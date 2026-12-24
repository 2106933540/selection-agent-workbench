"""organization role permission overrides

Revision ID: a7c9e1d2f4b6
Revises: f1b2c3d4e5f6
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "a7c9e1d2f4b6"
down_revision = "f1b2c3d4e5f6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "role_permissions",
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("permissions_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("updated_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("org_id", "role"),
    )


def downgrade() -> None:
    op.drop_table("role_permissions")
