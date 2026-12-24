"""异步任务 worker：消费平台队列，当前支持独立 SLA 巡检与 Copilot 评测任务。"""

from __future__ import annotations

import argparse
import logging
import os
import socket
import time
import uuid
from typing import Any

from app import escalation
from app.audit import record_audit
from app.config import settings
from app.jobs import claim_next_job, complete_job, fail_job
from app.org_scope import organization

logger = logging.getLogger("app.worker")


def _run_job(job: dict[str, Any]) -> dict[str, Any]:
    job_type = job.get("type")
    payload = job.get("payload") or {}
    if job_type == "sla_escalation":
        org = str(payload.get("org") or job.get("org_id") or "demo")
        with organization(org):
            result = escalation.run_auto_escalation()
        record_audit(
            "sla.escalation",
            org_id=org,
            resource_type="sla",
            resource_id=str(job.get("id") or ""),
            detail={"created": len(result.get("created") or []), "source": "worker", "org": org},
        )
        return result
    if job_type == "automation_cycle":
        from app import automation_agent
        org = str(payload.get("org") or job.get("org_id") or "demo")
        with organization(org):
            result = automation_agent.run_automation_cycle()
        record_audit(
            "automation.run",
            org_id=org,
            resource_type="workflow",
            resource_id=str(result.get("workflow_id") or ""),
            detail={"summary": result.get("summary"), "source": "worker"},
        )
        return result
    if job_type == "competitor_monitor":
        from app import competitor_monitor
        org = str(payload.get("org") or job.get("org_id") or "demo")
        with organization(org):
            result = competitor_monitor.run_monitor(sync=True)
        record_audit(
            "competitor.monitor",
            org_id=org,
            resource_type="workflow",
            resource_id=str(result.get("workflow_id") or ""),
            detail={"alerts": len(result.get("alerts") or []), "severity": result.get("severity"), "sync": True, "source": "worker"},
        )
        return result
    if job_type == "copilot_eval":
        from app.copilot_eval import run_eval
        return run_eval(mode=str(payload.get("mode") or "mock"), output_path=payload.get("output_path"))
    if job_type == "noop":
        return {"ok": True}
    raise ValueError(f"未知任务类型：{job_type}")


def process_once(worker_id: str | None = None) -> bool:
    worker_id = worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    job = claim_next_job(worker_id)
    if not job:
        return False
    try:
        result = _run_job(job)
    except Exception as exc:
        logger.exception("任务执行失败", extra={"action": "job.run", "resource_id": job.get("id")})
        fail_job(str(job["id"]), f"{exc.__class__.__name__}: {exc}")
        return True
    complete_job(str(job["id"]), result=result if isinstance(result, dict) else {"result": result})
    logger.info("任务完成", extra={"action": "job.complete", "resource_id": job.get("id")})
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="异步任务 worker")
    parser.add_argument("--once", action="store_true", help="只处理一个任务后退出")
    parser.add_argument("--drain", action="store_true", help="处理完当前队列后退出")
    parser.add_argument("--worker-id", default="")
    args = parser.parse_args()
    worker_id = args.worker_id or f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    while True:
        try:
            processed = process_once(worker_id)
        except Exception:
            logger.exception("worker 循环异常")
            processed = False
        if args.once:
            return
        if args.drain and not processed:
            return
        if not processed:
            time.sleep(max(0.2, settings.worker_poll_seconds))


if __name__ == "__main__":
    main()
