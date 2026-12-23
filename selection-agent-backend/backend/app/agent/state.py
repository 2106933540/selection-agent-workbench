"""AgentState：一次会话的完整状态，落盘 JSON 即可回放每一步。"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field

from app.llm.base import ChatMessage


class TraceEvent(BaseModel):
    """工具调用轨迹，前端右栏与 runs/ 回放的唯一数据源。"""

    event_id: str
    seq: int
    type: str  # route | tool_start | tool_end | llm_call | fallback | final
    tool_name: str = ""
    arguments: dict[str, Any] = Field(default_factory=dict)
    ok: bool | None = None
    summary: str = ""
    error: str | None = None
    error_type: str | None = None
    fallback_used: bool = False
    duration_ms: int = 0
    timestamp: str = ""


class AgentState(BaseModel):
    session_id: str = Field(default_factory=lambda: f"sess_{uuid.uuid4().hex[:12]}")
    pack_id: str = "apparel"
    # 改参数重算会派生新会话：parent_session_id 指向被继承的那一轮，旧报告因此原样留存可回放
    parent_session_id: str = ""
    created_at: str = Field(default_factory=lambda: datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    status: str = "running"  # running | done | failed | degraded
    route: str = ""  # retrieval | tool | hybrid | chitchat
    route_label: str = ""
    route_reason: str = ""
    file_names: list[str] = Field(default_factory=list)
    file_types: dict[str, str] = Field(default_factory=dict)
    data_source: str = "file"  # file | database | mixed
    db_datasets: list[str] = Field(default_factory=list)
    source_warnings: list[str] = Field(default_factory=list)
    raw_text: str = ""  # 用户直接粘贴的资料正文，供 parse_materials(source=inline) 使用
    simulate_error: bool = False  # 演示：首次工具输出不完整，触发校验失败与错误回灌
    simulate_error_used: bool = False
    messages: list[dict[str, Any]] = Field(default_factory=list)
    trace: list[TraceEvent] = Field(default_factory=list)
    artifacts: dict[str, Any] = Field(default_factory=dict)
    usage: dict[str, Any] = Field(default_factory=dict)
    # 本轮改参数重算解析到的变更（字段、渠道、作用范围），供前端展示「按假设值重算」
    param_change: dict[str, Any] = Field(default_factory=dict)
    final_answer: str = ""
    error: str | None = None

    def append_message(self, msg: ChatMessage) -> None:
        self.messages.append(msg.model_dump())

    def add_trace(self, event: TraceEvent) -> None:
        self.trace.append(event)
