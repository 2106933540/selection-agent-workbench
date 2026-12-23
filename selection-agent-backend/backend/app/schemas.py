"""全项目数据契约：资料解析 → 信息提取 → 财务测算 → 风险识别 → 报告待办。

设计原则：
- 抽取、测算、风险判定全部走确定性代码，LLM 只负责规划与表达，数字可复现；
- 每个待办带 mode 字段，对应 AI 自动执行 / AI 辅助 / 人工复核三边界；
- 所有 Skill 的输入输出都用 Pydantic 校验，字段缺失显式进入数据缺口而不是编造。
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field

# ---------------------------------------------------------------------------
# 枚举与通用结构
# ---------------------------------------------------------------------------


class RiskLevel(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class TaskMode(str, Enum):
    """AI 介入边界：自动执行 / 辅助建议 / 人工复核。"""

    AUTO = "auto"
    ASSIST = "assist"
    REVIEW = "review"


class Verdict(str, Enum):
    """选品结论。"""

    RECOMMEND = "recommend"  # 建议主推
    TRIAL = "trial"  # 谨慎试销
    REJECT = "reject"  # 暂缓/放弃
    PENDING = "pending"  # 资料不足，待补充


class SkillResult(BaseModel):
    """所有 Skill 的统一返回信封，Agent 循环据此判断重试或降级。"""

    ok: bool
    data: dict[str, Any] = Field(default_factory=dict)
    error: str | None = None
    error_type: str | None = None  # validation_error | parse_error | dependency_missing | unsupported_file
    warnings: list[str] = Field(default_factory=list)
    fallback_used: bool = False
    duration_ms: int = 0


# ---------------------------------------------------------------------------
# parse_materials：零散资料解析结果
# ---------------------------------------------------------------------------


class CompetitorCard(BaseModel):
    competitor_sku: str
    platform: str = ""
    category: str = ""
    title: str = ""
    price: float | None = None
    promo_price: float | None = None
    monthly_sales: int | None = None
    rating: float | None = None
    selling_points: list[str] = Field(default_factory=list)
    negative_keywords: list[str] = Field(default_factory=list)


class ReviewSnippet(BaseModel):
    review_id: str
    sku: str = ""
    rating: int | None = None
    platform: str = ""
    content: str = ""


class PriceRow(BaseModel):
    sku: str
    product_name: str = ""
    category: str = ""
    list_price: float | None = None
    promo_price: float | None = None
    platform: str = ""
    monthly_sales: int | None = None
    rating: float | None = None
    # 选品方案字段：资料里有就抽，没有就留空由 extract 记为缺口，不编造
    channel: str = ""
    target_audience: str = ""
    colors: int | None = None
    sizes: int | None = None
    commission_rate: float | None = None


class SupplierQuote(BaseModel):
    sku: str
    supplier: str = ""
    cost_price: float | None = None
    moq: int | None = None
    lead_time_days: int | None = None
    size_chart: bool | None = None
    compliance_report: str = ""
    sample_days: int | None = None
    colors: int | None = None
    sizes: int | None = None


class ReturnRow(BaseModel):
    sku: str
    sales_count: int | None = None
    return_count: int | None = None
    return_rate: float | None = None
    reasons: list[str] = Field(default_factory=list)


class TrendNote(BaseModel):
    title: str
    category: str = ""
    text: str = ""
    tags: list[str] = Field(default_factory=list)


class MaterialDigest(BaseModel):
    """单份资料的解析摘要，Agent 产物中的 materials 列表即由它组成。"""

    file_id: str
    file_name: str
    source: str = "file"  # file | database
    material_type: str  # competitor_card | review | price_list | supplier_quote | return_reason | trend_note | generic
    record_count: int = 0
    competitor_cards: list[CompetitorCard] = Field(default_factory=list)
    reviews: list[ReviewSnippet] = Field(default_factory=list)
    prices: list[PriceRow] = Field(default_factory=list)
    quotes: list[SupplierQuote] = Field(default_factory=list)
    returns: list[ReturnRow] = Field(default_factory=list)
    trends: list[TrendNote] = Field(default_factory=list)
    missing: list[str] = Field(default_factory=list)
    dirty_rows: list[dict[str, Any]] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    confidence: float = 1.0
    # 资料级补充属性（渠道 / 目标人群 / 色码宽度 / 佣金），行级没有时用它兜底
    attributes: dict[str, Any] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# extract_product_info：SKU 画像与竞品价格带
# ---------------------------------------------------------------------------


class ProductProfile(BaseModel):
    sku: str
    product_name: str = ""
    category: str = ""
    our_price: float | None = None
    list_price: float | None = None
    cost: float | None = None
    moq: int | None = None
    lead_time_days: int | None = None
    sample_days: int | None = None
    monthly_sales: int | None = None
    return_rate: float | None = None
    return_reasons: list[str] = Field(default_factory=list)
    negative_keywords: list[str] = Field(default_factory=list)
    selling_points: list[str] = Field(default_factory=list)
    competitor_prices: list[float] = Field(default_factory=list)
    competitor_min: float | None = None
    competitor_median: float | None = None
    competitor_max: float | None = None
    competitor_sku_count: int = 0
    size_chart: bool | None = None
    compliance_report: str = ""
    sources: list[str] = Field(default_factory=list)
    data_gaps: list[str] = Field(default_factory=list)
    # 选品方案维度：人群 / 渠道 / SKU 宽度 / 佣金，缺失时进 data_gaps 而不是编造
    target_audience: str = ""
    channel: str = ""
    colors: int | None = None
    sizes: int | None = None
    commission_rate: float | None = None
    # 竞争度由 extract_product_info 按竞品同款数确定性打分，不由 LLM 主观给
    competition_score: int | None = None
    competition_level: str = ""


class ExtractionResult(BaseModel):
    products: list[ProductProfile] = Field(default_factory=list)
    competitor_cards: list[CompetitorCard] = Field(default_factory=list)
    price_bands: dict[str, dict[str, float]] = Field(default_factory=dict)
    negative_keyword_summary: list[dict[str, Any]] = Field(default_factory=list)
    trends: list[TrendNote] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    ready_for_finance: bool = False
    coverage: dict[str, int] = Field(default_factory=dict)


# ---------------------------------------------------------------------------
# finance_calc：财务测算
# ---------------------------------------------------------------------------


class ScenarioResult(BaseModel):
    """单档敏感性测算结果。neutral 档与 FinanceRow 主字段同源同值。"""

    name: str  # conservative | neutral | optimistic
    label: str  # 保守 / 中性 / 乐观
    return_rate: float
    monthly_sales: int
    commission_rate: float
    net_margin_per_unit: float
    net_margin_rate: float
    monthly_profit: float
    breakeven_units: int | None = None
    payback_months: float | None = None


class FinanceRow(BaseModel):
    sku: str
    product_name: str = ""
    price: float | None = None
    cost: float | None = None
    gross_margin: float | None = None
    gross_margin_rate: float | None = None
    net_margin_per_unit: float | None = None
    net_margin_rate: float | None = None
    monthly_sales: int | None = None
    monthly_profit: float | None = None
    monthly_roi: float | None = None
    breakeven_units: int | None = None
    payback_months: float | None = None
    inventory_days: float | None = None
    verdict: Verdict = Verdict.PENDING
    reason: str = ""
    # 保守 / 中性 / 乐观三档；主字段即中性档
    scenarios: list[ScenarioResult] = Field(default_factory=list)


class FinanceResult(BaseModel):
    rows: list[FinanceRow] = Field(default_factory=list)
    summary: dict[str, Any] = Field(default_factory=dict)
    assumptions: dict[str, float] = Field(default_factory=dict)
    gaps: list[str] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# search_knowledge：RAG 召回片段
# ---------------------------------------------------------------------------


class KnowledgeChunk(BaseModel):
    doc_id: str
    title: str
    source: str  # sop | trend | competitor_intel
    text: str
    score: float = 0.0


# ---------------------------------------------------------------------------
# assess_risk：风险识别
# ---------------------------------------------------------------------------


class RiskFinding(BaseModel):
    rule_id: str
    rule_name: str
    level: RiskLevel
    evidence: str
    ref_ids: list[str] = Field(default_factory=list)
    suggestion: str = ""
    mode: TaskMode
    todo_title: str = ""
    owner: str = "商品运营"
    priority: Literal["P0", "P1", "P2"] = "P1"
    due_days: int = 3


# ---------------------------------------------------------------------------
# build_report：结构化选品报告与待办
# ---------------------------------------------------------------------------


class TodoItem(BaseModel):
    title: str
    owner: str
    due: str
    priority: Literal["P0", "P1", "P2"]
    mode: TaskMode
    source_rule: str
    ref_ids: list[str] = Field(default_factory=list)


class Report(BaseModel):
    title: str
    generated_at: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    market_trend: list[str] = Field(default_factory=list)
    competitor_comparison: list[dict[str, Any]] = Field(default_factory=list)
    finance_rows: list[dict[str, Any]] = Field(default_factory=list)
    conclusions: list[dict[str, Any]] = Field(default_factory=list)
    risk_level: str = "low"
    findings: list[RiskFinding] = Field(default_factory=list)
    todos: list[TodoItem] = Field(default_factory=list)
    data_gaps: list[str] = Field(default_factory=list)
    supplement_checklist: list[str] = Field(default_factory=list)
    # 渠道适配：各渠道的价格带、扣点、佣金、退货率假设与测款阈值
    channel_fit: list[dict[str, Any]] = Field(default_factory=list)
    report_md: str = ""
