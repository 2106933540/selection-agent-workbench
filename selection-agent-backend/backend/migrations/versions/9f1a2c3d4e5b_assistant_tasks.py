"""assistant tasks

Revision ID: 9f1a2c3d4e5b
Revises: 5642b1dcfa54
Create Date: 2026-12-24 15:50:00.000000
"""

from __future__ import annotations

from alembic import op
import sqlalchemy as sa


revision = '9f1a2c3d4e5b'
down_revision = '5642b1dcfa54'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'assistant_tasks',
        sa.Column('id', sa.String(length=40), nullable=False),
        sa.Column('org_id', sa.String(length=64), nullable=False),
        sa.Column('user_id', sa.String(length=64), nullable=False),
        sa.Column('title', sa.String(length=200), nullable=False),
        sa.Column('goal', sa.Text(), nullable=False),
        sa.Column('skill_id', sa.String(length=40), nullable=False),
        sa.Column('route', sa.String(length=40), nullable=False),
        sa.Column('status', sa.String(length=30), nullable=False),
        sa.Column('message', sa.Text(), nullable=False),
        sa.Column('plan_json', sa.Text(), nullable=False),
        sa.Column('workflow_id', sa.String(length=80), nullable=True),
        sa.Column('result_json', sa.Text(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_assistant_tasks_status'), 'assistant_tasks', ['status'], unique=False)
    op.create_index('idx_assistant_tasks_user_time', 'assistant_tasks', ['org_id', 'user_id', 'created_at'], unique=False)


def downgrade() -> None:
    op.drop_index('idx_assistant_tasks_user_time', table_name='assistant_tasks')
    op.drop_index(op.f('ix_assistant_tasks_status'), table_name='assistant_tasks')
    op.drop_table('assistant_tasks')
