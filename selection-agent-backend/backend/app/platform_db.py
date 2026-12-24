"""平台级数据库：审计、任务队列、调度租约、Copilot 记忆与评测记录。

默认 SQLite，便于本地演示；设置 PLATFORM_DATABASE_URL 可切换 PostgreSQL。
表结构由 Alembic 管理（migrations/），测试和本地快速验证可以用 create_all。
"""

from __future__ import annotations

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator

from sqlalchemy import Boolean, DateTime, Float, Index, Integer, String, Text, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column, sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import settings


class Base(DeclarativeBase):
    pass


def _now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_platform_database_directory(url: str | None = None) -> None:
    value = url or settings.platform_database_url
    if value.startswith("sqlite"):
        from sqlalchemy.engine import make_url

        database = str(make_url(value).database or "")
        if database and database != ":memory:":
            Path(database).expanduser().parent.mkdir(parents=True, exist_ok=True)


class CopilotThread(Base):
    __tablename__ = "copilot_threads"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, default="demo")
    domain: Mapped[str] = mapped_column(String(40), nullable=False)
    title: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class CopilotMessage(Base):
    __tablename__ = "copilot_messages"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    thread_id: Mapped[str] = mapped_column(String(64), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String(16), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False, default="")
    actions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    tool_events_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False)
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    actor_name: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    resource_type: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    resource_id: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    detail_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    request_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    __table_args__ = (
        Index("idx_audit_org_time", "org_id", "created_at"),
        Index("idx_audit_action", "action"),
    )


class BackgroundJob(Base):
    __tablename__ = "background_jobs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, default="demo")
    job_type: Mapped[str] = mapped_column(String(80), nullable=False)
    payload_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    dedupe_key: Mapped[str | None] = mapped_column(String(160), unique=True, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="queued", index=True)
    attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=3)
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    locked_by: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    last_error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class SchedulerLease(Base):
    __tablename__ = "scheduler_leases"
    name: Mapped[str] = mapped_column(String(80), primary_key=True)
    owner: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class EvalRun(Base):
    __tablename__ = "eval_runs"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    mode: Mapped[str] = mapped_column(String(20), nullable=False, default="mock")
    dataset: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    summary_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class AssistantTask(Base):
    __tablename__ = "assistant_tasks"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, default="demo")
    user_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    title: Mapped[str] = mapped_column(String(200), nullable=False, default="")
    goal: Mapped[str] = mapped_column(Text, nullable=False, default="")
    skill_id: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    route: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="routed", index=True)
    message: Mapped[str] = mapped_column(Text, nullable=False, default="")
    plan_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    context_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    workflow_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)

    __table_args__ = (
        Index("idx_assistant_tasks_user_time", "org_id", "user_id", "created_at"),
    )


class ImportedDataset(Base):
    """Validated CSV data imported by an operator and usable as selection input."""

    __tablename__ = "imported_datasets"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, default="demo", index=True)
    name: Mapped[str] = mapped_column(String(160), nullable=False, default="")
    pack_id: Mapped[str] = mapped_column(String(40), nullable=False, default="apparel")
    kind: Mapped[str] = mapped_column(String(24), nullable=False, default="product")
    lineage_id: Mapped[str] = mapped_column(String(40), nullable=False, default="", index=True)
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False, default="")
    row_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    valid_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    error_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    quality_score: Mapped[float] = mapped_column(Float, nullable=False, default=0)
    columns_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    mapping_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    rows_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    errors_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    selection_files_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    allowed_roles_json: Mapped[str] = mapped_column(Text, nullable=False, default='["operator","manager","admin"]')
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    source_upload_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)


class RolePermission(Base):
    """Organization-level overrides on top of the safe role defaults."""

    __tablename__ = "role_permissions"
    org_id: Mapped[str] = mapped_column(String(64), primary_key=True, default="demo")
    role: Mapped[str] = mapped_column(String(32), primary_key=True)
    permissions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class LocalUser(Base):
    """Independently manageable local account for small-team pilots (SSO replaces this in production)."""

    __tablename__ = "local_users"
    id: Mapped[str] = mapped_column(String(48), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, default="demo", index=True)
    username: Mapped[str] = mapped_column(String(80), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="operator")
    team: Mapped[str] = mapped_column(String(80), nullable=False, default="")
    password_hash: Mapped[str] = mapped_column(String(128), nullable=False)
    password_salt: Mapped[str] = mapped_column(String(64), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class CaseComment(Base):
    """Persisted team comments on a business case (selection root workflow)."""

    __tablename__ = "case_comments"
    id: Mapped[str] = mapped_column(String(40), primary_key=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=False, default="demo", index=True)
    case_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    author_id: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    author_name: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    author_role: Mapped[str] = mapped_column(String(40), nullable=False, default="")
    body: Mapped[str] = mapped_column(Text, nullable=False, default="")
    mentions_json: Mapped[str] = mapped_column(Text, nullable=False, default="[]")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, index=True)

    __table_args__ = (
        Index("idx_case_comments_case_time", "org_id", "case_id", "created_at"),
    )


class CasePolicy(Base):
    """Per-organization policy for Case SLA and selection risk admission."""

    __tablename__ = "case_policies"
    org_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    operator_sla_hours: Mapped[float] = mapped_column(Float, nullable=False, default=12.0)
    manager_sla_hours: Mapped[float] = mapped_column(Float, nullable=False, default=24.0)
    listing_sla_hours: Mapped[float] = mapped_column(Float, nullable=False, default=24.0)
    min_gross_margin: Mapped[float] = mapped_column(Float, nullable=False, default=0.30)
    max_risk_total: Mapped[float] = mapped_column(Float, nullable=False, default=3.0)
    updated_by: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)


class Workflow(Base):
    __tablename__ = "workflows"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    type: Mapped[str] = mapped_column(String(40), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    current_step: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    product_id: Mapped[str] = mapped_column(String(80), nullable=True, server_default="SKU-A")
    sku: Mapped[str] = mapped_column(String(120), nullable=True, server_default="")
    channel: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)
    context_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="{}")
    result_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="{}")
    usage_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="{}")
    error: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    paused_from: Mapped[str] = mapped_column(String(40), nullable=True, server_default="")
    manual_owner: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    control_reason: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    created_by: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    owner_role: Mapped[str] = mapped_column(String(40), nullable=True, server_default="")
    org_id: Mapped[str] = mapped_column(String(64), nullable=True, server_default="demo", index=True)


class WorkflowStep(Base):
    __tablename__ = "workflow_steps"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    agent: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False)
    duration_ms: Mapped[float] = mapped_column(Float, nullable=True, server_default="0")
    summary: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    source: Mapped[str] = mapped_column(String(120), nullable=True, server_default="")
    usage_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (Index("idx_steps_workflow", "workflow_id", "seq"),)


class WorkflowEvent(Base):
    __tablename__ = "workflow_events"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    seq: Mapped[int] = mapped_column(Integer, nullable=False)
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    agent: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    payload_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="{}")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (Index("idx_events_workflow", "workflow_id", "seq"),)


class Artifact(Base):
    __tablename__ = "artifacts"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    artifact_type: Mapped[str] = mapped_column(String(80), nullable=False)
    version: Mapped[int] = mapped_column(Integer, nullable=True, server_default="1")
    payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_ids_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="[]")
    created_by: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (Index("idx_artifacts_workflow", "workflow_id"),)


class Evidence(Base):
    __tablename__ = "evidence"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    source_type: Mapped[str] = mapped_column(String(80), nullable=False)
    source_id: Mapped[str] = mapped_column(String(120), nullable=True, server_default="")
    snippet: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    location: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    captured_at: Mapped[str] = mapped_column(Text, nullable=False)
    __table_args__ = (Index("idx_evidence_workflow", "workflow_id"),)


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    artifact_id: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    artifact_type: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=False, server_default="pending")
    requested_by: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    decided_at: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    decided_by: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    comment: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    diff_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="{}")
    __table_args__ = (Index("idx_approvals_workflow", "workflow_id", "status"),)


class Handoff(Base):
    __tablename__ = "handoffs"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    selection_workflow_id: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(40), nullable=False, server_default="pending")
    from_role: Mapped[str] = mapped_column(String(40), nullable=False, server_default="operator")
    to_role: Mapped[str] = mapped_column(String(40), nullable=False, server_default="listing")
    created_by: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    accepted_by: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    accepted_at: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    listing_workflow_id: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    priority: Mapped[str] = mapped_column(String(20), nullable=True, server_default="normal")
    due_at: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    assignee: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    assigned_by: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    assigned_at: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    payload_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="{}")
    __table_args__ = (
        Index("idx_handoffs_workflow", "selection_workflow_id", "status"),
        Index("idx_handoffs_role", "to_role", "status"),
    )


class Reminder(Base):
    __tablename__ = "reminders"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    workflow_id: Mapped[str] = mapped_column(String(80), nullable=True, server_default="", index=True)
    target_role: Mapped[str] = mapped_column(String(40), nullable=False, server_default="")
    target_user: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    level: Mapped[str] = mapped_column(String(20), nullable=False, server_default="info")
    message: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False, server_default="open", index=True)
    created_by: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    due_at: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    source: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    dedupe_key: Mapped[str] = mapped_column(String(200), nullable=True, server_default="")
    org_id: Mapped[str] = mapped_column(String(64), nullable=True, server_default="demo")
    resolved_at: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    __table_args__ = (Index("idx_reminders_status", "status", "target_role"),)


class WorkspaceMeta(Base):
    __tablename__ = "workspace_meta"
    key: Mapped[str] = mapped_column(String(120), primary_key=True)
    value: Mapped[str] = mapped_column(Text, nullable=False)


class Product(Base):
    __tablename__ = "products"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    sku: Mapped[str] = mapped_column(String(120), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=True, server_default="")
    channel: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    org_id: Mapped[str] = mapped_column(String(64), nullable=True, server_default="demo")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class Material(Base):
    __tablename__ = "materials"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(80), nullable=False)
    name: Mapped[str] = mapped_column(String(300), nullable=False)
    source: Mapped[str] = mapped_column(String(300), nullable=True, server_default="")
    state: Mapped[str] = mapped_column(String(40), nullable=True, server_default="待确认")
    detail: Mapped[str] = mapped_column(Text, nullable=True, server_default="")
    position: Mapped[int] = mapped_column(Integer, nullable=True, server_default="0", index=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=True, server_default="demo")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class WorkspaceTask(Base):
    __tablename__ = "tasks"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(80), nullable=False)
    sku: Mapped[str] = mapped_column(String(120), nullable=True, server_default="SKU-A")
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    source: Mapped[str] = mapped_column(String(80), nullable=True, server_default="")
    status: Mapped[str] = mapped_column(String(40), nullable=True, server_default="待处理")
    source_ids_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="[]")
    position: Mapped[int] = mapped_column(Integer, nullable=True, server_default="0", index=True)
    org_id: Mapped[str] = mapped_column(String(64), nullable=True, server_default="demo")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)
    updated_at: Mapped[str] = mapped_column(Text, nullable=False)


class AgentRunRecord(Base):
    __tablename__ = "agent_runs"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    agent: Mapped[str] = mapped_column(String(80), nullable=False)
    status: Mapped[str] = mapped_column(String(40), nullable=True, server_default="完成")
    summary: Mapped[str] = mapped_column(Text, nullable=False, server_default="")
    product_id: Mapped[str] = mapped_column(String(80), nullable=False)
    source_ids_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="[]")
    org_id: Mapped[str] = mapped_column(String(64), nullable=True, server_default="demo")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class FeedbackItem(Base):
    __tablename__ = "feedback"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    product_id: Mapped[str] = mapped_column(String(80), nullable=False)
    kind: Mapped[str] = mapped_column(String(80), nullable=False)
    text: Mapped[str] = mapped_column(Text, nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=True, server_default="0")
    org_id: Mapped[str] = mapped_column(String(64), nullable=True, server_default="demo")
    created_at: Mapped[str] = mapped_column(Text, nullable=False)


class CompetitorSnapshot(Base):
    __tablename__ = "competitor_snapshots"
    id: Mapped[str] = mapped_column(String(80), primary_key=True)
    sku: Mapped[str] = mapped_column(String(120), nullable=True, server_default="", index=True)
    name: Mapped[str] = mapped_column(String(300), nullable=True, server_default="")
    price: Mapped[float | None] = mapped_column(Float, nullable=True)
    rating: Mapped[float | None] = mapped_column(Float, nullable=True)
    reviews_count: Mapped[int | None] = mapped_column(Integer, nullable=True)
    source: Mapped[str] = mapped_column(String(120), nullable=True, server_default="")
    captured_at: Mapped[str] = mapped_column(Text, nullable=False)
    raw_json: Mapped[str] = mapped_column(Text, nullable=True, server_default="{}")
    org_id: Mapped[str] = mapped_column(String(64), nullable=True, server_default="demo")


_engine = None
_engine_url = ""
_session_factory: sessionmaker[Session] | None = None


def get_engine():
    global _engine, _engine_url, _session_factory
    url = settings.platform_database_url
    if _engine is not None and _engine_url == url:
        return _engine
    if _engine is not None:
        _engine.dispose()
    kwargs: dict = {"future": True, "pool_pre_ping": True}
    if url.startswith("sqlite"):
        ensure_platform_database_directory(url)
        kwargs["connect_args"] = {"check_same_thread": False, "timeout": 10}
        if ":memory:" in url:
            kwargs["poolclass"] = StaticPool
    _engine = create_engine(url, **kwargs)
    _engine_url = url
    _session_factory = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    get_engine()
    assert _session_factory is not None
    return _session_factory


@contextmanager
def session_scope() -> Iterator[Session]:
    db = get_session_factory()()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def create_all() -> None:
    """用于测试和本地快速验证；生产升级请运行 alembic upgrade head。"""
    Base.metadata.create_all(get_engine())


def reset_engine() -> None:
    global _engine, _engine_url, _session_factory
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _engine_url = ""
    _session_factory = None
