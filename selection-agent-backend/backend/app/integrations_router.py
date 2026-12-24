"""外部连接器 API：发布网关、客服数据 feed、竞品快照 feed。"""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import integrations, workspace_store
from app.auth import require_permission

router = APIRouter(prefix="/api/integrations", tags=["integrations"])


class PublishRequest(BaseModel):
    operator: str = Field(default="human", max_length=80)
    note: str = Field(default="", max_length=2000)


@router.get("/status")
def status(_user: dict = Depends(require_permission("connector:read"))) -> dict[str, Any]:
    return integrations.get_status()


@router.post("/publish/{workflow_id}")
def publish(workflow_id: str, request: PublishRequest, _user: dict = Depends(require_permission("integration:publish"))) -> dict[str, Any]:
    try:
        return integrations.publish_listing(workflow_id, request.operator, request.note)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="工作流不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"外部发布网关调用失败：{exc}") from exc


@router.post("/customer/sync")
def sync_customer(_user: dict = Depends(require_permission("integration:sync"))) -> dict[str, Any]:
    try:
        return integrations.sync_customer_feedback()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"外部客服数据 feed 调用失败：{exc}") from exc


@router.post("/competitor/sync")
def sync_competitor(_user: dict = Depends(require_permission("integration:sync"))) -> dict[str, Any]:
    try:
        return integrations.sync_competitor_snapshots()
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"外部竞品 feed 调用失败：{exc}") from exc


@router.get("/competitor")
def competitor_snapshots(limit: int = 100, _user: dict = Depends(require_permission("connector:read"))) -> dict[str, Any]:
    return {"items": workspace_store.list_competitor_snapshots(limit)}
