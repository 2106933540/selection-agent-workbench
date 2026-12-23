"""SLA 巡检与自动升级：只生成幂等提醒，不自动审批、不自动发布。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any

from app.config import settings
from app.workflows import store


def _parse_time(value: str | None) -> datetime | None:
    if not value:
        return None
    text = str(value).strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def _age_hours(value: str | None, now: datetime) -> float:
    parsed = _parse_time(value)
    if not parsed:
        return 0.0
    return max(0.0, (now - parsed).total_seconds() / 3600)


def _level(age_hours: float, limit_hours: float, due_at: str | None = None, now: datetime | None = None) -> str:
    due = _parse_time(due_at)
    if due and now and due < now:
        return "urgent"
    return "urgent" if limit_hours > 0 and age_hours > limit_hours * 2 else "attention"


def _pending_selection_confirmations(workflows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        item for item in workflows
        if item.get("type") == "selection"
        and item.get("status") == "pending_approval"
        and not (item.get("context") or {}).get("operator_confirmed")
    ]


def _snapshot(now: datetime | None = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    workflows = store.list_workflows(limit=500)
    approvals = store.list_approvals("pending")
    handoffs = store.list_handoffs(limit=500)
    reminders = store.list_reminders("open", limit=500)
    unconfirmed = _pending_selection_confirmations(workflows)
    approval_overdue = [
        item for item in approvals
        if _age_hours(item.get("created_at"), now) > settings.approval_sla_hours
    ]
    pending_handoffs = [item for item in handoffs if item.get("status") == "pending"]
    handoff_overdue = [
        item for item in pending_handoffs
        if (_parse_time(item.get("due_at")) and _parse_time(item.get("due_at")) < now)  # type: ignore[operator]
        or _age_hours(item.get("created_at"), now) > settings.handoff_sla_hours
    ]
    accepted_stale = [
        item for item in handoffs
        if item.get("status") == "accepted"
        and not item.get("listing_workflow_id")
        and _age_hours(item.get("accepted_at") or item.get("created_at"), now) > settings.handoff_sla_hours
    ]
    reminder_overdue = [
        item for item in reminders
        if _age_hours(item.get("created_at"), now) > settings.reminder_sla_hours
    ]
    return {
        "auto_escalation_enabled": settings.auto_escalation_enabled,
        "interval_minutes": settings.escalation_interval_minutes,
        "approval_sla_hours": settings.approval_sla_hours,
        "handoff_sla_hours": settings.handoff_sla_hours,
        "reminder_sla_hours": settings.reminder_sla_hours,
        "pending_selection_confirmations": len(unconfirmed),
        "pending_approvals": len(approvals),
        "pending_approvals_overdue": len(approval_overdue),
        "pending_handoffs": len(pending_handoffs),
        "unassigned_handoffs": sum(1 for item in pending_handoffs if not item.get("assignee")),
        "pending_handoffs_overdue": len(handoff_overdue),
        "accepted_handoffs_stale": len(accepted_stale),
        "open_reminders": len(reminders),
        "open_reminders_overdue": len(reminder_overdue),
        "checked_at": now.isoformat(),
    }


def run_auto_escalation(now: datetime | None = None) -> dict[str, Any]:
    """扫描并生成幂等升级提醒；重复调用不会给同一问题重复发催办。"""
    now = now or datetime.now(timezone.utc)
    workflows = store.list_workflows(limit=500)
    approvals = store.list_approvals("pending")
    handoffs = store.list_handoffs(limit=500)
    reminders = store.list_reminders("open", limit=500)
    created: list[dict[str, Any]] = []

    def remind(
        *,
        workflow_id: str,
        message: str,
        target_role: str,
        target_user: str = "",
        level: str = "attention",
        dedupe_key: str,
        due_hours: float,
    ) -> None:
        before = len(store.list_reminders(limit=2000))
        item = store.create_reminder(
            workflow_id,
            message,
            target_role=target_role,
            target_user=target_user,
            level=level,
            created_by="system",
            due_at=(now + timedelta(hours=due_hours)).isoformat(),
            source="auto_sla",
            dedupe_key=dedupe_key,
        )
        # create_reminder returns an existing reminder for a duplicate dedupe key.
        if item.get("source") == "auto_sla" and item.get("status") == "open":
            if len(store.list_reminders(limit=2000)) > before:
                created.append(item)

    for workflow in _pending_selection_confirmations(workflows):
        age = _age_hours(workflow.get("created_at"), now)
        if age <= settings.approval_sla_hours:
            continue
        remind(
            workflow_id=str(workflow.get("id") or ""),
            message=f"选品结论《{workflow.get('title') or workflow.get('sku') or '未命名'}》已等待 {age:.1f} 小时，请运营确认后再交主决策审批。",
            target_role="operator",
            level=_level(age, settings.approval_sla_hours, now=now),
            dedupe_key=f"auto:selection-confirm:{workflow.get('id')}",
            due_hours=settings.approval_sla_hours,
        )

    for approval in approvals:
        age = _age_hours(approval.get("created_at"), now)
        if age <= settings.approval_sla_hours:
            continue
        workflow_id = str(approval.get("workflow_id") or "")
        title = approval.get("workflow_title") or approval.get("title") or workflow_id
        remind(
            workflow_id=workflow_id,
            message=f"待审批《{title}》已等待 {age:.1f} 小时，请主决策处理。",
            target_role="manager",
            level=_level(age, settings.approval_sla_hours, now=now),
            dedupe_key=f"auto:approval:{approval.get('id')}",
            due_hours=settings.approval_sla_hours,
        )

    for handoff in handoffs:
        status = handoff.get("status")
        if status not in {"pending", "accepted"}:
            continue
        if status == "accepted" and handoff.get("listing_workflow_id"):
            continue
        assignee = str(handoff.get("assignee") or "")
        age = _age_hours(handoff.get("accepted_at") if status == "accepted" else handoff.get("created_at"), now)
        due = _parse_time(handoff.get("due_at"))
        if age <= settings.handoff_sla_hours and not (due and due < now):
            continue
        sku = (handoff.get("selection") or {}).get("sku") or handoff.get("workflow_sku") or "未命名 SKU"
        level = _level(age, settings.handoff_sla_hours, handoff.get("due_at"), now)
        if not assignee:
            remind(
                workflow_id=str(handoff.get("selection_workflow_id") or ""),
                message=f"选品交接 {sku} 已等待 {age:.1f} 小时且尚未分配上新负责人，请主决策改派。",
                target_role="manager",
                level=level,
                dedupe_key=f"auto:handoff-unassigned:{handoff.get('id')}",
                due_hours=settings.handoff_sla_hours,
            )
            continue
        stage = "接手中" if status == "pending" else "已接手但尚未生成上新方案"
        remind(
            workflow_id=str(handoff.get("selection_workflow_id") or ""),
            message=f"选品交接 {sku}（{stage}）已等待 {age:.1f} 小时，请尽快处理。",
            target_role=str(handoff.get("to_role") or "listing"),
            target_user=assignee,
            level=level,
            dedupe_key=f"auto:handoff:{handoff.get('id')}:{assignee}:{status}",
            due_hours=settings.handoff_sla_hours,
        )

    for reminder in reminders:
        if reminder.get("source") == "auto_sla":
            continue
        age = _age_hours(reminder.get("created_at"), now)
        if age <= settings.reminder_sla_hours:
            continue
        remind(
            workflow_id=str(reminder.get("workflow_id") or ""),
            message=f"催办仍未处理（已 {age:.1f} 小时）：{reminder.get('message')}",
            target_role="manager",
            level="urgent",
            dedupe_key=f"auto:reminder:{reminder.get('id')}",
            due_hours=settings.reminder_sla_hours,
        )

    return {
        "created_count": len(created),
        "created": created,
        "snapshot": _snapshot(now),
        "checked_at": now.isoformat(),
    }


def escalation_status() -> dict[str, Any]:
    return _snapshot()
