"""后台任务查询 API。"""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from app.auth import require_permission
from app.config import RUNS_DIR
from app.jobs import enqueue_job, list_jobs

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


class EvalJobRequest(BaseModel):
    mode: Literal["mock", "live"] = "mock"
    output_path: str = Field(default="", max_length=300)


@router.get("")
def jobs(limit: int = 50, _user: dict = Depends(require_permission("management:read_all"))) -> dict[str, Any]:
    org_id = str((_user.get("scope") or {}).get("org") or "demo")
    items = list_jobs(org_id=org_id, limit=limit)
    return {"items": items, "total": len(items)}


@router.post("/copilot-eval")
def enqueue_copilot_eval(payload: EvalJobRequest, user: dict = Depends(require_permission("audit:read"))) -> dict[str, Any]:
    org_id = str((user.get("scope") or {}).get("org") or "demo")
    job = enqueue_job(
        "copilot_eval",
        {"mode": payload.mode, "output_path": payload.output_path or "runs/eval/copilot_report.json"},
        org_id=org_id,
    )
    return {"job": job}


@router.get("/copilot-eval/latest")
def latest_copilot_eval(_user: dict = Depends(require_permission("audit:read"))) -> dict[str, Any]:
    for name in ("copilot_report_live.json", "copilot_report.json"):
        path = RUNS_DIR / "eval" / name
        if path.is_file():
            try:
                return {"report": json.loads(path.read_text(encoding="utf-8")), "path": str(path)}
            except json.JSONDecodeError:
                continue
    return {"report": None, "path": ""}
