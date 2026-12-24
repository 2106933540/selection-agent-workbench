"""审计查询：记录关键人工/Agent 动作，支持按组织、动作、资源追溯。"""

from __future__ import annotations

import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Any

from app.observability import get_request_id
from app.platform_db import AuditLog, session_scope

logger = logging.getLogger(__name__)


def _org(user: dict[str, Any] | None) -> str:
    return str(((user or {}).get("scope") or {}).get("org") or "demo")


def record_audit(
    action: str,
    *,
    user: dict[str, Any] | None = None,
    org_id: str | None = None,
    resource_type: str = "",
    resource_id: str = "",
    detail: dict[str, Any] | None = None,
) -> str | None:
    """写入审计日志；审计失败不能阻断主业务，但要写应用日志。"""
    try:
        with session_scope() as db:
            row = AuditLog(
                id=uuid.uuid4().hex[:24],
                org_id=org_id or _org(user),
                user_id=str((user or {}).get("id") or ""),
                actor_name=str((user or {}).get("name") or (user or {}).get("username") or "system"),
                action=action,
                resource_type=resource_type,
                resource_id=str(resource_id or ""),
                detail_json=json.dumps(detail or {}, ensure_ascii=False, default=str),
                request_id=get_request_id(),
                created_at=datetime.now(timezone.utc),
            )
            db.add(row)
            return row.id
    except Exception:
        logger.exception("审计写入失败", extra={"action": action, "resource_type": resource_type, "resource_id": resource_id})
        return None


def query_audit(
    *,
    org_id: str,
    action: str = "",
    resource_type: str = "",
    resource_id: str = "",
    limit: int = 100,
) -> list[dict[str, Any]]:
    from sqlalchemy import select

    with session_scope() as db:
        stmt = select(AuditLog).where(AuditLog.org_id == org_id)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if resource_type:
            stmt = stmt.where(AuditLog.resource_type == resource_type)
        if resource_id:
            stmt = stmt.where(AuditLog.resource_id == resource_id)
        rows = db.execute(stmt.order_by(AuditLog.created_at.desc(), AuditLog.id.desc()).limit(max(1, min(limit, 500)))).scalars().all()
        result = []
        for row in rows:
            try:
                detail = json.loads(row.detail_json or "{}")
            except json.JSONDecodeError:
                detail = {}
            result.append({
                "id": row.id,
                "org_id": row.org_id,
                "user_id": row.user_id,
                "actor_name": row.actor_name,
                "action": row.action,
                "resource_type": row.resource_type,
                "resource_id": row.resource_id,
                "detail": detail,
                "request_id": row.request_id,
                "created_at": row.created_at.isoformat() if row.created_at else "",
            })
        return result


def delete_audit(org_id: str, ids: list[str]) -> int:
    """Hard-delete selected audit rows only within the caller's organization."""
    from sqlalchemy import delete

    clean_ids = list(dict.fromkeys(item for item in ids if item))[:500]
    if not clean_ids:
        return 0
    with session_scope() as db:
        result = db.execute(delete(AuditLog).where(AuditLog.org_id == org_id, AuditLog.id.in_(clean_ids)))
        return int(result.rowcount or 0)


def count_audit(*, org_id: str, action: str = "", resource_type: str = "", resource_id: str = "") -> int:
    from sqlalchemy import func, select

    with session_scope() as db:
        stmt = select(func.count()).select_from(AuditLog).where(AuditLog.org_id == org_id)
        if action:
            stmt = stmt.where(AuditLog.action == action)
        if resource_type:
            stmt = stmt.where(AuditLog.resource_type == resource_type)
        if resource_id:
            stmt = stmt.where(AuditLog.resource_id == resource_id)
        return int(db.execute(stmt).scalar() or 0)
