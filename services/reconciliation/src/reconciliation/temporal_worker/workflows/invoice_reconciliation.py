from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from pydantic import BaseModel
from temporalio import workflow
from temporalio.common import RetryPolicy



with workflow.unsafe.imports_passed_through():
    from reconciliation.core.repository import ReconFlowRepository


class InvoiceReconciliationInput(BaseModel):
    invoice_id: str
    audit_run_id: str
    po_number_hint: str | None = None
    attempt_number: int = 1
    hitl_timeout_hours: int = 72


class HITLDecisionSignal(BaseModel):
    reviewer_id: str
    action: str  # APPROVE | REJECT | ESCALATE | REQUEST_CREDIT_NOTE | REPROCESS
    comment: str
    override_payload: dict[str, Any] | None = None


class InvoiceReconciliationResult(BaseModel):
    invoice_id: str
    audit_run_id: str
    final_status: str
    match_outcome: str
    reconciliation_run_id: str
    hitl_action: str | None = None
    attempts: int = 1


@workflow.defn(name="InvoiceReconciliationWorkflow")
class InvoiceReconciliationWorkflow:
    """Durable workflow orchestrating OCR -> 3-way match -> anomaly notes -> HITL signals."""

    def __init__(self) -> None:
        self._pending_decision: HITLDecisionSignal | None = None
        self._current_status: str = "INGESTED"
        self._last_outcome: str = "UNKNOWN"
        self._last_run_id: str = ""
        self._attempt: int = 1

    @workflow.signal(name="hitl_decision")
    async def receive_hitl_decision(self, decision: HITLDecisionSignal) -> None:
        self._pending_decision = decision

    @workflow.query(name="workflow_state")
    def get_workflow_state(self) -> dict[str, Any]:
        return {
            "status": self._current_status,
            "match_outcome": self._last_outcome,
            "reconciliation_run_id": self._last_run_id,
            "attempt": self._attempt,
            "awaiting_hitl": self._pending_decision is None
            and self._current_status in {"PENDING_REVIEW", "FLAGGED"},
        }

    @workflow.run
    async def run(self, inp: InvoiceReconciliationInput) -> InvoiceReconciliationResult:
        self._attempt = inp.attempt_number
        po_hint = inp.po_number_hint

        activity_retry = RetryPolicy(
            initial_interval=timedelta(seconds=2),
            backoff_coefficient=2.0,
            maximum_interval=timedelta(seconds=60),
            maximum_attempts=5,
        )

        # 1. OCR extraction from MinIO + line-item persistence
        extraction = await workflow.execute_activity(
            "ocr_extract_invoice",
            args=[inp.invoice_id, inp.audit_run_id],
            start_to_close_timeout=timedelta(minutes=5),
            retry_policy=activity_retry,
        )
        if extraction.get("po_number") and not po_hint:
            po_hint = extraction["po_number"]

        hitl_action_taken: str | None = None

        while True:
            # 2. Deterministic 3-way match + atomic persistence
            match_res = await workflow.execute_activity(
                "run_and_persist_three_way_match",
                args=[
                    inp.invoice_id,
                    inp.audit_run_id,
                    self._attempt,
                    po_hint,
                    extraction.get("extractor_model", "doc-ocr-v1"),
                    extraction.get("overall_confidence", "0.9500"),
                ],
                start_to_close_timeout=timedelta(minutes=2),
                retry_policy=activity_retry,
            )

            self._last_run_id = match_res["reconciliation_run_id"]
            self._last_outcome = match_res["match_outcome"]
            self._current_status = match_res["recommended_status"]

            # 3. Optional plain-English explanation when exceptions exist
            if match_res.get("requires_llm_explanation"):
                await workflow.execute_activity(
                    "explain_match_anomalies",
                    args=[
                        self._last_run_id,
                        inp.invoice_id,
                        inp.audit_run_id,
                        match_res,
                    ],
                    start_to_close_timeout=timedelta(minutes=2),
                    retry_policy=activity_retry,
                )

            # Fast path: clean auto-match
            if self._current_status == "RECONCILED":
                return InvoiceReconciliationResult(
                    invoice_id=inp.invoice_id,
                    audit_run_id=inp.audit_run_id,
                    final_status="RECONCILED",
                    match_outcome=self._last_outcome,
                    reconciliation_run_id=self._last_run_id,
                    hitl_action=hitl_action_taken,
                    attempts=self._attempt,
                )

            # 4. Pause for Human-in-the-Loop (HITL) signal
            self._pending_decision = None
            timed_out = False
            try:
                await workflow.wait_condition(
                    lambda: self._pending_decision is not None,
                    timeout=timedelta(hours=inp.hitl_timeout_hours),
                )
            except TimeoutError:
                timed_out = True

            if timed_out or self._pending_decision is None:
                self._current_status = await workflow.execute_activity(
                    "apply_hitl_decision",
                    args=[
                        inp.invoice_id,
                        inp.audit_run_id,
                        "system-sla-timeout",
                        "ESCALATE",
                        f"HITL review timed out after {inp.hitl_timeout_hours}h",
                        None,
                    ],
                    start_to_close_timeout=timedelta(minutes=1),
                    retry_policy=activity_retry,
                )
                return InvoiceReconciliationResult(
                    invoice_id=inp.invoice_id,
                    audit_run_id=inp.audit_run_id,
                    final_status=self._current_status,
                    match_outcome=self._last_outcome,
                    reconciliation_run_id=self._last_run_id,
                    hitl_action="ESCALATE",
                    attempts=self._attempt,
                )

            decision = self._pending_decision
            hitl_action_taken = decision.action

            if decision.action == "REPROCESS":
                # Re-run OCR if requested, then loop back for a new reconciliation attempt
                extraction = await workflow.execute_activity(
                    "ocr_extract_invoice",
                    args=[inp.invoice_id, inp.audit_run_id],
                    start_to_close_timeout=timedelta(minutes=5),
                    retry_policy=activity_retry,
                )
                if extraction.get("po_number"):
                    po_hint = extraction["po_number"]
                self._attempt += 1
                continue

            final_status = await workflow.execute_activity(
                "apply_hitl_decision",
                args=[
                    inp.invoice_id,
                    inp.audit_run_id,
                    decision.reviewer_id,
                    decision.action,
                    decision.comment,
                    decision.override_payload,
                ],
                start_to_close_timeout=timedelta(minutes=1),
                retry_policy=activity_retry,
            )
            self._current_status = final_status
            return InvoiceReconciliationResult(
                invoice_id=inp.invoice_id,
                audit_run_id=inp.audit_run_id,
                final_status=final_status,
                match_outcome=self._last_outcome,
                reconciliation_run_id=self._last_run_id,
                hitl_action=decision.action,
                attempts=self._attempt,
            )