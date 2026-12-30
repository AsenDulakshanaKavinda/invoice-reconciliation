"""SQLAlchemy 2.0 declarative models for invoice ingestion, 3-way matching, and HITL audit."""

from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


# ---------------------------------------------------------------------------
# Base
# ---------------------------------------------------------------------------
class Base(DeclarativeBase):
    pass


# ---------------------------------------------------------------------------
# 1. Enums
# ---------------------------------------------------------------------------
class UserRole(str, enum.Enum):
    UPLOADER = "UPLOADER"
    REVIEWER = "REVIEWER"
    ADMIN = "ADMIN"
    AUDITOR = "AUDITOR"


class IngestionSourceType(str, enum.Enum):
    REST_API = "REST_API"
    EMAIL = "EMAIL"
    MOCK_UPLOADER = "MOCK_UPLOADER"
    BATCH_DROP = "BATCH_DROP"


class InvoiceStatus(str, enum.Enum):
    INGESTED = "INGESTED"
    PROCESSING = "PROCESSING"
    PENDING_REVIEW = "PENDING_REVIEW"
    FLAGGED = "FLAGGED"
    RECONCILED = "RECONCILED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"


class MatchOutcome(str, enum.Enum):
    AUTO_MATCHED = "AUTO_MATCHED"
    PARTIAL_MATCH = "PARTIAL_MATCH"
    MISMATCH = "MISMATCH"
    DUPLICATE_SUSPECT = "DUPLICATE_SUSPECT"


class HitlAction(str, enum.Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    ESCALATE = "ESCALATE"
    REQUEST_CREDIT_NOTE = "REQUEST_CREDIT_NOTE"
    REPROCESS = "REPROCESS"


class ExceptionSeverity(str, enum.Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


def _pg_enum(enum_cls: type[enum.Enum], name: str) -> Enum:
    return Enum(
        enum_cls,
        name=name,
        values_callable=lambda obj: [e.value for e in obj],
        create_type=False,
    )


# ---------------------------------------------------------------------------
# 2. Users & Access Control
# ---------------------------------------------------------------------------
class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    email: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    full_name: Mapped[str] = mapped_column(Text, nullable=False)
    role: Mapped[UserRole] = mapped_column(
        _pg_enum(UserRole, "user_role"),
        nullable=False,
        server_default=text("'REVIEWER'::user_role"),
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    uploaded_invoices: Mapped[list[Invoice]] = relationship(
        back_populates="uploader",
        foreign_keys="Invoice.uploaded_by",
    )
    assigned_invoices: Mapped[list[Invoice]] = relationship(
        back_populates="reviewer",
        foreign_keys="Invoice.assigned_reviewer",
    )
    status_changes: Mapped[list[InvoiceStatusHistory]] = relationship(back_populates="actor")
    hitl_decisions: Mapped[list[HitlDecision]] = relationship(back_populates="reviewer")


# ---------------------------------------------------------------------------
# 3. ERP Reference Tables (PO & GRN for 3-Way Matching)
# ---------------------------------------------------------------------------
class Vendor(Base):
    __tablename__ = "vendors"
    __table_args__ = (
        CheckConstraint("trust_tier BETWEEN 1 AND 5", name="ck_vendors_trust_tier"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    vendor_code: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    legal_name: Mapped[str] = mapped_column(Text, nullable=False)
    tax_id: Mapped[str | None] = mapped_column(Text)
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, server_default=text("'USD'"))
    trust_tier: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default=text("2"))
    price_tolerance_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default=text("2.00")
    )
    qty_tolerance_pct: Mapped[Decimal] = mapped_column(
        Numeric(5, 2), nullable=False, server_default=text("1.00")
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    purchase_orders: Mapped[list[PurchaseOrder]] = relationship(back_populates="vendor")
    invoices: Mapped[list[Invoice]] = relationship(back_populates="vendor")


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    po_number: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    vendor_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vendors.id"), nullable=False
    )
    currency_code: Mapped[str] = mapped_column(String(3), nullable=False, server_default=text("'USD'"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False, server_default=text("'OPEN'"))
    ordered_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    vendor: Mapped[Vendor] = relationship(back_populates="purchase_orders")
    line_items: Mapped[list[PoLineItem]] = relationship(
        back_populates="purchase_order", cascade="all, delete-orphan"
    )
    goods_receipts: Mapped[list[GoodsReceipt]] = relationship(back_populates="purchase_order")
    invoices: Mapped[list[Invoice]] = relationship(back_populates="purchase_order")


class PoLineItem(Base):
    __tablename__ = "po_line_items"
    __table_args__ = (UniqueConstraint("po_id", "line_number", name="uq_po_line_items_po_line"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    po_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("purchase_orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku: Mapped[str] = mapped_column(Text, nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    quantity: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="line_items")
    grn_line_items: Mapped[list[GrnLineItem]] = relationship(back_populates="po_line_item")


class GoodsReceipt(Base):
    __tablename__ = "goods_receipts"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    grn_number: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    po_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id"), nullable=False
    )
    received_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    purchase_order: Mapped[PurchaseOrder] = relationship(back_populates="goods_receipts")
    line_items: Mapped[list[GrnLineItem]] = relationship(
        back_populates="goods_receipt", cascade="all, delete-orphan"
    )


class GrnLineItem(Base):
    __tablename__ = "grn_line_items"
    __table_args__ = (UniqueConstraint("grn_id", "line_number", name="uq_grn_line_items_grn_line"),)

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    grn_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("goods_receipts.id", ondelete="CASCADE"),
        nullable=False,
    )
    po_line_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("po_line_items.id")
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku: Mapped[str] = mapped_column(Text, nullable=False)
    quantity_rcvd: Mapped[Decimal] = mapped_column(Numeric(12, 3), nullable=False)

    goods_receipt: Mapped[GoodsReceipt] = relationship(back_populates="line_items")
    po_line_item: Mapped[PoLineItem | None] = relationship(back_populates="grn_line_items")


# ---------------------------------------------------------------------------
# 4. Ingestion Sources & Invoices (Storage-First Source of Truth)
# ---------------------------------------------------------------------------
class IngestionSource(Base):
    __tablename__ = "ingestion_sources"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(Text, nullable=False, unique=True)
    source_type: Mapped[IngestionSourceType] = mapped_column(
        _pg_enum(IngestionSourceType, "ingestion_source_type"),
        nullable=False,
    )
    config_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    last_healthy_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("TRUE"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    invoices: Mapped[list[Invoice]] = relationship(back_populates="source")


class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (
        CheckConstraint("file_size_bytes >= 0", name="ck_invoices_file_size_nonneg"),
        Index("idx_invoices_status_ingested", "status", text("ingested_at DESC")),
        Index("idx_invoices_reviewer_status", "assigned_reviewer", "status"),
        Index("idx_invoices_vendor_number", "vendor_id", "invoice_number"),
        Index("idx_invoices_sha256", "file_sha256"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    audit_run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, unique=True)
    invoice_number: Mapped[str | None] = mapped_column(Text)
    vendor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("vendors.id"))
    po_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("purchase_orders.id")
    )
    source_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ingestion_sources.id")
    )
    source_type: Mapped[IngestionSourceType] = mapped_column(
        _pg_enum(IngestionSourceType, "ingestion_source_type"),
        nullable=False,
    )
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"))

    # MinIO / S3 lineage
    s3_bucket: Mapped[str] = mapped_column(Text, nullable=False)
    s3_key: Mapped[str] = mapped_column(Text, nullable=False)
    file_sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    file_size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    page_count: Mapped[int | None] = mapped_column(Integer)
    is_scanned_pdf: Mapped[bool | None] = mapped_column(Boolean)

    # Extracted header financials
    currency_code: Mapped[str | None] = mapped_column(String(3))
    subtotal_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    tax_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    total_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    invoice_date: Mapped[date | None] = mapped_column(Date)
    due_date: Mapped[date | None] = mapped_column(Date)

    # Workflow & review state
    status: Mapped[InvoiceStatus] = mapped_column(
        _pg_enum(InvoiceStatus, "invoice_status"),
        nullable=False,
        server_default=text("'INGESTED'::invoice_status"),
    )
    assigned_reviewer: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    temporal_workflow_id: Mapped[str | None] = mapped_column(Text)
    temporal_run_id: Mapped[str | None] = mapped_column(Text)
    idempotency_key: Mapped[str | None] = mapped_column(Text, unique=True)

    ingested_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    vendor: Mapped[Vendor | None] = relationship(back_populates="invoices")
    purchase_order: Mapped[PurchaseOrder | None] = relationship(back_populates="invoices")
    source: Mapped[IngestionSource | None] = relationship(back_populates="invoices")
    uploader: Mapped[User | None] = relationship(
        back_populates="uploaded_invoices", foreign_keys=[uploaded_by]
    )
    reviewer: Mapped[User | None] = relationship(
        back_populates="assigned_invoices", foreign_keys=[assigned_reviewer]
    )
    line_items: Mapped[list[InvoiceLineItem]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    status_history: Mapped[list[InvoiceStatusHistory]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    reconciliation_runs: Mapped[list[ReconciliationRun]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    exceptions: Mapped[list[MatchException]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )
    hitl_decisions: Mapped[list[HitlDecision]] = relationship(
        back_populates="invoice", cascade="all, delete-orphan"
    )


class InvoiceLineItem(Base):
    __tablename__ = "invoice_line_items"
    __table_args__ = (
        UniqueConstraint("invoice_id", "line_number", name="uq_invoice_line_items_inv_line"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    line_number: Mapped[int] = mapped_column(Integer, nullable=False)
    sku: Mapped[str | None] = mapped_column(Text)
    description: Mapped[str | None] = mapped_column(Text)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3))
    unit_price: Mapped[Decimal | None] = mapped_column(Numeric(14, 4))
    line_total: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    bbox_json: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    confidence_score: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))

    invoice: Mapped[Invoice] = relationship(back_populates="line_items")


class InvoiceStatusHistory(Base):
    __tablename__ = "invoice_status_history"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    audit_run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    from_status: Mapped[InvoiceStatus | None] = mapped_column(
        _pg_enum(InvoiceStatus, "invoice_status")
    )
    to_status: Mapped[InvoiceStatus] = mapped_column(
        _pg_enum(InvoiceStatus, "invoice_status"), nullable=False
    )
    reason: Mapped[str | None] = mapped_column(Text)
    actor_user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id")
    )
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    invoice: Mapped[Invoice] = relationship(back_populates="status_history")
    actor: Mapped[User | None] = relationship(back_populates="status_changes")


# ---------------------------------------------------------------------------
# 5. Deterministic 3-Way Match, LLM Anomaly Routing & HITL Decisions
# ---------------------------------------------------------------------------
class ReconciliationRun(Base):
    __tablename__ = "reconciliation_runs"
    __table_args__ = (
        UniqueConstraint(
            "invoice_id", "attempt_number", name="uq_reconciliation_runs_inv_attempt"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    audit_run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    attempt_number: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("1"))
    match_outcome: Mapped[MatchOutcome] = mapped_column(
        _pg_enum(MatchOutcome, "match_outcome"), nullable=False
    )

    # Deterministic diff metrics
    po_variance_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, server_default=text("0")
    )
    grn_variance_qty: Mapped[Decimal] = mapped_column(
        Numeric(12, 3), nullable=False, server_default=text("0")
    )
    tax_variance_amount: Mapped[Decimal] = mapped_column(
        Numeric(14, 2), nullable=False, server_default=text("0")
    )
    diff_summary_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )

    # LLM extraction & anomaly metadata
    extractor_model: Mapped[str | None] = mapped_column(Text)
    anomaly_model: Mapped[str | None] = mapped_column(Text)
    overall_confidence: Mapped[Decimal | None] = mapped_column(Numeric(5, 4))
    llm_anomaly_notes: Mapped[str | None] = mapped_column(Text)
    routing_policy_version: Mapped[str] = mapped_column(
        Text, nullable=False, server_default=text("'v1'")
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    invoice: Mapped[Invoice] = relationship(back_populates="reconciliation_runs")
    exceptions: Mapped[list[MatchException]] = relationship(
        back_populates="reconciliation_run", cascade="all, delete-orphan"
    )


class MatchException(Base):
    __tablename__ = "match_exceptions"
    __table_args__ = (
        Index("idx_exceptions_unresolved", "is_resolved", "severity", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    reconciliation_run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("reconciliation_runs.id", ondelete="CASCADE"),
        nullable=False,
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    exception_code: Mapped[str] = mapped_column(Text, nullable=False)
    severity: Mapped[ExceptionSeverity] = mapped_column(
        _pg_enum(ExceptionSeverity, "exception_severity"),
        nullable=False,
        server_default=text("'MEDIUM'::exception_severity"),
    )
    details_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    is_resolved: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("FALSE"))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    reconciliation_run: Mapped[ReconciliationRun] = relationship(back_populates="exceptions")
    invoice: Mapped[Invoice] = relationship(back_populates="exceptions")


class HitlDecision(Base):
    __tablename__ = "hitl_decisions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    invoice_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("invoices.id", ondelete="CASCADE"), nullable=False
    )
    audit_run_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    reviewer_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    action: Mapped[HitlAction] = mapped_column(
        _pg_enum(HitlAction, "hitl_action"), nullable=False
    )
    comment: Mapped[str] = mapped_column(Text, nullable=False)
    override_payload: Mapped[dict[str, Any] | None] = mapped_column(JSONB)
    decided_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )

    invoice: Mapped[Invoice] = relationship(back_populates="hitl_decisions")
    reviewer: Mapped[User] = relationship(back_populates="hitl_decisions")


# ---------------------------------------------------------------------------
# 6. DLQ & Immutable Compliance Audit Log
# ---------------------------------------------------------------------------
class DeadLetterEvent(Base):
    __tablename__ = "dead_letter_events"
    __table_args__ = (
        Index(
            "idx_dlq_unreplayed",
            "replayed_at",
            postgresql_where=text("replayed_at IS NULL"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        primary_key=True,
        server_default=text("gen_random_uuid()"),
    )
    queue_name: Mapped[str] = mapped_column(Text, nullable=False)
    routing_key: Mapped[str | None] = mapped_column(Text)
    audit_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    payload_json: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    error_message: Mapped[str] = mapped_column(Text, nullable=False)
    retry_count: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    replayed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("idx_audit_logs_run_id", "audit_run_id", "created_at"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    audit_run_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    entity_type: Mapped[str] = mapped_column(Text, nullable=False)
    entity_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    actor_type: Mapped[str] = mapped_column(Text, nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    action: Mapped[str] = mapped_column(Text, nullable=False)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, server_default=text("'{}'::jsonb")
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("NOW()")
    )