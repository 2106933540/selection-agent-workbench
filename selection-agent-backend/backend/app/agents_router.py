"""单 Agent 总览：Agent 中心、导航可用性和最近运行摘要。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.auth import get_current_user
from app.config import settings
from app.workflows import store

router = APIRouter(prefix="/api/agents", tags=["single-agents"])


def _latest(workflows: list[dict[str, Any]], workflow_type: str) -> dict[str, Any] | None:
    target = next((item for item in workflows if item.get("type") == workflow_type), None)
    if not target:
        return None
    return {
        "id": target.get("id"),
        "title": target.get("title"),
        "status": target.get("status"),
        "updated_at": target.get("updated_at"),
        "result": {
            key: (target.get("result") or {}).get(key)
            for key in ("summary", "agent_summary", "workflow_id", "sample_count", "alerts", "price_band", "status")
            if key in (target.get("result") or {})
        },
    }


@router.get("/overview")
def overview(user: dict = Depends(get_current_user)) -> dict[str, Any]:
    from app import workspace_store

    permissions = set(user.get("permissions") or [])
    workflows = store.list_workflows(limit=100)
    workspace = workspace_store.read_workspace()
    snapshots = workspace_store.list_competitor_snapshots(limit=500)
    latest_voice = _latest(workflows, "voice_analysis")
    latest_review = _latest(workflows, "post_launch_review")
    latest_competitor = _latest(workflows, "competitor_monitor")
    latest_automation = _latest(workflows, "automation")
    agents = [
        {
            "id": "voice", "name": "客服问题归因", "page": "voice", "status": "已接入",
            "description": "导入客服样本，识别主题与原始证据，生成归因摘要、建议和工作流产物。",
            "available": "workspace:read" in permissions,
            "metrics": {"样本": len(workspace.get("feedback") or [])},
            "latest": latest_voice,
        },
        {
            "id": "review", "name": "上线复盘", "page": "review", "status": "已接入",
            "description": "对比上新基线与实际销量/退货/评分，生成规则建议并进入人工审批。",
            "available": "review:run" in permissions,
            "metrics": {"复盘工作流": sum(1 for item in workflows if item.get("type") == "post_launch_review")},
            "latest": latest_review,
        },
        {
            "id": "competitor", "name": "竞品监控", "page": "competitor", "status": "已接入",
            "description": "保留竞品快照历史，识别价格/评分/评价变化，生成价格带、提醒和监控工作流。",
            "available": "connector:read" in permissions,
            "metrics": {"快照": len(snapshots), "告警": len((latest_competitor or {}).get("result", {}).get("alerts") or [])},
            "latest": latest_competitor,
        },
        {
            "id": "automation", "name": "自动化任务", "page": "automation", "status": "已接入",
            "description": "定时选品/审批/交接/资料检查和竞品检查，只生成提醒与工作流产物，不自动发布。",
            "available": "management:read_all" in permissions,
            "metrics": {"待审批": len(store.list_approvals("pending")), "待交接": len(store.list_handoffs(status="pending", limit=200))},
            "schedule": {"enabled": settings.automation_enabled, "interval_minutes": settings.automation_interval_minutes, "mode": settings.sla_scheduler_mode},
            "latest": latest_automation,
        },
        {
            "id": "general", "name": "通用运营问答", "page": "general", "status": "已接入",
            "description": "通用电商运营问答，复用当前角色、行业包和知识检索工具。",
            "available": True,
            "metrics": {"模型": settings.model_name},
        },
    ]
    return {"agents": agents, "model": settings.model_name, "llm_mode": settings.llm_mode}
