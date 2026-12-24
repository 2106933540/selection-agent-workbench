"""Admin-only user directory and editable role permission matrix."""

from __future__ import annotations

import json
import re
import secrets
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import auth
from app.audit import record_audit
from app.config import settings
from app.platform_db import LocalUser, RolePermission, session_scope

router = APIRouter(prefix="/api/access-control", tags=["access-control"])

PERMISSION_LABELS = {
    "selection:run": "发起选品", "selection:confirm": "确认选品结论", "selection:read": "查看选品",
    "listing:read": "查看上新", "listing:prepare": "准备上新内容", "listing:submit": "提交发布申请",
    "market:run": "运行市场对比", "review:run": "运行上线复盘", "report:read": "查看本人报告",
    "report:read_all": "查看全部报告", "report:export": "导出报告", "workspace:read": "查看工作区",
    "workspace:write": "编辑工作区内容", "task:read": "查看本人任务", "task:write": "处理本人任务",
    "task:read_all": "查看全部任务", "task:remind": "催办", "task:urge": "加急催办",
    "task:escalate": "升级", "task:reassign": "改派", "task:prioritize": "调整优先级",
    "task:request_update": "要求补充进展", "task:return_for_rework": "退回重做",
    "workflow:control": "控制本人流程", "workflow:read_all": "查看全部流程", "management:read_all": "查看管理总览",
    "approval:read_all": "查看全部审批", "approval:decide": "批准/拒绝决策", "connector:read": "查看连接器",
    "connector:manage": "管理连接器", "audit:read": "查看审计日志", "config:manage": "管理系统配置",
    "pack:manage": "管理行业包", "data:manage": "管理数据集与版本", "user:manage": "管理角色权限",
    "integration:publish": "执行已审批的上新发布", "integration:sync": "同步客服与竞品业务数据", "audit:delete": "批量删除审计日志",
    "policy:manage": "管理业务策略",
}
ROLE_NOTES = {
    "admin": "只管数据、权限、连接器和系统配置；不参与业务审批，不执行运营/上新内容。",
    "manager": "老板 / 决策：统筹所有业务审批；不运行选品、市场、复盘或制作上新内容。",
    "operator": "运营：选品、市场、客服归因、上线复盘；不能最终批准自己提交的决策。",
    "listing": "上新：负责上新方案、内容、合规与发布申请；不能最终批准。",
}


def _org(user: dict[str, Any]) -> str:
    return str((user.get("scope") or {}).get("org") or "demo")


def _view(org: str) -> dict[str, Any]:
    all_permissions = sorted({item for values in auth.ROLE_PERMISSIONS.values() for item in values})
    with session_scope() as db:
        rows = db.query(RolePermission).filter(RolePermission.org_id == org).all()
        overrides = {row.role: sorted(json.loads(row.permissions_json or "[]")) for row in rows}
        local_rows = db.query(LocalUser).filter(LocalUser.org_id == org).order_by(LocalUser.created_at.asc()).all()
    roles = []
    for role in ("admin", "manager", "operator", "listing"):
        core = set(auth.ROLE_CORE_PERMISSIONS.get(role, frozenset()))
        roles.append({
            "role": role, "label": auth.ROLE_LABELS.get(role, role), "note": ROLE_NOTES.get(role, ""),
            "default_permissions": sorted(auth.ROLE_PERMISSIONS.get(role, frozenset())),
            "permissions": overrides.get(role) or sorted(auth.ROLE_PERMISSIONS.get(role, frozenset())),
            "core_permissions": sorted(core), "all_permissions": all_permissions,
            "allowed_permissions": sorted(auth.ROLE_PERMISSIONS.get(role, frozenset())),
            "overridden": role in overrides,
        })
    users = [{"id": item["id"], "username": item["username"], "name": item["name"], "role": item["role"],
              "role_label": auth.ROLE_LABELS.get(item["role"], item["role"]), "org": item.get("org", "demo"), "enabled": True,
              "source": "directory"}
             for item in auth.team_accounts() if item.get("org", "demo") == org and item.get("source") != "local"]
    users += [{"id": row.id, "username": row.username, "name": row.name, "role": row.role,
               "role_label": auth.ROLE_LABELS.get(row.role, row.role), "org": row.org_id,
               "enabled": bool(row.enabled), "source": "local"}
              for row in local_rows if settings.auth_mode == "local"]
    return {"users": users, "roles": roles, "permission_labels": PERMISSION_LABELS,
            "local_accounts_available": settings.auth_mode == "local",
            "permission_groups": {"系统治理": ["user:manage", "data:manage", "config:manage", "pack:manage", "connector:manage", "connector:read", "audit:read", "audit:delete"],
                                  "业务决策": ["approval:read_all", "approval:decide", "policy:manage", "management:read_all", "report:read_all", "report:export", "workflow:read_all", "task:read_all", "task:remind", "task:urge", "task:escalate", "task:reassign", "task:prioritize", "task:request_update", "task:return_for_rework"],
                                  "内容执行": ["selection:run", "selection:confirm", "selection:read", "listing:read", "listing:prepare", "listing:submit", "integration:publish", "integration:sync", "market:run", "review:run", "workspace:read", "workspace:write", "task:read", "task:write", "workflow:control", "report:read"]}}


@router.get("")
def access_overview(user: dict[str, Any] = Depends(auth.require_permission("user:manage"))) -> dict[str, Any]:
    return _view(_org(user))


class RolePermissionUpdate(BaseModel):
    permissions: list[str] = Field(max_length=100)


@router.put("/roles/{role}")
def update_role_permissions(role: str, payload: RolePermissionUpdate, user: dict[str, Any] = Depends(auth.require_permission("user:manage"))) -> dict[str, Any]:
    if role not in auth.ROLE_PERMISSIONS:
        raise HTTPException(status_code=404, detail="角色不存在")
    allowed = set(auth.ROLE_PERMISSIONS.get(role, frozenset()))
    requested = set(payload.permissions)
    unknown = requested - allowed
    if unknown:
            raise HTTPException(status_code=422, detail=f"超出该角色职责边界：{'、'.join(sorted(unknown))}")
    core = set(auth.ROLE_CORE_PERMISSIONS.get(role, frozenset()))
    permissions = requested | core
    if role == "admin" and not {"user:manage", "data:manage"} <= permissions:
        raise HTTPException(status_code=422, detail="管理员必须保留数据管理与权限管理能力")
    org = _org(user)
    with session_scope() as db:
        row = db.query(RolePermission).filter(RolePermission.org_id == org, RolePermission.role == role).first()
        if row is None:
            row = RolePermission(org_id=org, role=role)
            db.add(row)
        row.permissions_json = json.dumps(sorted(permissions), ensure_ascii=False)
        row.updated_by = str(user.get("name") or user.get("username") or "")
        row.updated_at = datetime.now(timezone.utc)
    record_audit("access.role_permissions.update", user=user, resource_type="role", resource_id=f"{org}:{role}", detail={"permissions": sorted(permissions)})
    result = _view(org)
    result["updated_role"] = role
    return result


class LocalUserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=40, pattern=r"^[A-Za-z0-9._-]+$")
    name: str = Field(min_length=1, max_length=120)
    role: str = Field(min_length=1, max_length=32)
    password: str = Field(min_length=8, max_length=128)


class LocalUserUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    role: str | None = Field(default=None, max_length=32)
    enabled: bool | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)


def _public_local_user(row: LocalUser) -> dict[str, Any]:
    return {"id": row.id, "username": row.username, "name": row.name, "role": row.role,
            "role_label": auth.ROLE_LABELS.get(row.role, row.role), "org": row.org_id,
            "enabled": bool(row.enabled), "source": "local"}


@router.post("/users")
def create_local_user(payload: LocalUserCreate, user: dict[str, Any] = Depends(auth.require_permission("user:manage"))) -> dict[str, Any]:
    if settings.auth_mode != "local":
        raise HTTPException(status_code=409, detail="当前为 SSO 网关模式，账号生命周期由身份网关管理")
    if payload.role not in auth.ROLE_PERMISSIONS:
        raise HTTPException(status_code=422, detail="角色不存在")
    username = payload.username.strip().lower()
    if auth._account(username) or re.fullmatch(r"[a-z0-9._-]{3,40}", username) is None:
        raise HTTPException(status_code=409, detail="账号已存在或格式不合法")
    org = _org(user)
    salt = secrets.token_hex(16)
    row = LocalUser(id=f"u_local_{uuid4().hex[:12]}", org_id=org, username=username, name=payload.name.strip(),
                    role=payload.role, team="", password_hash=auth._password_hash(payload.password, salt), password_salt=salt,
                    enabled=True, created_by=str(user.get("name") or user.get("username") or ""))
    with session_scope() as db:
        db.add(row)
    record_audit("access.user.create", user=user, resource_type="user", resource_id=row.id, detail={"username": username, "role": payload.role})
    result = _view(org); result["created_user"] = _public_local_user(row)
    return result


@router.patch("/users/{user_id}")
def update_local_user(user_id: str, payload: LocalUserUpdate, user: dict[str, Any] = Depends(auth.require_permission("user:manage"))) -> dict[str, Any]:
    if settings.auth_mode != "local":
        raise HTTPException(status_code=409, detail="当前为 SSO 网关模式，账号生命周期由身份网关管理")
    org = _org(user)
    with session_scope() as db:
        row = db.query(LocalUser).filter(LocalUser.org_id == org, LocalUser.id == user_id).first()
        if not row:
            raise HTTPException(status_code=404, detail="本地成员不存在或来自身份目录")
        if payload.role is not None and payload.role not in auth.ROLE_PERMISSIONS:
            raise HTTPException(status_code=422, detail="角色不存在")
        if payload.enabled is False and row.username == user.get("username"):
            raise HTTPException(status_code=422, detail="不能停用当前登录账号")
        active_admins = [item for item in auth.team_accounts() if item.get("role") == "admin"]
        if row.role == "admin" and (payload.role not in (None, "admin") or payload.enabled is False) and len(active_admins) <= 1:
            raise HTTPException(status_code=422, detail="不能移除或停用最后一个管理员")
        if payload.name is not None:
            row.name = payload.name.strip()
        if payload.role is not None:
            row.role = payload.role
        if payload.enabled is not None:
            row.enabled = payload.enabled
        if payload.password:
            row.password_salt = secrets.token_hex(16)
            row.password_hash = auth._password_hash(payload.password, row.password_salt)
        row.updated_at = datetime.now(timezone.utc)
        public = _public_local_user(row)
    record_audit("access.user.update", user=user, resource_type="user", resource_id=user_id,
                 detail={"role": public["role"], "enabled": public["enabled"], "password_reset": bool(payload.password)})
    result = _view(org); result["updated_user"] = public
    return result
