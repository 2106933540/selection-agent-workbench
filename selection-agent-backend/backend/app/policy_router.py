"""Business policy API for Case SLA and selection risk rules."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.auth import get_current_user, require_permission
from app.audit import record_audit
from app import case_policy

router = APIRouter(prefix="/api/policies", tags=["policies"])


class CasePolicyUpdate(BaseModel):
    operator_sla_hours: float = Field(ge=1, le=168)
    manager_sla_hours: float = Field(ge=1, le=168)
    listing_sla_hours: float = Field(ge=1, le=168)
    min_gross_margin: float = Field(ge=0, le=1)
    max_risk_total: float = Field(ge=0, le=100)


@router.get("/case")
def get_case_policy(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    org = str((user.get("scope") or {}).get("org") or "demo")
    return {"policy": case_policy.get_policy(org), "defaults": case_policy.DEFAULT_POLICY}


@router.put("/case")
def update_case_policy(payload: CasePolicyUpdate, user: dict[str, Any] = Depends(require_permission("config:manage"))) -> dict[str, Any]:
    org = str((user.get("scope") or {}).get("org") or "demo")
    policy = case_policy.update_policy(org, payload.model_dump(), user)
    record_audit("case.policy.update", user=user, resource_type="case_policy", resource_id=org, detail={"policy": {key: policy[key] for key in case_policy.DEFAULT_POLICY}})
    return {"policy": policy}
