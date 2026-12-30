



import asyncio
from datetime import date
from decimal import Decimal
import io
from typing import Any
from uuid import UUID, uuid4

from pydantic import BaseModel

from temporalio import activity

from reconciliation.core.conn import get_db
from reconciliation.core.minio_store import get_minio_client
from reconciliation.core.model import InvoiceLineItem
from reconciliation.core.repository import ReconFlowRepository



class ExtractedLineItemDTO(BaseModel):
    line_number: int
    sku: str | None
    description: str | None
    quantity: str | None
    unit_price: str | None
    line_total: str | None
    bbox_json: dict[str, Any] 
    confidence_score: str = "0.9500"


class ExtractionOutput(BaseModel):
    invoice_id: str
    audit_run_id: str
    invoice_number: str | None
    po_number: str | None
    currency_code: str | None
    subtotal_amount: str | None
    tax_amount: str | None
    total_amount: str | None
    invoice_date: str | None
    due_date: str | None
    page_count: int
    is_scanned_pdf: bool
    overall_confidence: str
    extractor_model: str
    lines: list[ExtractedLineItemDTO] 


def _download_pdf_bytes(bucket: str, key: str) -> bytes:
    client = get_minio_client()
    response = client.get_object(bucket, key)
    try:
        return response.read()
    finally:
        response.close()
        response.release_conn()

def _detect_pdf_metadata(pdf_bytes: bytes) -> tuple[int, bool]:
    try:
        from pypdf import PdfReader
        reader = PdfReader(io.BytesIO(pdf_bytes))
        page_count = len(reader.pages)
        extracted_text = "".join((page.extract_text() or "").strip() for page in reader.pages)
        is_scanned = len(extracted_text) < 25
        return max(page_count, 1), is_scanned
    except Exception:
        return 1, False

def _run_document_extractor(pdf_bytes: bytes, invoice_id: str, audit_run_id: str):
    page_count, is_scanned = _detect_pdf_metadata(pdf_bytes)
    return ExtractionOutput(
        invoice_id=invoice_id,
        audit_run_id=audit_run_id,
        invoice_number=None,
        po_number=None,
        currency_code="USD",
        subtotal_amount=None,
        tax_amount=None,
        total_amount=None,
        invoice_date=None,
        due_date=None,
        page_count=page_count,
        is_scanned_pdf=is_scanned,
        overall_confidence="0.9500",
        extractor_model="doc-ocr-v1",
        lines=[],
    ) 


@activity.defn(name="ocr_extract_invoice")
async def ocr_extract_invoice(invoice_id: str, audit_run_id: str) -> dict[str, Any]:
    inv_uuid = UUID(invoice_id)
    audit_uuid = UUID(audit_run_id)

    db = get_db()
    repo = ReconFlowRepository(db)

    invoice = await repo.invoices.get_by_id(inv_uuid)
    if invoice is None:
        raise ValueError(f"Invoice not found for OCR extraction: {invoice_id}")

    await repo.invoices.transition_status(
        inv_uuid, audit_uuid, "PROCESSING", reason="OCR extraction activity started",
    )

    s3_bucket = invoice.s3_bucket
    s3_key = invoice.s3_key

    pdf_bytes = await asyncio.to_thread(_download_pdf_bytes, s3_bucket, s3_key)
    extraction = await asyncio.to_thread(
        _run_document_extractor, pdf_bytes, invoice_id, audit_run_id
    )

    invoice = await repo.invoices.get_by_id(inv_uuid)
    if invoice is None:
        raise ValueError(f"Invoice disappeared during OCR extraction: {invoice_id}")

    invoice.page_count = extraction.page_count
    invoice.is_scanned_pdf = extraction.is_scanned_pdf
    if extraction.invoice_number and not invoice.invoice_number:
        invoice.invoice_number = extraction.invoice_number
    if extraction.currency_code and not invoice.currency_code:
        invoice.currency_code = extraction.currency_code
    if extraction.subtotal_amount is not None:
        invoice.subtotal_amount = Decimal(extraction.subtotal_amount)
    if extraction.tax_amount is not None:
        invoice.tax_amount = Decimal(extraction.tax_amount)
    if extraction.total_amount is not None:
        invoice.total_amount = Decimal(extraction.total_amount)
    if extraction.invoice_date:
        invoice.invoice_date = date.fromisoformat(extraction.invoice_date)
    if extraction.due_date:
        invoice.due_date = date.fromisoformat(extraction.due_date)

    if extraction.lines:
        orm_lines = [
            InvoiceLineItem(
                id=uuid4(),
                invoice_id=inv_uuid,
                line_number=line.line_number,
                sku=line.sku,
                description=line.description,
                quantity=Decimal(line.quantity) if line.quantity is not None else None,
                unit_price=Decimal(line.unit_price) if line.unit_price is not None else None,
                line_total=Decimal(line.line_total) if line.line_total is not None else None,
                bbox_json=line.bbox_json or None,
                confidence_score=Decimal(line.confidence_score),
            )
            for line in extraction.lines
        ]
        await repo.invoices.replace_line_items(inv_uuid, orm_lines)

    await repo.ops.append_audit_log(
            audit_run_id=audit_uuid,
            entity_type="INVOICE",
            entity_id=inv_uuid,
            actor_type="SYSTEM",
            actor_id=None,
            action="OCR_EXTRACTION_COMPLETED",
            metadata_json={
                "extractor_model": extraction.extractor_model,
                "page_count": extraction.page_count,
                "is_scanned_pdf": extraction.is_scanned_pdf,
                "line_count": len(extraction.lines),
                "overall_confidence": extraction.overall_confidence,
            },
        )

    return {
        "invoice_id": invoice_id,
        "audit_run_id": audit_run_id,
        "po_number": extraction.po_number,
        "overall_confidence": extraction.overall_confidence,
        "extractor_model": extraction.extractor_model,
        "line_count": len(extraction.lines),
        "is_scanned_pdf": extraction.is_scanned_pdf,
    }

    








