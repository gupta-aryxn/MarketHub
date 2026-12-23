"""Idempotent CLI to backfill plaintext PII/KYC columns and rotate AEAD keys.

Usage:
    python -m cli.encrypt_existing_pii [--dry-run] [--rotate-to-active-key] [--batch-size 200]
"""

from __future__ import annotations

import argparse
import os
import sys

from sqlalchemy import column, select, table, update
from sqlalchemy.orm import Session

_BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND_DIR not in sys.path:
    sys.path.insert(0, _BACKEND_DIR)

from app.core.crypto import (  # noqa: E402
    ENC_PREFIX,
    decrypt_value,
    encrypt_value,
    get_encryption_keyring,
    is_encrypted_value,
)
from app.db.session import SessionLocal  # noqa: E402

TARGET_COLUMNS: dict[str, tuple[str, ...]] = {
    "users": ("phone",),
    "seller_applications": (
        "phone",
        "gstin",
        "pan_number",
        "business_email",
        "business_phone",
        "business_address",
        "pickup_address",
    ),
    "user_addresses": ("phone", "street_address", "apartment"),
    "orders": ("customer_name", "shipping_address", "shipping_phone"),
}


def backfill_encrypted_pii(
    db: Session,
    *,
    dry_run: bool = False,
    rotate_to_active_key: bool = False,
    batch_size: int = 200,
) -> dict[str, int]:
    """Encrypt legacy plaintext values and optionally rotate envelopes to active_key_id."""
    active_key_id, _ = get_encryption_keyring()
    active_prefix = f"{ENC_PREFIX}{active_key_id}:"
    stats = {"rows_updated": 0, "fields_updated": 0}

    for table_name, col_names in TARGET_COLUMNS.items():
        tbl = table(table_name, column("id"), *[column(c) for c in col_names])
        last_id = 0
        while True:
            rows = (
                db.execute(
                    select(tbl).where(tbl.c.id > last_id).order_by(tbl.c.id.asc()).limit(batch_size)
                )
                .mappings()
                .all()
            )
            if not rows:
                break

            for row in rows:
                last_id = row["id"]
                updates: dict[str, str] = {}
                for col_name in col_names:
                    raw_val = row[col_name]
                    if raw_val is None or raw_val == "":
                        continue
                    raw_str = str(raw_val)
                    aad = f"{table_name}.{col_name}".encode("utf-8")
                    is_valid_ciphertext = False
                    if is_encrypted_value(raw_str):
                        try:
                            plaintext = decrypt_value(raw_str, aad=aad)
                            is_valid_ciphertext = True
                        except Exception:
                            is_valid_ciphertext = False

                    if not is_valid_ciphertext:
                        updates[col_name] = encrypt_value(raw_str, aad=aad)
                    elif rotate_to_active_key and not raw_str.startswith(active_prefix):
                        updates[col_name] = encrypt_value(plaintext, aad=aad)

                if updates:
                    stats["rows_updated"] += 1
                    stats["fields_updated"] += len(updates)
                    if not dry_run:
                        db.execute(update(tbl).where(tbl.c.id == row["id"]).values(**updates))

            if not dry_run:
                db.commit()

    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Backfill and rotate encrypted PII/KYC columns.")
    parser.add_argument("--dry-run", action="store_true", help="Count rows needing encryption without writing.")
    parser.add_argument("--rotate-to-active-key", action="store_true", help="Re-encrypt envelopes using older key_ids.")
    parser.add_argument("--batch-size", type=int, default=200)
    args = parser.parse_args()

    with SessionLocal() as db:
        res = backfill_encrypted_pii(
            db,
            dry_run=args.dry_run,
            rotate_to_active_key=args.rotate_to_active_key,
            batch_size=max(1, args.batch_size),
        )
        print(
            f"Completed (dry_run={args.dry_run}): "
            f"rows_updated={res['rows_updated']} fields_updated={res['fields_updated']}"
        )


if __name__ == "__main__":
    main()
