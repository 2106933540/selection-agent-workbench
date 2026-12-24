"""local account lifecycle

Revision ID: b8d0f2e3a5c7
Revises: a7c9e1d2f4b6
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "b8d0f2e3a5c7"
down_revision = "a7c9e1d2f4b6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "local_users",
        sa.Column("id", sa.String(length=48), nullable=False),
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("username", sa.String(length=80), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("team", sa.String(length=80), nullable=False),
        sa.Column("password_hash", sa.String(length=128), nullable=False),
        sa.Column("password_salt", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(length=120), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_local_users_org_id", "local_users", ["org_id"], unique=False)
    op.create_index("ix_local_users_username", "local_users", ["username"], unique=True)


def downgrade() -> None:
    op.drop_index("ix_local_users_username", table_name="local_users")
    op.drop_index("ix_local_users_org_id", table_name="local_users")
    op.drop_table("local_users")
