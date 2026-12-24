"""竞品监控单 Agent API。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import competitor_monitor, integrations, workspace_store
from app.audit import record_audit
from app.auth import require_permission
from app.workflows import store

router = APIRouter(prefix="/api/ops/competitor", tags=["competitor-monitor"])


class CompetitorAnalyzeRequest(BaseModel):
    sync: bool = False
    own_price: float | None = Field(default=None, ge=0)
    own_sku: str = Field(default="", max_length=120)


@router.get("/overview")
def overview(_user: dict = Depends(require_permission("connector:read"))) -> dict[str, Any]:
    snapshots = workspace_store.list_competitor_snapshots(limit=500)
    workflows = [item for item in store.list_workflows(limit=50) if item.get("type") == "competitor_monitor"]
    return {
        "snapshots": snapshots,
        "analysis": competitor_monitor.analyze_snapshots(snapshots),
        "feed": integrations.get_status().get("competitor"),
        "latest_workflow": workflows[0] if workflows else None,
    }


@router.post("/analyze")
def analyze(payload: CompetitorAnalyzeRequest, user: dict = Depends(require_permission("connector:read"))) -> dict[str, Any]:
    if payload.sync and "integration:sync" not in set(user.get("permissions") or []):
        raise HTTPException(status_code=403, detail="当前角色没有同步外部竞品 feed 的权限；可以分析已有快照")
    result = competitor_monitor.run_monitor(sync=payload.sync, own_price=payload.own_price, own_sku=payload.own_sku)
    record_audit(
        "competitor.monitor",
        user=user,
        resource_type="workflow",
        resource_id=str(result.get("workflow_id") or ""),
        detail={"alerts": len(result.get("alerts") or []), "severity": result.get("severity"), "sync": payload.sync},
    )
    return result
