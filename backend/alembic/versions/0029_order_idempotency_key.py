"""Add idempotency_key column to orders table to prevent duplicate order creation.

Revision ID: 0029_order_idempotency_key
Revises: 0028_product_enrichment_drafts
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy import inspect


revision: str = "0029_order_idempotency_key"
down_revision: Union[str, Sequence[str], None] = "0028_product_enrichment_drafts"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    cols = {c["name"] for c in insp.get_columns("orders")}
    if "idempotency_key" not in cols:
        op.add_column("orders", sa.Column("idempotency_key", sa.String(length=128), nullable=True))
    existing_indexes = {idx["name"] for idx in insp.get_indexes("orders")}
    if "ix_orders_idempotency_key" not in existing_indexes:
        op.create_index("ix_orders_idempotency_key", "orders", ["idempotency_key"], unique=True)


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    existing_indexes = {idx["name"] for idx in insp.get_indexes("orders")}
    if "ix_orders_idempotency_key" in existing_indexes:
        op.drop_index("ix_orders_idempotency_key", table_name="orders")
    cols = {c["name"] for c in insp.get_columns("orders")}
    if "idempotency_key" in cols:
        op.drop_column("orders", "idempotency_key")
