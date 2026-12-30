#!/usr/bin/env python3
"""Seed ReconFlow PostgreSQL 17 database with mock data for 3 sample invoices."""

from __future__ import annotations

import argparse
import hashlib
import os
import sys
from datetime import date, datetime, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from uuid import UUID

import psycopg
from psycopg.types.json import Jsonb


def sha256_file(path: Path) -> str:
    if path.exists():
        return hashlib.sha256(path.read_bytes()).hexdigest()
    # Deterministic fallback so seeding still works before PDFs are placed locally.
    return hashlib.sha256(path.name.encode("utf-8")).hexdigest()


def seed_database(database_url: str, invoices_dir: Path) -> None:
    now = datetime(2026, 12, 30, 3, 15, 0, tzinfo=timezone.utc)

    # Fixed UUIDs for idempotent re-runs across all tables.
    users = [
        (
            UUID("11111111-1111-4111-8111-111111111101"),
            "uploader@reconflow.local",
            "Nimal Perera",
            "UPLOADER",
        ),
        (
            UUID("11111111-1111-4111-8111-111111111102"),
            "reviewer@reconflow.local",
            "Kasuni Fernando",
            "REVIEWER",
        ),
        (
            UUID("11111111-1111-4111-8111-111111111103"),
            "admin@reconflow.local",
            "Asen Kavinda",
            "ADMIN",
        ),
        (
            UUID("11111111-1111-4111-8111-111111111104"),
            "auditor@reconflow.local",
            "Dilani Silva",
            "AUDITOR",
        ),
    ]

    vendors = [
        (
            UUID("22222222-2222-4222-8222-222222222201"),
            "VND-001",
            "Apex Industrial Supply Ltd.",
            "TAX-APX-991",
            "USD",
            4,
            Decimal("2.00"),
            Decimal("1.00"),
        ),
        (
            UUID("22222222-2222-4222-8222-222222222202"),
            "VND-002",
            "Lanka Precision Components",
            "TAX-LPC-442",
            "USD",
            2,
            Decimal("1.50"),
            Decimal("0.50"),
        ),
    ]

    sources = [
        (
            UUID("33333333-3333-4333-8333-333333333301"),
            "nightly-mock-uploader",
            "MOCK_UPLOADER",
            {"bucket": "invoices-raw", "env": "dev"},
            now,
        ),
        (
            UUID("33333333-3333-4333-8333-333333333302"),
            "ap-rest-gateway",
            "REST_API",
            {"version": "v1"},
            now,
        ),
    ]

    pos = [
        (
            UUID("44444444-4444-4444-8444-444444444401"),
            "PO-88410",
            vendors[0][0],
            "USD",
            Decimal("1250.00"),
            "OPEN",
            datetime(2026, 12, 10, 9, 0, tzinfo=timezone.utc),
        ),
        (
            UUID("44444444-4444-4444-8444-444444444402"),
            "PO-88411",
            vendors[1][0],
            "USD",
            Decimal("2400.00"),
            "PARTIALLY_RECEIVED",
            datetime(2026, 12, 12, 10, 30, tzinfo=timezone.utc),
        ),
    ]

    po_lines = [
        (UUID("55555555-5555-4555-8555-555555555501"), pos[0][0], 1, "SKU-VALVE-10", "Brass Gate Valve 10mm", Decimal("50.000"), Decimal("25.0000"), Decimal("1250.00")),
        (UUID("55555555-5555-4555-8555-555555555502"), pos[1][0], 1, "SKU-SENSOR-2", "Industrial Temp Sensor", Decimal("100.000"), Decimal("20.0000"), Decimal("2000.00")),
        (UUID("55555555-5555-4555-8555-555555555503"), pos[1][0], 2, "SKU-CABLE-5M", "Shielded Patch Cable 5m", Decimal("40.000"), Decimal("10.0000"), Decimal("400.00")),
    ]

    grns = [
        (UUID("66666666-6666-4666-8666-666666666601"), "GRN-5501", pos[0][0], datetime(2026, 12, 18, 14, 0, tzinfo=timezone.utc)),
        (UUID("66666666-6666-4666-8666-666666666602"), "GRN-5502", pos[1][0], datetime(2026, 12, 20, 11, 15, tzinfo=timezone.utc)),
    ]

    grn_lines = [
        (UUID("77777777-7777-4777-8777-777777777701"), grns[0][0], po_lines[0][0], 1, "SKU-VALVE-10", Decimal("50.000")),
        (UUID("77777777-7777-4777-8777-777777777702"), grns[1][0], po_lines[1][0], 1, "SKU-SENSOR-2", Decimal("80.000")),
        (UUID("77777777-7777-4777-8777-777777777703"), grns[1][0], po_lines[2][0], 2, "SKU-CABLE-5M", Decimal("40.000")),
    ]

    hash_1041 = sha256_file(invoices_dir / "invoice_inv_2026_1041.pdf")
    hash_1042 = sha256_file(invoices_dir / "invoice_inv_2026_1042.pdf")
    hash_1043 = sha256_file(invoices_dir / "invoice_inv_2026_1043.pdf")

    invoices: list[tuple[Any, ...]] = [
        (
            UUID("88888888-8888-4888-8888-888888888801"),
            UUID("99999999-9999-4999-8999-999999999901"),
            "INV-2026-1041",
            vendors[0][0],
            pos[0][0],
            sources[0][0],
            "MOCK_UPLOADER",
            users[0][0],
            "invoices-raw",
            "invoices-raw/2026/12/30/99999999-9999-4999-8999-999999999901.pdf",
            hash_1041,
            48210,
            1,
            False,
            "USD",
            Decimal("1250.00"),
            Decimal("100.00"),
            Decimal("1350.00"),
            date(2026, 12, 22),
            date(2026, 1, 21),
            "RECONCILED",
            users[1][0],
            "wf-recon-1041",
            "run-1041-1",
            "idem-inv-2026-1041",
        ),
        (
            UUID("88888888-8888-4888-8888-888888888802"),
            UUID("99999999-9999-4999-8999-999999999902"),
            "INV-2026-1042",
            vendors[1][0],
            pos[1][0],
            sources[0][0],
            "MOCK_UPLOADER",
            users[0][0],
            "invoices-raw",
            "invoices-raw/2026/12/30/99999999-9999-4999-8999-999999999902.pdf",
            hash_1042,
            53900,
            1,
            True,
            "USD",
            Decimal("2760.00"),
            Decimal("220.80"),
            Decimal("2980.80"),
            date(2026, 12, 24),
            date(2026, 1, 23),
            "PENDING_REVIEW",
            users[1][0],
            "wf-recon-1042",
            "run-1042-1",
            "idem-inv-2026-1042",
        ),
        (
            UUID("88888888-8888-4888-8888-888888888803"),
            UUID("99999999-9999-4999-8999-999999999903"),
            "INV-2026-1043",
            vendors[0][0],
            pos[0][0],
            sources[1][0],
            "REST_API",
            users[0][0],
            "invoices-raw",
            "invoices-raw/2026/12/30/99999999-9999-4999-8999-999999999903.pdf",
            hash_1043,
            48210,
            1,
            False,
            "USD",
            Decimal("1250.00"),
            Decimal("100.00"),
            Decimal("1350.00"),
            date(2026, 12, 28),
            date(2026, 1, 27),
            "FLAGGED",
            users[2][0],
            "wf-recon-1043",
            "run-1043-1",
            "idem-inv-2026-1043",
        ),
    ]

    line_items = [
        (UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaa01"), invoices[0][0], 1, "SKU-VALVE-10", "Brass Gate Valve 10mm", Decimal("50.000"), Decimal("25.0000"), Decimal("1250.00"), {"page": 1, "x": 0.12, "y": 0.42, "w": 0.76, "h": 0.06}, Decimal("0.9940")),
        (UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaa02"), invoices[1][0], 1, "SKU-SENSOR-2", "Industrial Temp Sensor", Decimal("100.000"), Decimal("23.6000"), Decimal("2360.00"), {"page": 1, "x": 0.12, "y": 0.44, "w": 0.76, "h": 0.06}, Decimal("0.8610")),
        (UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaa03"), invoices[1][0], 2, "SKU-CABLE-5M", "Shielded Patch Cable 5m", Decimal("40.000"), Decimal("10.0000"), Decimal("400.00"), {"page": 1, "x": 0.12, "y": 0.51, "w": 0.76, "h": 0.06}, Decimal("0.9420")),
        (UUID("aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaa04"), invoices[2][0], 1, "SKU-VALVE-10", "Brass Gate Valve 10mm", Decimal("50.000"), Decimal("25.0000"), Decimal("1250.00"), {"page": 1, "x": 0.12, "y": 0.42, "w": 0.76, "h": 0.06}, Decimal("0.9900")),
    ]

    runs = [
        (UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb1"), invoices[0][0], invoices[0][1], 1, "AUTO_MATCHED", Decimal("0.00"), Decimal("0.000"), Decimal("0.00"), {"matched": True}, "doc-ocr-v1", "anom-guard-v1", Decimal("0.9940"), "Exact 3-way match within tolerance.", "v1"),
        (UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb2"), invoices[1][0], invoices[1][1], 1, "PARTIAL_MATCH", Decimal("360.00"), Decimal("20.000"), Decimal("20.80"), {"price_drift_pct": 18.0, "qty_shortfall": 20}, "doc-ocr-v1", "anom-guard-v1", Decimal("0.8610"), "Unit price for SKU-SENSOR-2 rose 18% above PO; GRN received only 80 of 100 units.", "v1"),
        (UUID("bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbb3"), invoices[2][0], invoices[2][1], 1, "DUPLICATE_SUSPECT", Decimal("0.00"), Decimal("0.000"), Decimal("0.00"), {"duplicate_of": "INV-2026-1041"}, "doc-ocr-v1", "anom-guard-v1", Decimal("0.9900"), "SHA-256 checksum matches previously ingested invoice; escalated for fraud/compliance check.", "v1"),
    ]

    exceptions = [
        (UUID("cccccccc-cccc-4ccc-8ccc-ccccccccccc1"), runs[1][0], invoices[1][0], "PRICE_DRIFT", "HIGH", {"sku": "SKU-SENSOR-2", "po_price": "20.00", "inv_price": "23.60"}, False),
        (UUID("cccccccc-cccc-4ccc-8ccc-ccccccccccc2"), runs[1][0], invoices[1][0], "QTY_SHORTFALL", "MEDIUM", {"sku": "SKU-SENSOR-2", "grn_qty": "80", "inv_qty": "100"}, False),
        (UUID("cccccccc-cccc-4ccc-8ccc-ccccccccccc3"), runs[2][0], invoices[2][0], "DUPLICATE_HASH", "CRITICAL", {"sha256": hash_1043, "matched_invoice": "INV-2026-1041"}, False),
    ]

    decisions = [
        (UUID("dddddddd-dddd-4ddd-8ddd-ddddddddddd1"), invoices[0][0], invoices[0][1], users[1][0], "APPROVE", "Auto-matched PO and GRN verified during morning batch.", {"auto_approved": True}),
    ]

    dlq_events = [
        (
            UUID("eeeeeeee-eeee-4eee-8eee-eeeeeeeeeee1"),
            "invoice.ingested.dlq",
            "invoice.duplicate",
            invoices[2][1],
            {"audit_run_id": str(invoices[2][1]), "invoice_number": "INV-2026-1043", "reason": "DUPLICATE_HASH"},
            "Duplicate checksum detected; held from automatic ERP posting.",
            1,
        ),
    ]

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO users (id, email, full_name, role)
                VALUES (%s, %s, %s, %s::user_role)
                ON CONFLICT (email) DO NOTHING
                """,
                users,
            )
            cur.executemany(
                """
                INSERT INTO vendors (id, vendor_code, legal_name, tax_id, currency_code, trust_tier, price_tolerance_pct, qty_tolerance_pct)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (vendor_code) DO NOTHING
                """,
                vendors,
            )
            cur.executemany(
                """
                INSERT INTO ingestion_sources (id, name, source_type, config_json, last_healthy_at)
                VALUES (%s, %s, %s::ingestion_source_type, %s, %s)
                ON CONFLICT (name) DO NOTHING
                """,
                [(s[0], s[1], s[2], Jsonb(s[3]), s[4]) for s in sources],
            )
            cur.executemany(
                """
                INSERT INTO purchase_orders (id, po_number, vendor_id, currency_code, total_amount, status, ordered_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (po_number) DO NOTHING
                """,
                pos,
            )
            cur.executemany(
                """
                INSERT INTO po_line_items (id, po_id, line_number, sku, description, quantity, unit_price, line_total)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (po_id, line_number) DO NOTHING
                """,
                po_lines,
            )
            cur.executemany(
                """
                INSERT INTO goods_receipts (id, grn_number, po_id, received_at)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (grn_number) DO NOTHING
                """,
                grns,
            )
            cur.executemany(
                """
                INSERT INTO grn_line_items (id, grn_id, po_line_id, line_number, sku, quantity_rcvd)
                VALUES (%s, %s, %s, %s, %s, %s)
                ON CONFLICT (grn_id, line_number) DO NOTHING
                """,
                grn_lines,
            )
            cur.executemany(
                """
                INSERT INTO invoices (
                    id, audit_run_id, invoice_number, vendor_id, po_id, source_id, source_type, uploaded_by,
                    s3_bucket, s3_key, file_sha256, file_size_bytes, page_count, is_scanned_pdf,
                    currency_code, subtotal_amount, tax_amount, total_amount, invoice_date, due_date,
                    status, assigned_reviewer, temporal_workflow_id, temporal_run_id, idempotency_key
                )
                VALUES (
                    %s, %s, %s, %s, %s, %s, %s::ingestion_source_type, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    %s::invoice_status, %s, %s, %s, %s
                )
                ON CONFLICT (audit_run_id) DO NOTHING
                """,
                invoices,
            )
            cur.executemany(
                """
                INSERT INTO invoice_line_items (
                    id, invoice_id, line_number, sku, description, quantity, unit_price, line_total, bbox_json, confidence_score
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (invoice_id, line_number) DO NOTHING
                """,
                [(li[0], li[1], li[2], li[3], li[4], li[5], li[6], li[7], Jsonb(li[8]), li[9]) for li in line_items],
            )
            cur.executemany(
                """
                INSERT INTO reconciliation_runs (
                    id, invoice_id, audit_run_id, attempt_number, match_outcome,
                    po_variance_amount, grn_variance_qty, tax_variance_amount, diff_summary_json,
                    extractor_model, anomaly_model, overall_confidence, llm_anomaly_notes, routing_policy_version
                )
                VALUES (%s, %s, %s, %s, %s::match_outcome, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (invoice_id, attempt_number) DO NOTHING
                """,
                [(r[0], r[1], r[2], r[3], r[4], r[5], r[6], r[7], Jsonb(r[8]), r[9], r[10], r[11], r[12], r[13]) for r in runs],
            )
            cur.executemany(
                """
                INSERT INTO match_exceptions (
                    id, reconciliation_run_id, invoice_id, exception_code, severity, details_json, is_resolved
                )
                VALUES (%s, %s, %s, %s, %s::exception_severity, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                [(e[0], e[1], e[2], e[3], e[4], Jsonb(e[5]), e[6]) for e in exceptions],
            )
            cur.executemany(
                """
                INSERT INTO hitl_decisions (
                    id, invoice_id, audit_run_id, reviewer_id, action, comment, override_payload
                )
                VALUES (%s, %s, %s, %s, %s::hitl_action, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                [(d[0], d[1], d[2], d[3], d[4], d[5], Jsonb(d[6])) for d in decisions],
            )
            cur.executemany(
                """
                INSERT INTO dead_letter_events (
                    id, queue_name, routing_key, audit_run_id, payload_json, error_message, retry_count
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO NOTHING
                """,
                [(q[0], q[1], q[2], q[3], Jsonb(q[4]), q[5], q[6]) for q in dlq_events],
            )

            # Status history & audit log entries for all 3 invoices
            for inv in invoices:
                inv_id, audit_id, inv_num, _, _, _, _, actor_id, _, s3_key, file_hash, _, _, _, _, _, _, _, _, _, status, _, _, _, _ = inv
                cur.execute(
                    """
                    INSERT INTO invoice_status_history (invoice_id, audit_run_id, from_status, to_status, reason, actor_user_id)
                    VALUES (%s, %s, NULL, 'INGESTED'::invoice_status, 'Seeded mock ingestion', %s)
                    """,
                    (inv_id, audit_id, actor_id),
                )
                cur.execute(
                    """
                    INSERT INTO audit_logs (audit_run_id, entity_type, entity_id, actor_type, actor_id, action, metadata_json)
                    VALUES (%s, 'INVOICE', %s, 'SYSTEM', %s, 'SEEDED_MOCK_INVOICE', %s)
                    """,
                    (audit_id, inv_id, actor_id, Jsonb({"invoice_number": inv_num, "s3_key": s3_key, "sha256": file_hash, "status": status})),
                )
        conn.commit()


def main() -> int:
    parser = argparse.ArgumentParser(description="Seed ReconFlow PostgreSQL tables with 3 mock invoices.")
    parser.add_argument(
        "--database-url",
        default=os.getenv("DATABASE_URL", "postgresql://admin:1234@localhost:5432/invoice_audit_db"),
        help="PostgreSQL 17 connection URL",
    )
    parser.add_argument(
        "--invoices-dir",
        type=Path,
        default=Path("."),
        help="Directory containing invoice_inv_2026_1041.pdf .. 1043.pdf",
    )
    args = parser.parse_args()

    try:
        seed_database(args.database_url, args.invoices_dir)
    except Exception as exc:
        print(f"Seed failed: {exc}", file=sys.stderr)
        return 1

    print("Seeded ReconFlow mock data for INV-2026-1041, INV-2026-1042, and INV-2026-1043.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
