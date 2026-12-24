"""dataset access roles and archive

Revision ID: c1d2e3f4a5b6
Revises: b8d0f2e3a5c7
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "c1d2e3f4a5b6"
down_revision = "b8d0f2e3a5c7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("imported_datasets", sa.Column("allowed_roles_json", sa.Text(), nullable=False, server_default='["operator","manager","admin"]'))
    op.add_column("imported_datasets", sa.Column("archived_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("imported_datasets", "archived_at")
    op.drop_column("imported_datasets", "allowed_roles_json")
