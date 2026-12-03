"""Add product_enrichment_drafts staging table for AI Product Enrichment Engine

Revision ID: 0028_product_enrichment_drafts
Revises: 0027_trending_now_cache
Create Date: 2026-11-30
"""

from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect
from sqlalchemy.dialects.postgresql import JSONB


revision: str = "0028_product_enrichment_drafts"
down_revision: Union[str, Sequence[str], None] = "0027_trending_now_cache"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    tables = insp.get_table_names()

    # Portable JSON type: JSONB on PostgreSQL, JSON on SQLite
    dialect_name = bind.dialect.name
    json_type = JSONB if dialect_name == "postgresql" else sa.JSON

    if "product_enrichment_drafts" not in tables:
        op.create_table(
            "product_enrichment_drafts",
            sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
            sa.Column("product_id", sa.Integer(), sa.ForeignKey("products.id", ondelete="CASCADE"), nullable=False),
            sa.Column("original_description_snapshot", sa.Text(), nullable=True),
            sa.Column("generated_description", sa.Text(), nullable=False),
            sa.Column("generated_feature_bullets", json_type, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("extracted_specifications", json_type, nullable=False, server_default=sa.text("'{}'")),
            sa.Column("source_citations", json_type, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("generation_type", sa.String(length=50), nullable=False),
            sa.Column("generation_model", sa.String(length=100), nullable=False),
            sa.Column("confidence_score", sa.Numeric(precision=4, scale=2), nullable=False, server_default=sa.text("1.0")),
            sa.Column("validation_status", sa.String(length=20), nullable=False, server_default="PASSED"),
            sa.Column("validation_errors", json_type, nullable=False, server_default=sa.text("'[]'")),
            sa.Column("review_status", sa.String(length=20), nullable=False, server_default="PENDING_REVIEW"),
            sa.Column("processing_error", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
            sa.Column("reviewed_at", sa.DateTime(timezone=True), nullable=True),
            sa.Column("reviewed_by", sa.Integer(), sa.ForeignKey("users.id", ondelete="SET NULL"), nullable=True),
            sa.PrimaryKeyConstraint("id"),
        )

        op.create_index(
            "ix_product_enrichment_drafts_product_id",
            "product_enrichment_drafts",
            ["product_id"],
            unique=False,
        )
        op.create_index(
            "ix_product_enrichment_drafts_review_status",
            "product_enrichment_drafts",
            ["review_status"],
            unique=False,
        )
        op.create_index(
            "ix_product_enrichment_drafts_validation_status",
            "product_enrichment_drafts",
            ["validation_status"],
            unique=False,
        )
        op.create_index(
            "ix_product_enrichment_drafts_created_at",
            "product_enrichment_drafts",
            ["created_at"],
            unique=False,
        )

        # Unique index preventing duplicate pending drafts for the same product
        op.create_index(
            "uq_product_pending_draft",
            "product_enrichment_drafts",
            ["product_id"],
            unique=True,
            postgresql_where=sa.text("review_status = 'PENDING_REVIEW'"),
            sqlite_where=sa.text("review_status = 'PENDING_REVIEW'"),
        )


def downgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    tables = insp.get_table_names()

    if "product_enrichment_drafts" in tables:
        indices = [idx["name"] for idx in insp.get_indexes("product_enrichment_drafts")]
        for idx_name in [
            "uq_product_pending_draft",
            "ix_product_enrichment_drafts_created_at",
            "ix_product_enrichment_drafts_validation_status",
            "ix_product_enrichment_drafts_review_status",
            "ix_product_enrichment_drafts_product_id",
        ]:
            if idx_name in indices:
                op.drop_index(idx_name, table_name="product_enrichment_drafts")

        op.drop_table("product_enrichment_drafts")
