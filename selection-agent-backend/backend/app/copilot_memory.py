"""Copilot 服务端对话记忆（平台库，SQLite/PostgreSQL 通用）。

浏览器 localStorage 只负责当前设备的展示；服务端按 user_id + org_id 保存 thread 与消息，
后续请求优先使用服务端历史。工具动作只记录为“建议/已展示”，不在这里自动执行。
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import delete, func, select

from app.platform_db import CopilotMessage, CopilotThread, session_scope


def _owner(user: dict[str, Any]) -> tuple[str, str]:
    return str(user.get("id") or ""), str((user.get("scope") or {}).get("org") or "demo")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def ensure_thread(thread_id: str, user: dict[str, Any], domain: str, title: str = "") -> None:
    """创建或校验 thread 归属；跨用户/组织复用同一 thread_id 时失败关闭。"""
    user_id, org_id = _owner(user)
    if not user_id:
        raise PermissionError("缺少登录用户")
    with session_scope() as db:
        row = db.get(CopilotThread, thread_id)
        if row and (row.user_id != user_id or row.org_id != org_id):
            raise PermissionError("不能访问其他用户或组织的对话")
        if row is None:
            now = _now()
            db.add(CopilotThread(
                id=thread_id,
                user_id=user_id,
                org_id=org_id,
                domain=domain,
                title=title[:120],
                created_at=now,
                updated_at=now,
            ))


def recent_messages(thread_id: str, user: dict[str, Any], limit: int = 10) -> list[dict[str, str]]:
    user_id, org_id = _owner(user)
    with session_scope() as db:
        thread = db.get(CopilotThread, thread_id)
        if thread is None:
            return []
        if thread.user_id != user_id or thread.org_id != org_id:
            raise PermissionError("不能读取其他用户或组织的对话")
        rows = db.execute(
            select(CopilotMessage)
            .where(CopilotMessage.thread_id == thread_id)
            .order_by(CopilotMessage.id.desc())
            .limit(max(1, limit))
        ).scalars().all()
        return [{"role": item.role, "text": item.text} for item in reversed(rows)]


def thread_messages(thread_id: str, user: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
    user_id, org_id = _owner(user)
    with session_scope() as db:
        thread = db.get(CopilotThread, thread_id)
        if thread is None:
            raise LookupError("对话不存在")
        if thread.user_id != user_id or thread.org_id != org_id:
            raise PermissionError("不能读取其他用户或组织的对话")
        rows = db.execute(
            select(CopilotMessage)
            .where(CopilotMessage.thread_id == thread_id)
            .order_by(CopilotMessage.id.desc())
            .limit(max(1, limit))
        ).scalars().all()
        result = []
        for item in reversed(rows):
            try:
                actions = json.loads(item.actions_json or "[]")
            except json.JSONDecodeError:
                actions = []
            try:
                tools = json.loads(item.tool_events_json or "[]")
            except json.JSONDecodeError:
                tools = []
            result.append({
                "role": item.role,
                "text": item.text,
                "actions": actions,
                "tool_events": tools,
                "created_at": item.created_at.isoformat() if item.created_at else "",
            })
        return result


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
    with session_scope() as db:
        thread = db.get(CopilotThread, thread_id)
        if thread is None:
            now = _now()
            thread = CopilotThread(
                id=thread_id,
                user_id=user_id,
                org_id=org_id,
                domain=domain,
                title=user_text[:120],
                created_at=now,
                updated_at=now,
            )
            db.add(thread)
        elif thread.user_id != user_id or thread.org_id != org_id:
            raise PermissionError("不能写入其他用户或组织的对话")
        now = _now()
        db.add(CopilotMessage(
            thread_id=thread_id,
            role="user",
            text=user_text[:4000],
            actions_json="[]",
            tool_events_json="[]",
            created_at=now,
        ))
        db.add(CopilotMessage(
            thread_id=thread_id,
            role="agent",
            text=answer[:8000],
            actions_json=json.dumps(actions, ensure_ascii=False, default=str),
            tool_events_json=json.dumps(tool_events, ensure_ascii=False, default=str),
            created_at=now,
        ))
        thread.updated_at = now
        thread.domain = domain


def list_threads(user: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
    user_id, org_id = _owner(user)
    with session_scope() as db:
        threads = db.execute(
            select(CopilotThread)
            .where(CopilotThread.user_id == user_id, CopilotThread.org_id == org_id)
            .order_by(CopilotThread.updated_at.desc(), CopilotThread.id.desc())
            .limit(max(1, min(limit, 200)))
        ).scalars().all()
        result = []
        for thread in threads:
            count = db.scalar(select(func.count()).select_from(CopilotMessage).where(CopilotMessage.thread_id == thread.id)) or 0
            last = db.execute(
                select(CopilotMessage)
                .where(CopilotMessage.thread_id == thread.id)
                .order_by(CopilotMessage.id.desc())
                .limit(1)
            ).scalar_one_or_none()
            result.append({
                "id": thread.id,
                "domain": thread.domain,
                "title": thread.title,
                "updated_at": thread.updated_at.isoformat() if thread.updated_at else "",
                "created_at": thread.created_at.isoformat() if thread.created_at else "",
                "message_count": int(count),
                "last_message": (last.text[:200] if last else ""),
            })
        return result


def rename_thread(thread_id: str, user: dict[str, Any], title: str) -> dict[str, Any]:
    user_id, org_id = _owner(user)
    with session_scope() as db:
        thread = db.get(CopilotThread, thread_id)
        if thread is None:
            raise LookupError("对话不存在")
        if thread.user_id != user_id or thread.org_id != org_id:
            raise PermissionError("不能修改其他用户或组织的对话")
        thread.title = title.strip()[:120] or thread.title
        thread.updated_at = _now()
        return {
            "id": thread.id,
            "domain": thread.domain,
            "title": thread.title,
            "updated_at": thread.updated_at.isoformat() if thread.updated_at else "",
        }


def delete_thread(thread_id: str, user: dict[str, Any]) -> None:
    user_id, org_id = _owner(user)
    with session_scope() as db:
        thread = db.get(CopilotThread, thread_id)
        if thread is None:
            raise LookupError("对话不存在")
        if thread.user_id != user_id or thread.org_id != org_id:
            raise PermissionError("不能删除其他用户或组织的对话")
        db.execute(delete(CopilotMessage).where(CopilotMessage.thread_id == thread_id))
        db.delete(thread)
