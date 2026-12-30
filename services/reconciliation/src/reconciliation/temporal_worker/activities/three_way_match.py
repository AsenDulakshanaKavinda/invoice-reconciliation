
from __future__ import annotations


from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any
from uuid import UUID

from pydantic import BaseModel

# Model classes used for three-way match activities in the reconciliation service. 
# These classes are used to represent snapshots of vendors, purchase orders, goods receipt notes, invoices, 
# and the results of the three-way match process. They provide a structured way to handle and validate data throughout the reconciliation workflow.


class VendorSnapshot(BaseModel):
    """ Snapshot representation of a vendor in the reconciliation process.
    Attributes:
        id (UUID): Unique identifier for the vendor.
        currency_code (str): The currency code associated with the vendor.
        trust_tier (int): The trust tier level of the vendor.
        price_tolerance_pct (Decimal): The percentage tolerance for price discrepancies.
        qty_tolerance_pct (Decimal): The percentage tolerance for quantity discrepancies.
        is_active (bool): Indicates whether the vendor is currently active. Defaults to True.
    """
    id: UUID
    currency_code: str
    trust_tier: int
    price_tolerance_pct: Decimal
    qty_tolerance_pct: Decimal
    is_active: bool = True


class POLineSnapshot(BaseModel):
    """ Snapshot representation of a purchase order line in the reconciliation process.
    Attributes:
        line_number (int): The line number of the purchase order.
        sku (str): The stock keeping unit for the item.
        description (str): A description of the item.
        quantity (Decimal): The quantity ordered.
        unit_price (Decimal): The price per unit.
        line_total (Decimal): The total amount for the line.
    """
    line_number: int
    sku: str
    description: str
    quantity: Decimal
    unit_price: Decimal
    line_total: Decimal
    po_line_id: UUID | None = None


class POSnapshot(BaseModel):
    """ Snapshot representation of a purchase order in the reconciliation process.
    Attributes:
        id (UUID): Unique identifier for the purchase order.
        po_number (str): The purchase order number.
        vendor_id (UUID): The identifier for the vendor associated with the purchase order.
        currency_code (str): The currency code associated with the purchase order.
        total_amount (Decimal): The total amount for the purchase order.
        status (str): The status of the purchase order.
        lines (tuple[POLineSnapshot, ...]): A tuple of line items associated with the purchase order.
    """
    id: UUID
    po_number: str
    vendor_id: UUID
    currency_code: str
    total_amount: Decimal
    status: str
    lines: tuple[POLineSnapshot, ...] = ()


class GRNLineSnapshot(BaseModel):
    """ Snapshot representation of a goods receipt note line in the reconciliation process.
    Attributes:
        line_number (int): The line number of the goods receipt note.
        sku (str): The stock keeping unit for the item.
        quantity_rcvd (Decimal): The quantity received.
        po_line_id (UUID | None): The identifier for the purchase order line associated with the goods receipt note.
    """
    line_number: int
    sku: str
    quantity_rcvd: Decimal
    po_line_id: UUID | None = None



class InvoiceLineSnapshot(BaseModel):
    """ Snapshot representation of an invoice line in the reconciliation process.
    Attributes:
        line_number (int): The line number of the invoice.
        sku (str | None): The stock keeping unit for the item.
        description (str | None): A description of the item.
        quantity (Decimal | None): The quantity invoiced.
        unit_price (Decimal | None): The price per unit.
        line_total (Decimal | None): The total amount for the line.
        confidence_score (Decimal | None): The confidence score for the line.
    """
    line_number: int
    sku: str | None
    description: str | None
    quantity: Decimal | None
    unit_price: Decimal | None
    line_total: Decimal | None
    confidence_score: Decimal | None = None



class InvoiceSnapshot(BaseModel):
    """ Snapshot representation of an invoice in the reconciliation process.
    Attributes:
        id (UUID): Unique identifier for the invoice.
        audit_run_id (UUID): The identifier for the audit run associated with the invoice.
        invoice_number (str | None): The invoice number.
        vendor_id (UUID | None): The identifier for the vendor associated with the invoice.
        po_id (UUID | None): The identifier for the purchase order associated with the invoice.
        file_sha256 (str): The SHA256 hash of the invoice file.
        currency_code (str | None): The currency code associated with the invoice.
        subtotal_amount (Decimal | None): The subtotal amount for the invoice.
        tax_amount (Decimal | None): The tax amount for the invoice.
        total_amount (Decimal | None): The total amount for the invoice.
    """
    id: UUID
    audit_run_id: UUID
    invoice_number: str | None
    vendor_id: UUID | None
    po_id: UUID | None
    file_sha256: str
    currency_code: str | None
    subtotal_amount: Decimal | None
    tax_amount: Decimal | None
    total_amount: Decimal | None
    invoice_date: date | None
    due_date: date | None
    lines: tuple[InvoiceLineSnapshot, ...] = ()
    duplicate_sha256_invoice_id: UUID | None = None
    duplicate_invoice_number_id: UUID | None = None



class MatchPolicy(BaseModel):
    """ Defines the matching policy parameters used in the reconciliation process.
    Attributes:
        min_confidence (Decimal): The minimum confidence score required for a match.
        tax_tolerance_amount (Decimal): The tolerance amount for tax discrepancies.
        subtotal_tolerance_amount (Decimal): The tolerance amount for subtotal discrepancies.
        price_floor_amount (Decimal | None): The minimum price allowed for matching.
        price_cap_amount (Decimal | None): The maximum price allowed for matching.
        routing_policy_version (str): The version of the routing policy to be applied.
    """
    min_confidence: Decimal = Decimal("0.8500")
    tax_tolerance_amount: Decimal = Decimal("0.50")
    subtotal_tolerance_amount: Decimal = Decimal("0.50")
    price_floor_amount: Decimal | None = None
    price_cap_amount: Decimal | None = None
    routing_policy_version: str = "v1"



class MatchExceptionDraft(BaseModel):
    """ Represents an exception encountered during the three-way match process.
    Attributes:
        exception_code (str): A code representing the type of exception.
        severity (str): The severity level of the exception.
        details (dict[str, Any]): Additional details about the exception.
    """
    exception_code: str
    severity: str
    details: dict[str, Any] 



class ThreeWayMatchResult(BaseModel):
    """ Represents the result of the three-way match process.
    Attributes:
        invoice_id (UUID): The identifier for the invoice involved in the match.
        audit_run_id (UUID): The identifier for the audit run associated with the match.
        match_outcome (str): The outcome of the match (e.g., AUTO_MATCHED, PARTIAL_MATCH, MISMATCH, DUPLICATE_SUSPECT).
        recommended_status (str): The recommended status for the invoice based on the match outcome (e.g., RECONCILED, PENDING_REVIEW, FLAGGED).
        po_variance_amount (Decimal): The variance amount between the purchase order and the invoice.
        grn_variance_qty (Decimal): The variance quantity between the goods receipt note and the invoice.
        tax_variance_amount (Decimal): The variance amount for tax discrepancies.
        diff_summary (dict[str, Any]): A summary of the differences identified during the match process.
        exceptions (tuple[MatchExceptionDraft, ...]): A tuple of exceptions encountered during the match process.
        routing_policy_version (str): The version of the routing policy applied during the match.
        requires_llm_explanation (bool): Indicates whether an explanation from a language model is required for the match outcome.
    """
    invoice_id: UUID
    audit_run_id: UUID
    match_outcome: str  # AUTO_MATCHED | PARTIAL_MATCH | MISMATCH | DUPLICATE_SUSPECT
    recommended_status: str  # RECONCILED | PENDING_REVIEW | FLAGGED
    po_variance_amount: Decimal
    grn_variance_qty: Decimal
    tax_variance_amount: Decimal
    diff_summary: dict[str, Any]
    exceptions: tuple[MatchExceptionDraft, ...]
    routing_policy_version: str
    requires_llm_explanation: bool

CENT = Decimal("0.01")
PRICE_SCALE = Decimal("0.0001")
QTY_SCALE = Decimal("0.001")
PCT_SCALE = Decimal("0.01")
HUNDRED = Decimal("100")


def quantize_money(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def quantize_price(value: Decimal) -> Decimal:
    return value.quantize(PRICE_SCALE, rounding=ROUND_HALF_UP)


def quantize_qty(value: Decimal) -> Decimal:
    return value.quantize(QTY_SCALE, rounding=ROUND_HALF_UP)


def quantize_pct(value: Decimal) -> Decimal:
    return value.quantize(PCT_SCALE, rounding=ROUND_HALF_UP)


def _pct_diff(actual: Decimal, expected: Decimal) -> Decimal:
    if expected == Decimal("0"):
        return Decimal("100") if actual != Decimal("0") else Decimal("0")
    return quantize_pct((abs(actual - expected) / abs(expected)) * HUNDRED)


def _normalize_sku(sku: str | None) -> str:
    return (sku or "").strip().upper()


def run_three_way_match(
    invoice: InvoiceSnapshot,
    vendor: VendorSnapshot | None,
    po: POSnapshot | None,
    grn_lines: tuple[GRNLineSnapshot, ...] = (),
    policy: MatchPolicy | None = None,
) -> ThreeWayMatchResult:
    """Execute deterministic 3-way matching rules without DB or network I/O."""
    cfg = policy or MatchPolicy()
    exceptions: list[MatchExceptionDraft] = []
    line_diffs: list[dict[str, Any]] = []

    inv_currency = (invoice.currency_code or "").strip().upper()
    inv_subtotal = invoice.subtotal_amount if invoice.subtotal_amount is not None else Decimal("0.00")
    inv_tax = invoice.tax_amount if invoice.tax_amount is not None else Decimal("0.00")
    inv_total = invoice.total_amount if invoice.total_amount is not None else Decimal("0.00")

    # 1. Duplicate & Lineage Checks
    if invoice.duplicate_sha256_invoice_id is not None:
        exceptions.append(
            MatchExceptionDraft(
                exception_code="DUPLICATE_HASH",
                severity="CRITICAL",
                details={
                    "file_sha256": invoice.file_sha256,
                    "duplicate_invoice_id": str(invoice.duplicate_sha256_invoice_id),
                },
            )
        )

    if invoice.duplicate_invoice_number_id is not None:
        exceptions.append(
            MatchExceptionDraft(
                exception_code="DUPLICATE_INVOICE_NUM",
                severity="HIGH",
                details={
                    "invoice_number": invoice.invoice_number,
                    "vendor_id": str(invoice.vendor_id) if invoice.vendor_id else None,
                    "duplicate_invoice_id": str(invoice.duplicate_invoice_number_id),
                },
            )
        )

    # 2. Vendor & Date Sanity Checks
    if vendor is None or not vendor.is_active:
        exceptions.append(
            MatchExceptionDraft(
                exception_code="VENDOR_INVALID",
                severity="HIGH",
                details={
                    "vendor_id": str(invoice.vendor_id) if invoice.vendor_id else None,
                    "is_active": vendor.is_active if vendor else False,
                },
            )
        )
        price_tol = Decimal("2.00")
        qty_tol = Decimal("1.00")
        vendor_currency = (po.currency_code if po else inv_currency) or "USD"
        trust_tier = 1
    else:
        price_tol = vendor.price_tolerance_pct
        qty_tol = vendor.qty_tolerance_pct
        vendor_currency = vendor.currency_code.strip().upper()
        trust_tier = vendor.trust_tier

    if invoice.invoice_date and invoice.due_date and invoice.due_date < invoice.invoice_date:
        exceptions.append(
            MatchExceptionDraft(
                exception_code="INVALID_DATE_RANGE",
                severity="LOW",
                details={
                    "invoice_date": invoice.invoice_date.isoformat(),
                    "due_date": invoice.due_date.isoformat(),
                },
            )
        )

    # 3. Extraction Confidence & Line Arithmetic Checks
    low_conf_lines: list[dict[str, Any]] = []
    computed_line_subtotal = Decimal("0.00")
    inv_qty_sum = Decimal("0.000")

    inv_by_sku: dict[str, list[InvoiceLineSnapshot]] = {}
    for line in invoice.lines:
        sku_key = _normalize_sku(line.sku)
        if sku_key:
            inv_by_sku.setdefault(sku_key, []).append(line)

        if line.confidence_score is not None and line.confidence_score < cfg.min_confidence:
            low_conf_lines.append(
                {
                    "line_number": line.line_number,
                    "sku": line.sku,
                    "confidence_score": str(line.confidence_score),
                }
            )

        if line.quantity is not None:
            inv_qty_sum += line.quantity

        if line.quantity is not None and line.unit_price is not None and line.line_total is not None:
            expected_line_total = quantize_money(line.quantity * line.unit_price)
            if abs(quantize_money(line.line_total) - expected_line_total) > cfg.subtotal_tolerance_amount:
                exceptions.append(
                    MatchExceptionDraft(
                        exception_code="LINE_MATH_MISMATCH",
                        severity="MEDIUM",
                        details={
                            "line_number": line.line_number,
                            "sku": line.sku,
                            "extracted_line_total": str(line.line_total),
                            "expected_line_total": str(expected_line_total),
                        },
                    )
                )

        if line.line_total is not None:
            computed_line_subtotal += line.line_total

    if low_conf_lines:
        exceptions.append(
            MatchExceptionDraft(
                exception_code="LOW_OCR_CONFIDENCE",
                severity="MEDIUM",
                details={"threshold": str(cfg.min_confidence), "lines": low_conf_lines},
            )
        )

    if invoice.subtotal_amount is not None and invoice.lines:
        if abs(quantize_money(computed_line_subtotal) - quantize_money(inv_subtotal)) > cfg.subtotal_tolerance_amount:
            exceptions.append(
                MatchExceptionDraft(
                    exception_code="SUBTOTAL_MISMATCH",
                    severity="MEDIUM",
                    details={
                        "invoice_subtotal": str(inv_subtotal),
                        "sum_line_totals": str(quantize_money(computed_line_subtotal)),
                    },
                )
            )

    # 4. PO Existence, Status & Currency Checks
    if po is None:
        exceptions.append(
            MatchExceptionDraft(
                exception_code="MISSING_PO",
                severity="HIGH",
                details={"po_id": str(invoice.po_id) if invoice.po_id else None},
            )
        )
        po_variance_amount = quantize_money(inv_subtotal - Decimal("0.00"))
        grn_total_qty = sum((g.quantity_rcvd for g in grn_lines), Decimal("0.000"))
        grn_variance_qty = quantize_qty(inv_qty_sum - grn_total_qty)
        return _finalize_result(
            invoice=invoice,
            exceptions=exceptions,
            po_variance_amount=po_variance_amount,
            grn_variance_qty=grn_variance_qty,
            tax_variance_amount=Decimal("0.00"),
            trust_tier=trust_tier,
            policy=cfg,
            diff_summary={
                "po_found": False,
                "grn_line_count": len(grn_lines),
                "line_diffs": line_diffs,
            },
        )

    po_currency = po.currency_code.strip().upper()
    if inv_currency and (inv_currency != po_currency or inv_currency != vendor_currency):
        exceptions.append(
            MatchExceptionDraft(
                exception_code="CURRENCY_MISMATCH",
                severity="HIGH",
                details={
                    "invoice_currency": inv_currency,
                    "po_currency": po_currency,
                    "vendor_currency": vendor_currency,
                },
            )
        )

    if po.status.upper() in {"CANCELLED", "CLOSED"}:
        exceptions.append(
            MatchExceptionDraft(
                exception_code="PO_CLOSED_OR_CANCELLED",
                severity="HIGH",
                details={"po_number": po.po_number, "po_status": po.status},
            )
        )

    # 5. Aggregate PO & GRN Lines by SKU (handles split/partial GRNs)
    po_by_sku: dict[str, list[POLineSnapshot]] = {}
    for pol in po.lines:
        po_by_sku.setdefault(_normalize_sku(pol.sku), []).append(pol)

    grn_qty_by_sku: dict[str, Decimal] = {}
    for grnl in grn_lines:
        sku_key = _normalize_sku(grnl.sku)
        grn_qty_by_sku[sku_key] = grn_qty_by_sku.get(sku_key, Decimal("0.000")) + grnl.quantity_rcvd

    all_skus = sorted(set(po_by_sku.keys()) | set(inv_by_sku.keys()))
    total_grn_qty = sum(grn_qty_by_sku.values(), Decimal("0.000"))

    for sku in all_skus:
        po_group = po_by_sku.get(sku, [])
        inv_group = inv_by_sku.get(sku, [])
        grn_qty = grn_qty_by_sku.get(sku, Decimal("0.000"))

        if not po_group:
            exceptions.append(
                MatchExceptionDraft(
                    exception_code="UNMAPPED_SKU",
                    severity="MEDIUM",
                    details={"sku": sku, "po_number": po.po_number},
                )
            )
            continue

        po_qty = sum((p.quantity for p in po_group), Decimal("0.000"))
        po_price = po_group[0].unit_price
        inv_qty = sum((i.quantity or Decimal("0.000") for i in inv_group), Decimal("0.000"))
        inv_prices = [i.unit_price for i in inv_group if i.unit_price is not None]
        inv_price = inv_prices[0] if inv_prices else Decimal("0.0000")

        price_drift_pct = _pct_diff(inv_price, po_price)
        price_diff_abs = abs(inv_price - po_price)
        price_exceeds_pct = price_drift_pct > price_tol
        if cfg.price_floor_amount is not None and price_diff_abs < cfg.price_floor_amount:
            price_exceeds_pct = False

        if price_exceeds_pct:
            sev = "HIGH" if (cfg.price_cap_amount is not None and price_diff_abs >= cfg.price_cap_amount) else "MEDIUM"
            if price_drift_pct >= Decimal("15.00"):
                sev = "HIGH"
            exceptions.append(
                MatchExceptionDraft(
                    exception_code="PRICE_DRIFT",
                    severity=sev,
                    details={
                        "sku": sku,
                        "po_number": po.po_number,
                        "po_unit_price": str(quantize_price(po_price)),
                        "inv_unit_price": str(quantize_price(inv_price)),
                        "price_drift_pct": str(price_drift_pct),
                        "tolerance_pct": str(price_tol),
                    },
                )
            )

        if po_qty > Decimal("0") and grn_qty == Decimal("0"):
            exceptions.append(
                MatchExceptionDraft(
                    exception_code="MISSING_GRN",
                    severity="HIGH",
                    details={"sku": sku, "po_number": po.po_number, "po_qty": str(quantize_qty(po_qty))},
                )
            )
        elif grn_qty > Decimal("0"):
            qty_drift_pct = _pct_diff(inv_qty, grn_qty)
            if qty_drift_pct > qty_tol:
                code = "QTY_SHORTFALL" if inv_qty > grn_qty else "QTY_OVERAGE"
                sev = "HIGH" if code == "QTY_SHORTFALL" else "MEDIUM"
                exceptions.append(
                    MatchExceptionDraft(
                        exception_code=code,
                        severity=sev,
                        details={
                            "sku": sku,
                            "po_number": po.po_number,
                            "grn_qty_rcvd": str(quantize_qty(grn_qty)),
                            "inv_qty": str(quantize_qty(inv_qty)),
                            "qty_drift_pct": str(qty_drift_pct),
                            "tolerance_pct": str(qty_tol),
                        },
                    )
                )

        line_diffs.append(
            {
                "sku": sku,
                "po_qty": str(quantize_qty(po_qty)),
                "grn_qty": str(quantize_qty(grn_qty)),
                "inv_qty": str(quantize_qty(inv_qty)),
                "po_unit_price": str(quantize_price(po_price)),
                "inv_unit_price": str(quantize_price(inv_price)),
                "price_drift_pct": str(price_drift_pct),
            }
        )

    # 6. Header Variances & Tax Check
    inv_basis_subtotal = computed_line_subtotal if invoice.lines else inv_subtotal
    po_variance_amount = quantize_money(inv_basis_subtotal - po.total_amount)
    grn_variance_qty = quantize_qty(inv_qty_sum - total_grn_qty)

    # Expected tax benchmarked against PO tax ratio when PO total > 0
    expected_tax_ratio = (
        (po.total_amount * Decimal("0.08")) if po.total_amount == Decimal("0.00") else Decimal("0.00")
    )
    if invoice.subtotal_amount and invoice.total_amount:
        # Compare invoice tax against 8% baseline only if explicit tax variance isn't already captured
        pass
    tax_variance_amount = quantize_money(inv_tax - expected_tax_ratio) if False else Decimal("0.00")
    if invoice.subtotal_amount is not None and invoice.total_amount is not None:
        implied_tax = quantize_money(inv_total - inv_subtotal)
        tax_variance_amount = quantize_money(inv_tax - implied_tax)
        if abs(tax_variance_amount) > cfg.tax_tolerance_amount:
            exceptions.append(
                MatchExceptionDraft(
                    exception_code="TAX_VARIANCE",
                    severity="LOW",
                    details={
                        "invoice_tax": str(inv_tax),
                        "implied_tax_from_totals": str(implied_tax),
                        "variance": str(tax_variance_amount),
                    },
                )
            )

    return _finalize_result(
        invoice=invoice,
        exceptions=exceptions,
        po_variance_amount=po_variance_amount,
        grn_variance_qty=grn_variance_qty,
        tax_variance_amount=tax_variance_amount,
        trust_tier=trust_tier,
        policy=cfg,
        diff_summary={
            "po_found": True,
            "po_number": po.po_number,
            "po_total": str(quantize_money(po.total_amount)),
            "invoice_subtotal": str(quantize_money(inv_basis_subtotal)),
            "total_grn_qty": str(quantize_qty(total_grn_qty)),
            "invoice_qty": str(quantize_qty(inv_qty_sum)),
            "line_diffs": line_diffs,
        },
    )


def _finalize_result(
    *,
    invoice: InvoiceSnapshot,
    exceptions: list[MatchExceptionDraft],
    po_variance_amount: Decimal,
    grn_variance_qty: Decimal,
    tax_variance_amount: Decimal,
    trust_tier: int,
    policy: MatchPolicy,
    diff_summary: dict[str, Any],
) -> ThreeWayMatchResult:
    codes = {e.exception_code for e in exceptions}
    severities = {e.severity for e in exceptions}

    if "DUPLICATE_HASH" in codes or "DUPLICATE_INVOICE_NUM" in codes:
        outcome = "DUPLICATE_SUSPECT"
        status = "FLAGGED"
    elif "MISSING_PO" in codes or "CURRENCY_MISMATCH" in codes or "PO_CLOSED_OR_CANCELLED" in codes or "CRITICAL" in severities:
        outcome = "MISMATCH"
        status = "FLAGGED"
    elif exceptions:
        outcome = "PARTIAL_MATCH"
        # High-trust vendors with only LOW severity issues can still go to PENDING_REVIEW; HIGH goes to FLAGGED
        status = "FLAGGED" if ("HIGH" in severities and trust_tier <= 1) else "PENDING_REVIEW"
    else:
        outcome = "AUTO_MATCHED"
        status = "RECONCILED"

    return ThreeWayMatchResult(
        invoice_id=invoice.id,
        audit_run_id=invoice.audit_run_id,
        match_outcome=outcome,
        recommended_status=status,
        po_variance_amount=po_variance_amount,
        grn_variance_qty=grn_variance_qty,
        tax_variance_amount=tax_variance_amount,
        diff_summary=diff_summary,
        exceptions=tuple(exceptions),
        routing_policy_version=policy.routing_policy_version,
        requires_llm_explanation=bool(exceptions),
    )
        
