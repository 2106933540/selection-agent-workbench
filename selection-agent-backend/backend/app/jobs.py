"""数据库支撑的轻量异步任务队列（SQLite 演示可用，PostgreSQL 直接复用）。"""

from __future__ import annotations

import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.platform_db import BackgroundJob, session_scope


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime | None) -> str:
    return value.isoformat() if value else ""


def job_to_dict(job: BackgroundJob) -> dict[str, Any]:
    try:
        payload = json.loads(job.payload_json or "{}")
    except json.JSONDecodeError:
        payload = {}
    return {
        "id": job.id,
        "org_id": job.org_id,
        "type": job.job_type,
        "payload": payload,
        "dedupe_key": job.dedupe_key,
        "status": job.status,
        "attempts": job.attempts,
        "max_attempts": job.max_attempts,
        "available_at": _iso(job.available_at),
        "locked_at": _iso(job.locked_at),
        "locked_by": job.locked_by,
        "last_error": job.last_error,
        "created_at": _iso(job.created_at),
        "updated_at": _iso(job.updated_at),
        "finished_at": _iso(job.finished_at),
    }


def enqueue_job(
    job_type: str,
    payload: dict[str, Any] | None = None,
    *,
    org_id: str = "demo",
    dedupe_key: str | None = None,
    max_attempts: int = 3,
    available_at: datetime | None = None,
) -> dict[str, Any]:
    """入队；相同 dedupe_key 返回已有任务，不重复创建。"""
    now = _now()
    try:
        with session_scope() as db:
            if dedupe_key:
                existing = db.execute(select(BackgroundJob).where(BackgroundJob.dedupe_key == dedupe_key)).scalar_one_or_none()
                if existing:
                    return job_to_dict(existing)
            job = BackgroundJob(
                id=uuid.uuid4().hex[:24],
                org_id=org_id,
                job_type=job_type,
                payload_json=json.dumps(payload or {}, ensure_ascii=False, default=str),
                dedupe_key=dedupe_key,
                status="queued",
                attempts=0,
                max_attempts=max(1, max_attempts),
                available_at=available_at or now,
                created_at=now,
                updated_at=now,
            )
            db.add(job)
            db.flush()
            return job_to_dict(job)
    except IntegrityError:
        with session_scope() as db:
            existing = db.execute(select(BackgroundJob).where(BackgroundJob.dedupe_key == dedupe_key)).scalar_one_or_none()
            if existing:
                return job_to_dict(existing)
        raise


def claim_next_job(worker_id: str, *, now: datetime | None = None) -> dict[str, Any] | None:
    """原子领取一个 queued 任务；用条件更新避免两个 worker 同时拿到同一任务。"""
    now = now or _now()
    for _ in range(5):
        with session_scope() as db:
            candidate = db.execute(
                select(BackgroundJob)
                .where(BackgroundJob.status == "queued", BackgroundJob.available_at <= now)
                .order_by(BackgroundJob.available_at.asc(), BackgroundJob.created_at.asc())
                .limit(1)
            ).scalar_one_or_none()
            if not candidate:
                return None
            result = db.execute(
                update(BackgroundJob)
                .where(BackgroundJob.id == candidate.id, BackgroundJob.status == "queued")
                .values(status="running", locked_by=worker_id, locked_at=now, attempts=BackgroundJob.attempts + 1, updated_at=now)
            )
            if result.rowcount == 1:
                db.flush()
                # 先提交，再给 worker 使用
                db.commit()
                claimed = db.get(BackgroundJob, candidate.id)
                return job_to_dict(claimed) if claimed else None
    return None


def complete_job(job_id: str, *, result: dict[str, Any] | None = None) -> None:
    now = _now()
    with session_scope() as db:
        job = db.get(BackgroundJob, job_id)
        if not job:
            return
        job.status = "succeeded"
        job.finished_at = now
        job.updated_at = now
        job.last_error = ""
        if result is not None:
            job.payload_json = json.dumps({"input": json.loads(job.payload_json or "{}"), "result": result}, ensure_ascii=False, default=str)


def fail_job(job_id: str, error: str) -> None:
    now = _now()
    with session_scope() as db:
        job = db.get(BackgroundJob, job_id)
        if not job:
            return
        job.last_error = error[:4000]
        if job.attempts >= job.max_attempts:
            job.status = "failed"
            job.finished_at = now
        else:
            job.status = "queued"
            job.locked_by = ""
            job.locked_at = None
            job.available_at = now + timedelta(seconds=30 * max(1, job.attempts))
        job.updated_at = now


def list_jobs(org_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    with session_scope() as db:
        stmt = select(BackgroundJob).order_by(BackgroundJob.created_at.desc()).limit(max(1, min(limit, 200)))
        if org_id:
            stmt = stmt.where(BackgroundJob.org_id == org_id)
        return [job_to_dict(item) for item in db.execute(stmt).scalars().all()]
