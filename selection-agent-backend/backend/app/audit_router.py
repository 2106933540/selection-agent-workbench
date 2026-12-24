"""审计查询 API。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from app.audit import query_audit
from app.auth import require_permission

router = APIRouter(prefix="/api/audit", tags=["audit"])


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
    return {"items": items, "total": len(items), "org_id": org_id}
