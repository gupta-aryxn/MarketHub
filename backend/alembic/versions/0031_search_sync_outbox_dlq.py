"""Add failed_at column to search_sync_outbox for Dead Letter Queue tracking.

Revision ID: 0031_search_sync_outbox_dlq
Revises: 0030_idempotency_keys_table
Create Date: 2026-12-22
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0031_search_sync_outbox_dlq"
down_revision: Union[str, Sequence[str], None] = "0030_idempotency_keys_table"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "search_sync_outbox",
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.execute(
        "UPDATE search_sync_outbox SET status = 'DEAD', failed_at = COALESCE(failed_at, completed_at, updated_at) "
        "WHERE status = 'DEAD_LETTER'"
    )


def downgrade() -> None:
    op.drop_column("search_sync_outbox", "failed_at")
