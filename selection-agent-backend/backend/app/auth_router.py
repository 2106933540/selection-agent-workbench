"""本地演示登录入口。生产环境替换为 SSO/OIDC 后，登录接口由身份网关接管。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app import auth
from app.audit import record_audit
from app.config import settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)
    role: str | None = Field(default=None, max_length=20)


@router.post("/login")
def login(payload: LoginRequest, response: Response) -> dict:
    if settings.auth_mode != "local":
        raise HTTPException(status_code=403, detail="当前为 SSO 网关模式，请通过身份网关登录")
    user = auth.authenticate(payload.username, payload.password)
    if not user:
        raise HTTPException(status_code=401, detail="账号或密码不正确")
    if payload.role and payload.role != user.get("role"):
        record_audit(
            "auth.login.role_mismatch",
            user=user,
            resource_type="session",
            resource_id=user.get("id", ""),
            detail={"selected_role": payload.role, "actual_role": user.get("role")},
        )
        raise HTTPException(status_code=403, detail="所选身份与账号不匹配，请选择该账号对应的岗位")
    token = auth.create_session_token(user)
    record_audit("auth.login", user=user, resource_type="session", resource_id=user.get("id", ""), detail={"role": user.get("role"), "mode": settings.auth_mode})
    response.set_cookie(
        key=auth.SESSION_COOKIE,
        value=token,
        max_age=auth.TOKEN_TTL_SECONDS,
        httponly=True,
        samesite="lax",
        secure=False,
        path="/",
    )
    return {"user": user}


@router.post("/logout")
def logout(response: Response, user: dict | None = Depends(auth.get_optional_user)) -> dict:
    if user:
        record_audit("auth.logout", user=user, resource_type="session", resource_id=user.get("id", ""))
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    if settings.auth_mode == "proxy":
        return {"ok": True, "logout_url": settings.auth_proxy_logout_url}
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(auth.get_current_user)) -> dict:
    return {"user": user, "auth_disabled": settings.auth_disabled}


@router.get("/demo-accounts")
def demo_accounts() -> dict:
    if settings.auth_mode != "local" or not settings.auth_demo_enabled:
        return {"accounts": []}
    return {
        "accounts": [
            {
                "username": item["username"],
                "password": item.get("password", ""),
                "name": item["name"],
                "role": item["role"],
                "role_label": auth.ROLE_LABELS.get(item["role"], item["role"]),
                "permissions": sorted(auth.ROLE_PERMISSIONS.get(item["role"], frozenset())),
                "org": item.get("org", "demo"),
            }
            for item in auth.team_accounts() if item.get("source") != "local"
        ]
    }


@router.get("/config")
def auth_config() -> dict:
    return {
        "mode": settings.auth_mode,
        "environment": settings.environment,
        "demo_enabled": settings.auth_demo_enabled and settings.auth_mode == "local",
        "login_url": settings.auth_proxy_login_url if settings.auth_mode == "proxy" else "",
        "logout_url": settings.auth_proxy_logout_url if settings.auth_mode == "proxy" else "",
    }
