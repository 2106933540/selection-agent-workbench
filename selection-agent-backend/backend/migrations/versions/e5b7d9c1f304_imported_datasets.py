"""imported datasets

Revision ID: e5b7d9c1f304
Revises: d4a6c8e0b1f2
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "e5b7d9c1f304"
down_revision = "d4a6c8e0b1f2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "imported_datasets",
        sa.Column("id", sa.String(length=40), primary_key=True),
        sa.Column("org_id", sa.String(length=64), nullable=False, server_default="demo"),
        sa.Column("name", sa.String(length=160), nullable=False, server_default=""),
        sa.Column("pack_id", sa.String(length=40), nullable=False, server_default="apparel"),
        sa.Column("file_name", sa.String(length=255), nullable=False, server_default=""),
        sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("valid_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("error_count", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("quality_score", sa.Float(), nullable=False, server_default="0"),
        sa.Column("columns_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("mapping_json", sa.Text(), nullable=False, server_default="{}"),
        sa.Column("rows_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("errors_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("selection_files_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("source_upload_id", sa.String(length=64), nullable=False, server_default=""),
        sa.Column("created_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_imported_datasets_org_id", "imported_datasets", ["org_id"], unique=False)
    op.create_index("ix_imported_datasets_created_at", "imported_datasets", ["created_at"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_imported_datasets_created_at", table_name="imported_datasets")
    op.drop_index("ix_imported_datasets_org_id", table_name="imported_datasets")
    op.drop_table("imported_datasets")
