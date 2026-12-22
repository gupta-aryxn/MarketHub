"""Add newsletter_subscribers table for double opt-in newsletter flow.

Revision ID: 0032_newsletter_subscribers
Revises: 0031_search_sync_outbox_dlq
Create Date: 2026-12-22
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0032_newsletter_subscribers"
down_revision: Union[str, Sequence[str], None] = "0031_search_sync_outbox_dlq"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "newsletter_subscribers",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("email", sa.String(length=255), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="PENDING"),
        sa.Column("confirm_token_hash", sa.String(length=64), nullable=True),
        sa.Column("confirm_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unsubscribe_token_hash", sa.String(length=64), nullable=True),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("unsubscribed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("email", name="uq_newsletter_subscribers_email"),
        sa.UniqueConstraint("confirm_token_hash", name="uq_newsletter_subscribers_confirm_hash"),
        sa.UniqueConstraint("unsubscribe_token_hash", name="uq_newsletter_subscribers_unsub_hash"),
    )
    op.create_index("ix_newsletter_subscribers_id", "newsletter_subscribers", ["id"], unique=False)
    op.create_index("ix_newsletter_subscribers_email", "newsletter_subscribers", ["email"], unique=True)
    op.create_index("ix_newsletter_subscribers_status", "newsletter_subscribers", ["status"], unique=False)
    op.create_index(
        "ix_newsletter_subscribers_confirm_token_hash",
        "newsletter_subscribers",
        ["confirm_token_hash"],
        unique=True,
    )
    op.create_index(
        "ix_newsletter_subscribers_unsubscribe_token_hash",
        "newsletter_subscribers",
        ["unsubscribe_token_hash"],
        unique=True,
    )


def downgrade() -> None:
    op.drop_index("ix_newsletter_subscribers_unsubscribe_token_hash", table_name="newsletter_subscribers")
    op.drop_index("ix_newsletter_subscribers_confirm_token_hash", table_name="newsletter_subscribers")
    op.drop_index("ix_newsletter_subscribers_status", table_name="newsletter_subscribers")
    op.drop_index("ix_newsletter_subscribers_email", table_name="newsletter_subscribers")
    op.drop_index("ix_newsletter_subscribers_id", table_name="newsletter_subscribers")
    op.drop_table("newsletter_subscribers")
