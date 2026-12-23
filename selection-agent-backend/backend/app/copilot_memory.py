"""Copilot 服务端对话记忆。

浏览器 localStorage 只负责当前设备的展示；服务端按 user_id + org_id 保存 thread 与消息，
后续请求优先使用服务端历史。工具动作只记录为“建议/已展示”，不在这里自动执行。
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from app.config import RUNS_DIR

MEMORY_DB = RUNS_DIR / "copilot.sqlite3"


def _connect() -> sqlite3.Connection:
    MEMORY_DB.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(MEMORY_DB, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS copilot_threads (
            id TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            org_id TEXT NOT NULL,
            domain TEXT NOT NULL,
            title TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS copilot_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            thread_id TEXT NOT NULL,
            role TEXT NOT NULL,
            text TEXT NOT NULL,
            actions_json TEXT NOT NULL DEFAULT '[]',
            tool_events_json TEXT NOT NULL DEFAULT '[]',
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_copilot_messages_thread
            ON copilot_messages (thread_id, id);
        """
    )
    return conn


def _owner(user: dict[str, Any]) -> tuple[str, str]:
    return str(user.get("id") or ""), str((user.get("scope") or {}).get("org") or "demo")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def ensure_thread(thread_id: str, user: dict[str, Any], domain: str, title: str = "") -> None:
    """创建或校验 thread 归属；跨用户/组织复用同一 thread_id 时失败关闭。"""
    user_id, org_id = _owner(user)
    if not user_id:
        raise PermissionError("缺少登录用户")
    conn = _connect()
    try:
        row = conn.execute("SELECT user_id, org_id FROM copilot_threads WHERE id=?", (thread_id,)).fetchone()
        if row and (row["user_id"] != user_id or row["org_id"] != org_id):
            raise PermissionError("不能访问其他用户或组织的对话")
        if row is None:
            now = _now()
            conn.execute(
                "INSERT INTO copilot_threads (id, user_id, org_id, domain, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (thread_id, user_id, org_id, domain, title[:120], now, now),
            )
            conn.commit()
    finally:
        conn.close()


def recent_messages(thread_id: str, user: dict[str, Any], limit: int = 10) -> list[dict[str, str]]:
    user_id, org_id = _owner(user)
    conn = _connect()
    try:
        row = conn.execute("SELECT user_id, org_id FROM copilot_threads WHERE id=?", (thread_id,)).fetchone()
        if row is None:
            return []
        if row["user_id"] != user_id or row["org_id"] != org_id:
            raise PermissionError("不能读取其他用户或组织的对话")
        rows = conn.execute(
            "SELECT role, text FROM copilot_messages WHERE thread_id=? ORDER BY id DESC LIMIT ?",
            (thread_id, max(1, limit)),
        ).fetchall()
        return [{"role": item["role"], "text": item["text"]} for item in reversed(rows)]
    finally:
        conn.close()


def thread_messages(thread_id: str, user: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
    user_id, org_id = _owner(user)
    conn = _connect()
    try:
        row = conn.execute("SELECT user_id, org_id FROM copilot_threads WHERE id=?", (thread_id,)).fetchone()
        if row is None:
            raise LookupError("对话不存在")
        if row["user_id"] != user_id or row["org_id"] != org_id:
            raise PermissionError("不能读取其他用户或组织的对话")
        rows = conn.execute(
            "SELECT role, text, actions_json, tool_events_json, created_at FROM copilot_messages WHERE thread_id=? ORDER BY id DESC LIMIT ?",
            (thread_id, max(1, limit)),
        ).fetchall()
        result = []
        for item in reversed(rows):
            try:
                actions = json.loads(item["actions_json"] or "[]")
            except json.JSONDecodeError:
                actions = []
            try:
                tools = json.loads(item["tool_events_json"] or "[]")
            except json.JSONDecodeError:
                tools = []
            result.append({
                "role": item["role"],
                "text": item["text"],
                "actions": actions,
                "tool_events": tools,
                "created_at": item["created_at"],
            })
        return result
    finally:
        conn.close()


def append_turn(
    thread_id: str,
    user: dict[str, Any],
    *,
    domain: str,
    user_text: str,
    answer: str,
    actions: list[dict[str, Any]],
    tool_events: list[dict[str, Any]],
) -> None:
    user_id, org_id = _owner(user)
    conn = _connect()
    try:
        row = conn.execute("SELECT user_id, org_id FROM copilot_threads WHERE id=?", (thread_id,)).fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO copilot_threads (id, user_id, org_id, domain, title, created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
                (thread_id, user_id, org_id, domain, user_text[:120], _now(), _now()),
            )
        elif row["user_id"] != user_id or row["org_id"] != org_id:
            raise PermissionError("不能写入其他用户或组织的对话")
        now = _now()
        conn.execute(
            "INSERT INTO copilot_messages (thread_id, role, text, actions_json, tool_events_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (thread_id, "user", user_text[:4000], "[]", "[]", now),
        )
        conn.execute(
            "INSERT INTO copilot_messages (thread_id, role, text, actions_json, tool_events_json, created_at) VALUES (?, ?, ?, ?, ?, ?)",
            (thread_id, "agent", answer[:8000], json.dumps(actions, ensure_ascii=False, default=str), json.dumps(tool_events, ensure_ascii=False, default=str), now),
        )
        conn.execute("UPDATE copilot_threads SET updated_at=?, domain=? WHERE id=?", (now, domain, thread_id))
        conn.commit()
    finally:
        conn.close()
