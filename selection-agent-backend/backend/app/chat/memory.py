"""thread 级多轮记忆：保存 messages 与关键槽位。

存储位置：backend/runs/threads/{thread_id}.json
- 单文件原子写入（先写临时文件再替换）；
- thread_id 做字符白名单清洗，避免路径穿越；
- 只保存工程可回放数据，不保存模型思维链。
"""

from __future__ import annotations

import json
import re
import threading
from datetime import datetime
from pathlib import Path

from pydantic import BaseModel, Field

from app.config import RUNS_DIR

THREAD_DIR = RUNS_DIR / "threads"
_SAFE_ID = re.compile(r"[^A-Za-z0-9_-]")
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


class ThreadMemory(BaseModel):
    thread_id: str
    slots: dict = Field(default_factory=dict)
    messages: list[dict] = Field(default_factory=list)
    updated_at: str = ""
    # 该 thread 已把多 SKU 资料转交给 Agent 主循环时，记下 Agent 会话 ID，
    # 后续追问直接基于那份报告解读，不再回落到单品槽位模型。
    agent_session_id: str = ""


class ThreadStore:
    def __init__(self, root: Path | None = None) -> None:
        self.root = root or THREAD_DIR

    @staticmethod
    def _safe_id(thread_id: str) -> str:
        cleaned = _SAFE_ID.sub("_", thread_id)[:64]
        return cleaned or "anonymous"

    def _path(self, thread_id: str) -> Path:
        return self.root / f"{self._safe_id(thread_id)}.json"

    @staticmethod
    def _lock(thread_id: str) -> threading.Lock:
        with _LOCKS_GUARD:
            return _LOCKS.setdefault(thread_id, threading.Lock())

    def load(self, thread_id: str) -> ThreadMemory | None:
        path = self._path(thread_id)
        if not path.is_file():
            return None
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
            payload.setdefault("thread_id", thread_id)
            return ThreadMemory.model_validate(payload)
        except (json.JSONDecodeError, ValueError):
            return None

    def save(self, memory: ThreadMemory) -> None:
        memory.updated_at = datetime.now().isoformat(timespec="seconds")
        self.root.mkdir(parents=True, exist_ok=True)
        path = self._path(memory.thread_id)
        with self._lock(memory.thread_id):
            tmp = path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps(memory.model_dump(), ensure_ascii=False, indent=2, default=str),
                encoding="utf-8",
            )
            tmp.replace(path)
