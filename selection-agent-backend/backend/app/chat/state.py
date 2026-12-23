"""聊天会话状态。

与 AgentState 的差异：ChatState 不承载 LLM 消息循环，只保存本轮输入、
归一化槽位、节点产物、缺口、引用、工程 trace 与最终状态。
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.chat.schemas import ChatRequest, DevEvent, FinalStatus, RagHit, StateSnapshot, ToolCallRecord


class ChatState(BaseModel):
    messages: list[dict[str, Any]] = Field(default_factory=list)
    thread_id: str = ""
    intent: str = ""
    raw_text: str = ""
    simulate_error: bool = False
    simulate_fallback: bool = False
    memory: dict[str, Any] = Field(default_factory=dict)
    extracted_info: dict[str, Any] = Field(default_factory=dict)
    finance: dict[str, Any] = Field(default_factory=dict)
    risks: list[dict[str, Any]] = Field(default_factory=list)
    citations: list[dict[str, Any]] = Field(default_factory=list)
    missing_slots: list[str] = Field(default_factory=list)
    retry_count: int = 0
    trace_id: str = Field(default_factory=lambda: f"trace_{uuid.uuid4().hex[:12]}")
    dev_trace: dict[str, Any] = Field(default_factory=dict)
    final_status: FinalStatus = "running"

    @classmethod
    def from_request(cls, request: ChatRequest) -> "ChatState":
        thread_id = request.thread_id or f"thread_{uuid.uuid4().hex[:12]}"
        state = cls(
            thread_id=thread_id,
            raw_text=request.raw_text,
            simulate_error=request.simulate_error,
            simulate_fallback=request.simulate_fallback,
            messages=[{"role": "user", "content": request.message}],
        )
        state.dev_trace = {
            "trace_id": state.trace_id,
            "final_status": "running",
            "state_snapshots": [],
            "tool_calls": [],
            "rag_hits": [],
            "events": [],
        }
        return state

    # ------------------------------------------------------------ dev_trace
    def log_event(self, event_type: str, node: str, message: str = "") -> None:
        event = DevEvent(
            ts=datetime.now().isoformat(timespec="milliseconds"),
            type=event_type,
            node=node,
            message=message,
        )
        self.dev_trace.setdefault("events", []).append(event.model_dump())

    def log_tool(self, record: ToolCallRecord) -> None:
        self.dev_trace.setdefault("tool_calls", []).append(record.model_dump())

    def log_snapshot(self, node: str, summary: dict[str, Any], duration_ms: int) -> None:
        snapshot = StateSnapshot(node=node, state=summary, duration_ms=duration_ms)
        self.dev_trace.setdefault("state_snapshots", []).append(snapshot.model_dump())

    def log_rag(self, hit: RagHit) -> None:
        self.dev_trace.setdefault("rag_hits", []).append(hit.model_dump())

    def finalize(self, status: FinalStatus) -> None:
        self.final_status = status
        self.dev_trace["final_status"] = status

    # ---------------------------------------------------------------- 消息
    def add_message(self, role: str, content: str) -> None:
        self.messages.append({"role": role, "content": content})

    def snapshot_summary(self) -> dict[str, Any]:
        slots = self.extracted_info or {}
        return {
            "thread_id": self.thread_id,
            "intent": self.intent,
            "slots": {
                "category": slots.get("category"),
                "price": slots.get("price"),
                "cost": slots.get("cost"),
                "return_rate": slots.get("return_rate"),
            },
            "missing_slots": self.missing_slots,
            "citations": len(self.citations),
            "retry_count": self.retry_count,
            "final_status": self.final_status,
        }
