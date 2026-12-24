"""Case-centric workbench API for the team collaboration view."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import case_collab, case_service
from app.audit import record_audit
from app.auth import get_current_user, require_permission
from app.workflows import store

router = APIRouter(prefix="/api/cases", tags=["cases"])


@router.get("")
def list_cases(scope: Literal["mine", "all"] = "mine", user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return case_service.list_cases(user, scope=scope)


@router.get("/mentionable-users")
def mentionable_users(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"users": case_collab.mentionable_users(user)}


class CaseCommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=2000)


class CaseNudge(BaseModel):
    message: str = Field(default="", max_length=500)
    urgent: bool = False


@router.post("/{case_id}/nudge")
def nudge_case(case_id: str, payload: CaseNudge, user: dict[str, Any] = Depends(require_permission("task:remind"))) -> dict[str, Any]:
    case = case_service.get_case(case_id, user)
    if not case:
        raise HTTPException(status_code=404, detail="case not found")
    next_role = str(case.get("next_role") or "")
    if not next_role or case.get("status") != "open":
        raise HTTPException(status_code=409, detail="案件当前没有可催办的下一步")
    if next_role == user.get("role"):
        raise HTTPException(status_code=409, detail="当前案件由你负责，无需催办自己")
    urgent = payload.urgent or bool(case.get("overdue"))
    if urgent and "task:urge" not in set(user.get("permissions") or []):
        raise HTTPException(status_code=403, detail="当前角色不能发送紧急催办")
    target_user = ""
    if next_role == "listing" and case.get("handoff"):
        target_user = str(case["handoff"].get("assignee") or "")
    message = payload.message.strip() or f"请尽快处理：{case.get('next_action')}（Case {case_id}）"
    reminder = store.create_reminder(
        case_id, message, target_role=next_role, target_user=target_user,
        level="urgent" if urgent else "attention", created_by=str(user.get("name") or user.get("username") or "manager"),
        due_at=str(case.get("due_at") or ""), source="case_nudge",
    )
    record_audit("case.nudge", user=user, resource_type="case", resource_id=case_id, detail={"reminder_id": reminder.get("id"), "target_role": next_role, "level": reminder.get("level"), "urgent": urgent})
    return {"reminder": reminder, "case_id": case_id}


@router.get("/{case_id}/comments")
def list_comments(case_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not store.get_workflow(case_id):
        raise HTTPException(status_code=404, detail="case not found")
    org = str((user.get("scope") or {}).get("org") or "demo")
    return {"comments": case_collab.list_comments(org, case_id)}


@router.post("/{case_id}/comments")
def create_comment(case_id: str, payload: CaseCommentCreate, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    if not store.get_workflow(case_id):
        raise HTTPException(status_code=404, detail="case not found")
    body = payload.body.strip()
    if not body:
        raise HTTPException(status_code=422, detail="评论不能为空")
    try:
        comment = case_collab.create_comment(case_id, body, user)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"comment": comment}


@router.get("/{case_id}")
def get_case(case_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    case = case_service.get_case(case_id, user)
    if not case:
        raise HTTPException(status_code=404, detail="case not found")
    return case
