"""dataset kinds and versions

Revision ID: f1b2c3d4e5f6
Revises: e5b7d9c1f304
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "f1b2c3d4e5f6"
down_revision = "e5b7d9c1f304"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("imported_datasets", sa.Column("kind", sa.String(length=24), nullable=False, server_default="product"))
    op.add_column("imported_datasets", sa.Column("lineage_id", sa.String(length=40), nullable=False, server_default=""))
    op.add_column("imported_datasets", sa.Column("version", sa.Integer(), nullable=False, server_default="1"))
    op.execute("UPDATE imported_datasets SET lineage_id = id WHERE lineage_id = ''")
    op.create_index("ix_imported_datasets_lineage_id", "imported_datasets", ["lineage_id"], unique=False)


def downgrade() -> None:
    op.drop_index("ix_imported_datasets_lineage_id", table_name="imported_datasets")
    op.drop_column("imported_datasets", "version")
    op.drop_column("imported_datasets", "lineage_id")
    op.drop_column("imported_datasets", "kind")
