"""Additive migration for Single-User MVP schema:
- Adds search_queries, jobs, cost_ledger, worker_heartbeats, suggested_domains
- Adds additive columns on raw_signals (source_id, normalized_url, clean_text, query_id, stage, stage_rejection_reason, text_purged_at)
- Adds high_fit_threshold on product_profiles
- Safe on BOTH fresh databases and existing databases (preserves all existing records!).

Revision ID: 0001_single_user_mvp
Revises:
Create Date: 2026-12-25
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

from app import models  # noqa: F401
from app.database import Base

revision = "0001_single_user_mvp"
down_revision = None
branch_labels = None
depends_on = None


def _has_column(insp, table_name: str, column_name: str) -> bool:
    return any(c["name"] == column_name for c in insp.get_columns(table_name))


def upgrade() -> None:
    bind = op.get_bind()
    insp = inspect(bind)
    existing_tables = set(insp.get_table_names())

    # 1. Create any missing tables cleanly without touching existing rows
    Base.metadata.create_all(bind=bind, checkfirst=True)

    # Refresh inspector after create_all
    insp = inspect(bind)

    # 2. Additive columns for pre-existing product_profiles table
    if "product_profiles" in existing_tables and not _has_column(insp, "product_profiles", "high_fit_threshold"):
        op.add_column(
            "product_profiles",
            sa.Column("high_fit_threshold", sa.Float(), nullable=False, server_default="60.0"),
        )

    # 3. Additive columns for pre-existing raw_signals table
    if "raw_signals" in existing_tables:
        additive_cols = [
            ("source_id", sa.Column("source_id", sa.String(250), nullable=True)),
            ("normalized_url", sa.Column("normalized_url", sa.String(1000), nullable=True)),
            ("clean_text", sa.Column("clean_text", sa.Text(), nullable=True)),
            ("query_id", sa.Column("query_id", sa.Integer(), nullable=True)),
            ("stage", sa.Column("stage", sa.String(24), nullable=False, server_default="raw")),
            ("stage_rejection_reason", sa.Column("stage_rejection_reason", sa.String(400), nullable=True)),
            ("text_purged_at", sa.Column("text_purged_at", sa.DateTime(timezone=True), nullable=True)),
        ]
        for col_name, col_def in additive_cols:
            if not _has_column(insp, "raw_signals", col_name):
                op.add_column("raw_signals", col_def)


def downgrade() -> None:
    # Intentionally non-destructive: never drop user tables or customer data on downgrade.
    pass
