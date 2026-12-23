"""演示用角色认证与权限模型。

生产环境应替换为 SSO/OIDC + 组织/数据范围授权；这里保留一套可运行的本地演示账号，
并让所有动作权限都在后端校验，而不是只依赖前端隐藏入口。
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import time
from typing import Any

from fastapi import Depends, HTTPException, Request

from app.config import settings

SESSION_COOKIE = "ops_session"
TOKEN_TTL_SECONDS = 12 * 60 * 60

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    "operator": frozenset({
        "selection:run",
        "selection:confirm",
        "selection:read",
        "listing:read",
        "market:run",
        "review:run",
        "report:read",
        "workspace:read",
        "workspace:write",
        "task:read",
        "task:write",
        "workflow:control",
    }),
    "listing": frozenset({
        "listing:read",
        "listing:prepare",
        "listing:submit",
        "report:read",
        "workspace:read",
        "workspace:write",
        "task:read",
        "task:write",
        "workflow:control",
    }),
    "manager": frozenset({
        "management:read_all",
        "workflow:read_all",
        "report:read_all",
        "report:export",
        "approval:read_all",
        "approval:decide",
        "task:read_all",
        "task:remind",
        "task:urge",
        "task:escalate",
        "task:reassign",
        "task:prioritize",
        "task:request_update",
        "task:return_for_rework",
        "workflow:control",
        "connector:read",
        "audit:read",
        "workspace:read",
        "market:run",
        "review:run",
    }),
    "admin": frozenset({
        "management:read_all",
        "workflow:read_all",
        "report:read_all",
        "report:export",
        "task:read_all",
        "approval:read_all",
        "workspace:read",
        "audit:read",
        "config:manage",
        "connector:manage",
        "connector:read",
        "pack:manage",
    }),
}

# 本地演示账号。上线前必须替换为组织身份系统，且不要在生产环境启用这些口令。
DEMO_USERS: tuple[dict[str, str], ...] = (
    {"id": "u_operator", "username": "operator", "password": "operator123", "name": "运营-小张", "role": "operator"},
    {"id": "u_operator2", "username": "operator2", "password": "operator123", "name": "运营-小李", "role": "operator"},
    {"id": "u_listing", "username": "listing", "password": "listing123", "name": "上新-小李", "role": "listing"},
    {"id": "u_listing2", "username": "listing2", "password": "listing123", "name": "上新-小王", "role": "listing"},
    {"id": "u_manager", "username": "manager", "password": "manager123", "name": "主决策-王总", "role": "manager"},
    {"id": "u_admin", "username": "admin", "password": "admin123", "name": "管理员", "role": "admin"},
)

ROLE_LABELS = {
    "operator": "运营",
    "listing": "上新专员",
    "manager": "主决策",
    "admin": "管理员",
}


def _password_hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()


def _account(username: str) -> dict[str, str] | None:
    for item in DEMO_USERS:
        if item["username"] == username:
            return item
    return None


def authenticate(username: str, password: str) -> dict[str, Any] | None:
    account = _account(username.strip())
    if not account:
        return None
    computed = _password_hash(password, f"ops-demo-salt:{account['username']}")
    expected = _password_hash(account["password"], f"ops-demo-salt:{account['username']}")
    if not hmac.compare_digest(computed, expected):
        return None
    return public_user(account)


def public_user(account: dict[str, str]) -> dict[str, Any]:
    role = account["role"]
    return {
        "id": account["id"],
        "username": account["username"],
        "name": account["name"],
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "permissions": sorted(ROLE_PERMISSIONS.get(role, frozenset())),
        "scope": {"org": "demo", "packs": ["*"], "categories": ["*"], "channels": ["*"]},
    }


def _b64encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64decode(value: str) -> bytes:
    padding = "=" * (-len(value) % 4)
    return base64.urlsafe_b64decode(value + padding)


def create_session_token(user: dict[str, Any]) -> str:
    payload = {
        "sub": user["username"],
        "uid": user["id"],
        "role": user["role"],
        "name": user["name"],
        "exp": int(time.time()) + TOKEN_TTL_SECONDS,
    }
    encoded = _b64encode(json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    signature = hmac.new(settings.auth_secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{encoded}.{signature}"


def decode_session_token(token: str | None) -> dict[str, Any] | None:
    if not token or "." not in token:
        return None
    encoded, signature = token.rsplit(".", 1)
    expected = hmac.new(settings.auth_secret.encode("utf-8"), encoded.encode("ascii"), hashlib.sha256).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        payload = json.loads(_b64decode(encoded).decode("utf-8"))
    except (ValueError, json.JSONDecodeError):
        return None
    if int(payload.get("exp", 0)) < int(time.time()):
        return None
    account = _account(str(payload.get("sub", "")))
    if not account:
        return None
    return public_user(account)


def _local_test_user() -> dict[str, Any]:
    account = _account("admin")
    if account is None:  # pragma: no cover - defensive
        raise RuntimeError("demo accounts missing")
    user = public_user(account)
    # 仅用于 AUTH_DISABLED=1 的本地测试；测试需要覆盖既有全部接口。
    all_permissions = sorted({permission for values in ROLE_PERMISSIONS.values() for permission in values})
    user["permissions"] = all_permissions
    user["role_label"] = "本地测试身份"
    return user


def get_optional_user(request: Request) -> dict[str, Any] | None:
    if settings.auth_disabled:
        return _local_test_user()
    token = request.cookies.get(SESSION_COOKIE)
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
    return decode_session_token(token)


def get_current_user(request: Request) -> dict[str, Any]:
    user = get_optional_user(request)
    if not user:
        raise HTTPException(status_code=401, detail="请先登录")
    return user


def require_permission(permission: str):
    def dependency(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
        if permission not in set(user.get("permissions") or []):
            role = user.get("role_label") or user.get("role") or "当前角色"
            raise HTTPException(status_code=403, detail=f"{role}没有执行该操作的权限")
        return user

    return dependency


def user_by_username(username: str) -> dict[str, Any] | None:
    account = _account(username)
    return public_user(account) if account else None


def demo_accounts() -> list[dict[str, Any]]:
    return [public_user(item) for item in DEMO_USERS]

