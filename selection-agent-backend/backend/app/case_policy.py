"""Organization-level Case SLA and selection risk rules."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from app.platform_db import CasePolicy, session_scope

DEFAULT_POLICY: dict[str, Any] = {
    "operator_sla_hours": 12.0,
    "manager_sla_hours": 24.0,
    "listing_sla_hours": 24.0,
    "min_gross_margin": 0.30,
    "max_risk_total": 3.0,
}


def _as_dict(row: CasePolicy) -> dict[str, Any]:
    return {
        "org_id": row.org_id,
        "operator_sla_hours": float(row.operator_sla_hours),
        "manager_sla_hours": float(row.manager_sla_hours),
        "listing_sla_hours": float(row.listing_sla_hours),
        "min_gross_margin": float(row.min_gross_margin),
        "max_risk_total": float(row.max_risk_total),
        "updated_by": row.updated_by or "",
        "updated_at": row.updated_at.isoformat() if isinstance(row.updated_at, datetime) else str(row.updated_at or ""),
    }


def get_policy(org: str) -> dict[str, Any]:
    with session_scope() as db:
        row = db.get(CasePolicy, org)
        if not row:
            return {**DEFAULT_POLICY, "org_id": org, "updated_by": "", "updated_at": ""}
        return _as_dict(row)


def update_policy(org: str, values: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    with session_scope() as db:
        row = db.get(CasePolicy, org)
        if not row:
            row = CasePolicy(org_id=org)
        for key in DEFAULT_POLICY:
            if key in values and values[key] is not None:
                setattr(row, key, float(values[key]))
        row.updated_by = str(user.get("name") or user.get("username") or "")
        row.updated_at = datetime.now(timezone.utc)
        db.add(row)
        db.commit()
        db.refresh(row)
        return _as_dict(row)


def policy_checks(metrics: dict[str, Any], policy: dict[str, Any]) -> list[dict[str, Any]]:
    margin = metrics.get("gross_margin_rate")
    risk = metrics.get("risk_total")
    margin_known = isinstance(margin, (int, float))
    risk_known = isinstance(risk, (int, float))
    return [
        {
            "key": "gross_margin", "label": "预估毛利率",
            "actual": margin if margin_known else None,
            "expected": f"≥ {float(policy['min_gross_margin']) * 100:.1f}%",
            "passed": bool(margin >= float(policy["min_gross_margin"])) if margin_known else None,
        },
        {
            "key": "risk_total", "label": "风险项",
            "actual": risk if risk_known else None,
            "expected": f"≤ {float(policy['max_risk_total']):g}",
            "passed": bool(risk <= float(policy["max_risk_total"])) if risk_known else None,
        },
    ]


def policy_status(checks: list[dict[str, Any]]) -> str:
    if any(item.get("passed") is False for item in checks):
        return "fail"
    if checks and all(item.get("passed") is True for item in checks):
        return "pass"
    return "unknown"


def approval_requires_exception(workflow: dict[str, Any] | None, policy: dict[str, Any]) -> bool:
    if not workflow or workflow.get("type") != "selection":
        return False
    metrics = ((workflow.get("result") or {}).get("metrics") or {})
    return policy_status(policy_checks(metrics, policy)) == "fail"
