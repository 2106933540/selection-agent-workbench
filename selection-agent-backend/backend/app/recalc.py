"""改参数重算：把口语追问解析成确定性参数变更，并保证工具链真的按新参数重跑。

为什么需要这一层：实测「把退货率改成 12% 重新算」时，模型反问「需要哪个 SKU 的实测退货率」，
重算停在反问上，前端 Diff 全为空。参数变更是确定性意图，不该交给模型自由发挥：
这里在代码里解析出「改哪个字段、改成多少、作用于哪些 SKU」，落到 SKU 画像上，
再让 finance_calc → assess_risk → build_report 重跑；模型没按新参数重算时由代码兜底重算。

用户给的数字一律按「假设值」处理：直接用于重算，答复里写明按假设值重算、实测到位后需复核。
"""

from __future__ import annotations

import copy
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable

from app.agent.registry import SkillRegistry
from app.agent.state import AgentState, TraceEvent
from app.scenario import load_channel_benchmarks

NUM = r"\d+(?:\.\d+)?"
UNIT = r"(?:%|％|个百分点|个点|元|块|件)?"
# 必须是明确的「改」动词：「成本是 56 还是 58」这类口径追问不能被当成改参数
CHANGE_VERBS = (
    r"(?:改成|改为|改到|换到|换成|降到|降为|降成|下调到|下调为|调到|调整到|调整成|"
    r"提到|提高到|上调到|上调为|涨到|涨成|抬到|设为|设置为|设定为|定为|变成|变为|按|取)"
)
DOWN_WORDS = ("降", "下调", "减", "砍", "压", "低")
UP_WORDS = ("涨", "提", "上调", "加", "抬", "高")
PERCENT_UNITS = ("%", "％", "个点", "个百分点")
CHANNEL_VERBS = r"(?:改走|换到|换成|切换到|放到|走|上)"
# 无动词的「佣金 25%」只有在整句带改参数/假设语境时才认，避免把「佣金 25% 算高吗」当成改参数
RECALC_CUE = re.compile(
    r"(?:重算|重新算|重新测算|重跑|再算|改成|改为|改到|降到|降为|调到|调整|提到|提高|涨|如果|假如|假设|要是|按|换)"
)
CN_DIGITS = {"一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    keywords: tuple[str, ...]
    kind: str  # percent | money | count | assumption


FIELD_SPECS: tuple[FieldSpec, ...] = (
    FieldSpec("return_rate", "退货率", ("退货率", "退款率", "退货比例"), "percent"),
    FieldSpec("commission_rate", "佣金", ("达人佣金", "主播佣金", "佣金"), "percent"),
    FieldSpec("platform_fee_rate", "平台扣点", ("平台扣点", "平台佣金", "技术服务费", "扣点"), "assumption"),
    FieldSpec("cost", "成本", ("成本价", "采购价", "拿货价", "进价", "成本"), "money"),
    FieldSpec("our_price", "售价", ("到手价", "卖价", "售价", "价格"), "money"),
    FieldSpec("monthly_sales", "月销", ("月销量", "月销", "月售"), "count"),
)

# 字段 → 摘要里的展示顺序
FIELD_ORDER = [spec.key for spec in FIELD_SPECS]


@dataclass
class ParamChange:
    """一次改参数：落到 SKU 画像的字段、落到财务假设的字段、渠道与作用范围。"""

    product_fields: dict[str, Any] = field(default_factory=dict)
    assumptions: dict[str, float] = field(default_factory=dict)
    channel: str = ""
    targets: list[str] = field(default_factory=list)  # 空列表 = 全部 SKU
    warnings: list[str] = field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        return not (self.product_fields or self.assumptions or self.channel)

    def labels(self) -> list[str]:
        items: list[str] = []
        for key in FIELD_ORDER:
            if key in self.product_fields:
                items.append(_format_value(key, self.product_fields[key]))
            elif key in self.assumptions:
                items.append(_format_value(key, self.assumptions[key]))
        if self.channel:
            items.append(f"渠道改为{_channel_label(self.channel)}")
        return items

    def summary(self, sku_total: int) -> str:
        parts = "、".join(self.labels())
        if self.targets:
            scope = f"作用于 {'、'.join(self.targets)}"
        else:
            scope = f"作用于全部 {sku_total} 个 SKU" if sku_total else "作用于全部 SKU"
        text = f"{parts}（{scope}）"
        if self.warnings:
            text += "；" + "；".join(self.warnings)
        return text

    def to_dict(self, applied: list[str]) -> dict[str, Any]:
        def normalize(value: Any) -> Any:
            if isinstance(value, tuple) and value and value[0] == "relative":
                return {"relative": float(value[1])}
            return value

        return {
            "product_fields": {key: normalize(value) for key, value in self.product_fields.items()},
            "assumptions": dict(self.assumptions),
            "channel": self.channel,
            "targets": list(self.targets),
            "applied_skus": applied,
            "labels": self.labels(),
            "warnings": list(self.warnings),
        }


def _field_label(key: str) -> str:
    return next((spec.label for spec in FIELD_SPECS if spec.key == key), key)


def _format_value(key: str, value: Any) -> str:
    label = _field_label(key)
    if isinstance(value, tuple) and value and value[0] == "relative":
        factor = float(value[1])
        if factor < 1:
            return f"{label}下调 {(1 - factor) * 100:g}%"
        return f"{label}上调 {(factor - 1) * 100:g}%"
    if key in {"return_rate", "commission_rate", "platform_fee_rate"}:
        return f"{label} {float(value) * 100:g}%"
    if key == "monthly_sales":
        return f"{label} {int(value)} 件"
    return f"{label} ¥{float(value):g}"


def _channel_label(key: str) -> str:
    benchmark = load_channel_benchmarks().get(key)
    return benchmark.label if benchmark else key


def _field_patterns(spec: FieldSpec) -> list[re.Pattern[str]]:
    keywords = "|".join(re.escape(k) for k in sorted(spec.keywords, key=len, reverse=True))
    return [
        # 「退货率改成 12%」「成本降到 37」「把售价从 129 降到 109」
        re.compile(
            rf"(?:{keywords})\s*(?:从\s*{NUM}\s*{UNIT}\s*)?{CHANGE_VERBS}\s*[¥￥]?\s*"
            rf"(?P<num>{NUM})\s*(?P<unit>{UNIT})"
        ),
        # 「按退货率 12% 重算」「按佣金 20% 算」
        re.compile(rf"(?:按|按照|以)\s*(?:{keywords})\s*[¥￥]?\s*(?P<num>{NUM})\s*(?P<unit>{UNIT})"),
    ]


def _bare_pattern(spec: FieldSpec) -> re.Pattern[str]:
    keywords = "|".join(re.escape(k) for k in sorted(spec.keywords, key=len, reverse=True))
    return re.compile(rf"(?:{keywords})\s*[¥￥]?\s*(?P<num>{NUM})\s*(?P<unit>{UNIT})")


def _relative_pattern(spec: FieldSpec) -> re.Pattern[str]:
    """「成本降 10%」「售价涨 5%」：只认带百分号的相对涨跌，避免把「降 10 块」当成绝对值。"""
    keywords = "|".join(re.escape(k) for k in sorted(spec.keywords, key=len, reverse=True))
    return re.compile(
        rf"(?:{keywords})\s*(?:从\s*{NUM}\s*{UNIT}\s*)?"
        rf"(?P<verb>下调|上调|降|涨|减|加|砍|压)\s*(?P<num>{NUM})\s*(?:%|％)"
    )


def _to_percent(num: float, unit: str) -> float | None:
    if unit in PERCENT_UNITS or num > 1:
        return round(num / 100, 6)
    return round(num, 6)


def _relative_factor(text: str) -> float | None:
    """「降 10%」「涨 5%」这类相对变更 → 乘数；方向不明返回 None。"""
    down = any(word in text for word in DOWN_WORDS)
    up = any(word in text for word in UP_WORDS)
    if down == up:
        return None
    match = re.search(rf"(?P<num>{NUM})\s*(?:%|％)", text)
    if not match:
        return None
    ratio = float(match.group("num")) / 100
    return round(1 - ratio, 6) if down else round(1 + ratio, 6)


def _parse_field(message: str, spec: FieldSpec, allow_bare: bool = False) -> tuple[str, Any] | None:
    patterns = _field_patterns(spec)
    if allow_bare:
        patterns = [*patterns, _bare_pattern(spec)]
    for pattern in patterns:
        match = pattern.search(message)
        if not match:
            continue
        num = float(match.group("num"))
        unit = match.group("unit") or ""
        if spec.kind in {"percent", "assumption"}:
            value = _to_percent(num, unit)
            return (spec.key, value) if value is not None else None
        if spec.kind == "count":
            return spec.key, int(round(num))
        # 金额：带百分号视为相对涨跌，绝对值优先
        if unit in PERCENT_UNITS:
            factor = _relative_factor(match.group(0))
            return (spec.key, ("relative", factor)) if factor is not None else None
        return spec.key, round(num, 2)

    if spec.kind == "money":
        relative = _relative_pattern(spec).search(message)
        if relative:
            factor = _relative_factor(relative.group(0))
            if factor is not None:
                return spec.key, ("relative", factor)
    return None


def _parse_discount(message: str) -> tuple[str, float] | None:
    """「打九折」「打 8.5 折」：默认改售价，附近提到成本则改成本。"""
    match = re.search(r"打\s*(?P<num>\d(?:\.\d)?|[一二三四五六七八九])\s*折", message)
    if not match:
        return None
    raw = match.group("num")
    ratio = CN_DIGITS.get(raw, None)
    factor = (ratio if ratio is not None else float(raw)) / 10
    head = message[max(0, match.start() - 12) : match.start()]
    key = "cost" if "成本" in head or "进价" in head else "our_price"
    return key, round(factor, 4)


def _parse_channel(message: str, change: ParamChange) -> None:
    benchmarks = load_channel_benchmarks()
    for key, spec in benchmarks.channels.items():
        aliases = {key, spec.label, *spec.label.split("/")}
        for alias in sorted(aliases, key=len, reverse=True):
            if not alias:
                continue
            if re.search(rf"{CHANNEL_VERBS}\s*(?:渠道)?\s*{re.escape(alias)}", message):
                change.channel = key
                return
    unknown = re.search(r"(?P<name>平台[A-Za-z0-9一二三四五六七八九十]+)", message)
    if unknown:
        change.warnings.append(
            f"渠道「{unknown.group('name')}」未识别，按默认渠道基准给参考，不套用任何具体平台"
        )


def _match_targets(message: str, products: list[dict[str, Any]]) -> list[str]:
    lowered = message.lower()
    hits: list[str] = []
    for product in products:
        sku = str(product.get("sku") or "")
        for token in (sku, product.get("product_name"), product.get("category")):
            text = str(token or "").strip()
            if len(text) >= 2 and text.lower() in lowered:
                hits.append(sku)
                break
    return hits


def parse_param_change(message: str, products: list[dict[str, Any]]) -> ParamChange | None:
    """把口语追问解析成参数变更；没有任何可识别的参数变更时返回 None。"""
    if not message or not products:
        return None
    change = ParamChange()
    allow_bare = bool(RECALC_CUE.search(message))
    for spec in FIELD_SPECS:
        parsed = _parse_field(message, spec, allow_bare)
        if parsed is None:
            continue
        key, value = parsed
        if spec.kind == "assumption":
            if isinstance(value, float):
                change.assumptions[key] = value
        else:
            change.product_fields[key] = value

    discount = _parse_discount(message)
    if discount and discount[0] not in change.product_fields:
        change.product_fields[discount[0]] = ("relative", discount[1])

    _parse_channel(message, change)
    # 只有「渠道未识别」这类告警、没有实际参数变更时不算改参数，交给常规问答处理
    if change.is_empty:
        return None
    change.targets = _match_targets(message, products)
    return change


def apply_param_change(
    products: list[dict[str, Any]], change: ParamChange
) -> tuple[list[dict[str, Any]], list[str]]:
    """把变更落到 SKU 画像上，返回新画像与被改动的 SKU 列表。"""
    updated = copy.deepcopy(products)
    applied: list[str] = []
    for product in updated:
        sku = str(product.get("sku") or "")
        if change.targets and sku not in change.targets:
            continue
        for key, value in change.product_fields.items():
            if isinstance(value, tuple) and value[0] == "relative":
                base = product.get(key)
                if not isinstance(base, (int, float)):
                    warning = f"{sku or 'SKU'} 缺少{_field_label(key)}，相对调整未生效"
                    if warning not in change.warnings:
                        change.warnings.append(warning)
                    continue
                product[key] = round(float(base) * float(value[1]), 2)
            else:
                product[key] = value
        if change.channel:
            product["channel"] = change.channel
        applied.append(sku)
    return updated, applied


def build_instruction(message: str, change: ParamChange, sku_total: int) -> str:
    return (
        f"{message}\n\n"
        "【这是改参数重算】用户给出的数字就是假设值，直接采用：不要反问需要实测数据，"
        "也不要要求用户先补充资料。\n"
        f"本次变更：{change.summary(sku_total)}。\n"
        "上一轮的资料与 SKU 画像仍在上下文里，不要重新解析资料；SKU 画像已按新参数更新，"
        "请重新调用 finance_calc → assess_risk → build_report 产出新结论与待办，"
        "并在答复里写明「按假设值重算，实测数据到位后需复核」。"
    )


def _trace(state: AgentState, on_event: Callable[[TraceEvent], None] | None, **kwargs: Any) -> None:
    event = TraceEvent(
        event_id=uuid.uuid4().hex,
        seq=len(state.trace),
        timestamp=datetime.now().strftime("%H:%M:%S"),
        **kwargs,
    )
    state.add_trace(event)
    if on_event:
        on_event(event)


def recompute(
    state: AgentState,
    products: list[dict[str, Any]],
    assumptions: dict[str, float] | None = None,
    on_event: Callable[[TraceEvent], None] | None = None,
) -> dict[str, Any]:
    """按给定 SKU 画像确定性重跑 财务 → 风险 → 报告，产物写回 state.artifacts。"""
    registry = SkillRegistry()
    extraction = state.artifacts.setdefault("extraction", {})
    extraction["products"] = products
    context = {
        "artifacts": state.artifacts,
        "file_names": state.file_names,
        "raw_text": state.raw_text,
    }
    results: dict[str, Any] = {}

    def call(name: str, arguments: dict[str, Any]) -> Any:
        started = time.perf_counter()
        _trace(state, on_event, type="tool_start", tool_name=name, arguments=arguments)
        result = registry.dispatch(name, arguments, context)
        _trace(
            state,
            on_event,
            type="tool_end",
            tool_name=name,
            arguments=arguments,
            ok=result.ok,
            summary=registry.summarize(name, result),
            error=result.error,
            error_type=result.error_type,
            fallback_used=result.fallback_used,
            duration_ms=int((time.perf_counter() - started) * 1000),
        )
        return result

    finance_args: dict[str, Any] = {"products": products}
    if assumptions:
        finance_args["assumptions"] = assumptions
    finance = call("finance_calc", finance_args)
    results["finance_calc"] = finance
    if finance.ok:
        state.artifacts["finance"] = finance.data

    risk = call("assess_risk", {})
    results["assess_risk"] = risk
    if risk.ok:
        state.artifacts["findings"] = risk.data.get("findings", [])

    report = call("build_report", {})
    results["build_report"] = report
    if report.ok:
        state.artifacts["report"] = report.data
    return results


_COMPARE_KEYS = (
    "price",
    "cost",
    "gross_margin_rate",
    "net_margin_per_unit",
    "net_margin_rate",
    "monthly_sales",
    "monthly_profit",
    "breakeven_units",
    "verdict",
)


def _rows_match(left: list[dict[str, Any]], right: list[dict[str, Any]]) -> bool:
    if len(left) != len(right):
        return False
    right_by_sku = {str(row.get("sku")): row for row in right}
    for row in left:
        other = right_by_sku.get(str(row.get("sku")))
        if other is None:
            return False
        for key in _COMPARE_KEYS:
            a, b = row.get(key), other.get(key)
            if isinstance(a, (int, float)) and isinstance(b, (int, float)):
                if abs(float(a) - float(b)) > 1e-6:
                    return False
            elif a != b:
                return False
    return True


def artifacts_match(state: AgentState, expected_finance: dict[str, Any]) -> bool:
    """当前会话产物是否已经按新参数重算过。"""
    if not state.artifacts.get("report"):
        return False
    finance = state.artifacts.get("finance") or {}
    return _rows_match(finance.get("rows") or [], expected_finance.get("rows") or [])


def build_recalc_answer(state: AgentState, change: ParamChange, sku_total: int) -> str:
    """完全由工具数据生成的 5 块答复，并写明本次按假设值重算。"""
    from app.agent.loop import AgentRunner

    report = state.artifacts.get("report") or {}
    body = AgentRunner._grounded_answer(report)
    body = body.replace("- 本段由工具数据直接生成（模型正文与报告结论冲突，已自动重建）。", "")
    note = (
        f"- 本次按假设值重算：{change.summary(sku_total)}；"
        "这些是假设而非实测数据，实测到位后需复核。"
    )
    return f"{body.rstrip()}\n{note}"


def ensure_recomputed(
    state: AgentState,
    change: ParamChange,
    products: list[dict[str, Any]],
    on_event: Callable[[TraceEvent], None] | None = None,
) -> bool:
    """保证会话产物确实按新参数重算；模型没算对时由代码兜底重算。

    返回 True 表示执行了兜底重算。
    """
    sku_total = len(products)
    probe = state.model_copy(deep=True)
    expected = recompute(probe, copy.deepcopy(products), change.assumptions or None)
    if not expected["finance_calc"].ok:
        return False
    if artifacts_match(state, expected["finance_calc"].data):
        _append_assumption_note(state, change, sku_total)
        return False

    recompute(state, copy.deepcopy(products), change.assumptions or None, on_event)
    if state.artifacts.get("report"):
        state.final_answer = build_recalc_answer(state, change, sku_total)
        state.status = "done"
    _trace(
        state,
        on_event,
        type="fallback",
        summary=f"模型未按新参数重算，已按解析到的参数确定性重算：{change.summary(sku_total)}",
    )
    return True


def _append_assumption_note(state: AgentState, change: ParamChange, sku_total: int) -> None:
    """模型已正确重算时，仍确保答复写明「按假设值重算」。"""
    answer = (state.final_answer or "").strip()
    if not answer:
        state.final_answer = build_recalc_answer(state, change, sku_total)
        return
    if "假设" in answer:
        return
    state.final_answer = (
        f"{answer}\n\n> 本次按假设值重算：{change.summary(sku_total)}；"
        "这些是假设而非实测数据，实测到位后需复核。"
    )
