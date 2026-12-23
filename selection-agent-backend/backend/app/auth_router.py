"""本地演示登录入口。生产环境替换为 SSO/OIDC 后，登录接口由身份网关接管。"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel, Field

from app import auth
from app.config import settings

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


@router.post("/login")
def login(payload: LoginRequest, response: Response) -> dict:
    user = auth.authenticate(payload.username, payload.password)
    if not user:
        raise HTTPException(status_code=401, detail="账号或密码不正确")
    token = auth.create_session_token(user)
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
def logout(response: Response) -> dict:
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(auth.get_current_user)) -> dict:
    return {"user": user, "auth_disabled": settings.auth_disabled}


@router.get("/demo-accounts")
def demo_accounts() -> dict:
    if not settings.auth_demo_enabled:
        return {"accounts": []}
    return {
        "accounts": [
            {
                "username": item["username"],
                "password": item["password"],
                "name": item["name"],
                "role": item["role"],
                "role_label": auth.ROLE_LABELS.get(item["role"], item["role"]),
            }
            for item in auth.DEMO_USERS
        ]
    }
