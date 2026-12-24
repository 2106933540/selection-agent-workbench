"""Case-centric workbench API for the team collaboration view."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException

from app import case_service
from app.auth import get_current_user

router = APIRouter(prefix="/api/cases", tags=["cases"])


@router.get("")
def list_cases(scope: Literal["mine", "all"] = "mine", user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return case_service.list_cases(user, scope=scope)


@router.get("/{case_id}")
def get_case(case_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    case = case_service.get_case(case_id, user)
    if not case:
        raise HTTPException(status_code=404, detail="case not found")
    return case
