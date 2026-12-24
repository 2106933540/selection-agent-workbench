"""自动化任务单 Agent：定时做选品/审批/交接检查并生成提醒，不自动审批或发布。"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any
from uuid import uuid4

from app import competitor_monitor, escalation, workspace_store
from app.config import settings
from app.workflows import store


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _material_gaps(handoff: dict[str, Any], materials: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sku = str((handoff.get("selection") or {}).get("sku") or "")
    selected = [item for item in materials if not sku or str(item.get("product_id") or sku) in {sku, "SKU-A"}]
    return [item for item in selected if item.get("state") in {"待确认", "缺失"}]


def run_automation_cycle(now: datetime | None = None) -> dict[str, Any]:
    now = now or _now()
    sla = escalation.run_auto_escalation(now)
    created = int(sla.get("created_count") or len(sla.get("created") or []))
    workspace = workspace_store.read_workspace()
    materials = workspace.get("materials") or []
    handoffs = store.list_handoffs(status="pending", limit=200)
    material_reminders: list[dict[str, Any]] = []
    for handoff in handoffs:
        gaps = _material_gaps(handoff, materials)
        if not gaps:
            continue
        names = "、".join(str(item.get("name") or "资料") for item in gaps[:4])
        workflow_id = str(handoff.get("selection_workflow_id") or "")
        reminder = store.create_reminder(
            workflow_id,
            f"上新资料待确认：{(handoff.get('selection') or {}).get('sku') or 'SKU'} 的 {names} 需要补齐后再生成上新方案",
            target_role="listing",
            level="attention",
            created_by="automation_agent",
            due_at=(now + timedelta(hours=24)).isoformat(),
            source="auto_automation_material",
            dedupe_key=f"auto:materials:{handoff.get('id')}:{','.join(sorted(str(item.get('id') or item.get('name') or '') for item in gaps))}",
        )
        material_reminders.append({
            "handoff_id": handoff.get("id"),
            "sku": (handoff.get("selection") or {}).get("sku"),
            "missing": names,
            "reminder_id": reminder.get("id"),
        })

    competitor = None
    if settings.competitor_monitor_enabled:
        try:
            competitor = competitor_monitor.run_monitor(sync=False, persist=False)
        except Exception as exc:
            competitor = {"status": "error", "reason": str(exc)}

    alerts = int((competitor or {}).get("alerts") and len((competitor or {}).get("alerts") or []) or 0)
    summary = (
        f"完成自动化检查：SLA 升级 {created} 条，上新资料提醒 {len(material_reminders)} 条，"
        f"竞品变化 {alerts} 条。所有动作只生成提醒/工作流产物，未自动审批或发布。"
    )
    workflow_id = f"automation_{uuid4().hex[:10]}"
    result = {
        "agent": "automation",
        "checked_at": now.isoformat(),
        "summary": summary,
        "sla_created": created,
        "material_reminders": material_reminders,
        "competitor": {
            "workflow_id": (competitor or {}).get("workflow_id"),
            "alerts": alerts,
            "severity": (competitor or {}).get("severity"),
            "status": (competitor or {}).get("status"),
        },
        "handoff_checks": len(handoffs),
        "source_counts": {
            "materials": len(materials),
            "handoffs": len(handoffs),
        },
        "no_auto_publish": True,
    }
    store.create_workflow(
        workflow_id,
        "automation",
        "自动化任务 · 定时检查",
        status="completed",
        result=result,
        context={"checked_at": now.isoformat()},
    )
    store.add_step(workflow_id, "AutomationAgent", "done", summary=summary)
    store.add_event(workflow_id, "automation_completed", "AutomationAgent", {
        "sla_created": created, "material_reminders": len(material_reminders), "competitor_alerts": alerts,
    })
    store.add_artifact(workflow_id, "automation_report", result, created_by="automation_agent")
    result["workflow_id"] = workflow_id
    return result
