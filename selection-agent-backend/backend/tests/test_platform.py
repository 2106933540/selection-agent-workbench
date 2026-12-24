"""平台库、Alembic、队列、调度器、审计与请求可观测性测试。"""

from __future__ import annotations

import json
from pathlib import Path

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import inspect

from app import audit, jobs, platform_db, scheduler, worker
from app.config import settings
from app.main import app
from app.observability import JsonFormatter


def test_alembic_upgrade_creates_platform_schema(tmp_path, monkeypatch):
    url = f"sqlite:///{(tmp_path / 'migration.sqlite3').as_posix()}"
    monkeypatch.setattr(settings, "platform_database_url", url)
    platform_db.reset_engine()
    cfg = Config("alembic.ini")
    command.upgrade(cfg, "head")
    tables = set(inspect(platform_db.get_engine()).get_table_names())
    assert {"audit_logs", "background_jobs", "copilot_threads", "copilot_messages", "scheduler_leases", "eval_runs", "workflows", "workflow_steps", "workflow_events", "artifacts", "evidence", "approvals", "handoffs", "reminders", "workspace_meta", "products", "materials", "tasks", "agent_runs", "feedback", "competitor_snapshots", "assistant_tasks", "case_comments", "case_policies", "imported_datasets", "local_users", "role_permissions"} <= tables
    platform_db.reset_engine()


def test_queue_claim_complete_and_retry():
    job = jobs.enqueue_job("noop", {"hello": "world"}, org_id="demo")
    duplicate = jobs.enqueue_job("noop", {}, org_id="demo", dedupe_key=None)
    assert duplicate["id"] != job["id"]
    claimed = jobs.claim_next_job("test-worker")
    assert claimed and claimed["id"] == job["id"]
    jobs.complete_job(claimed["id"], result={"ok": True})
    rows = jobs.list_jobs(org_id="demo", limit=20)
    assert next(item for item in rows if item["id"] == claimed["id"])["status"] == "succeeded"
    leftover = jobs.claim_next_job("test-worker")
    if leftover:
        jobs.complete_job(leftover["id"])

    retry = jobs.enqueue_job("noop", {}, org_id="demo", max_attempts=2)
    first = jobs.claim_next_job("test-worker")
    jobs.fail_job(first["id"], "temporary")
    row = next(item for item in jobs.list_jobs(org_id="demo", limit=20) if item["id"] == retry["id"])
    assert row["status"] == "queued" and row["attempts"] == 1 and row["last_error"] == "temporary"


def test_dedupe_key_prevents_duplicate_scheduled_jobs():
    first = jobs.enqueue_job("sla_escalation", {"org": "demo"}, org_id="demo", dedupe_key="sla:demo:test-slot")
    second = jobs.enqueue_job("sla_escalation", {"org": "demo"}, org_id="demo", dedupe_key="sla:demo:test-slot")
    assert first["id"] == second["id"]
    assert len([item for item in jobs.list_jobs(org_id="demo", limit=50) if item["dedupe_key"] == "sla:demo:test-slot"]) == 1


def test_scheduler_cycle_enqueues_per_org_and_worker_runs_sla(monkeypatch):
    monkeypatch.setattr(settings, "escalation_interval_minutes", 15)
    queued = scheduler.enqueue_sla_cycle()
    assert queued and all(item["type"] == "sla_escalation" for item in queued)
    assert any(item["org_id"] == "demo" for item in queued)
    again = scheduler.enqueue_sla_cycle()
    assert [item["id"] for item in queued] == [item["id"] for item in again]

    processed = worker.process_once("test-worker")
    assert processed is True
    rows = jobs.list_jobs(org_id="demo", limit=100)
    sla_rows = [item for item in rows if item["type"] == "sla_escalation"]
    assert any(item["status"] == "succeeded" for item in sla_rows)


def test_scheduler_enqueues_competitor_and_automation_jobs(monkeypatch):
    queued = scheduler.enqueue_competitor_cycle()
    assert queued and all(item["type"] == "competitor_monitor" for item in queued)
    assert [item["id"] for item in queued] == [item["id"] for item in scheduler.enqueue_competitor_cycle()]
    automation = scheduler.enqueue_automation_cycle()
    assert automation and all(item["type"] == "automation_cycle" for item in automation)
    assert [item["id"] for item in automation] == [item["id"] for item in scheduler.enqueue_automation_cycle()]
    assert worker.process_once("test-worker") is True
    assert worker.process_once("test-worker") is True


def test_copilot_eval_runs_as_worker_job(tmp_path):
    report_path = tmp_path / "eval-report.json"
    job = jobs.enqueue_job("copilot_eval", {"mode": "mock", "output_path": str(report_path)}, org_id="demo")
    assert worker.process_once("test-worker") is True
    row = next(item for item in jobs.list_jobs(org_id="demo", limit=50) if item["id"] == job["id"])
    assert row["status"] == "succeeded" and report_path.is_file()
    assert json.loads(report_path.read_text(encoding="utf-8"))["mode"] == "mock"
    with platform_db.session_scope() as db:
        assert db.query(platform_db.EvalRun).count() == 1


def test_jobs_api_lists_queue_and_enqueues_copilot_eval():
    client = TestClient(app)
    queued = client.post("/api/jobs/copilot-eval", json={"mode": "mock"})
    assert queued.status_code == 200 and queued.json()["job"]["type"] == "copilot_eval"
    listing = client.get("/api/jobs")
    assert listing.status_code == 200
    assert any(item["type"] == "copilot_eval" for item in listing.json()["items"])
    latest = client.get("/api/jobs/copilot-eval/latest")
    assert latest.status_code == 200 and "report" in latest.json()


def test_legacy_sqlite_workflows_and_workspace_migrate_idempotently(tmp_path):
    import sqlite3

    from app import workspace_store
    from app.legacy_migration import migrate_legacy_sqlite
    from app.workflows import store

    source = tmp_path / "legacy-workflows.sqlite3"
    conn = sqlite3.connect(source)
    conn.executescript("""
        CREATE TABLE workflows (id TEXT, type TEXT, status TEXT, title TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE workflow_steps (id INTEGER PRIMARY KEY, workflow_id TEXT, seq INTEGER, agent TEXT, status TEXT, created_at TEXT);
        CREATE TABLE products (id TEXT PRIMARY KEY, sku TEXT, name TEXT, channel TEXT, org_id TEXT, created_at TEXT, updated_at TEXT);
        CREATE TABLE workspace_meta (key TEXT PRIMARY KEY, value TEXT);
    """)
    conn.execute("INSERT INTO workflows VALUES ('legacy-wf', 'selection', 'pending_approval', '旧工作流', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')")
    conn.execute("INSERT INTO workflow_steps VALUES (7, 'legacy-wf', 1, 'SelectionAnalyst', 'done', '2026-01-01T00:00:00+00:00')")
    conn.execute("INSERT INTO products VALUES ('SKU-OLD', 'SKU-OLD', '旧商品', '', 'demo', '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')")
    conn.execute("INSERT INTO workspace_meta VALUES ('legacy_migrated', '1')")
    conn.commit(); conn.close()

    first = migrate_legacy_sqlite(source)
    assert first["status"] == "ok"
    workflow = store.get_workflow("legacy-wf")
    assert workflow and workflow["title"] == "旧工作流" and workflow["steps"][0]["id"] == 7
    assert any(item["id"] == "SKU-OLD" for item in workspace_store.read_workspace()["products"])
    second = migrate_legacy_sqlite(source)
    assert all(item["inserted"] == 0 for item in second["tables"].values())


def test_audit_api_and_request_id_middleware():
    client = TestClient(app)
    response = client.get("/api/health", headers={"X-Request-ID": "rid-trace-1"})
    assert response.headers["X-Request-ID"] == "rid-trace-1"

    audit.record_audit("test.event", org_id="demo", resource_type="test", resource_id="res-1", detail={"nested": [1, 2]})
    api = client.get("/api/audit/logs?action=test.event")
    assert api.status_code == 200
    items = api.json()["items"]
    assert items and items[0]["resource_id"] == "res-1" and items[0]["detail"]["nested"] == [1, 2]


def test_json_log_formatter_contains_request_and_structured_fields():
    import logging

    record = logging.LogRecord("app.test", logging.INFO, __file__, 1, "hello", (), None)
    record.request_id = "rid-2"
    record.action = "copilot.chat"
    payload = json.loads(JsonFormatter().format(record))
    assert payload["message"] == "hello" and payload["action"] == "copilot.chat" and payload["request_id"] == "rid-2"
