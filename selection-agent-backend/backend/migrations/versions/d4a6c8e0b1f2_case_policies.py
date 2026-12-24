"""case policies

Revision ID: d4a6c8e0b1f2
Revises: c8e1d3f5a7b9
Create Date: 2026-12-24
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = "d4a6c8e0b1f2"
down_revision = "c8e1d3f5a7b9"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "case_policies",
        sa.Column("org_id", sa.String(length=64), primary_key=True),
        sa.Column("operator_sla_hours", sa.Float(), nullable=False, server_default="12"),
        sa.Column("manager_sla_hours", sa.Float(), nullable=False, server_default="24"),
        sa.Column("listing_sla_hours", sa.Float(), nullable=False, server_default="24"),
        sa.Column("min_gross_margin", sa.Float(), nullable=False, server_default="0.30"),
        sa.Column("max_risk_total", sa.Float(), nullable=False, server_default="3"),
        sa.Column("updated_by", sa.String(length=120), nullable=False, server_default=""),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )


def downgrade() -> None:
    op.drop_table("case_policies")
