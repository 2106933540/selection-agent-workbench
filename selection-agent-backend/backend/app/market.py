"""平台导出 CSV 市场对比：阔腿 vs 紧身等分组的一键对比。"""

from __future__ import annotations

import csv
import io
import json
import re
import statistics
from time import perf_counter
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app import industry
from app.auth import get_current_user, require_permission
from app.config import settings
from app.llm import ChatMessage, get_real_llm_client
from app.usage import usage_summary
from app.workflows import store

router = APIRouter(prefix="/api/ops/market", tags=["market-comparison"])

TEMPLATE_HEADERS = ["商品标题", "价格", "月销量", "评分", "评价数", "评价内容", "店铺", "商品链接", "退货率"]
TEMPLATE_ROWS = [
    ["示例商品 A（请替换为平台导出商品）", "299", "1200", "4.7", "350", "尺码偏小，版型宽松", "示例店铺", "https://example.com/a", "0.18"],
    ["示例商品 B（请替换为平台导出商品）", "359", "860", "4.6", "210", "面料舒适，颜色好看", "示例店铺", "https://example.com/b", "0.12"],
]

FIELD_ALIASES: dict[str, tuple[str, ...]] = {
    "title": ("商品标题", "标题", "商品名称", "宝贝标题"),
    "price": ("到手价", "券后价", "售价", "价格", "均价"),
    "sales": ("月销量", "30天销量", "销量", "月销", "成交件数", "支付买家数", "交易指数"),
    "rating": ("商品评分", "评价得分", "评分", "星级"),
    "reviews": ("评价数", "评论数", "评价人数", "评价数量", "评论数量", "评价总数"),
    "review_text": ("评价内容", "评论内容", "评价文本", "评论正文", "review_text", "review_content", "评价", "评论"),
    "return_rate": ("退货率",),
    "shop": ("店铺名称", "店铺", "商家", "shop"),
    "url": ("商品链接", "详情链接", "链接", "url", "detail_url"),
}

REVIEW_THEMES = {
    "尺码": ("尺码", "偏小", "偏大", "大一码", "小一码"),
    "版型": ("版型", "宽松", "紧身", "修身", "显瘦", "显胖"),
    "面料/质量": ("面料", "质量", "起球", "掉色", "线头", "厚实", "薄"),
    "舒适度": ("舒适", "柔软", "扎人", "闷", "透气"),
    "价格": ("价格", "划算", "性价比", "偏贵"),
    "物流/服务": ("物流", "发货", "客服", "快递"),
}


class MarketCsv(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    file_name: str = Field(default="", max_length=200)
    headers: list[str] = Field(default_factory=list, max_length=80)
    rows: list[list[str]] = Field(default_factory=list, max_length=5000)


class MarketCompareRequest(BaseModel):
    platform: Literal["淘宝", "京东"]
    category: str = Field(min_length=1, max_length=80)
    segments: list[MarketCsv] = Field(min_length=2, max_length=2)
    source_note: str = Field(default="", max_length=500)
    pack_id: str = "apparel"


def _normalize_header(value: str) -> str:
    return re.sub(r"[\s_\-]+", "", str(value or "")).lower()


def _find_column(headers: list[str], aliases: tuple[str, ...]) -> int | None:
    normalized = [_normalize_header(header) for header in headers]
    for alias in aliases:
        target = _normalize_header(alias)
        for index, header in enumerate(normalized):
            if header == target:
                return index
    for alias in aliases:
        target = _normalize_header(alias)
        for index, header in enumerate(normalized):
            if target and target in header:
                # 避免「评价」误命中「评价数」等计数列
                if target == "评价" and ("数" in header or "得分" in header):
                    continue
                return index
    return None


def _number(value: Any, *, percent: bool = False) -> float | None:
    text = str(value or "").strip().replace(",", "").replace("，", "")
    if not text or text in {"-", "—", "--", "暂无"}:
        return None
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    try:
        number = float(match.group(0))
    except ValueError:
        return None
    if number < 0:
        return None
    lower = text.lower()
    if "万" in text or "w" in lower:
        number *= 10000
    elif "k" in lower and "kg" not in lower:
        number *= 1000
    if percent:
        if "%" in text or number > 1:
            number /= 100
        return max(0.0, min(number, 1.0))
    return number


def _median(values: list[float]) -> float | None:
    return round(float(statistics.median(values)), 2) if values else None


def _avg(values: list[float], digits: int = 2) -> float | None:
    return round(float(sum(values) / len(values)), digits) if values else None


def _top_products(records: list[dict[str, Any]], limit: int = 3) -> list[dict[str, Any]]:
    def key(item: dict[str, Any]) -> tuple[float, float, float]:
        return (
            float(item.get("sales") or -1),
            float(item.get("reviews") or -1),
            float(item.get("rating") or -1),
        )

    ranked = sorted(records, key=key, reverse=True)[:limit]
    return [
        {
            "title": item.get("title", ""),
            "price": item.get("price"),
            "sales": item.get("sales"),
            "rating": item.get("rating"),
            "reviews": item.get("reviews"),
            "shop": item.get("shop", ""),
            "url": item.get("url", ""),
        }
        for item in ranked
    ]


def _normalize_segment(segment: MarketCsv) -> dict[str, Any]:
    headers = segment.headers
    mapping: dict[str, str] = {}
    indexes: dict[str, int | None] = {}
    for field, aliases in FIELD_ALIASES.items():
        index = _find_column(headers, aliases)
        indexes[field] = index
        if index is not None and index < len(headers):
            mapping[field] = headers[index]

    records: list[dict[str, Any]] = []
    review_texts: list[str] = []
    for raw_row in segment.rows:
        def cell(field: str) -> str:
            index = indexes.get(field)
            if index is None or index >= len(raw_row):
                return ""
            return str(raw_row[index] or "").strip()

        record = {
            "title": cell("title"),
            "price": _number(cell("price")),
            "sales": _number(cell("sales")),
            "rating": _number(cell("rating")),
            "reviews": _number(cell("reviews")),
            "return_rate": _number(cell("return_rate"), percent=True),
            "review_text": cell("review_text"),
            "shop": cell("shop"),
            "url": cell("url"),
        }
        if record["review_text"]:
            review_texts.append(record["review_text"])
        records.append(record)

    prices = [item["price"] for item in records if item["price"] is not None]
    sales = [item["sales"] for item in records if item["sales"] is not None]
    ratings = [item["rating"] for item in records if item["rating"] is not None]
    reviews = [item["reviews"] for item in records if item["reviews"] is not None]
    returns = [item["return_rate"] for item in records if item["return_rate"] is not None]
    themes: dict[str, int] = {}
    configured_themes = industry.current_pack().get("review_themes") or REVIEW_THEMES
    for text in review_texts:
        for theme, terms in configured_themes.items():
            if any(term in text for term in terms):
                themes[theme] = themes.get(theme, 0) + 1
    ordered_themes = [
        {"theme": name, "count": count}
        for name, count in sorted(themes.items(), key=lambda item: item[1], reverse=True)
    ]
    sales_metric = "index" if "指数" in mapping.get("sales", "") else ("actual" if "sales" in mapping else "missing")
    return {
        "name": segment.name,
        "file_name": segment.file_name,
        "row_count": len(records),
        "usable_count": sum(
            1 for item in records
            if any(item[key] is not None for key in ("price", "sales", "rating", "reviews", "return_rate"))
        ),
        "column_mapping": mapping,
        "missing_fields": [field for field, value in (("title", "title"), ("price", "price"), ("sales", "sales"), ("rating", "rating"), ("reviews", "reviews"), ("review_text", "review_text"), ("return_rate", "return_rate")) if value not in mapping],
        "sales_metric": sales_metric,
        "metrics": {
            "price": {"avg": _avg(prices), "median": _median(prices), "min": min(prices) if prices else None, "max": max(prices) if prices else None},
            "sales": {"avg": _avg(sales), "median": _median(sales), "total": round(sum(sales), 2) if sales else None},
            "rating": {"avg": _avg(ratings)},
            "reviews": {"avg": _avg(reviews), "median": _median(reviews), "total": round(sum(reviews), 2) if reviews else None},
            "return_rate": {"avg": _avg(returns, 4)},
        },
        "review_themes": ordered_themes,
        "top_products": _top_products(records),
    }


def _normalize_pair_values(first: float | None, second: float | None) -> tuple[float, float] | None:
    if first is None or second is None:
        return None
    if first == second:
        return 0.5, 0.5
    low, high = min(first, second), max(first, second)
    return (first - low) / (high - low), (second - low) / (high - low)


def _score_segments(first: dict[str, Any], second: dict[str, Any]) -> dict[str, Any]:
    first_metrics = first["metrics"]
    second_metrics = second["metrics"]
    components: list[dict[str, Any]] = []

    demand_metric = None
    if first_metrics["sales"]["median"] is not None and second_metrics["sales"]["median"] is not None:
        demand_metric = "销量中位数"
        pair = _normalize_pair_values(first_metrics["sales"]["median"], second_metrics["sales"]["median"])
    elif first_metrics["reviews"]["median"] is not None and second_metrics["reviews"]["median"] is not None:
        demand_metric = "评价数中位数（销量缺失时的替代信号）"
        pair = _normalize_pair_values(first_metrics["reviews"]["median"], second_metrics["reviews"]["median"])
    else:
        pair = None
    if pair:
        components.append({"name": "demand", "label": demand_metric, "weight": 0.55, "first": pair[0], "second": pair[1]})

    rating_pair = _normalize_pair_values(first_metrics["rating"]["avg"], second_metrics["rating"]["avg"])
    if rating_pair:
        components.append({"name": "rating", "label": "平均评分", "weight": 0.35, "first": rating_pair[0], "second": rating_pair[1]})

    return_pair = _normalize_pair_values(
        None if first_metrics["return_rate"]["avg"] is None else 1 - first_metrics["return_rate"]["avg"],
        None if second_metrics["return_rate"]["avg"] is None else 1 - second_metrics["return_rate"]["avg"],
    )
    if return_pair:
        components.append({"name": "return", "label": "退货率（越低越好）", "weight": 0.10, "first": return_pair[0], "second": return_pair[1]})

    if components:
        total_weight = sum(item["weight"] for item in components)
        first_score = sum(item["weight"] * item["first"] for item in components) / total_weight
        second_score = sum(item["weight"] * item["second"] for item in components) / total_weight
    else:
        first_score = second_score = 0.5
    diff = first_score - second_score
    winner = None
    if abs(diff) >= 0.02:
        winner = first["name"] if diff > 0 else second["name"]
    min_rows = min(first["usable_count"], second["usable_count"])
    names = {item["name"] for item in components}
    confidence = "low"
    if winner and min_rows >= 8 and {"demand", "rating"} <= names and abs(diff) >= 0.08:
        confidence = "high"
    elif winner and min_rows >= 3 and abs(diff) >= 0.04:
        confidence = "medium"
    return {
        "metric": demand_metric,
        "components": components,
        "first_score": round(first_score, 3),
        "second_score": round(second_score, 3),
        "score_diff": round(diff, 3),
        "winner": winner,
        "confidence": confidence,
    }


def _reasons(first: dict[str, Any], second: dict[str, Any], scoring: dict[str, Any]) -> list[str]:
    a = first["metrics"]
    b = second["metrics"]
    reasons: list[str] = []
    if scoring.get("winner"):
        reasons.append(
            f"综合样本分：{first['name']} {scoring['first_score']:.2f} vs {second['name']} {scoring['second_score']:.2f}"
            f"（置信度：{ {'high': '高', 'medium': '中', 'low': '低'}.get(scoring['confidence'], scoring['confidence']) }）"
        )
    else:
        reasons.append(f"两组综合分接近（{scoring['first_score']:.2f} vs {scoring['second_score']:.2f}），当前样本不足以形成强推荐")
    if a["sales"]["median"] is not None and b["sales"]["median"] is not None:
        reasons.append(f"销量中位数：{first['name']} {a['sales']['median']:g} vs {second['name']} {b['sales']['median']:g}")
    if a["price"]["median"] is not None and b["price"]["median"] is not None:
        reasons.append(f"价格中位数：{first['name']} {a['price']['median']:g} vs {second['name']} {b['price']['median']:g}")
    if a["rating"]["avg"] is not None and b["rating"]["avg"] is not None:
        reasons.append(f"平均评分：{first['name']} {a['rating']['avg']:g} vs {second['name']} {b['rating']['avg']:g}")
    if a["reviews"]["median"] is not None and b["reviews"]["median"] is not None:
        reasons.append(f"评价数中位数：{first['name']} {a['reviews']['median']:g} vs {second['name']} {b['reviews']['median']:g}")
    if a["return_rate"]["avg"] is not None and b["return_rate"]["avg"] is not None:
        reasons.append(f"平均退货率：{first['name']} {a['return_rate']['avg'] * 100:.1f}% vs {second['name']} {b['return_rate']['avg'] * 100:.1f}%")
    return reasons


def _limitations(first: dict[str, Any], second: dict[str, Any], source_note: str) -> list[str]:
    limitations = ["结论仅基于本次导入的两个样本文件，不代表平台全量或实时数据。", "平台搜索排序、推荐位、商家投放和导出字段口径都会影响样本。"]
    if source_note:
        limitations.append(f"数据来源备注：{source_note}。")
    for segment in (first, second):
        missing = segment["missing_fields"]
        if "sales" in missing:
            limitations.append(f"{segment['name']} 未提供可解析销量/交易指数，需求判断使用评价数或不完整。")
        if "reviews" in missing:
            limitations.append(f"{segment['name']} 未提供评价数，评价热度判断缺失。")
        if "rating" in missing:
            limitations.append(f"{segment['name']} 未提供评分，满意度判断缺失。")
        if "review_text" in missing:
            limitations.append(f"{segment['name']} 未提供评价内容，无法做差评主题。")
        if "return_rate" in missing:
            limitations.append(f"{segment['name']} 未提供退货率，退货风险判断缺失。")
        if segment["sales_metric"] == "index":
            limitations.append(f"{segment['name']} 的销量列含“交易指数”，只能作为相对热度，不是实际销量。")
        if segment["usable_count"] < 5:
            limitations.append(f"{segment['name']} 可用样本仅 {segment['usable_count']} 条，波动较大。")
    return limitations


def _fallback_summary(first: dict[str, Any], second: dict[str, Any], scoring: dict[str, Any]) -> str:
    if scoring["winner"]:
        who = scoring["winner"]
        other = second["name"] if who == first["name"] else first["name"]
        return (
            f"基于本次导入样本，数据更支持「{who}」。相对「{other}」，它在综合样本分上更高"
            f"（{scoring['first_score']:.2f} vs {scoring['second_score']:.2f}），置信度为"
            f"{ {'high': '高', 'medium': '中', 'low': '低'}.get(scoring['confidence'], scoring['confidence']) }。"
            "这不等于平台官方排名，也不是全量市场结论；请结合样本量、字段口径和更新时间判断。"
        )
    return (
        f"基于本次导入样本，两组信号接近（{scoring['first_score']:.2f} vs {scoring['second_score']:.2f}），"
        "暂不能形成强推荐。建议补充更多商品、评价数、销量/交易指数和退货率数据后再比较。"
    )


def _llm_summary(facts: dict[str, Any]) -> tuple[str | None, dict[str, Any]]:
    if settings.llm_mode != "deepseek":
        return None, {}
    prompt = (
        "你是电商市场对比分析师。只依据提供的 CSV 统计结果，用中文写 2-4 句结论。"
        "不得编造平台搜索热度、排名、销量或评论；必须说明样本/口径限制。"
        "如果数据不足以强推荐，要明确说“当前数据更支持/暂不明确”。"
    )
    try:
        reply = get_real_llm_client().chat(
            [ChatMessage("system", prompt), ChatMessage("user", "统计事实：\n" + json.dumps(facts, ensure_ascii=False))],
            [],
        )
        return (reply.content.strip() or None), (reply.usage or {})
    except Exception:
        return None, {}


def _workflow_result(request: MarketCompareRequest, segments: list[dict[str, Any]], scoring: dict[str, Any], limitations: list[str], reasons: list[str], summary: str, summary_source: str, usage: dict[str, Any]) -> dict[str, Any]:
    return {
        "workflow_id": "",
        "platform": request.platform,
        "category": request.category,
        "pack_id": industry.resolve_pack_id(request.pack_id),
        "source_note": request.source_note,
        "source_type": "workspace_csv_import",
        "segments": segments,
        "scoring": scoring,
        "recommendation": {
            "segment": scoring["winner"],
            "confidence": scoring["confidence"],
            "summary": summary,
            "summary_source": summary_source,
            "reasons": reasons,
            "limitations": limitations,
        },
        "usage": usage_summary(usage),
        "approval_required": True,
        "approval_status": "pending",
        "created_at": settings.clock.strftime("%Y-%m-%d %H:%M"),
    }


@router.get("/template.csv")
def market_template(pack_id: str | None = None, _user: dict = Depends(get_current_user)) -> PlainTextResponse:
    pack = industry.get_pack(pack_id)
    template = pack.get("market_template") or {}
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(template.get("headers") or TEMPLATE_HEADERS)
    writer.writerows(template.get("rows") or TEMPLATE_ROWS)
    return PlainTextResponse(
        "\ufeff" + buffer.getvalue(),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="market-comparison-template.csv"'},
    )


@router.post("/compare")
def compare_market(request: MarketCompareRequest, _user: dict = Depends(require_permission("market:run"))) -> dict[str, Any]:
    with industry.pack_context(request.pack_id):
        segments = [_normalize_segment(segment) for segment in request.segments]
    usable = [segment["usable_count"] for segment in segments]
    if min(usable) == 0:
        raise HTTPException(status_code=422, detail="至少有一组 CSV 缺少可解析的价格、销量、评分或评价数字段")
    started = perf_counter()
    scoring = _score_segments(segments[0], segments[1])
    reasons = _reasons(segments[0], segments[1], scoring)
    limitations = _limitations(segments[0], segments[1], request.source_note)
    normalize_ms = round((perf_counter() - started) * 1000)
    fallback = _fallback_summary(segments[0], segments[1], scoring)
    facts = {
        "platform": request.platform,
        "category": request.category,
        "source_note": request.source_note,
        "segments": [
            {
                "name": segment["name"],
                "row_count": segment["row_count"],
                "usable_count": segment["usable_count"],
                "sales_metric": segment["sales_metric"],
                "metrics": segment["metrics"],
                "review_themes": segment["review_themes"],
            }
            for segment in segments
        ],
        "scoring": scoring,
        "limitations": limitations,
    }
    summary_started = perf_counter()
    llm_text, llm_usage = _llm_summary(facts)
    summary = llm_text or fallback
    summary_source = "llm" if llm_text else "rules"
    result = _workflow_result(request, segments, scoring, limitations, reasons, summary, summary_source, llm_usage)
    workflow_id = f"market_{uuid4().hex[:12]}"
    result["workflow_id"] = workflow_id
    store.create_workflow(
        workflow_id,
        "market_comparison",
        f"市场对比 · {request.category}",
        status="pending_approval",
        sku="",
        channel=request.platform,
        context={
            "category": request.category,
            "pack_id": industry.resolve_pack_id(request.pack_id),
            "source_note": request.source_note,
            "files": [{"name": item["name"], "file_name": item["file_name"]} for item in segments],
        },
        result=result,
        usage=usage_summary(llm_usage),
    )
    store.add_step(
        workflow_id,
        "Market Data Normalizer",
        "completed",
        normalize_ms,
        f"解析 {segments[0]['name']} {segments[0]['usable_count']} 条、{segments[1]['name']} {segments[1]['usable_count']} 条可用记录",
        "rules",
        usage_summary({}),
    )
    store.add_step(
        workflow_id,
        "Market Analyst",
        "completed",
        round((perf_counter() - summary_started) * 1000),
        summary,
        summary_source,
        usage_summary(llm_usage),
    )
    store.add_event(workflow_id, "handoff", "Market Data Normalizer", {"status": "completed"})
    store.add_event(workflow_id, "handoff", "Market Analyst", {"status": "completed", "source": summary_source})
    artifact_id = store.add_artifact(workflow_id, "market_comparison", result, created_by="Market Analyst")
    for segment in segments:
        store.add_evidence(
            workflow_id,
            "market_snapshot",
            segment["file_name"],
            f"{segment['name']}：{segment['usable_count']} 条可用记录；价格中位数 {segment['metrics']['price']['median']}；销量中位数 {segment['metrics']['sales']['median']}；平均评分 {segment['metrics']['rating']['avg']}",
            "CSV import",
        )
    store.create_approval(
        workflow_id,
        "确认市场对比结论与导入数据",
        artifact_id=artifact_id,
        artifact_type="market_comparison",
        diff={
            "kind": "new",
            "items": [
                {"field": "对比对象", "before": None, "after": f"{segments[0]['name']} vs {segments[1]['name']}"},
                {"field": "推荐分段", "before": None, "after": scoring["winner"] or "暂不明确"},
                {"field": "置信度", "before": None, "after": scoring["confidence"]},
                {"field": "可用样本", "before": None, "after": f"{segments[0]['usable_count']} / {segments[1]['usable_count']}"},
                {"field": "数据缺口", "before": None, "after": len(limitations)},
            ],
        },
        requested_by="Market Analyst",
    )
    store.update_workflow(workflow_id, current_step="human_approval")
    return result
