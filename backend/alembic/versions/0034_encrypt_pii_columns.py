"""Widen PII/KYC columns to Text for AEAD encrypted envelopes.

Revision ID: 0034_encrypt_pii_columns
Revises: 0033_refresh_tokens
Create Date: 2026-12-23
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0034_encrypt_pii_columns"
down_revision: str | Sequence[str] | None = "0033_refresh_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column("phone", existing_type=sa.String(length=20), type_=sa.Text(), existing_nullable=True)

    with op.batch_alter_table("seller_applications") as batch_op:
        batch_op.alter_column("phone", existing_type=sa.String(length=20), type_=sa.Text(), existing_nullable=True)
        batch_op.alter_column("gstin", existing_type=sa.String(length=20), type_=sa.Text(), existing_nullable=True)
        batch_op.alter_column("pan_number", existing_type=sa.String(length=20), type_=sa.Text(), existing_nullable=True)
        batch_op.alter_column("business_email", existing_type=sa.String(length=255), type_=sa.Text(), existing_nullable=True)
        batch_op.alter_column("business_phone", existing_type=sa.String(length=20), type_=sa.Text(), existing_nullable=True)
        batch_op.alter_column("business_address", existing_type=sa.String(length=500), type_=sa.Text(), existing_nullable=True)
        batch_op.alter_column("pickup_address", existing_type=sa.String(length=500), type_=sa.Text(), existing_nullable=True)

    with op.batch_alter_table("user_addresses") as batch_op:
        batch_op.alter_column("phone", existing_type=sa.String(length=20), type_=sa.Text(), existing_nullable=False)
        batch_op.alter_column("street_address", existing_type=sa.String(length=255), type_=sa.Text(), existing_nullable=False)
        batch_op.alter_column("apartment", existing_type=sa.String(length=100), type_=sa.Text(), existing_nullable=True)

    with op.batch_alter_table("orders") as batch_op:
        batch_op.alter_column("customer_name", existing_type=sa.String(length=100), type_=sa.Text(), existing_nullable=False)
        batch_op.alter_column("shipping_address", existing_type=sa.String(length=500), type_=sa.Text(), existing_nullable=False)
        batch_op.alter_column("shipping_phone", existing_type=sa.String(length=20), type_=sa.Text(), existing_nullable=True)


def downgrade() -> None:
    bind = op.get_bind()
    checks = {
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
    for tbl, cols in checks.items():
        for col in cols:
            has_enc = bind.execute(
                sa.text(f"SELECT 1 FROM {tbl} WHERE {col} LIKE 'enc:%' LIMIT 1")
            ).first()
            if has_enc:
                raise RuntimeError(
                    f"Cannot downgrade 0034_encrypt_pii_columns while {tbl}.{col} contains encrypted values. "
                    "Decrypt rows before narrowing columns."
                )

    with op.batch_alter_table("orders") as batch_op:
        batch_op.alter_column("shipping_phone", existing_type=sa.Text(), type_=sa.String(length=20), existing_nullable=True)
        batch_op.alter_column("shipping_address", existing_type=sa.Text(), type_=sa.String(length=500), existing_nullable=False)
        batch_op.alter_column("customer_name", existing_type=sa.Text(), type_=sa.String(length=100), existing_nullable=False)

    with op.batch_alter_table("user_addresses") as batch_op:
        batch_op.alter_column("apartment", existing_type=sa.Text(), type_=sa.String(length=100), existing_nullable=True)
        batch_op.alter_column("street_address", existing_type=sa.Text(), type_=sa.String(length=255), existing_nullable=False)
        batch_op.alter_column("phone", existing_type=sa.Text(), type_=sa.String(length=20), existing_nullable=False)

    with op.batch_alter_table("seller_applications") as batch_op:
        batch_op.alter_column("pickup_address", existing_type=sa.Text(), type_=sa.String(length=500), existing_nullable=True)
        batch_op.alter_column("business_address", existing_type=sa.Text(), type_=sa.String(length=500), existing_nullable=True)
        batch_op.alter_column("business_phone", existing_type=sa.Text(), type_=sa.String(length=20), existing_nullable=True)
        batch_op.alter_column("business_email", existing_type=sa.Text(), type_=sa.String(length=255), existing_nullable=True)
        batch_op.alter_column("pan_number", existing_type=sa.Text(), type_=sa.String(length=20), existing_nullable=True)
        batch_op.alter_column("gstin", existing_type=sa.Text(), type_=sa.String(length=20), existing_nullable=True)
        batch_op.alter_column("phone", existing_type=sa.Text(), type_=sa.String(length=20), existing_nullable=True)

    with op.batch_alter_table("users") as batch_op:
        batch_op.alter_column("phone", existing_type=sa.Text(), type_=sa.String(length=20), existing_nullable=True)
