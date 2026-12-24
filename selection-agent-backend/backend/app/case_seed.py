"""Idempotent realistic demo cases for the team workbench.

Run from the backend directory::

    python -m app.case_seed

The script creates five SKU cases across the operator / manager / listing
queues without calling an external model or publishing anything.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.agent.state import AgentState
from app.auth import public_user, team_accounts
from app.case_collab import create_comment, list_comments
from app.config import RUNS_DIR
from app.workflows import store

DEMO_PRODUCTS = {
    "SKU-A": ("轻薄短款羽绒服", "淘宝", {"gross_margin_rate": 0.34, "risk_total": 2, "recommend_count": 1, "sku_count": 2}),
    "SKU-B": ("加厚连帽羽绒服", "京东", {"gross_margin_rate": 0.38, "risk_total": 1, "recommend_count": 1, "sku_count": 3}),
    "SKU-C": ("短款面包羽绒服", "淘宝", {"gross_margin_rate": 0.41, "risk_total": 1, "recommend_count": 1, "sku_count": 2}),
    "SKU-D": ("双面羊毛大衣", "淘宝", {"gross_margin_rate": 0.36, "risk_total": 3, "recommend_count": 0, "sku_count": 2}),
    "SKU-E": ("高腰直筒牛仔裤", "京东", {"gross_margin_rate": 0.44, "risk_total": 1, "recommend_count": 1, "sku_count": 2}),
}


def _selection_result(sku: str) -> dict[str, Any]:
    name, channel, metrics = DEMO_PRODUCTS[sku]
    return {
        "sku": sku, "product_name": name, "channel": channel,
        "final_answer": f"建议主推 {sku} {name}：毛利空间和渠道匹配度较好，建议小单试销并关注退货率。",
        "metrics": metrics,
        "conclusions": [
            {"sku": sku, "product_name": name, "verdict": "recommend", "gross_margin_rate": metrics["gross_margin_rate"], "risk_level": "medium"},
        ],
        "findings": [
            {"rule_id": "S006", "rule_name": "退货率偏高", "level": "medium", "evidence": "评价样本里出现尺码/版型预期偏差", "ref_ids": [sku]},
        ],
    }


def _selection_diff(sku: str) -> dict[str, Any]:
    _, channel, metrics = DEMO_PRODUCTS[sku]
    return {"kind": "new", "items": [
        {"field": "目标 SKU", "before": None, "after": sku},
        {"field": "渠道", "before": None, "after": channel},
        {"field": "预估毛利率", "before": None, "after": f"{metrics['gross_margin_rate'] * 100:.1f}%"},
        {"field": "风险项", "before": None, "after": metrics["risk_total"]},
    ]}


def _listing_diff(sku: str) -> dict[str, Any]:
    name, channel, metrics = DEMO_PRODUCTS[sku]
    return {"kind": "new", "items": [
        {"field": "上新准备度", "before": None, "after": "94%" if sku == "SKU-E" else "88%"},
        {"field": "合规预审", "before": None, "after": "待确认" if sku == "SKU-D" else "通过"},
        {"field": "标题", "before": None, "after": f"{name} {channel} 秋冬保暖款"},
        {"field": "尺码说明", "before": None, "after": "需补充肩宽/胸围/袖长对照"},
    ]}


def _review_diff() -> dict[str, Any]:
    return {"kind": "review", "items": [
        {"field": "销量偏差", "before": "基线 110 件", "after": "实际 86 件（-21.8%）"},
        {"field": "退货率差", "before": "基线", "after": "+7.0 个百分点"},
        {"field": "规则建议", "before": None, "after": "尺码信息不完整时进入观察名单"},
    ]}


def _ensure_diffs(workflow_id: str, diff: dict[str, Any]) -> None:
    workflow = store.get_workflow(workflow_id)
    if not workflow:
        return
    for approval in workflow.get("approvals") or []:
        if not (approval.get("diff") or {}).get("items"):
            store.update_approval_diff(approval["id"], diff)


def _seed_session(session_id: str, sku: str) -> None:
    path = Path(RUNS_DIR) / f"{session_id}.json"
    if path.exists():
        return
    name, channel, metrics = DEMO_PRODUCTS[sku]
    state = AgentState(session_id=session_id, pack_id="apparel", status="done", route="hybrid", route_label="选品分析", file_names=[f"{sku}-price.csv", f"{sku}-reviews.csv"])
    state.final_answer = _selection_result(sku)["final_answer"]
    state.artifacts = {"report": {"conclusions": [{"sku": sku, "product_name": name, "channel": channel, "verdict": "recommend" if metrics["recommend_count"] else "caution", "gross_margin_rate": metrics["gross_margin_rate"]}], "metrics": metrics, "summary": state.final_answer}}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(state.model_dump_json(indent=2), encoding="utf-8")


def _seed_selection(workflow_id: str, sku: str, *, confirmed: bool, approved: bool, actor: str, listing_status: str | None = None, handoff_status: str = "pending", review: bool = False) -> None:
    name, channel, metrics = DEMO_PRODUCTS[sku]
    _seed_session(f"sess_{workflow_id}", sku)
    if store.get_workflow(workflow_id):
        return
    store.create_workflow(
        workflow_id, "selection", f"选品分析 · {sku}", status="approved" if approved else "pending_approval",
        sku=sku, channel=channel,
        context={"session_id": f"sess_{workflow_id}", "operator_confirmed": confirmed, "pack_id": "apparel"},
        result=_selection_result(sku), created_by=actor, owner_role="operator",
    )
    store.add_step(workflow_id, "Selection Analyst", "completed", summary="基于商品资料、价格、评价和竞品数据生成选品报告")
    store.add_evidence(workflow_id, "price_table", source_id=f"{sku}-price", snippet=f"{sku} 成本与售价测算：目标毛利率 {metrics['gross_margin_rate'] * 100:.0f}%", location="选品测算")
    store.add_evidence(workflow_id, "customer_feedback", source_id=f"{sku}-review", snippet="用户反馈版型偏小、页面尺码说明不够清楚", location="评价摘要")
    store.add_artifact(workflow_id, "selection_report", _selection_result(sku), created_by="Selection Analyst")
    if not confirmed:
        return
    approval_id = store.create_approval(workflow_id, f"审批选品结论 · {sku}", requested_by="运营", diff=_selection_diff(sku))
    if not approved:
        return
    store.decide_approval(approval_id, "approved", decided_by="主决策-王总", comment="同意小单试销")
    handoff = store.create_handoff_for_selection(workflow_id, actor="主决策-王总")
    if handoff_status == "pending":
        return
    store.accept_handoff(handoff["id"], "上新-小李", "listing")
    if listing_status:
        listing_id = f"listing_{workflow_id}"
        store.create_workflow(
            listing_id, "listing", f"上新方案 · {sku}", status=listing_status, sku=sku, channel=channel,
            context={"handoff_id": handoff["id"], "selection_session_id": f"sess_{workflow_id}"},
            result={
                "workflow_id": listing_id, "sku": sku, "product_name": name, "channel": channel,
                "plan": {"readiness_score": 88 if sku != "SKU-E" else 94, "risk_level": "medium", "summary": "准备度良好，需补齐尺码说明与主图 brief"},
                "compliance": {"status": "warning" if sku == "SKU-D" else "pass"},
            },
            created_by="上新-小李", owner_role="listing",
        )
        store.add_step(listing_id, "Listing Planner", "completed", summary="生成渠道上新清单、任务草稿与内容 brief")
        store.add_evidence(listing_id, "listing_plan", source_id=f"{sku}-listing", snippet="尺码表与主图 brief 需要运营确认", location="上新清单")
        listing_approval_id = store.create_approval(listing_id, f"审批上新方案 · {sku}", requested_by="Listing Planner", diff=_listing_diff(sku))
        store.complete_handoff(handoff["id"], listing_id)
        if review:
            store.decide_approval(listing_approval_id, "approved", decided_by="主决策-王总", comment="上新方案通过，进入发布与复盘")
            review_id = f"review_{workflow_id}"
            store.create_workflow(
                review_id, "post_launch_review", f"上线复盘 · {sku}", status="pending_approval", sku=sku, channel=channel,
                result={
                    "source_listing_workflow_id": listing_id, "sku": sku, "channel": channel,
                    "agent_summary": "实际销量略低于基线，退货率高于预期；建议补充尺码信息并进入复盘审批。",
                    "variance": {"actual_units": 86, "expected_units": 110, "return_rate_delta": 0.07},
                    "findings": [{"code": "return_rate_above_plan", "message": "退货率高于选品基线"}],
                },
                created_by="Review Analyst", owner_role="manager",
            )
            store.add_step(review_id, "Review Analyst", "completed", summary="对比基线与实际销量/退货/评分，生成规则建议")
            store.create_approval(review_id, f"审批上线复盘与规则修正建议 · {sku}", requested_by="Review Analyst", diff=_review_diff())


def _ensure_review_stage_listing() -> None:
    listing = store.get_workflow("listing_selection_demo_e")
    if not listing or listing.get("status") == "approved":
        return
    for approval in listing.get("approvals") or []:
        if approval.get("status") == "pending":
            store.decide_approval(approval["id"], "approved", decided_by="主决策-王总", comment="上新方案通过，进入发布与复盘")


def _seed_collaboration() -> None:
    accounts = team_accounts()
    manager_account = next((item for item in accounts if item.get("username") == "manager"), None)
    if manager_account and not list_comments("demo", "selection_demo_b"):
        create_comment("selection_demo_b", "@上新-小李 请先核对 SKU-B 的尺码表和主图 brief，确认缺什么再进审批。", public_user(manager_account))
    if not any(item.get("workflow_id") == "selection_demo_a" and item.get("source") == "case_nudge" for item in store.list_reminders(limit=500)):
        store.create_reminder(
            "selection_demo_a", "请今天 18:00 前确认 SKU-A 的选品结论和风险项",
            target_role="operator", level="attention", created_by="主决策-王总",
            source="case_nudge", dedupe_key="case_seed_nudge:selection_demo_a",
        )


def seed_demo_cases() -> dict[str, Any]:
    """Create five cases in different queues; existing case ids are untouched."""
    _seed_selection("selection_demo_a", "SKU-A", confirmed=False, approved=False, actor="运营-小张", handoff_status="pending")
    _seed_selection("selection_demo_b", "SKU-B", confirmed=True, approved=False, actor="运营-小张", handoff_status="pending")
    _seed_selection("selection_demo_c", "SKU-C", confirmed=True, approved=True, actor="运营-小张", handoff_status="pending")
    _seed_selection("selection_demo_d", "SKU-D", confirmed=True, approved=True, actor="运营-小张", handoff_status="accepted", listing_status="pending_approval")
    _seed_selection("selection_demo_e", "SKU-E", confirmed=True, approved=True, actor="运营-小张", handoff_status="accepted", listing_status="pending_approval", review=True)
    _ensure_diffs("selection_demo_b", _selection_diff("SKU-B"))
    _ensure_diffs("listing_selection_demo_d", _listing_diff("SKU-D"))
    _ensure_diffs("review_selection_demo_e", _review_diff())
    _ensure_review_stage_listing()
    _seed_collaboration()
    return {"seeded": ["selection_demo_a", "selection_demo_b", "selection_demo_c", "selection_demo_d", "selection_demo_e"]}


if __name__ == "__main__":
    print(seed_demo_cases())
