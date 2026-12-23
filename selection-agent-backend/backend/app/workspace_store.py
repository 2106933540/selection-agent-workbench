"""运营工作区关系型存储：Product / Material / Task / AgentRun / Feedback。"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.config import RUNS_DIR
from app.org_scope import current_org
from app.workflows import store

LEGACY_STORE_PATH = RUNS_DIR / "ops_workspace.json"
DEFAULT_PRODUCT_ID = "SKU-A"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS workspace_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS products (
    id TEXT PRIMARY KEY,
    sku TEXT NOT NULL,
    name TEXT DEFAULT '',
    channel TEXT DEFAULT '',
    org_id TEXT DEFAULT 'demo',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS materials (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL,
    name TEXT NOT NULL,
    source TEXT DEFAULT '',
    state TEXT DEFAULT '待确认',
    detail TEXT DEFAULT '',
    position INTEGER DEFAULT 0,
    org_id TEXT DEFAULT 'demo',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL,
    sku TEXT DEFAULT 'SKU-A',
    title TEXT NOT NULL,
    source TEXT DEFAULT '',
    status TEXT DEFAULT '待处理',
    source_ids_json TEXT DEFAULT '[]',
    position INTEGER DEFAULT 0,
    org_id TEXT DEFAULT 'demo',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS agent_runs (
    id TEXT PRIMARY KEY,
    agent TEXT NOT NULL,
    status TEXT DEFAULT '完成',
    summary TEXT DEFAULT '',
    product_id TEXT NOT NULL,
    source_ids_json TEXT DEFAULT '[]',
    org_id TEXT DEFAULT 'demo',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS feedback (
    id TEXT PRIMARY KEY,
    product_id TEXT NOT NULL,
    kind TEXT NOT NULL,
    text TEXT NOT NULL,
    position INTEGER DEFAULT 0,
    org_id TEXT DEFAULT 'demo',
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS competitor_snapshots (
    id TEXT PRIMARY KEY,
    sku TEXT DEFAULT '',
    name TEXT DEFAULT '',
    price REAL,
    rating REAL,
    reviews_count INTEGER,
    source TEXT DEFAULT '',
    captured_at TEXT NOT NULL,
    raw_json TEXT DEFAULT '{}',
    org_id TEXT DEFAULT 'demo'
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect() -> sqlite3.Connection:
    store.WORKFLOW_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(store.WORKFLOW_DB), timeout=10)
    conn.row_factory = sqlite3.Row
    conn.executescript(_SCHEMA)
    _ensure_workspace_columns(conn)
    return conn


def _ensure_workspace_columns(conn: sqlite3.Connection) -> None:
    for table in ("products", "materials", "tasks", "agent_runs", "feedback", "competitor_snapshots"):
        columns = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})").fetchall()}
        if "org_id" not in columns:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN org_id TEXT DEFAULT 'demo'")



def _loads(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except json.JSONDecodeError:
        return fallback


def _ensure_product(conn: sqlite3.Connection, product_id: str, *, sku: str | None = None) -> None:
    product_id = product_id or DEFAULT_PRODUCT_ID
    org = current_org()
    if conn.execute("SELECT id FROM products WHERE id=? AND org_id=?", (product_id, org)).fetchone():
        return
    now = _now()
    conn.execute(
        "INSERT OR IGNORE INTO products (id,sku,name,channel,org_id,created_at,updated_at) VALUES (?,?,?,?,?,?,?)",
        (product_id, sku or product_id, "", "", org, now, now),
    )


def _migrate_legacy(conn: sqlite3.Connection) -> None:
    row = conn.execute("SELECT value FROM workspace_meta WHERE key='legacy_migrated'").fetchone()
    if row:
        return
    data: dict[str, Any] = {}
    try:
        if LEGACY_STORE_PATH.is_file():
            data = json.loads(LEGACY_STORE_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    now = _now()
    for product in data.get("products") or []:
        product_id = str(product.get("id") or product.get("product_id") or DEFAULT_PRODUCT_ID)
        _ensure_product(conn, product_id, sku=str(product.get("sku") or product_id))
    _ensure_product(conn, DEFAULT_PRODUCT_ID)
    for index, material in enumerate(data.get("materials") or []):
        product_id = str(material.get("product_id") or DEFAULT_PRODUCT_ID)
        _ensure_product(conn, product_id)
        conn.execute(
            """INSERT OR REPLACE INTO materials
               (id,product_id,name,source,state,detail,position,org_id,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?)""",
            (
                str(material.get("id") or f"mat_{index}"), product_id, str(material.get("name") or ""),
                str(material.get("source") or ""), str(material.get("state") or "待确认"),
                str(material.get("detail") or ""), index, current_org(), str(material.get("created_at") or now), now,
            ),
        )
    for index, task in enumerate(data.get("tasks") or []):
        product_id = str(task.get("product_id") or task.get("sku") or DEFAULT_PRODUCT_ID)
        _ensure_product(conn, product_id)
        conn.execute(
            """INSERT OR REPLACE INTO tasks
               (id,product_id,sku,title,source,status,source_ids_json,position,org_id,created_at,updated_at)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            (
                str(task.get("id") or f"task_{index}"), product_id, str(task.get("sku") or product_id),
                str(task.get("title") or ""), str(task.get("source") or ""), str(task.get("status") or "待处理"),
                json.dumps(task.get("source_ids") or [], ensure_ascii=False), index, current_org(),
                str(task.get("created_at") or now), now,
            ),
        )
    for run in data.get("runs") or []:
        product_id = str(run.get("product_id") or DEFAULT_PRODUCT_ID)
        _ensure_product(conn, product_id)
        conn.execute(
            """INSERT OR REPLACE INTO agent_runs
               (id,agent,status,summary,product_id,source_ids_json,org_id,created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                str(run.get("id") or f"run_{len(data.get('runs') or [])}"), str(run.get("agent") or ""),
                str(run.get("status") or "完成"), str(run.get("summary") or ""), product_id,
                json.dumps(run.get("source_ids") or [], ensure_ascii=False), current_org(),
                str(run.get("created_at") or now),
            ),
        )
    for index, item in enumerate(data.get("feedback") or []):
        conn.execute(
            """INSERT OR REPLACE INTO feedback
               (id,product_id,kind,text,position,org_id,created_at)
               VALUES (?,?,?,?,?,?,?)""",
            (
                str(item.get("id") or f"feedback_{index}"), DEFAULT_PRODUCT_ID,
                str(item.get("kind") or "商品评价"), str(item.get("text") or ""), index, current_org(),
                str(item.get("created_at") or now),
            ),
        )
    conn.execute(
        "INSERT OR REPLACE INTO workspace_meta (key,value) VALUES ('legacy_migrated', '1')"
    )


def _source_rows(materials: list[dict[str, Any]], feedback: list[dict[str, Any]]) -> list[dict[str, Any]]:
    sources = [
        {
            "id": material["id"],
            "product_id": material["product_id"],
            "label": material["source"],
            "material_name": material["name"],
        }
        for material in materials
    ]
    sources += [
        {
            "id": f"feedback:{item['id']}",
            "product_id": item["product_id"],
            "kind": "客服样本",
            "label": item["kind"],
        }
        for item in feedback
    ]
    return sources


def read_workspace() -> dict[str, Any]:
    with _connect() as conn:
        _migrate_legacy(conn)
        products = [
            dict(row) for row in conn.execute("SELECT * FROM products WHERE org_id=? ORDER BY created_at", (current_org(),)).fetchall()
        ]
        materials = [
            {
                "id": row["id"],
                "product_id": row["product_id"],
                "name": row["name"],
                "source": row["source"],
                "state": row["state"],
                "detail": row["detail"],
            }
            for row in conn.execute("SELECT * FROM materials WHERE org_id=? ORDER BY position", (current_org(),)).fetchall()
        ]
        tasks = [
            {
                "id": row["id"],
                "product_id": row["product_id"],
                "sku": row["sku"],
                "title": row["title"],
                "source": row["source"],
                "status": row["status"],
                "source_ids": _loads(row["source_ids_json"], []),
            }
            for row in conn.execute("SELECT * FROM tasks WHERE org_id=? ORDER BY position", (current_org(),)).fetchall()
        ]
        runs = [
            {
                "id": row["id"],
                "agent": row["agent"],
                "status": row["status"],
                "summary": row["summary"],
                "product_id": row["product_id"],
                "source_ids": _loads(row["source_ids_json"], []),
                "created_at": row["created_at"],
            }
            for row in conn.execute("SELECT * FROM agent_runs WHERE org_id=? ORDER BY created_at DESC LIMIT 50", (current_org(),)).fetchall()
        ]
        feedback = [
            {"id": row["id"], "product_id": row["product_id"], "kind": row["kind"], "text": row["text"]}
            for row in conn.execute("SELECT * FROM feedback WHERE org_id=? ORDER BY position", (current_org(),)).fetchall()
        ]
    return {
        "products": products,
        "sources": _source_rows(materials, feedback),
        "materials": materials,
        "tasks": tasks,
        "runs": runs,
        "feedback": feedback,
    }


def replace_materials(items: list[dict[str, Any]]) -> dict[str, Any]:
    now = _now()
    with _connect() as conn:
        _migrate_legacy(conn)
        conn.execute("DELETE FROM materials WHERE org_id=?", (current_org(),))
        materials = []
        for index, material in enumerate(items):
            product_id = str(material.get("product_id") or DEFAULT_PRODUCT_ID)
            _ensure_product(conn, product_id)
            material = {**material, "product_id": product_id}
            conn.execute(
                """INSERT INTO materials
                   (id,product_id,name,source,state,detail,position,org_id,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    material["id"], product_id, material["name"], material.get("source", ""),
                    material.get("state", "待确认"), material.get("detail", ""), index, current_org(), now, now,
                ),
            )
            materials.append(material)
        sources = _source_rows(materials, [])
    return {"items": materials, "sources": sources}


def replace_tasks(items: list[dict[str, Any]]) -> dict[str, Any]:
    now = _now()
    with _connect() as conn:
        _migrate_legacy(conn)
        conn.execute("DELETE FROM tasks WHERE org_id=?", (current_org(),))
        tasks = []
        for index, task in enumerate(items):
            product_id = str(task.get("product_id") or task.get("sku") or DEFAULT_PRODUCT_ID)
            _ensure_product(conn, product_id)
            task = {**task, "product_id": product_id, "sku": str(task.get("sku") or product_id)}
            conn.execute(
                """INSERT INTO tasks
                   (id,product_id,sku,title,source,status,source_ids_json,position,org_id,created_at,updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    task["id"], product_id, task["sku"], task["title"], task.get("source", ""),
                    task.get("status", "待处理"), json.dumps(task.get("source_ids") or [], ensure_ascii=False),
                    index, current_org(), now, now,
                ),
            )
            tasks.append(task)
        result = [
            {
                "id": task["id"],
                "product_id": task["product_id"],
                "sku": task["sku"],
                "title": task["title"],
                "source": task["source"],
                "status": task["status"],
                "source_ids": task.get("source_ids") or [],
            }
            for task in tasks
        ]
    return {"items": result}


def insert_run(record: dict[str, Any]) -> dict[str, Any]:
    with _connect() as conn:
        _migrate_legacy(conn)
        product_id = str(record.get("product_id") or DEFAULT_PRODUCT_ID)
        _ensure_product(conn, product_id)
        conn.execute(
            """INSERT OR REPLACE INTO agent_runs
               (id,agent,status,summary,product_id,source_ids_json,org_id,created_at)
               VALUES (?,?,?,?,?,?,?,?)""",
            (
                record["id"], record["agent"], record.get("status", "完成"), record["summary"], product_id,
                json.dumps(record.get("source_ids") or [], ensure_ascii=False), current_org(), record["created_at"],
            ),
        )
        conn.execute(
            """DELETE FROM agent_runs WHERE id NOT IN
               (SELECT id FROM agent_runs WHERE org_id=? ORDER BY created_at DESC LIMIT 50)""", (current_org(),)
        )
    return record


def replace_feedback(items: list[dict[str, Any]]) -> dict[str, Any]:
    now = _now()
    with _connect() as conn:
        _migrate_legacy(conn)
        conn.execute("DELETE FROM feedback WHERE org_id=?", (current_org(),))
        feedback = []
        for index, item in enumerate(items):
            conn.execute(
                """INSERT INTO feedback (id,product_id,kind,text,position,org_id,created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (
                    item["id"], DEFAULT_PRODUCT_ID, item["kind"], item["text"], index, current_org(), now,
                ),
            )
            feedback.append({**item, "product_id": DEFAULT_PRODUCT_ID})
        materials = [
            {
                "id": row["id"],
                "product_id": row["product_id"],
                "name": row["name"],
                "source": row["source"],
            }
            for row in conn.execute("SELECT * FROM materials WHERE org_id=? ORDER BY position", (current_org(),)).fetchall()
        ]
        sources = _source_rows(materials, feedback)
        feedback_count = len(feedback)
    return {"count": feedback_count, "source_count": len(sources) - len(materials)}


def append_feedback(items: list[dict[str, Any]]) -> dict[str, Any]:
    """追加/覆盖指定 ID 的客服样本，供外部 feed 同步使用。"""
    with _connect() as conn:
        _migrate_legacy(conn)
        next_position = conn.execute("SELECT COALESCE(MAX(position),-1)+1 AS pos FROM feedback WHERE org_id=?", (current_org(),)).fetchone()["pos"]
        now = _now()
        feedback = []
        for index, item in enumerate(items):
            conn.execute(
                """INSERT OR REPLACE INTO feedback (id,product_id,kind,text,position,org_id,created_at)
                   VALUES (?,?,?,?,?,?,?)""",
                (
                    str(item["id"]), DEFAULT_PRODUCT_ID, str(item.get("kind") or "商品评价"),
                    str(item["text"]), next_position + index, current_org(), now,
                ),
            )
            feedback.append({**item, "product_id": DEFAULT_PRODUCT_ID})
    return {"count": len(feedback), "items": feedback}


def replace_competitor_snapshots(items: list[dict[str, Any]]) -> dict[str, Any]:
    with _connect() as conn:
        _migrate_legacy(conn)
        conn.execute("DELETE FROM competitor_snapshots WHERE org_id=?", (current_org(),))
        now = _now()
        for item in items:
            conn.execute(
                """INSERT OR REPLACE INTO competitor_snapshots
                   (id,sku,name,price,rating,reviews_count,source,captured_at,raw_json,org_id)
                   VALUES (?,?,?,?,?,?,?,?,?,?)""",
                (
                    str(item.get("id") or f"competitor_{uuid4()}"),
                    str(item.get("sku") or ""), str(item.get("name") or ""),
                    item.get("price") if isinstance(item.get("price"), (int, float)) else None,
                    item.get("rating") if isinstance(item.get("rating"), (int, float)) else None,
                    item.get("reviews_count") if isinstance(item.get("reviews_count"), int) else None,
                    str(item.get("source") or "external"), str(item.get("captured_at") or now),
                    json.dumps(item, ensure_ascii=False), current_org(),
                ),
            )
    return {"count": len(items), "items": items}


def list_competitor_snapshots(limit: int = 100) -> list[dict[str, Any]]:
    with _connect() as conn:
        _migrate_legacy(conn)
        rows = conn.execute(
            "SELECT * FROM competitor_snapshots WHERE org_id=? ORDER BY captured_at DESC LIMIT ?",
            (current_org(), max(1, min(limit, 500))),
        ).fetchall()
    return [
        {
            "id": row["id"],
            "sku": row["sku"],
            "name": row["name"],
            "price": row["price"],
            "rating": row["rating"],
            "reviews_count": row["reviews_count"],
            "source": row["source"],
            "captured_at": row["captured_at"],
            "raw": _loads(row["raw_json"], {}),
        }
        for row in rows
    ]
