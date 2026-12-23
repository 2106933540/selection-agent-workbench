"""上线复盘 Agent：对比上新方案基线与实际经营数据，生成复盘与规则建议。"""

from __future__ import annotations

from time import perf_counter
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, Field

from app import industry
from app.workflows import store
from app.workflows.adapters import find_listing_for_review


class ReviewRequest(BaseModel):
    workflow_id: str
    actual_units_sold: int = Field(ge=0)
    actual_return_rate: float = Field(ge=0, le=1)
    actual_rating: float | None = Field(default=None, ge=0, le=5)
    period_days: int = Field(default=30, ge=1, le=180)
    notes: str = Field(default="", max_length=2000)


def _compare(request: ReviewRequest, baseline: dict[str, Any]) -> dict[str, Any]:
    expected_units = baseline.get("expected_monthly_sales")
    expected_return = baseline.get("expected_return_rate")
    expected_units_for_period = (
        float(expected_units) * request.period_days / 30.0 if isinstance(expected_units, (int, float)) else None
    )
    return {
        "expected_units": round(expected_units_for_period, 1) if expected_units_for_period is not None else None,
        "actual_units": request.actual_units_sold,
        "units_variance_rate": (
            round((request.actual_units_sold - expected_units_for_period) / expected_units_for_period, 4)
            if expected_units_for_period
            else None
        ),
        "expected_return_rate": expected_return,
        "actual_return_rate": request.actual_return_rate,
        "return_rate_delta": (
            round(request.actual_return_rate - float(expected_return), 4)
            if isinstance(expected_return, (int, float))
            else None
        ),
        "actual_rating": request.actual_rating,
        "period_days": request.period_days,
    }


def _findings(variance: dict[str, Any], review_config: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    findings: list[dict[str, Any]] = []
    config = review_config or {}
    rating_floor = float(config.get("rating_floor", 4.3))
    return_delta_warning = float(config.get("return_delta_warning", 0.05))
    sales_low = float(config.get("sales_low", -0.3))
    sales_high = float(config.get("sales_high", 0.2))
    units_variance = variance.get("units_variance_rate")
    return_delta = variance.get("return_rate_delta")
    rating = variance.get("actual_rating")
    if isinstance(units_variance, (int, float)) and units_variance < sales_low:
        findings.append({
            "severity": "high",
            "code": "sales_below_plan",
            "message": f"实际销量低于预期 {abs(units_variance) * 100:.1f}%",
            "suggestion": "下调后续首单或降低预期月销，并检查流量与价格匹配",
        })
    elif isinstance(units_variance, (int, float)) and units_variance > sales_high:
        findings.append({
            "severity": "info",
            "code": "sales_above_plan",
            "message": f"实际销量高于预期 {units_variance * 100:.1f}%",
            "suggestion": "评估补货节奏和库存周转，避免断货",
        })
    if isinstance(return_delta, (int, float)) and return_delta > return_delta_warning:
        findings.append({
            "severity": "high",
            "code": "return_rate_above_plan",
            "message": f"实际退货率高于预期 {return_delta * 100:.1f} 个百分点",
            "suggestion": "复核尺码表、材质信息和内容宣称，考虑上调退货率假设",
        })
    elif isinstance(return_delta, (int, float)) and return_delta < -0.05:
        findings.append({
            "severity": "info",
            "code": "return_rate_below_plan",
            "message": f"实际退货率低于预期 {abs(return_delta) * 100:.1f} 个百分点",
            "suggestion": "保持当前规则，观察下一周期",
        })
    if isinstance(rating, (int, float)) and rating < rating_floor:
        findings.append({
            "severity": "warning",
            "code": "rating_low",
            "message": f"实际评分 {rating:.2f} 低于 {rating_floor:g}",
            "suggestion": "复查评价关键词、详情页承诺和商品实际体验",
        })
    if not findings:
        findings.append({
            "severity": "info",
            "code": "within_plan",
            "message": "实际结果基本符合上新基线",
            "suggestion": "保持当前规则，继续积累评价与退货数据",
        })
    return findings


def _proposals(findings: list[dict[str, Any]], baseline: dict[str, Any]) -> list[dict[str, Any]]:
    codes = {item["code"] for item in findings}
    proposals: list[dict[str, Any]] = []
    if "return_rate_above_plan" in codes:
        proposals.append({
            "target": "finance.return_rate_assumption",
            "change": f"考虑将 {baseline.get('sku', '该 SKU')} 的退货率假设上调 5 个百分点",
            "reason": "实际退货率显著高于选品基线",
            "status": "proposed",
        })
    if "sales_below_plan" in codes:
        proposals.append({
            "target": "finance.monthly_sales",
            "change": "下调预期月销或首单数量，增加小单试销验证",
            "reason": "实际销量低于基线 30% 以上",
            "status": "proposed",
        })
    if "rating_low" in codes:
        proposals.append({
            "target": "listing.content / material_checks",
            "change": "复查尺码、材质、卖点和详情页信息，并补充真实体验证据",
            "reason": "实际评分偏低，存在内容或体验落差",
            "status": "proposed",
        })
    if "sales_above_plan" in codes:
        proposals.append({
            "target": "inventory / first_order_units",
            "change": "评估提高首单或补货频率",
            "reason": "实际销量高于基线，存在断货风险",
            "status": "proposed",
        })
    if not proposals:
        proposals.append({
            "target": "keep",
            "change": "保持当前选品与上新规则",
            "reason": "本周期没有需要调整的显著偏差",
            "status": "proposed",
        })
    return proposals


def run_review(request: ReviewRequest) -> dict[str, Any]:
    listing_workflow = find_listing_for_review(request.workflow_id)
    listing_result = listing_workflow.get("result") or {}
    baseline = listing_result.get("baseline")
    if not isinstance(baseline, dict) or not baseline:
        raise ValueError("上新工作流缺少复盘基线，请先用新版上新工作流生成方案")
    pack = industry.get_pack(listing_result.get("pack_id"))
    review_config = pack.get("review") or {}
    started = perf_counter()
    variance = _compare(request, baseline)
    findings = _findings(variance, review_config)
    proposals = _proposals(findings, baseline)
    workflow_id = f"review_{uuid4().hex[:12]}"
    actuals = {
        "units_sold": request.actual_units_sold,
        "return_rate": request.actual_return_rate,
        "rating": request.actual_rating,
        "period_days": request.period_days,
        "notes": request.notes,
    }
    result = {
        "workflow_id": workflow_id,
        "source_listing_workflow_id": request.workflow_id,
        "sku": baseline.get("sku") or listing_result.get("sku") or "",
        "channel": baseline.get("channel") or listing_result.get("channel") or "",
        "baseline": baseline,
        "pack_id": listing_result.get("pack_id", "apparel"),
        "actuals": actuals,
        "variance": variance,
        "findings": findings,
        "proposals": proposals,
        "status": "completed",
        "approval_required": True,
        "approval_status": "pending",
        "usage": {"cost": 0.0, "currency": "USD"},
    }
    store.create_workflow(
        workflow_id,
        "post_launch_review",
        f"上线复盘 · {result['sku']}",
        status="pending_approval",
        sku=str(result["sku"]),
        channel=str(result["channel"]),
        context={"source_listing_workflow_id": request.workflow_id, "pack_id": listing_result.get("pack_id", "apparel"), "actuals": actuals},
        result=result,
    )
    store.add_step(
        workflow_id,
        "Review Analyst",
        "completed",
        round((perf_counter() - started) * 1000),
        f"对比基线并生成 {len(findings)} 条复盘发现、{len(proposals)} 条规则建议",
        "rules",
        {},
    )
    store.add_event(workflow_id, "handoff", "Review Analyst", {"status": "completed"})
    artifact_id = store.add_artifact(workflow_id, "post_launch_review", result, created_by="Review Analyst")
    store.create_approval(
        workflow_id,
        "审批上线复盘与规则修正建议",
        artifact_id=artifact_id,
        artifact_type="post_launch_review",
        diff={
            "kind": "review",
            "items": [
                {"field": "销量偏差", "before": None, "after": variance.get("units_variance_rate")},
                {"field": "退货率差", "before": None, "after": variance.get("return_rate_delta")},
                {"field": "复盘发现数", "before": None, "after": len(findings)},
                {"field": "规则建议数", "before": None, "after": len(proposals)},
            ],
        },
        requested_by="Review Analyst",
    )
    store.update_workflow(workflow_id, current_step="human_approval")
    return result
