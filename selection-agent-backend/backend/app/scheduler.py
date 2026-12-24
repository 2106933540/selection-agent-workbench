"""独立 SLA 调度器。

每个周期把各组织的 SLA 巡检任务放入队列；真正的扫描由 app.worker 异步执行。
多实例部署通过 scheduler_leases 表避免多个调度循环并发入队。
"""

from __future__ import annotations

import argparse
import os
import socket
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select

from app.auth import organization_ids
from app.config import settings
from app.jobs import enqueue_job
from app.platform_db import SchedulerLease, session_scope
from app.workflows import store as workflow_store


def _now() -> datetime:
    return datetime.now(timezone.utc)


def acquire_lease(name: str, owner: str, ttl_seconds: int = 120) -> bool:
    now = _now()
    with session_scope() as db:
        row = db.get(SchedulerLease, name)
        if row is None:
            db.add(SchedulerLease(name=name, owner=owner, expires_at=now + timedelta(seconds=ttl_seconds), updated_at=now))
            return True
        expires = row.expires_at
        if expires.tzinfo is None:
            expires = expires.replace(tzinfo=timezone.utc)
        if row.owner == owner or expires <= now:
            row.owner = owner
            row.expires_at = now + timedelta(seconds=ttl_seconds)
            row.updated_at = now
            return True
        return False


def enqueue_sla_cycle(now: datetime | None = None) -> list[dict[str, Any]]:
    now = now or _now()
    interval = max(1, settings.escalation_interval_minutes)
    slot = int(now.timestamp() // (interval * 60))
    orgs = sorted(set(workflow_store.list_organizations()) | set(organization_ids())) or ["demo"]
    jobs = []
    for org in orgs:
        jobs.append(enqueue_job(
            "sla_escalation",
            {"org": org, "slot": slot},
            org_id=org,
            dedupe_key=f"sla:{org}:{slot}",
        ))
    return jobs


def enqueue_competitor_cycle(now: datetime | None = None) -> list[dict[str, Any]]:
    if not settings.competitor_monitor_enabled:
        return []
    now = now or _now()
    interval = max(5, settings.competitor_monitor_interval_minutes)
    slot = int(now.timestamp() // (interval * 60))
    orgs = sorted(set(workflow_store.list_organizations()) | set(organization_ids())) or ["demo"]
    jobs = []
    for org in orgs:
        jobs.append(enqueue_job(
            "competitor_monitor",
            {"org": org, "slot": slot},
            org_id=org,
            dedupe_key=f"competitor:{org}:{slot}",
        ))
    return jobs


def enqueue_automation_cycle(now: datetime | None = None) -> list[dict[str, Any]]:
    if not settings.automation_enabled:
        return []
    now = now or _now()
    interval = max(5, settings.automation_interval_minutes)
    slot = int(now.timestamp() // (interval * 60))
    orgs = sorted(set(workflow_store.list_organizations()) | set(organization_ids())) or ["demo"]
    jobs = []
    for org in orgs:
        jobs.append(enqueue_job(
            "automation_cycle",
            {"org": org, "slot": slot},
            org_id=org,
            dedupe_key=f"automation:{org}:{slot}",
        ))
    return jobs


def run_forever(*, once: bool = False, max_cycles: int | None = None) -> None:
    owner = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
    cycles = 0
    while True:
        try:
            if acquire_lease("sla_scheduler", owner, ttl_seconds=max(60, settings.escalation_interval_minutes * 60)):
                enqueue_sla_cycle()
                enqueue_competitor_cycle()
                enqueue_automation_cycle()
                cycles += 1
        except Exception:
            import logging
            logging.getLogger("app.scheduler").exception("SLA 调度失败")
        if once or (max_cycles and cycles >= max_cycles):
            return
        time.sleep(max(1, settings.escalation_interval_minutes) * 60)


def main() -> None:
    parser = argparse.ArgumentParser(description="独立 SLA 调度器")
    parser.add_argument("--once", action="store_true", help="只入队一轮后退出")
    parser.add_argument("--cycles", type=int, default=None, help="最多运行多少个周期")
    args = parser.parse_args()
    run_forever(once=args.once, max_cycles=args.cycles)


if __name__ == "__main__":
    main()
