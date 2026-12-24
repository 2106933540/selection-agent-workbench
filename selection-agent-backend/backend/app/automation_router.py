"""自动化任务单 Agent API。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app import automation_agent
from app.audit import record_audit
from app.auth import require_permission
from app.config import settings
from app.workflows import store

router = APIRouter(prefix="/api/ops/automation", tags=["automation-agent"])


@router.get("/overview")
def overview(_user: dict = Depends(require_permission("management:read_all"))) -> dict[str, Any]:
    workflows = [item for item in store.list_workflows(limit=50) if item.get("type") == "automation"]
    return {
        "rules": [
            {"id": "selection", "label": "选品确认检查", "description": "待确认选品和滞留选品会话生成提醒"},
            {"id": "approval", "label": "审批待办检查", "description": "超时待审批生成提醒，不自动审批"},
            {"id": "materials", "label": "上新资料提醒", "description": "待接手上新缺失/待确认资料提醒上新专员"},
            {"id": "competitor", "label": "竞品变化检查", "description": "竞品价格、评分、评价变化生成提醒"},
            {"id": "reminders", "label": "催办超时检查", "description": "未处理催办升级提醒"},
        ],
        "latest_workflow": workflows[0] if workflows else None,
        "schedule": {
            "enabled": settings.automation_enabled,
            "interval_minutes": settings.automation_interval_minutes,
            "scheduler_mode": settings.sla_scheduler_mode,
        },
    }


@router.post("/run")
def run(user: dict = Depends(require_permission("management:read_all"))) -> dict[str, Any]:
    result = automation_agent.run_automation_cycle()
    record_audit(
        "automation.run",
        user=user,
        resource_type="workflow",
        resource_id=str(result.get("workflow_id") or ""),
        detail={"summary": result.get("summary"), "source": "manual"},
    )
    return result
