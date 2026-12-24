"""case comments

Revision ID: c8e1d3f5a7b9
Revises: b7c2d4e6f8a1
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c8e1d3f5a7b9"
down_revision = "b7c2d4e6f8a1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "case_comments",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("org_id", sa.String(length=64), nullable=False, server_default="demo"),
        sa.Column("case_id", sa.String(length=80), nullable=False),
        sa.Column("author_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("author_name", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("author_role", sa.String(length=40), nullable=False, server_default=""),
        sa.Column("body", sa.Text(), nullable=False, server_default=""),
        sa.Column("mentions_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_case_comments_org_id", "case_comments", ["org_id"], unique=False)
    op.create_index("ix_case_comments_case_id", "case_comments", ["case_id"], unique=False)
    op.create_index("ix_case_comments_created_at", "case_comments", ["created_at"], unique=False)
    op.create_index("idx_case_comments_case_time", "case_comments", ["org_id", "case_id", "created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("idx_case_comments_case_time", table_name="case_comments")
    op.drop_index("ix_case_comments_created_at", table_name="case_comments")
    op.drop_index("ix_case_comments_case_id", table_name="case_comments")
    op.drop_index("ix_case_comments_org_id", table_name="case_comments")
    op.drop_table("case_comments")
