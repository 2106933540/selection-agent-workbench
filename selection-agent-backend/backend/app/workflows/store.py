"""统一 Workflow / Step / Event / Artifact / Evidence / Approval 存储（SQLite）。

表之间用 workflow_id 关联；payload 以 JSON 保存，便于 MCP/Agent 调试和回放。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.config import RUNS_DIR, settings
from app.org_scope import current_org

WORKFLOW_DB = RUNS_DIR / "workflows.sqlite3"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS workflows (
    id TEXT PRIMARY KEY,
    type TEXT NOT NULL,
    status TEXT NOT NULL,
    current_step TEXT DEFAULT '',
    title TEXT NOT NULL,
    product_id TEXT DEFAULT 'SKU-A',
    sku TEXT DEFAULT '',
    channel TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    context_json TEXT DEFAULT '{}',
    result_json TEXT DEFAULT '{}',
    usage_json TEXT DEFAULT '{}',
    error TEXT DEFAULT '',
    paused_from TEXT DEFAULT '',
    manual_owner TEXT DEFAULT '',
    control_reason TEXT DEFAULT '',
    created_by TEXT DEFAULT '',
    owner_role TEXT DEFAULT '',
    org_id TEXT DEFAULT 'demo'
);
CREATE TABLE IF NOT EXISTS workflow_steps (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    agent TEXT NOT NULL,
    status TEXT NOT NULL,
    duration_ms REAL DEFAULT 0,
    summary TEXT DEFAULT '',
    source TEXT DEFAULT '',
    usage_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS workflow_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    workflow_id TEXT NOT NULL,
    seq INTEGER NOT NULL,
    event_type TEXT NOT NULL,
    agent TEXT DEFAULT '',
    payload_json TEXT DEFAULT '{}',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS artifacts (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    version INTEGER DEFAULT 1,
    payload_json TEXT NOT NULL,
    evidence_ids_json TEXT DEFAULT '[]',
    created_by TEXT DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS evidence (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    source_type TEXT NOT NULL,
    source_id TEXT DEFAULT '',
    snippet TEXT DEFAULT '',
    location TEXT DEFAULT '',
    captured_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS approvals (
    id TEXT PRIMARY KEY,
    workflow_id TEXT NOT NULL,
    artifact_id TEXT DEFAULT '',
    artifact_type TEXT DEFAULT '',
    title TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    requested_by TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    decided_at TEXT DEFAULT '',
    decided_by TEXT DEFAULT '',
    comment TEXT DEFAULT '',
    diff_json TEXT DEFAULT '{}'
);
CREATE TABLE IF NOT EXISTS handoffs (
    id TEXT PRIMARY KEY,
    selection_workflow_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    from_role TEXT NOT NULL DEFAULT 'operator',
    to_role TEXT NOT NULL DEFAULT 'listing',
    created_by TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    accepted_by TEXT DEFAULT '',
    accepted_at TEXT DEFAULT '',
    listing_workflow_id TEXT DEFAULT '',
    priority TEXT DEFAULT 'normal',
    due_at TEXT DEFAULT '',
    assignee TEXT DEFAULT '',
    assigned_by TEXT DEFAULT '',
    assigned_at TEXT DEFAULT '',
    payload_json TEXT DEFAULT '{}'
);
CREATE INDEX IF NOT EXISTS idx_handoffs_workflow ON handoffs(selection_workflow_id, status);
CREATE INDEX IF NOT EXISTS idx_handoffs_role ON handoffs(to_role, status);
CREATE TABLE IF NOT EXISTS reminders (
    id TEXT PRIMARY KEY,
    workflow_id TEXT DEFAULT '',
    target_role TEXT NOT NULL DEFAULT '',
    target_user TEXT DEFAULT '',
    level TEXT NOT NULL DEFAULT 'info',
    message TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_by TEXT DEFAULT '',
    created_at TEXT NOT NULL,
    due_at TEXT DEFAULT '',
    source TEXT DEFAULT '',
    dedupe_key TEXT DEFAULT '',
    org_id TEXT DEFAULT 'demo',
    resolved_at TEXT DEFAULT ''
);
CREATE INDEX IF NOT EXISTS idx_reminders_status ON reminders(status, target_role);
CREATE INDEX IF NOT EXISTS idx_reminders_workflow ON reminders(workflow_id);
CREATE INDEX IF NOT EXISTS idx_steps_workflow ON workflow_steps(workflow_id, seq);
CREATE INDEX IF NOT EXISTS idx_events_workflow ON workflow_events(workflow_id, seq);
CREATE INDEX IF NOT EXISTS idx_artifacts_workflow ON artifacts(workflow_id);
CREATE INDEX IF NOT EXISTS idx_evidence_workflow ON evidence(workflow_id);
CREATE INDEX IF NOT EXISTS idx_approvals_workflow ON approvals(workflow_id, status);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    WORKFLOW_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(WORKFLOW_DB), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    _ensure_columns(conn)
    _ensure_handoff_columns(conn)
    _ensure_reminder_columns(conn)
    return conn


def _ensure_columns(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(workflows)").fetchall()}
    for name, ddl in {
        "paused_from": "ALTER TABLE workflows ADD COLUMN paused_from TEXT DEFAULT ''",
        "manual_owner": "ALTER TABLE workflows ADD COLUMN manual_owner TEXT DEFAULT ''",
        "control_reason": "ALTER TABLE workflows ADD COLUMN control_reason TEXT DEFAULT ''",
        "created_by": "ALTER TABLE workflows ADD COLUMN created_by TEXT DEFAULT ''",
        "owner_role": "ALTER TABLE workflows ADD COLUMN owner_role TEXT DEFAULT ''",
        "org_id": "ALTER TABLE workflows ADD COLUMN org_id TEXT DEFAULT 'demo'",
    }.items():
        if name not in columns:
            try:
                conn.execute(ddl)
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise


def _ensure_handoff_columns(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(handoffs)").fetchall()}
    for name, ddl in {
        "assignee": "ALTER TABLE handoffs ADD COLUMN assignee TEXT DEFAULT ''",
        "assigned_by": "ALTER TABLE handoffs ADD COLUMN assigned_by TEXT DEFAULT ''",
        "assigned_at": "ALTER TABLE handoffs ADD COLUMN assigned_at TEXT DEFAULT ''",
    }.items():
        if name not in columns:
            try:
                conn.execute(ddl)
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise



def _ensure_reminder_columns(conn: sqlite3.Connection) -> None:
    columns = {row["name"] for row in conn.execute("PRAGMA table_info(reminders)").fetchall()}
    for name, ddl in {
        "source": "ALTER TABLE reminders ADD COLUMN source TEXT DEFAULT ''",
        "dedupe_key": "ALTER TABLE reminders ADD COLUMN dedupe_key TEXT DEFAULT ''",
        "org_id": "ALTER TABLE reminders ADD COLUMN org_id TEXT DEFAULT 'demo'",
    }.items():
        if name not in columns:
            try:
                conn.execute(ddl)
            except sqlite3.OperationalError as exc:
                if "duplicate column" not in str(exc).lower():
                    raise



def _json(value: Any) -> str:
    return json.dumps(value if value is not None else {}, ensure_ascii=False, default=str)


def _loads(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def create_workflow(
    workflow_id: str,
    workflow_type: str,
    title: str,
    status: str = "running",
    sku: str = "",
    channel: str = "",
    product_id: str = "SKU-A",
    current_step: str = "",
    context: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    usage: dict[str, Any] | None = None,
    created_by: str = "",
    owner_role: str = "",
    org_id: str = "",
) -> str:
    now = _now()
    org = (org_id or current_org()).strip() or "demo"
    with _connect() as conn:
        exists = conn.execute("SELECT id, org_id FROM workflows WHERE id = ?", (workflow_id,)).fetchone()
        if exists and str(exists["org_id"] or "demo") != org:
            raise ValueError("workflow id belongs to another organization")
        if exists:
            conn.execute(
                """UPDATE workflows SET type=?, status=?, current_step=?, title=?, sku=?, channel=?,
                   product_id=?, context_json=COALESCE(?, context_json), result_json=COALESCE(?, result_json),
                   usage_json=COALESCE(?, usage_json), created_by=CASE WHEN ?='' THEN created_by ELSE ? END,
                   owner_role=CASE WHEN ?='' THEN owner_role ELSE ? END, org_id=?, updated_at=? WHERE id=?""",
                (
                    workflow_type, status, current_step, title, sku, channel, product_id,
                    _json(context) if context is not None else None,
                    _json(result) if result is not None else None,
                    _json(usage) if usage is not None else None,
                    created_by, created_by, owner_role, owner_role, org,
                    now, workflow_id,
                ),
            )
        else:
            conn.execute(
                """INSERT INTO workflows
                   (id,type,status,current_step,title,product_id,sku,channel,created_at,updated_at,context_json,result_json,usage_json,created_by,owner_role,org_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    workflow_id, workflow_type, status, current_step, title, product_id, sku, channel, now, now,
                    _json(context), _json(result), _json(usage), created_by, owner_role, org,
                ),
            )
    return workflow_id


def update_workflow(
    workflow_id: str,
    *,
    status: str | None = None,
    current_step: str | None = None,
    result: dict[str, Any] | None = None,
    context: dict[str, Any] | None = None,
    usage: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    fields: list[str] = []
    values: list[Any] = []
    for column, value in (
        ("status", status),
        ("current_step", current_step),
        ("result_json", _json(result) if result is not None else None),
        ("context_json", _json(context) if context is not None else None),
        ("usage_json", _json(usage) if usage is not None else None),
        ("error", error),
    ):
        if value is not None:
            fields.append(f"{column}=?")
            values.append(value)
    if not fields:
        return
    fields.append("updated_at=?")
    values.append(_now())
    values.append(workflow_id)
    with _connect() as conn:
        conn.execute(f"UPDATE workflows SET {', '.join(fields)} WHERE id=?", values)


def add_step(
    workflow_id: str,
    agent: str,
    status: str,
    duration_ms: float = 0,
    summary: str = "",
    source: str = "",
    usage: dict[str, Any] | None = None,
) -> None:
    with _connect() as conn:
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq),0)+1 AS seq FROM workflow_steps WHERE workflow_id=?",
            (workflow_id,),
        ).fetchone()["seq"]
        conn.execute(
            """INSERT INTO workflow_steps
               (workflow_id,seq,agent,status,duration_ms,summary,source,usage_json,created_at)
               VALUES (?,?,?,?,?,?,?,?,?)""",
            (workflow_id, seq, agent, status, duration_ms, summary, source, _json(usage), _now()),
        )


def add_event(workflow_id: str, event_type: str, agent: str = "", payload: dict[str, Any] | None = None) -> None:
    with _connect() as conn:
        seq = conn.execute(
            "SELECT COALESCE(MAX(seq),0)+1 AS seq FROM workflow_events WHERE workflow_id=?",
            (workflow_id,),
        ).fetchone()["seq"]
        conn.execute(
            """INSERT INTO workflow_events (workflow_id,seq,event_type,agent,payload_json,created_at)
               VALUES (?,?,?,?,?,?)""",
            (workflow_id, seq, event_type, agent, _json(payload), _now()),
        )


def add_artifact(
    workflow_id: str,
    artifact_type: str,
    payload: dict[str, Any],
    *,
    version: int | None = None,
    evidence_ids: list[str] | None = None,
    created_by: str = "",
    artifact_id: str | None = None,
) -> str:
    artifact_id = artifact_id or f"art_{uuid4().hex[:12]}"
    with _connect() as conn:
        if version is None:
            row = conn.execute(
                "SELECT COALESCE(MAX(version),0)+1 AS version FROM artifacts WHERE workflow_id=? AND artifact_type=?",
                (workflow_id, artifact_type),
            ).fetchone()
            version = int(row["version"])
        conn.execute(
            """INSERT INTO artifacts
               (id,workflow_id,artifact_type,version,payload_json,evidence_ids_json,created_by,created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (artifact_id, workflow_id, artifact_type, version, _json(payload), _json(evidence_ids or []), created_by, _now()),
        )
    return artifact_id


def add_evidence(
    workflow_id: str,
    source_type: str,
    source_id: str = "",
    snippet: str = "",
    location: str = "",
    *,
    captured_at: str | None = None,
    evidence_id: str | None = None,
) -> str:
    evidence_id = evidence_id or f"ev_{uuid4().hex[:12]}"
    with _connect() as conn:
        conn.execute(
            """INSERT INTO evidence
               (id,workflow_id,source_type,source_id,snippet,location,captured_at)
               VALUES (?,?,?,?,?,?,?)""",
            (evidence_id, workflow_id, source_type, source_id, snippet, location, captured_at or _now()),
        )
    return evidence_id


def create_approval(
    workflow_id: str,
    title: str,
    *,
    artifact_id: str = "",
    artifact_type: str = "",
    diff: dict[str, Any] | None = None,
    requested_by: str = "system",
) -> str:
    approval_id = f"apr_{uuid4().hex[:12]}"
    with _connect() as conn:
        conn.execute(
            """INSERT INTO approvals
               (id,workflow_id,artifact_id,artifact_type,title,status,requested_by,created_at,diff_json)
               VALUES (?,?,?,?,?,'pending',?,?,?)""",
            (approval_id, workflow_id, artifact_id, artifact_type, title, requested_by, _now(), _json(diff)),
        )
    return approval_id


def list_approvals(status: str | None = None) -> list[dict[str, Any]]:
    query = """SELECT a.*, w.type AS workflow_type, w.sku, w.channel, w.title AS workflow_title,
                      w.owner_role, w.created_by, w.context_json
               FROM approvals a JOIN workflows w ON w.id = a.workflow_id"""
    params: list[Any] = []
    clauses: list[str] = ["w.org_id = ?"]
    params.append(current_org())
    if status:
        clauses.append("a.status = ?")
        params.append(status)
    query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY a.created_at DESC"
    with _connect() as conn:
        rows = conn.execute(query, params).fetchall()
    result = []
    for row in rows:
        item = dict(row)
        item["diff"] = _loads(item.pop("diff_json", "{}"), {})
        context = _loads(item.pop("context_json", "{}"), {})
        item["operator_confirmed"] = bool(context.get("operator_confirmed"))
        if (status in (None, "pending")) and item.get("workflow_type") == "selection" and not settings.auth_disabled and not item["operator_confirmed"]:
            continue
        result.append(item)
    return result


def decide_approval(approval_id: str, decision: str, decided_by: str = "human", comment: str = "") -> dict[str, Any]:
    if decision not in {"approved", "rejected"}:
        raise ValueError("decision must be approved or rejected")
    with _connect() as conn:
        row = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
        if not row:
            raise KeyError(approval_id)
        approval_workflow = conn.execute("SELECT org_id FROM workflows WHERE id=?", (row["workflow_id"],)).fetchone()
        if not approval_workflow or str(approval_workflow["org_id"] or "demo") != current_org():
            raise KeyError(approval_id)
        if decision == "approved" and not settings.auth_disabled:
            workflow = conn.execute("SELECT type, context_json FROM workflows WHERE id=?", (row["workflow_id"],)).fetchone()
            if workflow and workflow["type"] == "selection" and not _loads(workflow["context_json"], {}).get("operator_confirmed"):
                raise ValueError("运营尚未确认选品结论，当前不能由主决策审批")
        conn.execute(
            "UPDATE approvals SET status=?, decided_at=?, decided_by=?, comment=? WHERE id=?",
            (decision, _now(), decided_by, comment, approval_id),
        )
        _recompute_workflow_status(conn, row["workflow_id"])
        updated = conn.execute("SELECT * FROM approvals WHERE id=?", (approval_id,)).fetchone()
    item = dict(updated)
    item["diff"] = _loads(item.pop("diff_json", "{}"), {})
    return item


def _recompute_workflow_status(conn: sqlite3.Connection, workflow_id: str) -> None:
    rows = conn.execute("SELECT status FROM approvals WHERE workflow_id=?", (workflow_id,)).fetchall()
    statuses = [row["status"] for row in rows]
    if not statuses:
        return
    current = conn.execute("SELECT status FROM workflows WHERE id=?", (workflow_id,)).fetchone()
    if current and current["status"] in {"paused", "manual_takeover"}:
        return
    if "rejected" in statuses:
        status = "rejected"
    elif all(item == "approved" for item in statuses):
        status = "approved"
    else:
        status = "pending_approval"
    conn.execute("UPDATE workflows SET status=?, updated_at=? WHERE id=?", (status, _now(), workflow_id))


def get_workflow(workflow_id: str) -> dict[str, Any] | None:
    with _connect() as conn:
        workflow = conn.execute("SELECT * FROM workflows WHERE id=? AND org_id=?", (workflow_id, current_org())).fetchone()
        if not workflow:
            return None
        steps = conn.execute(
            "SELECT * FROM workflow_steps WHERE workflow_id=? ORDER BY seq", (workflow_id,)
        ).fetchall()
        events = conn.execute(
            "SELECT * FROM workflow_events WHERE workflow_id=? ORDER BY seq", (workflow_id,)
        ).fetchall()
        artifacts = conn.execute(
            "SELECT * FROM artifacts WHERE workflow_id=? ORDER BY created_at", (workflow_id,)
        ).fetchall()
        evidence = conn.execute(
            "SELECT * FROM evidence WHERE workflow_id=? ORDER BY captured_at", (workflow_id,)
        ).fetchall()
        approvals = conn.execute(
            "SELECT * FROM approvals WHERE workflow_id=? ORDER BY created_at", (workflow_id,)
        ).fetchall()
    item = dict(workflow)
    item["context"] = _loads(item.pop("context_json", "{}"), {})
    item["result"] = _loads(item.pop("result_json", "{}"), {})
    item["usage"] = _loads(item.pop("usage_json", "{}"), {})
    item["steps"] = [
        {**dict(row), "usage": _loads(row["usage_json"], {})}
        for row in steps
    ]
    for step in item["steps"]:
        step.pop("usage_json", None)
    item["events"] = [
        {**dict(row), "payload": _loads(row["payload_json"], {})}
        for row in events
    ]
    for event in item["events"]:
        event.pop("payload_json", None)
    item["artifacts"] = [
        {
            **dict(row),
            "payload": _loads(row["payload_json"], {}),
            "evidence_ids": _loads(row["evidence_ids_json"], []),
        }
        for row in artifacts
    ]
    for artifact in item["artifacts"]:
        artifact.pop("payload_json", None)
        artifact.pop("evidence_ids_json", None)
    item["evidence"] = [dict(row) for row in evidence]
    item["approvals"] = [
        {**dict(row), "diff": _loads(row["diff_json"], {})}
        for row in approvals
    ]
    for approval in item["approvals"]:
        approval.pop("diff_json", None)
    return item


def list_workflows(workflow_type: str | None = None, limit: int = 30, created_by: str | None = None, owner_role: str | None = None) -> list[dict[str, Any]]:
    query = "SELECT * FROM workflows"
    params: list[Any] = []
    clauses: list[str] = []
    if workflow_type:
        clauses.append("type = ?")
        params.append(workflow_type)
    if created_by:
        clauses.append("created_by = ?")
        params.append(created_by)
    if owner_role:
        clauses.append("owner_role = ?")
        params.append(owner_role)
    clauses.append("org_id = ?")
    params.append(current_org())
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(max(1, min(limit, 100)))
    with _connect() as conn:
        rows = conn.execute(query, params).fetchall()
    results = []
    for row in rows:
        item = dict(row)
        item["context"] = _loads(item.pop("context_json", "{}"), {})
        result = _loads(item.pop("result_json", "{}"), {})
        item["result"] = {
            "sku": result.get("sku", ""),
            "product_name": result.get("product_name", ""),
            "channel": result.get("channel", ""),
            "plan_readiness": (result.get("plan") or {}).get("readiness_score"),
            "compliance_status": (result.get("compliance") or {}).get("status"),
            "metrics": result.get("metrics") or {},
            "pack_id": result.get("pack_id") or item.get("context", {}).get("pack_id", "apparel"),
            "selection_session_id": item.get("context", {}).get("session_id", ""),
        }
        item["usage"] = _loads(item.pop("usage_json", "{}"), {})
        results.append(item)
    return results


def create_reminder(
    workflow_id: str,
    message: str,
    *,
    target_role: str = "",
    target_user: str = "",
    level: str = "info",
    created_by: str = "manager",
    due_at: str = "",
    source: str = "",
    dedupe_key: str = "",
    org_id: str = "",
) -> dict[str, Any]:
    reminder_id = f"rem_{uuid4().hex[:12]}"
    org = (org_id or current_org()).strip() or "demo"
    with _connect() as conn:
        if dedupe_key:
            existing = conn.execute(
                "SELECT * FROM reminders WHERE dedupe_key=? ORDER BY created_at DESC LIMIT 1",
                (dedupe_key,),
            ).fetchone()
            if existing:
                return dict(existing)
        conn.execute(
            """INSERT INTO reminders
               (id,workflow_id,target_role,target_user,level,message,status,created_by,created_at,due_at,source,dedupe_key,org_id)
               VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (reminder_id, workflow_id, target_role, target_user, level, message, "open", created_by, _now(), due_at, source, dedupe_key, org),
        )
        if workflow_id:
            seq = conn.execute(
                "SELECT COALESCE(MAX(seq),0)+1 AS seq FROM workflow_events WHERE workflow_id=?",
                (workflow_id,),
            ).fetchone()["seq"]
            conn.execute(
                "INSERT INTO workflow_events (workflow_id,seq,event_type,agent,payload_json,created_at) VALUES (?,?,?,?,?,?)",
                (workflow_id, seq, "reminder", "management", _json({
                    "reminder_id": reminder_id, "level": level, "message": message,
                    "target_role": target_role, "target_user": target_user, "created_by": created_by,
                }), _now()),
            )
        row = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
    return dict(row)


def list_reminders(status: str | None = None, target_role: str | None = None, limit: int = 100, target_user: str | None = None, include_unassigned: bool = False) -> list[dict[str, Any]]:
    query = "SELECT * FROM reminders"
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("status = ?")
        params.append(status)
    if target_role:
        clauses.append("target_role = ?")
        params.append(target_role)
    if target_user:
        if include_unassigned:
            clauses.append("(target_user = ? OR target_user = '')")
            params.append(target_user)
        else:
            clauses.append("target_user = ?")
            params.append(target_user)
    clauses.append("org_id = ?")
    params.append(current_org())
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY created_at DESC LIMIT ?"
    params.append(max(1, min(limit, 200)))
    with _connect() as conn:
        rows = conn.execute(query, params).fetchall()
    return [dict(row) for row in rows]


def ack_reminder(reminder_id: str, actor: str = "") -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
        if not row:
            raise KeyError(reminder_id)
        conn.execute(
            "UPDATE reminders SET status='acknowledged', resolved_at=? WHERE id=?",
            (_now(), reminder_id),
        )
        updated = conn.execute("SELECT * FROM reminders WHERE id=?", (reminder_id,)).fetchone()
    return dict(updated)


def _handoff_row(row: sqlite3.Row) -> dict[str, Any]:
    item = dict(row)
    item["payload"] = _loads(item.pop("payload_json", "{}"), {})
    return item


def confirm_selection(workflow_id: str, actor: str) -> dict[str, Any]:
    workflow = get_workflow(workflow_id)
    if not workflow:
        raise KeyError(workflow_id)
    if workflow.get("type") != "selection":
        raise ValueError("workflow is not a selection workflow")
    context = dict(workflow.get("context") or {})
    context["operator_confirmed"] = True
    context["operator_confirmed_by"] = actor
    update_workflow(workflow_id, context=context, current_step="human_approval")
    add_event(workflow_id, "operator_confirmed", "operator", {"actor": actor})
    return get_workflow(workflow_id) or {}


def create_handoff_for_selection(selection_workflow_id: str, actor: str = "system") -> dict[str, Any]:
    """Manager-approved selection creates a listing handoff; idempotent per selection workflow."""
    workflow = get_workflow(selection_workflow_id)
    if not workflow:
        raise KeyError(selection_workflow_id)
    if workflow.get("type") != "selection":
        raise ValueError("workflow is not a selection workflow")
    if workflow.get("status") != "approved":
        raise ValueError("selection workflow is not approved")
    with _connect() as conn:
        existing = conn.execute(
            "SELECT * FROM handoffs WHERE selection_workflow_id=? AND status<>'cancelled' ORDER BY created_at DESC LIMIT 1",
            (selection_workflow_id,),
        ).fetchone()
        if existing:
            return _handoff_row(existing)
        result = workflow.get("result") or {}
        context = workflow.get("context") or {}
        handoff_id = f"ho_{uuid4().hex[:12]}"
        payload = {
            "selection_workflow_id": selection_workflow_id,
            "selection_session_id": context.get("session_id", ""),
            "sku": workflow.get("sku", ""),
            "pack_id": context.get("pack_id", "apparel"),
            "decision": result.get("status", workflow.get("status", "")),
            "requested_action": "prepare_listing",
        }
        now = _now()
        conn.execute(
            """INSERT INTO handoffs
               (id,selection_workflow_id,status,from_role,to_role,created_by,created_at,payload_json)
               VALUES (?,?,?,?,?,?,?,?)""",
            (handoff_id, selection_workflow_id, "pending", "manager", "listing", actor, now, _json(payload)),
        )
        row = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
    return _handoff_row(row)


def list_handoffs(status: str | None = None, to_role: str | None = None, limit: int = 100, selection_created_by: str | None = None, assignee: str | None = None, include_unassigned: bool = False) -> list[dict[str, Any]]:
    query = """SELECT h.*, w.title AS selection_title, w.sku AS workflow_sku,
                      w.channel AS workflow_channel, w.context_json AS selection_context_json,
                      w.result_json AS selection_result_json
               FROM handoffs h JOIN workflows w ON w.id = h.selection_workflow_id"""
    clauses: list[str] = []
    params: list[Any] = []
    if status:
        clauses.append("h.status = ?")
        params.append(status)
    if to_role:
        clauses.append("h.to_role = ?")
        params.append(to_role)
    if selection_created_by:
        clauses.append("w.created_by = ?")
        params.append(selection_created_by)
    clauses.append("w.org_id = ?")
    params.append(current_org())
    if assignee:
        if include_unassigned:
            clauses.append("(h.assignee = ? OR h.assignee = '')")
            params.append(assignee)
        else:
            clauses.append("h.assignee = ?")
            params.append(assignee)
    if clauses:
        query += " WHERE " + " AND ".join(clauses)
    query += " ORDER BY h.created_at DESC LIMIT ?"
    params.append(max(1, min(limit, 200)))
    with _connect() as conn:
        rows = conn.execute(query, params).fetchall()
    result = []
    for row in rows:
        item = _handoff_row(row)
        item["selection"] = {
            "title": item.pop("selection_title", ""),
            "sku": item.pop("workflow_sku", ""),
            "channel": item.pop("workflow_channel", ""),
            "context": _loads(item.pop("selection_context_json", "{}"), {}),
            "result": _loads(item.pop("selection_result_json", "{}"), {}),
        }
        result.append(item)
    return result


def get_handoff(handoff_id: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
    return _handoff_row(row) if row else None


def accept_handoff(handoff_id: str, actor: str, assignee: str = "") -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
        if not row:
            raise KeyError(handoff_id)
        if row["status"] in {"completed", "cancelled"}:
            raise ValueError(f"handoff already {row['status']}")
        if row["status"] == "pending":
            conn.execute(
                "UPDATE handoffs SET status='accepted', accepted_by=?, accepted_at=?, assignee=CASE WHEN IFNULL(assignee,'')='' THEN ? ELSE assignee END WHERE id=?",
                (actor, _now(), assignee, handoff_id),
            )
        updated = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
    return _handoff_row(updated)


def update_handoff(handoff_id: str, *, priority: str | None = None, due_at: str | None = None) -> dict[str, Any]:
    fields: list[str] = []
    values: list[Any] = []
    if priority is not None:
        fields.append("priority=?")
        values.append(priority)
    if due_at is not None:
        fields.append("due_at=?")
        values.append(due_at)
    with _connect() as conn:
        row = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
        if not row:
            raise KeyError(handoff_id)
        if fields:
            values.append(handoff_id)
            conn.execute(f"UPDATE handoffs SET {', '.join(fields)} WHERE id=?", values)
        updated = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
    return _handoff_row(updated)


def reassign_handoff(handoff_id: str, assignee: str, assigned_by: str = "") -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
        if not row:
            raise KeyError(handoff_id)
        if row["status"] in {"completed", "cancelled"}:
            raise ValueError(f"handoff already {row['status']}")
        conn.execute(
            """UPDATE handoffs
               SET assignee=?, assigned_by=?, assigned_at=?, status='pending',
                   accepted_by='', accepted_at=''
               WHERE id=?""",
            (assignee, assigned_by, _now(), handoff_id),
        )
        updated = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
    return _handoff_row(updated)


def complete_handoff(handoff_id: str, listing_workflow_id: str) -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
        if not row:
            raise KeyError(handoff_id)
        conn.execute(
            "UPDATE handoffs SET status='completed', listing_workflow_id=?, accepted_at=COALESCE(NULLIF(accepted_at,''), ?) WHERE id=?",
            (listing_workflow_id, _now(), handoff_id),
        )
        updated = conn.execute("SELECT * FROM handoffs WHERE id=?", (handoff_id,)).fetchone()
    return _handoff_row(updated)


def list_organizations() -> list[str]:
    """后台巡检需要跨组织遍历；普通请求仍只读写当前组织。"""
    with _connect() as conn:
        return [row["org_id"] for row in conn.execute("SELECT DISTINCT org_id FROM workflows ORDER BY org_id").fetchall() if row["org_id"]]


def previous_listing_result(sku: str, channel: str, exclude_workflow_id: str) -> dict[str, Any] | None:
    with _connect() as conn:
        row = conn.execute(
            """SELECT result_json FROM workflows
               WHERE type='listing' AND sku=? AND channel=? AND id<>?
               ORDER BY created_at DESC LIMIT 1""",
            (sku, channel, exclude_workflow_id),
        ).fetchone()
    return _loads(row["result_json"], {}) if row else None


def pause_workflow(workflow_id: str, actor: str = "human", reason: str = "") -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT status FROM workflows WHERE id=?", (workflow_id,)).fetchone()
        if not row:
            raise KeyError(workflow_id)
        status = row["status"]
        if status == "paused":
            return get_workflow(workflow_id) or {}
        if status not in {"running", "pending_approval"}:
            raise ValueError(f"当前状态 {status} 不支持暂停")
        conn.execute(
            "UPDATE workflows SET status='paused', paused_from=?, control_reason=?, updated_at=? WHERE id=?",
            (status, reason[:500], _now(), workflow_id),
        )
    return get_workflow(workflow_id) or {}


def resume_workflow(workflow_id: str, actor: str = "human", reason: str = "") -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT status, paused_from FROM workflows WHERE id=?", (workflow_id,)).fetchone()
        if not row:
            raise KeyError(workflow_id)
        if row["status"] != "paused":
            raise ValueError(f"当前状态 {row['status']} 不支持恢复")
        previous = row["paused_from"] or "pending_approval"
        conn.execute(
            "UPDATE workflows SET status=?, paused_from='', control_reason=?, updated_at=? WHERE id=?",
            (previous, reason[:500], _now(), workflow_id),
        )
        if previous == "pending_approval":
            _recompute_workflow_status(conn, workflow_id)
    return get_workflow(workflow_id) or {}


def manual_takeover(workflow_id: str, owner: str = "human", reason: str = "") -> dict[str, Any]:
    with _connect() as conn:
        row = conn.execute("SELECT status FROM workflows WHERE id=?", (workflow_id,)).fetchone()
        if not row:
            raise KeyError(workflow_id)
        status = row["status"]
        if status == "manual_takeover":
            return get_workflow(workflow_id) or {}
        if status not in {"running", "paused", "pending_approval"}:
            raise ValueError(f"当前状态 {status} 不支持人工接管")
        conn.execute(
            """UPDATE workflows SET status='manual_takeover', manual_owner=?, paused_from=?,
               control_reason=?, updated_at=? WHERE id=?""",
            (owner[:80], status, reason[:500], _now(), workflow_id),
        )
    return get_workflow(workflow_id) or {}
