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
from app.org_scope import set_org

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
        "integration:sync",
    }),
    "listing": frozenset({
        "listing:read",
        "listing:prepare",
        "listing:submit",
        "integration:publish",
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
        "policy:manage",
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
        "data:manage",
        "user:manage",
        "audit:delete",
    }),
}
ROLE_CORE_PERMISSIONS: dict[str, frozenset[str]] = {
    "admin": frozenset({"audit:read", "config:manage", "data:manage", "user:manage"}),
    "manager": frozenset({"approval:decide", "approval:read_all", "management:read_all", "policy:manage"}),
    "operator": frozenset({"selection:confirm", "selection:run", "workspace:write", "integration:sync"}),
    "listing": frozenset({"listing:prepare", "listing:submit", "workspace:write", "integration:publish"}),
}

# 本地演示账号。上线前必须替换为组织身份系统，且不要在生产环境启用这些口令。
DEMO_USERS: tuple[dict[str, str], ...] = (
    {"id": "u_operator", "username": "operator", "password": "operator123", "name": "运营-小张", "role": "operator", "org": "demo", "team": "demo"},
    {"id": "u_operator2", "username": "operator2", "password": "operator123", "name": "运营-小李", "role": "operator", "org": "demo", "team": "demo"},
    {"id": "u_listing", "username": "listing", "password": "listing123", "name": "上新-小李", "role": "listing", "org": "demo", "team": "demo"},
    {"id": "u_listing2", "username": "listing2", "password": "listing123", "name": "上新-小王", "role": "listing", "org": "demo", "team": "demo"},
    {"id": "u_manager", "username": "manager", "password": "manager123", "name": "主决策-王总", "role": "manager", "org": "demo", "team": "demo"},
    {"id": "u_admin", "username": "admin", "password": "admin123", "name": "管理员", "role": "admin", "org": "demo", "team": "demo"},
)

ROLE_LABELS = {
    "operator": "运营",
    "listing": "上新专员",
    "manager": "老板 / 决策",
    "admin": "系统管理员",
}


def _password_hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 120_000).hex()


def _local_accounts(*, include_disabled: bool = False) -> list[dict[str, str]]:
    if settings.auth_mode != "local":
        return []
    try:
        from app.platform_db import LocalUser, session_scope

        with session_scope() as db:
            query = db.query(LocalUser)
            if not include_disabled:
                query = query.filter(LocalUser.enabled.is_(True))
            rows = query.order_by(LocalUser.created_at.asc()).all()
            return [{"id": row.id, "username": row.username, "name": row.name, "role": row.role, "org": row.org_id,
                     "team": row.team, "password_hash": row.password_hash, "password_salt": row.password_salt,
                     "source": "local"} for row in rows]
    except Exception:
        return []


def team_accounts() -> tuple[dict[str, str], ...]:
    configured: list[dict[str, str]] = []
    if settings.auth_team_json.strip():
        try:
            parsed = json.loads(settings.auth_team_json)
            if isinstance(parsed, list):
                configured = [item for item in parsed if isinstance(item, dict) and item.get("username") and item.get("role")]
        except json.JSONDecodeError:
            configured = []
    base = configured if configured else (list(DEMO_USERS) if settings.auth_demo_enabled else [])
    return tuple([*base, *_local_accounts()])


def _account(username: str) -> dict[str, str] | None:
    for item in team_accounts():
        if item.get("username") == username:
            return item
    return None


def authenticate(username: str, password: str) -> dict[str, Any] | None:
    account = _account(username.strip())
    if not account:
        return None
    if account.get("password_hash"):
        computed = _password_hash(password, str(account.get("password_salt") or ""))
        expected = str(account["password_hash"])
    else:
        computed = _password_hash(password, f"ops-demo-salt:{account['username']}")
        expected = _password_hash(str(account.get("password") or ""), f"ops-demo-salt:{account['username']}")
    if not hmac.compare_digest(computed, expected):
        return None
    return public_user(account)


def effective_permissions(role: str, org: str = "demo") -> list[str]:
    """Apply saved organization overrides while keeping the role's core safe."""
    base = set(ROLE_PERMISSIONS.get(role, frozenset()))
    if not base:
        return []
    try:
        from app.platform_db import RolePermission, session_scope

        with session_scope() as db:
            row = db.query(RolePermission).filter(RolePermission.org_id == org, RolePermission.role == role).first()
            if row:
                saved = json.loads(row.permissions_json or "[]")
                if isinstance(saved, list):
                    base = set(saved)
    except Exception:
        pass
    base |= set(ROLE_CORE_PERMISSIONS.get(role, frozenset()))
    return sorted(base)


def public_user(account: dict[str, str]) -> dict[str, Any]:
    role = account["role"]
    org = account.get("org", "demo")
    return {
        "id": account["id"],
        "username": account["username"],
        "name": account["name"],
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
        "permissions": effective_permissions(role, org),
        "scope": {"org": org, "team": account.get("team", ""), "packs": ["*"], "categories": ["*"], "channels": ["*"]},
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


def _proxy_user(request: Request) -> dict[str, Any] | None:
    """信任 oauth2-proxy / OIDC 网关转发身份；要求共享密钥，缺失即失败关闭。"""
    if not settings.auth_proxy_secret:
        return None
    supplied = request.headers.get("X-Ops-Proxy-Secret", "")
    if not hmac.compare_digest(supplied, settings.auth_proxy_secret):
        return None
    username = (request.headers.get("X-Auth-Request-User") or request.headers.get("X-Forwarded-User") or "").strip()
    role = (request.headers.get("X-Ops-Role") or request.headers.get("X-Auth-Request-Role") or "").strip()
    if not username or role not in ROLE_PERMISSIONS:
        return None
    return public_user({
        "id": f"ext:{username}",
        "username": username,
        "name": (request.headers.get("X-Forwarded-Name") or username).strip(),
        "role": role,
        "org": (request.headers.get("X-Ops-Org") or "demo").strip() or "demo",
        "team": (request.headers.get("X-Ops-Team") or "").strip(),
    })


def validate_auth_settings() -> None:
    """生产环境启动保护：禁止演示账号、测试绕过和默认 HMAC 密钥。"""
    if settings.environment.strip().lower() not in {"production", "prod"}:
        return
    if settings.auth_disabled:
        raise RuntimeError("生产环境禁止 AUTH_DISABLED=1")
    if settings.auth_demo_enabled:
        raise RuntimeError("生产环境禁止 AUTH_DEMO_ENABLED=true")
    if settings.auth_mode != "proxy":
        raise RuntimeError("生产环境必须使用 AUTH_MODE=proxy 接入 OIDC/SSO 网关")
    if not settings.auth_proxy_secret:
        raise RuntimeError("生产环境 AUTH_PROXY_SECRET 不能为空")
    if settings.auth_secret == "dev-only-change-me" or len(settings.auth_secret) < 32:
        raise RuntimeError("生产环境必须配置至少 32 字符的 AUTH_SECRET")


def organization_ids() -> list[str]:
    values = {str(item.get("org") or "demo") for item in team_accounts()}
    return sorted(value for value in values if value)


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
        user = _local_test_user()
        set_org(user["scope"]["org"])
        return user
    if settings.auth_mode == "proxy":
        user = _proxy_user(request)
        if user:
            set_org(user["scope"]["org"])
        return user
    token = request.cookies.get(SESSION_COOKIE)
    header = request.headers.get("Authorization", "")
    if header.lower().startswith("bearer "):
        token = header[7:].strip()
    user = decode_session_token(token)
    if user:
        set_org(user["scope"]["org"])
    return user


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
