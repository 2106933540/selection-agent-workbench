"""assistant task context

Revision ID: b7c2d4e6f8a1
Revises: 9f1a2c3d4e5b
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "b7c2d4e6f8a1"
down_revision = "9f1a2c3d4e5b"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("assistant_tasks", sa.Column("context_json", sa.Text(), server_default="{}", nullable=False))


def downgrade() -> None:
    op.drop_column("assistant_tasks", "context_json")
