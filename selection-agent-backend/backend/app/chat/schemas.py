"""聊天模式第二阶段的请求、槽位、中间结果与工程事件模型。

设计原则：
- 只做工程可验证的结构，不保存模型思维链；
- 槽位缺失时宁可追问，也不让财务节点产出伪精确结论；
- 输出全部可 JSON 序列化，直接用于 SSE 与 dev_trace。
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

Intent = Literal["selection_analysis", "followup_param_change", "provide_material"]
FinalStatus = Literal["running", "success", "partial", "fallback"]
ValidationState = Literal["passed", "failed", "partial"]


class ChatRequest(BaseModel):
    thread_id: str | None = Field(default=None, description="会话标识；传入则读取该 thread 的槽位与消息")
    message: str = Field(min_length=1, max_length=4000, description="用户口语输入")
    raw_text: str = Field(default="", max_length=20000, description="可选，粘贴的零散资料")
    simulate_error: bool = Field(default=False, description="演示：首次工具输出缺字段，触发校验失败与重试")
    simulate_fallback: bool = Field(default=False, description="演示：连续两次校验失败，走 fallback")


class SlotSet(BaseModel):
    """口语归一化后的关键槽位。退货率用百分数：5 表示 5%。"""

    category: str | None = None
    price: float | None = None
    cost: float | None = None
    return_rate: float | None = None
    bad_keywords: list[str] = Field(default_factory=list)
    evidence: dict[str, str] = Field(default_factory=dict)

    def missing(self) -> list[str]:
        missing: list[str] = []
        if not self.category:
            missing.append("品类")
        if self.price is None:
            missing.append("售价")
        if self.cost is None:
            missing.append("成本")
        if self.return_rate is None:
            missing.append("退货率")
        return missing


class ExtractedProfile(BaseModel):
    """extract_node 的工具输出 schema，缺字段会触发 Pydantic 校验失败。"""

    sku: str
    category: str
    price_band: str
    price: float = Field(gt=0)
    cost: float = Field(gt=0)
    return_rate: float = Field(ge=0, le=100)
    bad_keywords: list[str] = Field(default_factory=list)
    missing_or_conflict: str = ""


class FinanceResult(BaseModel):
    price: float
    cost: float
    return_rate: float
    gross_margin_rate: float
    net_profit_per_unit: float
    net_margin_rate: float
    break_even_units: int | None
    assumptions: dict[str, float]


class RiskItem(BaseModel):
    level: Literal["high", "medium", "low"]
    type: str
    reason: str
    suggestion: str


class Citation(BaseModel):
    index: int
    source: str
    snippet: str
    score: float
    keywords: list[str] = Field(default_factory=list)


class RagHit(BaseModel):
    query: str
    doc_id: str = ""
    source: str
    snippet: str
    score: float


class ToolCallRecord(BaseModel):
    tool_name: str
    attempt: int = 1
    input: dict[str, Any] | None = None
    output: Any = None
    validation: ValidationState = "passed"
    error: str | None = None
    duration_ms: int = 0
    retried: bool = False


class StateSnapshot(BaseModel):
    node: str
    state: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int = 0


class DevEvent(BaseModel):
    """dev_trace.events 只记录工程事件。"""

    ts: str
    type: str  # node_enter | tool_call | validation_error | retry | rag_hit | fallback | final
    node: str = ""
    message: str = ""
