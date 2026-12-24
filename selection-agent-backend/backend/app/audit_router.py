"""审计查询 API。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.audit import count_audit, delete_audit, query_audit, record_audit
from app.auth import require_permission

router = APIRouter(prefix="/api/audit", tags=["audit"])


class AuditDeleteRequest(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=500)


@router.get("/logs")
def logs(
    action: str = "",
    resource_type: str = "",
    resource_id: str = "",
    limit: int = 100,
    _user: dict = Depends(require_permission("audit:read")),
) -> dict[str, Any]:
    org_id = str((_user.get("scope") or {}).get("org") or "demo")
    items = query_audit(
        org_id=org_id,
        action=action.strip(),
        resource_type=resource_type.strip(),
        resource_id=resource_id.strip(),
        limit=limit,
    )
    total = count_audit(org_id=org_id, action=action.strip(), resource_type=resource_type.strip(), resource_id=resource_id.strip())
    return {"items": items, "total": total, "returned": len(items), "limit": max(1, min(limit, 500)), "org_id": org_id}


@router.post("/logs/batch-delete")
def delete_logs(payload: AuditDeleteRequest, user: dict = Depends(require_permission("audit:delete"))) -> dict[str, Any]:
    org_id = str((user.get("scope") or {}).get("org") or "demo")
    requested = list(dict.fromkeys(item for item in payload.ids if item))
    deleted = delete_audit(org_id, requested)
    record_audit(
        "audit.logs.batch_delete",
        user=user,
        resource_type="audit_log",
        resource_id="bulk",
        detail={"requested": len(requested), "deleted": deleted},
    )
    return {"deleted": deleted, "skipped": len(requested) - deleted, "requested": len(requested)}
