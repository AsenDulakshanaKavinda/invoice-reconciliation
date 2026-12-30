

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from temporalio import activity

from reconciliation.core.conn import get_db
from reconciliation.core.model import MatchException, PurchaseOrder, ReconciliationRun
from reconciliation.core.repository import ReconFlowRepository
from reconciliation.temporal_worker.activities.three_way_match import GRNLineSnapshot, InvoiceLineSnapshot, InvoiceSnapshot, MatchPolicy, POLineSnapshot, POSnapshot, VendorSnapshot, run_three_way_match


@activity.defn(name="run_and_persist_three_way_match")
async def run_and_persist_three_way_match(
    invoice_id: str,
    audit_run_id: str,
    attempt_number: int = 1,
    po_number_hint: str | None = None,
    extractor_model: str = "doc-ocr-v1",
    overall_confidence: str = "0.9500",
    anomaly_model: str | None = None,
    llm_anomaly_notes: str | None = None,
) -> dict[str, Any]:
    inv_uuid = UUID(invoice_id)
    audit_uuid = UUID(audit_run_id)

    # 1. Fetch invoice and related data from the database
    db = get_db()
    repo = ReconFlowRepository(db)
    invoice = await repo.invoices.get_by_id(inv_uuid)
    if invoice is None:
        raise ValueError(f"Invoice not found: {invoice_id}")

    # 2. Fetch line items and vendor snapshot
    inv_lines = await repo.invoices.list_line_items(inv_uuid)

    # 3. Fetch vendor snapshot if vendor_id is present
    vendor = await repo.erp.get_vendor(invoice.vendor_id) if invoice.vendor_id else None
    vendor_snap = (
        VendorSnapshot(
            id=vendor.id,
            currency_code=vendor.currency_code,
            trust_tier=vendor.trust_tier,
            price_tolerance_pct=vendor.price_tolerance_pct,
            qty_tolerance_pct=vendor.qty_tolerance_pct,
            is_active=vendor.is_active,
        )
        if vendor
        else None
    )

    # 
    po = None
    if po_number_hint:
        po = await repo.erp.get_po_by_number(po_number_hint)
    elif invoice.po_id is not None:
        po = await repo.erp.get_po_by_id(invoice.po_id)

    po_snap: POSnapshot | None = None
    grn_snaps: tuple[GRNLineSnapshot, ...] = ()

    if po is not None:
        po_lines = await repo.erp.list_po_lines(po.id)
        grn_lines = await repo.erp.list_grn_lines_for_po(po.id)
        po_snap = POSnapshot(
            id=po.id,
            po_number=po.po_number,
            vendor_id=po.vendor_id,
            currency_code=po.currency_code,
            total_amount=po.total_amount,
            status=po.status,
            lines=tuple(
                POLineSnapshot(
                    line_number=p.line_number,
                    sku=p.sku,
                    description=p.description,
                    quantity=p.quantity,
                    unit_price=p.unit_price,
                    line_total=p.line_total,
                    po_line_id=p.id,
                )
                for p in po_lines
            ),
        )
        grn_snaps = tuple(
            GRNLineSnapshot(
                line_number=g.line_number,
                sku=g.sku,
                quantity_rcvd=g.quantity_rcvd,
                po_line_id=g.po_line_id,
            )
            for g in grn_lines
        )
        dup_sha = await repo.invoices.find_duplicate_by_sha256(
            invoice.file_sha256, exclude_invoice_id=invoice.id
        )

        invoice_snap = InvoiceSnapshot(
            id=invoice.id,
            audit_run_id=invoice.audit_run_id,
            invoice_number=invoice.invoice_number,
            vendor_id=invoice.vendor_id,
            po_id=po.id if po else invoice.po_id,
            file_sha256=invoice.file_sha256,
            currency_code=invoice.currency_code,
            subtotal_amount=invoice.subtotal_amount,
            tax_amount=invoice.tax_amount,
            total_amount=invoice.total_amount,
            invoice_date=invoice.invoice_date,
            due_date=invoice.due_date,
            lines=tuple(
                InvoiceLineSnapshot(
                    line_number=line.line_number,
                    sku=line.sku,
                    description=line.description,
                    quantity=line.quantity,
                    unit_price=line.unit_price,
                    line_total=line.line_total,
                    confidence_score=line.confidence_score,
                )
                for line in inv_lines
            ),
            duplicate_sha256_invoice_id=dup_sha.id if dup_sha else None,
        )

        result = run_three_way_match(
            invoice=invoice_snap,
            vendor=vendor_snap,
            po=po_snap,
            grn_lines=grn_snaps,
            policy=MatchPolicy(),
        )

        run_id = uuid4()
        now = datetime.now(timezone.utc)
        run_row = ReconciliationRun(
            id=run_id,
            invoice_id=inv_uuid,
            audit_run_id=audit_uuid,
            attempt_number=attempt_number,
            match_outcome=result.match_outcome,
            po_variance_amount=result.po_variance_amount,
            grn_variance_qty=result.grn_variance_qty,
            tax_variance_amount=result.tax_variance_amount,
            diff_summary_json=result.diff_summary,
            extractor_model=extractor_model,
            anomaly_model=anomaly_model,
            overall_confidence=Decimal(overall_confidence),
            llm_anomaly_notes=llm_anomaly_notes,
            routing_policy_version=result.routing_policy_version,
            created_at=now,
        )
        exc_rows = [
            MatchException(
                id=uuid4(),
                reconciliation_run_id=run_id,
                invoice_id=inv_uuid,
                exception_code=exc.exception_code,
                severity=exc.severity,
                details_json=exc.details,
                is_resolved=False,
                created_at=now,
            )
            for exc in result.exceptions
        ]
        await repo.reconciliation.create_run(run_row, exc_rows)

        await repo.invoices.transition_status(
            inv_uuid,
            audit_uuid,
            result.recommended_status,
            reason=f"3-way match outcome: {result.match_outcome} (attempt {attempt_number})",
        )
        await repo.ops.append_audit_log(
            audit_run_id=audit_uuid,
            entity_type="RECONCILIATION_RUN",
            entity_id=run_id,
            actor_type="SYSTEM",
            actor_id=None,
            action="THREE_WAY_MATCH_COMPLETED",
            metadata_json={
                "match_outcome": result.match_outcome,
                "recommended_status": result.recommended_status,
                "exception_count": len(result.exceptions),
                "exception_codes": [e.exception_code for e in result.exceptions],
                "routing_policy_version": result.routing_policy_version,
            },
        )
        

    return {
        "reconciliation_run_id": str(run_id),
        "invoice_id": invoice_id,
        "audit_run_id": audit_run_id,
        "match_outcome": result.match_outcome,
        "recommended_status": result.recommended_status,
        "po_variance_amount": str(result.po_variance_amount),
        "grn_variance_qty": str(result.grn_variance_qty),
        "tax_variance_amount": str(result.tax_variance_amount),
        "requires_llm_explanation": result.requires_llm_explanation,
        "exceptions": [
            {
                "exception_code": e.exception_code,
                "severity": e.severity,
                "details": e.details,
            }
            for e in result.exceptions
        ],
    }











