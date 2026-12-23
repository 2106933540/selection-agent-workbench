"""上新多 Agent 工作流：Listing Planner → Content Creator → Compliance Reviewer。

MVP 采用可回放的同步工作流：
- 计划、任务和资料清单由确定性规则生成；
- 内容优先调用真实模型，未配置或调用失败时使用规则草案；
- 合规检查使用渠道规则包，任何高风险项都需要人工审批；
- 不自动发布、不自动写入任务；
- 结果保存到 runs/listing，便于回放。
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from time import perf_counter
from typing import Any, Callable, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app import industry
from app.auth import get_current_user, require_permission
from app.config import RUNS_DIR, settings
from app.llm import ChatMessage, get_real_llm_client
from app.usage import merge_usage, usage_summary

router = APIRouter(prefix="/api/ops/listing", tags=["listing-workflow"])
RULES_FILE = Path(__file__).resolve().parent / "rules" / "listing_rules.json"
LISTING_DIR = RUNS_DIR / "listing"


class MaterialSnapshot(BaseModel):
    id: str = ""
    product_id: str = "SKU-A"
    name: str
    source: str = ""
    state: Literal["已识别", "待确认", "缺失"] = "待确认"
    detail: str = ""


class ListingWorkflowRequest(BaseModel):
    selection_report: dict[str, Any]
    selected_sku: str = ""
    channel: Literal["淘宝", "京东"] = "淘宝"
    materials: list[MaterialSnapshot] = Field(default_factory=list)
    launch_date: str | None = None
    selection_session_id: str | None = None
    handoff_id: str | None = None
    pack_id: str = "apparel"


class ListingContent(BaseModel):
    title: str = ""
    selling_points: list[str] = Field(default_factory=list)
    attributes: dict[str, str] = Field(default_factory=dict)
    image_brief: str = ""
    detail_outline: list[str] = Field(default_factory=list)
    claims: list[str] = Field(default_factory=list)
    source: str = "rules_fallback"


def _load_rules(pack_id: str | None = None) -> dict[str, Any]:
    path = Path(settings.listing_rules_path) if settings.listing_rules_path else industry.pack_path(pack_id, "listing_rules", "app/rules/listing_rules.json")
    return json.loads(path.read_text(encoding="utf-8"))


def _channel_key(channel: str) -> str:
    return "taobao" if channel == "淘宝" else "jd"


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _select_sku(report: dict[str, Any], selected_sku: str) -> tuple[str, dict[str, Any]]:
    conclusions = [row for row in _as_list(report.get("conclusions")) if isinstance(row, dict)]
    if selected_sku:
        chosen = next((row for row in conclusions if str(row.get("sku")) == selected_sku), None)
        if chosen:
            return selected_sku, chosen
    chosen = next((row for row in conclusions if row.get("verdict") == "recommend"), None)
    if chosen is None and conclusions:
        chosen = conclusions[0]
    if chosen is None:
        return selected_sku, {}
    return str(chosen.get("sku") or selected_sku), chosen


def _material_status(materials: list[MaterialSnapshot], match_names: list[str]) -> str:
    best = ""
    rank = {"缺失": 0, "待确认": 1, "已识别": 2}
    for material in materials:
        if any(name in material.name for name in match_names):
            if rank[material.state] > rank.get(best, -1):
                best = material.state
    return {"已识别": "ready", "待确认": "review"}.get(best, "missing")


def _due_days(days: int) -> str:
    return (settings.clock + timedelta(days=days)).strftime("%Y-%m-%d")


def _product_facts(report: dict[str, Any], sku: str, channel: str, conclusion: dict[str, Any]) -> dict[str, Any]:
    finance_rows = [row for row in _as_list(report.get("finance_rows")) if isinstance(row, dict)]
    finance = next((row for row in finance_rows if str(row.get("sku")) == sku), {})
    competitor_rows = [row for row in _as_list(report.get("competitor_comparison")) if isinstance(row, dict)]
    competitor = next((row for row in competitor_rows if str(row.get("sku")) == sku), {})
    scenarios = [row for row in _as_list(finance.get("scenarios")) if isinstance(row, dict)]
    neutral = next((row for row in scenarios if row.get("name") == "neutral"), {})
    return {
        "sku": sku,
        "product_name": str(conclusion.get("product_name") or finance.get("product_name") or "商品"),
        "category": str(conclusion.get("category") or ""),
        "target_audience": str(conclusion.get("target_audience") or ""),
        "role": str(conclusion.get("role") or ""),
        "competition_level": str(conclusion.get("competition_level") or ""),
        "channel": channel,
        "price": finance.get("price"),
        "expected_monthly_sales": finance.get("monthly_sales"),
        "expected_return_rate": neutral.get("return_rate"),
        "gross_margin_rate": conclusion.get("gross_margin_rate", finance.get("gross_margin_rate")),
        "net_margin_rate": finance.get("net_margin_rate"),
        "risk_level": conclusion.get("risk_level", ""),
        "verdict_label": conclusion.get("verdict_label", ""),
        "reason": conclusion.get("reason", ""),
        "competitor_position": competitor.get("position", ""),
    }


def _task(title: str, owner: str, priority: str, due_days: int, mode: str, source: str, sku: str) -> dict[str, Any]:
    return {
        "title": title,
        "owner": owner,
        "priority": priority,
        "due": _due_days(due_days),
        "mode": mode,
        "source": source,
        "source_ids": [sku] if sku else [],
    }


def _build_plan(report: dict[str, Any], materials: list[MaterialSnapshot], channel: str, channel_profile: dict[str, Any], sku: str, conclusion: dict[str, Any]) -> dict[str, Any]:
    findings = [row for row in _as_list(report.get("findings")) if isinstance(row, dict)]
    sku_findings = [
        row for row in findings
        if sku and sku in [str(item) for item in _as_list(row.get("ref_ids"))]
    ]
    high_findings = [row for row in sku_findings if row.get("level") == "high"]
    checklist: list[dict[str, Any]] = []
    for check in _as_list(channel_profile.get("material_checks")):
        status = _material_status(materials, [str(name) for name in _as_list(check.get("match_names"))])
        checklist.append({
            "key": check.get("key"),
            "label": check.get("label"),
            "status": status,
            "owner": check.get("owner"),
            "priority": check.get("priority"),
            "due": _due_days(int(check.get("due_days", 2))),
            "due_days": int(check.get("due_days", 2)),
            "detail": check.get("detail", ""),
            "mode": check.get("mode", "assist"),
            "source": "材料清单",
        })

    price_check = channel_profile.get("price_check") or {}
    gross_margin = conclusion.get("gross_margin_rate")
    if not conclusion:
        price_status = "missing"
        price_detail = "缺少选品结论"
    elif gross_margin is None:
        price_status = "missing"
        price_detail = "选品结论缺少毛利率"
    elif high_findings:
        price_status = "review"
        price_detail = f"毛利率 {float(gross_margin):.1%}，但存在 {len(high_findings)} 条高风险"
    else:
        price_status = "ready"
        price_detail = f"毛利率 {float(gross_margin):.1%}"
    checklist.append({
        "key": price_check.get("key", "price"),
        "label": price_check.get("label", "成本与定价确认"),
        "status": price_status,
        "owner": price_check.get("owner", "采购"),
        "priority": price_check.get("priority", "P0"),
        "due": _due_days(int(price_check.get("due_days", 2))),
        "due_days": int(price_check.get("due_days", 2)),
        "detail": price_detail,
        "mode": price_check.get("mode", "assist"),
        "source": "选品报告",
    })

    risk_status = "review" if high_findings else ("ready" if conclusion else "missing")
    checklist.append({
        "key": "selection_risk",
        "label": "选品风险人工确认",
        "status": risk_status,
        "owner": "商品运营",
        "priority": "P0" if high_findings else "P1",
        "due": _due_days(2),
        "due_days": 2,
        "detail": f"{len(high_findings)} 条高风险、{len(sku_findings)} 条风险关联该 SKU" if sku_findings else "未发现关联风险",
        "mode": "review" if high_findings else "assist",
        "source": "选品报告",
    })

    ready = [item for item in checklist if item["status"] == "ready"]
    review = [item for item in checklist if item["status"] == "review"]
    missing = [item for item in checklist if item["status"] == "missing"]
    readiness = round(len(ready) / len(checklist) * 100) if checklist else 0
    gaps = [f"{item['label']}：{item['detail']}" for item in checklist if item["status"] != "ready"]

    task_drafts: list[dict[str, Any]] = []
    for item in [*missing, *review]:
        verb = "补齐" if item["status"] == "missing" else "确认"
        task_drafts.append(_task(
            f"{channel}上新：{verb} {item['label']}",
            str(item["owner"]),
            str(item["priority"]),
            int(item.get("due_days", 2)),
            str(item.get("mode", "assist")),
            f"listing:checklist:{item['key']}",
            sku,
        ))

    schedule = [
        {"day": "D-7", "action": "确认选品结论、目标 SKU 与渠道", "owner": "商品运营"},
        {"day": "D-5", "action": "补齐资料缺口并按渠道核对", "owner": "商品运营 / 质检"},
        {"day": "D-4", "action": "生成标题、卖点与主图/详情 brief", "owner": "内容运营 / 视觉"},
        {"day": "D-2", "action": "合规预审与人工审批", "owner": "合规 / 主管"},
        {"day": "D-1", "action": "生成并确认发布前任务", "owner": "商品运营"},
    ]

    return {
        "sku": sku,
        "product_name": str(conclusion.get("product_name") or ""),
        "channel": channel,
        "channel_key": _channel_key(channel),
        "verdict_label": str(conclusion.get("verdict_label") or ""),
        "risk_level": str(conclusion.get("risk_level") or ""),
        "readiness_score": readiness,
        "checklist": checklist,
        "gaps": gaps,
        "schedule": schedule,
        "task_drafts": task_drafts,
        "risk_notes": [
            {"rule": str(row.get("rule_name") or ""), "level": str(row.get("level") or ""), "evidence": str(row.get("evidence") or "")}
            for row in sku_findings[:4]
        ],
        "summary": f"{sku or '未选择 SKU'} 在{channel}的上新准备度 {readiness}%：{len(ready)} 项就绪、{len(review)} 项待确认、{len(missing)} 项缺失。",
        "launch_date": None,
        "approval_required": True,
        "approval_status": "pending",
        "rules_version": "",
    }


CONTENT_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "emit_listing_content",
        "description": "基于已获批商品事实生成渠道上新内容草案，不得编造事实。",
        "parameters": {
            "type": "object",
            "properties": {
                "title": {"type": "string", "description": "渠道商品标题，遵守标题长度限制"},
                "selling_points": {"type": "array", "items": {"type": "string"}, "description": "至少 3 条卖点"},
                "attributes": {"type": "object", "additionalProperties": {"type": "string"}, "description": "属性建议，仅使用提供的事实"},
                "image_brief": {"type": "string", "description": "主图/详情素材拍摄或设计说明"},
                "detail_outline": {"type": "array", "items": {"type": "string"}, "description": "详情页结构"},
                "claims": {"type": "array", "items": {"type": "string"}, "description": "需要人工核验证据的宣称；没有则空数组"},
            },
            "required": ["title", "selling_points", "attributes", "image_brief", "detail_outline", "claims"],
        },
    },
}


def _fallback_content(facts: dict[str, Any], channel_profile: dict[str, Any]) -> ListingContent:
    content_rules = channel_profile.get("content") or {}
    labels = industry.current_pack_labels()
    size_spec = labels.get("size_spec", "规格表")
    product_name = str(facts.get("product_name") or "商品")
    target = str(facts.get("target_audience") or "")
    category = str(facts.get("category") or "")
    title = " ".join(part for part in [target, product_name] if part).strip() or "商品上新草案"
    title = title[: int(content_rules.get("title_max_chars", 30))]
    selling_points = [
        f"{category or '商品'}，适合{target or '目标人群'}",
        f"{size_spec}与商品信息详见详情页",
        "商品标识与合规信息以实际包装和页面为准",
        "下单前请核对规格、库存与售后服务",
    ]
    attributes = {
        "商品名称": product_name,
        "类目": category or "待确认",
        "目标人群": target or "待确认",
        "渠道": str(facts.get("channel") or ""),
        "上新角色": str(facts.get("role") or "待定"),
    }
    return ListingContent(
        title=title,
        selling_points=selling_points,
        attributes=attributes,
        image_brief=str(content_rules.get("image_requirements") or "主图与详情素材待视觉确认"),
        detail_outline=[str(item) for item in _as_list(content_rules.get("detail_outline"))],
        claims=[],
        source="rules_fallback",
    )


def _llm_content(facts: dict[str, Any], channel: str, channel_profile: dict[str, Any], banned: list[str]) -> tuple[ListingContent | None, dict[str, Any] | None]:
    if settings.llm_mode != "deepseek":
        return None, None
    content_rules = channel_profile.get("content") or {}
    system = (
        "你是电商商品上新内容 Agent。只能使用提供的商品事实，不得编造成分、认证、销量、排名、疗效或绝对化结论。"
        f"当前渠道：{channel}。渠道要求：{channel_profile.get('guidance', '')}。"
        f"标题不超过 {content_rules.get('title_max_chars', 30)} 字；卖点至少 {content_rules.get('selling_points_min', 3)} 条。"
        f"禁用词：{', '.join(banned)}。必须调用 emit_listing_content，不要直接输出正文。"
        "claims 只填写需要证据支撑的宣称；没有就返回空数组。"
    )
    user = (
        "商品事实（只能使用这些事实）：\n"
        + json.dumps(facts, ensure_ascii=False, indent=2)
        + "\n渠道内容要求：\n"
        + json.dumps(content_rules, ensure_ascii=False, indent=2)
    )
    usage: dict[str, Any] | None = None
    try:
        reply = get_real_llm_client().chat(
            [ChatMessage("system", system), ChatMessage("user", user)],
            [CONTENT_TOOL],
        )
        usage = reply.usage
        for call in reply.tool_calls:
            if call.name != "emit_listing_content" or call.arguments.get("_parse_error"):
                continue
            data = dict(call.arguments)
            data.pop("_parse_error", None)
            content = ListingContent.model_validate(data)
            content.source = "llm"
            return content, usage
    except Exception:
        return None, None
    return None, usage


def _add_task_titles(plan: dict[str, Any], content: ListingContent, compliance: dict[str, Any], channel: str, sku: str) -> None:
    tasks = plan["task_drafts"]
    tasks.append(_task(
        f"{channel}上新：审核并定稿标题、卖点与主图 brief",
        "内容运营",
        "P1",
        2,
        "review",
        "listing:content",
        sku,
    ))
    if compliance["status"] == "blocked":
        tasks.append(_task(
            f"{channel}上新：修复合规阻断项并重新预审",
            "商品运营",
            "P0",
            1,
            "review",
            "listing:compliance",
            sku,
        ))
    else:
        tasks.append(_task(
            f"{channel}上新：完成人工审批与发布前检查",
            "合规 / 主管",
            "P1",
            2,
            "review",
            "listing:compliance",
            sku,
        ))


def _review_content(content: ListingContent, channel_profile: dict[str, Any], plan: dict[str, Any]) -> dict[str, Any]:
    content_rules = channel_profile.get("content") or {}
    banned = [str(term) for term in _as_list(channel_profile.get("banned_terms"))]
    issues: list[dict[str, Any]] = []
    checks: list[str] = []

    checks.append("required_fields")
    required = [str(item) for item in _as_list(content_rules.get("required_fields"))]
    for field in required:
        value = getattr(content, field)
        if not value:
            issues.append({
                "severity": "blocking",
                "field": field,
                "term": "",
                "message": f"缺少必填内容字段：{field}",
                "suggestion": "补齐内容草案后再提交人工审批",
            })

    checks.append("title_length")
    max_chars = int(content_rules.get("title_max_chars", 30))
    if len(content.title) > max_chars:
        issues.append({
            "severity": "blocking",
            "field": "title",
            "term": "",
            "message": f"标题 {len(content.title)} 字，超过渠道上限 {max_chars} 字",
            "suggestion": "压缩标题并保留核心商品信息",
        })

    checks.append("selling_points")
    min_points = int(content_rules.get("selling_points_min", 3))
    if len(content.selling_points) < min_points:
        issues.append({
            "severity": "blocking",
            "field": "selling_points",
            "term": "",
            "message": f"卖点 {len(content.selling_points)} 条，少于要求的 {min_points} 条",
            "suggestion": "补充基于商品事实的卖点",
        })

    checks.append("banned_terms")
    searchable = " ".join([
        content.title,
        " ".join(content.selling_points),
        content.image_brief,
        " ".join(content.detail_outline),
        " ".join(content.claims),
    ])
    for term in banned:
        if term and term in searchable:
            issues.append({
                "severity": "blocking",
                "field": "content",
                "term": term,
                "message": f"命中禁用词/绝对化表述：{term}",
                "suggestion": "删除或改为可举证的中性描述",
            })

    checks.append("claims")
    if content.claims:
        issues.append({
            "severity": "warning",
            "field": "claims",
            "term": "",
            "message": f"内容包含 {len(content.claims)} 条待核验宣称",
            "suggestion": "在人工审批前补齐证据或删除宣称",
        })

    if plan.get("gaps"):
        issues.append({
            "severity": "warning",
            "field": "listing_plan",
            "term": "",
            "message": f"上新清单仍有 {len(plan['gaps'])} 项资料缺口",
            "suggestion": "优先补齐 P0 资料缺口，再提交发布审批",
        })

    if any(row.get("level") == "high" for row in _as_list(plan.get("risk_notes"))):
        issues.append({
            "severity": "warning",
            "field": "selection_risk",
            "term": "",
            "message": "选品结论存在高风险，需人工确认后再上新",
            "suggestion": "按选品报告完成高风险项整改",
        })

    if any(issue["severity"] == "blocking" for issue in issues):
        status = "blocked"
        summary = "合规预审发现阻断项，内容不可进入发布审批。"
    elif issues:
        status = "warning"
        summary = "合规预审无阻断项，但存在待人工核验的风险或资料缺口。"
    else:
        status = "pass"
        summary = "合规预审通过，仍需人工最终确认。"
    return {
        "status": status,
        "issues": issues,
        "checks": checks,
        "summary": summary,
        "source": "rules",
        "disclaimer": "演示规则，不是淘宝/京东官方审核结论，最终发布需人工复核。",
    }


def _save_workflow(result: dict[str, Any]) -> None:
    LISTING_DIR.mkdir(parents=True, exist_ok=True)
    path = LISTING_DIR / f"{result['workflow_id']}.json"
    path.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")


ListingEventCallback = Callable[[dict[str, Any]], None]


def _emit(on_event: ListingEventCallback | None, event_type: str, **payload: Any) -> None:
    if on_event:
        on_event({"type": event_type, **payload})


def execute_listing_workflow(
    request: ListingWorkflowRequest,
    on_event: ListingEventCallback | None = None,
    workflow_id: str | None = None,
    before_step: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    with industry.pack_context(request.pack_id):
        return _execute_listing_workflow(request, on_event, workflow_id, before_step)


def _execute_listing_workflow(
    request: ListingWorkflowRequest,
    on_event: ListingEventCallback | None = None,
    workflow_id: str | None = None,
    before_step: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """执行 Listing Planner → Content Creator → Compliance Reviewer，可逐段回调。"""
    rules = _load_rules(request.pack_id)
    channel_key = _channel_key(request.channel)
    channel_profile = (rules.get("channels") or {}).get(channel_key)
    if not channel_profile:
        raise HTTPException(status_code=400, detail=f"不支持的渠道：{request.channel}")
    result_workflow_id = workflow_id or f"listing_{uuid4().hex[:12]}"
    report = request.selection_report or {}
    sku, conclusion = _select_sku(report, request.selected_sku)
    if not sku or not conclusion:
        raise HTTPException(status_code=422, detail="选品结果中没有可用的目标 SKU 结论")
    if request.selected_sku and sku != request.selected_sku:
        raise HTTPException(status_code=422, detail=f"选品结果中不存在 SKU：{request.selected_sku}")

    steps: list[dict[str, Any]] = []
    total_usage: dict[str, Any] = {}

    if before_step:
        before_step("Listing Planner")
    _emit(on_event, "handoff", agent="Listing Planner", status="running")
    t0 = perf_counter()
    plan = _build_plan(report, request.materials, request.channel, channel_profile, sku, conclusion)
    plan["launch_date"] = request.launch_date
    plan["rules_version"] = rules.get("version", "")
    steps.append({
        "agent": "Listing Planner",
        "status": "completed",
        "duration_ms": round((perf_counter() - t0) * 1000),
        "summary": plan["summary"],
        "source": "rules",
        "usage": usage_summary({}),
    })
    _emit(on_event, "handoff", agent="Listing Planner", status="completed", summary=plan["summary"])

    facts = _product_facts(report, sku, request.channel, conclusion)
    banned = [str(term) for term in _as_list(channel_profile.get("banned_terms"))]
    if before_step:
        before_step("Content Creator")
    _emit(on_event, "handoff", agent="Content Creator", status="running")
    t1 = perf_counter()
    content_result, content_usage = _llm_content(facts, request.channel, channel_profile, banned)
    content = content_result or _fallback_content(facts, channel_profile)
    merge_usage(total_usage, content_usage)
    content_usage_summary = usage_summary(content_usage)
    steps.append({
        "agent": "Content Creator",
        "status": "completed",
        "duration_ms": round((perf_counter() - t1) * 1000),
        "summary": f"生成标题与 {len(content.selling_points)} 条卖点（{content.source}）",
        "source": content.source,
        "usage": content_usage_summary,
    })
    _emit(on_event, "handoff", agent="Content Creator", status="completed", summary=steps[-1]["summary"])

    if before_step:
        before_step("Compliance Reviewer")
    _emit(on_event, "handoff", agent="Compliance Reviewer", status="running")
    t2 = perf_counter()
    compliance = _review_content(content, channel_profile, plan)
    _add_task_titles(plan, content, compliance, request.channel, sku)
    steps.append({
        "agent": "Compliance Reviewer",
        "status": "blocked" if compliance["status"] == "blocked" else "completed",
        "duration_ms": round((perf_counter() - t2) * 1000),
        "summary": compliance["summary"],
        "source": "rules",
        "usage": usage_summary({}),
    })
    _emit(on_event, "handoff", agent="Compliance Reviewer", status=steps[-1]["status"], summary=compliance["summary"])

    baseline = {
        "sku": sku,
        "product_name": plan["product_name"],
        "channel": request.channel,
        "expected_price": facts.get("price"),
        "expected_monthly_sales": facts.get("expected_monthly_sales"),
        "expected_return_rate": facts.get("expected_return_rate"),
        "gross_margin_rate": facts.get("gross_margin_rate"),
        "net_margin_rate": facts.get("net_margin_rate"),
        "risk_level": facts.get("risk_level"),
        "verdict_label": facts.get("verdict_label"),
    }
    result = {
        "workflow_id": result_workflow_id,
        "status": "completed",
        "approval_required": True,
        "approval_status": "pending",
        "sku": sku,
        "product_name": plan["product_name"],
        "channel": request.channel,
        "channel_key": channel_key,
        "selection_session_id": request.selection_session_id,
        "pack_id": industry.resolve_pack_id(request.pack_id),
        "plan": plan,
        "content": content.model_dump(),
        "compliance": compliance,
        "steps": steps,
        "baseline": baseline,
        "usage": usage_summary(total_usage),
        "generated_at": settings.clock.strftime("%Y-%m-%d %H:%M"),
        "rules_version": rules.get("version", ""),
        "rules_disclaimer": rules.get("disclaimer", ""),
        "rules_meta": rules.get("source") or {},
    }
    _save_workflow(result)
    return result


@router.post("/workflow")
def run_listing_workflow(request: ListingWorkflowRequest, user: dict = Depends(require_permission("listing:prepare"))) -> dict[str, Any]:
    if user.get("role") == "listing" and not request.handoff_id:
        raise HTTPException(status_code=400, detail="上新任务需要由选品审批交接生成")
    result = execute_listing_workflow(request)
    try:
        from app.workflows.adapters import persist_listing_result
        persist_listing_result(result, actor=str(user.get("name") or user.get("username") or ""), handoff_id=request.handoff_id)
    except Exception:
        # 统一工作流存储失败不应破坏已有的同步接口契约
        pass
    return result


@router.get("/rules")
def get_listing_rules(pack_id: str | None = None, _user: dict = Depends(get_current_user)) -> dict[str, Any]:
    rules = _load_rules(pack_id)
    return {
        "version": rules.get("version", ""),
        "disclaimer": rules.get("disclaimer", ""),
        "source": rules.get("source") or {},
        "path": str(Path(settings.listing_rules_path) if settings.listing_rules_path else RULES_FILE),
    }


@router.get("/workflows/{workflow_id}")
def get_listing_workflow(workflow_id: str, _user: dict = Depends(get_current_user)) -> dict[str, Any]:
    if not workflow_id.startswith("listing_") or "/" in workflow_id or "\\" in workflow_id:
        raise HTTPException(status_code=400, detail="workflow_id 非法")
    path = (LISTING_DIR / f"{workflow_id}.json").resolve()
    if not str(path).startswith(str(LISTING_DIR.resolve())) or not path.is_file():
        raise HTTPException(status_code=404, detail="上新工作流不存在")
    return json.loads(path.read_text(encoding="utf-8"))
