"""Async SQLAlchemy 2.0 repository classes for ReconFlow (imports ORM models from models.py)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Sequence
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from reconciliation.core.model import (
    AuditLog,
    DeadLetterEvent,
    GRNLineItem,
    GoodsReceipt,
    HITLDecision,
    IngestionSource,
    Invoice,
    InvoiceLineItem,
    InvoiceStatusHistory,
    MatchException,
    POLineItem,
    PurchaseOrder,
    ReconciliationRun,
    User,
    Vendor,
)


class BaseRepository:
    def __init__(self, session: AsyncSession) -> None:
        self.session = session


class UserRepository(BaseRepository):
    async def get_by_id(self, user_id: UUID) -> User | None:
        return await self.session.get(User, user_id)

    async def get_by_email(self, email: str) -> User | None:
        res = await self.session.execute(select(User).where(User.email == email))
        return res.scalar_one_or_none()


class ERPReferenceRepository(BaseRepository):
    async def get_vendor(self, vendor_id: UUID) -> Vendor | None:
        return await self.session.get(Vendor, vendor_id)

    async def get_po_by_number(self, po_number: str) -> PurchaseOrder | None:
        res = await self.session.execute(select(PurchaseOrder).where(PurchaseOrder.po_number == po_number))
        return res.scalar_one_or_none()

    async def get_po_by_id(self, po_id: str) -> PurchaseOrder | None:
        res = await self.session.execute(select(PurchaseOrder).where(PurchaseOrder.id == po_id))
        return res.scalar_one_or_none()

    async def list_po_lines(self, po_id: UUID) -> Sequence[POLineItem]:
        res = await self.session.execute(
            select(POLineItem).where(POLineItem.po_id == po_id).order_by(POLineItem.line_number)
        )
        return res.scalars().all()

    async def list_grn_lines_for_po(self, po_id: UUID) -> Sequence[GRNLineItem]:
        stmt = (
            select(GRNLineItem)
            .join(GoodsReceipt, GRNLineItem.grn_id == GoodsReceipt.id)
            .where(GoodsReceipt.po_id == po_id)
            .order_by(GoodsReceipt.received_at, GRNLineItem.line_number)
        )
        res = await self.session.execute(stmt)
        return res.scalars().all()


class IngestionSourceRepository(BaseRepository):
    async def get_by_name(self, name: str) -> IngestionSource | None:
        res = await self.session.execute(select(IngestionSource).where(IngestionSource.name == name))
        return res.scalar_one_or_none()

    async def touch_health(self, source_id: UUID, healthy_at: datetime | None = None) -> None:
        ts = healthy_at or datetime.now(timezone.utc)
        await self.session.execute(
            update(IngestionSource).where(IngestionSource.id == source_id).values(last_healthy_at=ts)
        )


class InvoiceRepository(BaseRepository):
    async def get_by_id(self, invoice_id: UUID) -> Invoice | None:
        return await self.session.get(Invoice, invoice_id)

    async def get_by_audit_run_id(self, audit_run_id: UUID) -> Invoice | None:
        res = await self.session.execute(select(Invoice).where(Invoice.audit_run_id == audit_run_id))
        return res.scalar_one_or_none()

    async def find_duplicate_by_sha256(
        self, file_sha256: str, exclude_invoice_id: UUID | None = None
    ) -> Invoice | None:
        stmt = select(Invoice).where(Invoice.file_sha256 == file_sha256, Invoice.status != "FAILED")
        if exclude_invoice_id is not None:
            stmt = stmt.where(Invoice.id != exclude_invoice_id)
        res = await self.session.execute(stmt.order_by(Invoice.ingested_at.asc()).limit(1))
        return res.scalar_one_or_none()

    async def list_by_status(self, status: str, limit: int = 50, offset: int = 0) -> Sequence[Invoice]:
        stmt = (
            select(Invoice)
            .where(Invoice.status == status)
            .order_by(Invoice.ingested_at.desc())
            .limit(limit)
            .offset(offset)
        )
        res = await self.session.execute(stmt)
        return res.scalars().all()

    async def create(self, invoice: Invoice) -> Invoice:
        self.session.add(invoice)
        await self.session.flush()
        return invoice

    async def replace_line_items(self, invoice_id: UUID, items: Sequence[InvoiceLineItem]) -> None:
        existing = await self.session.execute(
            select(InvoiceLineItem).where(InvoiceLineItem.invoice_id == invoice_id)
        )
        for row in existing.scalars().all():
            await self.session.delete(row)
        for item in items:
            self.session.add(item)
        await self.session.flush()

    async def list_line_items(self, invoice_id: UUID) -> Sequence[InvoiceLineItem]:
        res = await self.session.execute(
            select(InvoiceLineItem)
            .where(InvoiceLineItem.invoice_id == invoice_id)
            .order_by(InvoiceLineItem.line_number)
        )
        return res.scalars().all()

    async def transition_status(
        self,
        invoice_id: UUID,
        audit_run_id: UUID,
        to_status: str,
        reason: str | None = None,
        actor_user_id: UUID | None = None,
    ) -> InvoiceStatusHistory:
        inv = await self.get_by_id(invoice_id)
        if inv is None:
            raise ValueError(f"Invoice not found: {invoice_id}")
        from_status = inv.status
        now = datetime.now(timezone.utc)
        inv.status = to_status
        inv.updated_at = now
        history = InvoiceStatusHistory(
            invoice_id=invoice_id,
            audit_run_id=audit_run_id,
            from_status=from_status,
            to_status=to_status,
            reason=reason,
            actor_user_id=actor_user_id,
            changed_at=now,
        )
        self.session.add(history)
        await self.session.flush()
        return history


class ReconciliationRepository(BaseRepository):
    async def create_run(
        self, run: ReconciliationRun, exceptions: Sequence[MatchException] = ()
    ) -> ReconciliationRun:
        self.session.add(run)
        for exc in exceptions:
            self.session.add(exc)
        await self.session.flush()
        return run

    async def list_unresolved_exceptions(self, invoice_id: UUID) -> Sequence[MatchException]:
        res = await self.session.execute(
            select(MatchException)
            .where(MatchException.invoice_id == invoice_id, MatchException.is_resolved.is_(False))
            .order_by(MatchException.created_at.asc())
        )
        return res.scalars().all()

    async def resolve_exceptions(self, invoice_id: UUID, resolved_at: datetime | None = None) -> None:
        ts = resolved_at or datetime.now(timezone.utc)
        await self.session.execute(
            update(MatchException)
            .where(MatchException.invoice_id == invoice_id, MatchException.is_resolved.is_(False))
            .values(is_resolved=True, resolved_at=ts)
        )

    async def record_hitl_decision(self, decision: HITLDecision) -> HITLDecision:
        self.session.add(decision)
        await self.session.flush()
        return decision


class OpsAuditRepository(BaseRepository):
    async def record_dlq_event(self, event: DeadLetterEvent) -> DeadLetterEvent:
        self.session.add(event)
        await self.session.flush()
        return event

    async def list_unreplayed_dlq_events(self, limit: int = 100) -> Sequence[DeadLetterEvent]:
        res = await self.session.execute(
            select(DeadLetterEvent)
            .where(DeadLetterEvent.replayed_at.is_(None))
            .order_by(DeadLetterEvent.created_at.asc())
            .limit(limit)
        )
        return res.scalars().all()

    async def mark_dlq_replayed(self, dlq_id: UUID, replayed_at: datetime | None = None) -> None:
        ts = replayed_at or datetime.now(timezone.utc)
        await self.session.execute(
            update(DeadLetterEvent).where(DeadLetterEvent.id == dlq_id).values(replayed_at=ts)
        )

    async def append_audit_log(
        self,
        *,
        audit_run_id: UUID | None,
        entity_type: str,
        entity_id: UUID | None,
        actor_type: str,
        actor_id: UUID | None,
        action: str,
        metadata_json: dict[str, Any] | None = None,
    ) -> AuditLog:
        entry = AuditLog(
            audit_run_id=audit_run_id,
            entity_type=entity_type,
            entity_id=entity_id,
            actor_type=actor_type,
            actor_id=actor_id,
            action=action,
            metadata_json=metadata_json or {},
            created_at=datetime.now(timezone.utc),
        )
        self.session.add(entry)
        await self.session.flush()
        return entry

    async def list_audit_timeline(self, audit_run_id: UUID) -> Sequence[AuditLog]:
        res = await self.session.execute(
            select(AuditLog)
            .where(AuditLog.audit_run_id == audit_run_id)
            .order_by(AuditLog.created_at.asc(), AuditLog.id.asc())
        )
        return res.scalars().all()


class ReconFlowRepository(BaseRepository):
    """Facade combining domain repositories over a single AsyncSession."""

    def __init__(self, session: AsyncSession) -> None:
        super().__init__(session)
        self.users = UserRepository(session)
        self.erp = ERPReferenceRepository(session)
        self.sources = IngestionSourceRepository(session)
        self.invoices = InvoiceRepository(session)
        self.reconciliation = ReconciliationRepository(session)
        self.ops = OpsAuditRepository(session)


"""
use - 
repo = ReconFlowRepository(session)
po = await repo.erp.get_po_by_number("PO-88410")
await repo.invoices.transition_status(invoice_id, audit_run_id, "PROCESSING", reason="Worker claimed")
await repo.ops.append_audit_log(
    audit_run_id=audit_run_id,
    entity_type="INVOICE",
    entity_id=invoice_id,
    actor_type="SYSTEM",
    actor_id=None,
    action="THREE_WAY_MATCH_STARTED",
)
"""