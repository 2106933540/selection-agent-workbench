"""Case-centric business read model for the team workbench.

A case is the business thread behind one SKU/channel: selection → operator
confirmation → manager approval → listing handoff → listing approval → review.
The underlying workflow stores remain the source of truth; this module joins
them into a role-aware queue and decision-record view.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from typing import Any

from app import case_policy, dataset_service
from app.case_collab import comments_by_case, list_comments
from app.platform_db import AssistantTask, session_scope
from app.workflows import store

ROLE_LABELS = {"operator": "运营", "manager": "主决策", "listing": "上新", "admin": "管理员"}



def _short_summary(value: Any, limit: int = 260) -> str:
    text = str(value or "")
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    candidate = ""
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith(("#", "|", "---", "- ", "* ")):
            continue
        candidate = re.sub(r"^\s*#{1,6}\s*", "", line)
        candidate = re.sub(r"[*_`>|]", "", candidate)
        candidate = re.sub(r"\s+", " ", candidate).strip()
        if candidate:
            break
    if not candidate:
        candidate = re.sub(r"[#*_`>|]", "", text)
        candidate = re.sub(r"\s+", " ", candidate).strip()
    return candidate if len(candidate) <= limit else candidate[:limit].rstrip() + "…"

def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def _hours_since(value: Any, now: datetime) -> float:
    parsed = _parse_dt(value)
    return round((now - parsed).total_seconds() / 3600, 1) if parsed else 0.0


def _dict(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _stage(stage: str, stage_key: str, next_role: str | None, next_action: str, action_type: str = "none", status: str = "open") -> dict[str, Any]:
    return {
        "stage": stage,
        "stage_key": stage_key,
        "next_role": next_role,
        "next_role_label": ROLE_LABELS.get(next_role or "", "—"),
        "next_action": next_action,
        "action_type": action_type,
        "status": status,
    }


def _review_stage(review: dict[str, Any] | None) -> dict[str, Any]:
    if not review:
        return _stage("待进入上线复盘", "review", "listing", "查看上新结果", "open_listing")
    status = str(review.get("status") or "")
    if status == "approved":
        return _stage("已完成", "completed", None, "查看复盘结果", "open_workflow", "completed")
    if status in {"rejected", "failed", "cancelled"}:
        return _stage("复盘被驳回", "rejected", "manager", "查看驳回原因", "open_workflow", "rejected")
    return _stage("待主决策审批复盘", "manager_review", "manager", "审批复盘结论", "open_approvals")


def _listing_stage(listing: dict[str, Any] | None, review: dict[str, Any] | None) -> dict[str, Any]:
    if not listing:
        return _stage("待生成上新方案", "listing_generate", "listing", "生成上新方案", "open_listing")
    if review:
        return _review_stage(review)
    status = str(listing.get("status") or "")
    if status in {"rejected", "failed", "cancelled"}:
        return _stage("上新方案被驳回", "rejected", "listing", "查看驳回原因", "open_listing", "rejected")
    if status == "approved":
        return _stage("待检查并提交发布", "listing_publish", "listing", "检查并提交发布", "open_listing")
    return _stage("待主决策审批上新方案", "manager_listing", "manager", "审批上新方案", "open_approvals")


def _selection_stage(selection: dict[str, Any], handoff: dict[str, Any] | None, listing: dict[str, Any] | None, review: dict[str, Any] | None) -> dict[str, Any]:
    status = str(selection.get("status") or "")
    context = _dict(selection.get("context"))
    if status in {"rejected", "failed", "cancelled"}:
        return _stage("选品结论被驳回", "rejected", "operator", "查看驳回原因", "open_workflow", "rejected")
    if not context.get("operator_confirmed") and status not in {"approved"}:
        return _stage("待运营确认", "operator_confirm", "operator", "确认选品结论", "confirm_selection")
    if status != "approved":
        return _stage("待主决策审批", "manager_selection", "manager", "审批选品结论", "open_approvals")
    if not handoff:
        return _stage("待生成上新交接", "manager_handoff", "manager", "生成上新交接", "open_approvals")
    if handoff.get("status") == "pending":
        return _stage("待上新接手", "listing_handoff", "listing", "接手上新案件", "accept_handoff")
    if not listing:
        return _stage("待生成上新方案", "listing_generate", "listing", "生成上新方案", "open_listing")
    return _listing_stage(listing, review)


def _market_stage(market: dict[str, Any]) -> dict[str, Any]:
    status = str(market.get("status") or "")
    if status == "approved":
        return _stage("已完成", "completed", None, "查看市场对比", "open_workflow", "completed")
    if status in {"rejected", "failed", "cancelled"}:
        return _stage("市场对比被驳回", "rejected", "manager", "查看驳回原因", "open_workflow", "rejected")
    return _stage("待主决策审批市场对比", "manager_market", "manager", "审批市场对比", "open_approvals")


def _task_item(task: AssistantTask) -> dict[str, Any]:
    try:
        plan = json.loads(task.plan_json or "{}")
    except json.JSONDecodeError:
        plan = {}
    return {
        "id": task.id, "goal": task.goal, "skill_id": task.skill_id,
        "skill_label": plan.get("skill", {}).get("label") or task.skill_id,
        "status": task.status, "message": task.message, "workflow_id": task.workflow_id,
        "created_at": task.created_at.isoformat() if isinstance(task.created_at, datetime) else str(task.created_at or ""),
        "updated_at": task.updated_at.isoformat() if isinstance(task.updated_at, datetime) else str(task.updated_at or ""),
        "result": json.loads(task.result_json or "{}") if task.result_json else {},
    }


def _load_tasks(org: str) -> list[AssistantTask]:
    with session_scope() as db:
        return db.query(AssistantTask).filter(AssistantTask.org_id == org).order_by(AssistantTask.created_at.desc()).limit(300).all()


def _load_snapshot() -> dict[str, Any]:
    rows = store.list_workflows(limit=100)
    workflows: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row.get("type") in {"selection", "listing", "post_launch_review", "market_comparison"}:
            full = store.get_workflow(str(row["id"]))
            if full:
                workflows[str(full["id"])] = full
    handoffs = store.list_handoffs(limit=200)
    return {"workflows": workflows, "handoffs": handoffs}


def _build_case(
    kind: str,
    *,
    selection: dict[str, Any] | None,
    selection_handoff: dict[str, Any] | None,
    listing: dict[str, Any] | None,
    review: dict[str, Any] | None,
    market: dict[str, Any] | None,
    all_handoffs: dict[str, dict[str, Any]],
    tasks: list[AssistantTask],
    policy: dict[str, Any],
) -> dict[str, Any]:
    root = selection or listing or market or review
    if not root:
        raise ValueError("case root workflow is required")
    now = datetime.now(timezone.utc)
    if kind == "selection":
        stage = _selection_stage(selection or {}, selection_handoff, listing, review)
    elif kind == "listing":
        stage = _listing_stage(listing, review)
    elif kind == "market":
        stage = _market_stage(market or {})
    else:
        stage = _review_stage(review)
    result = _dict(root.get("result"))
    metrics = _dict(result.get("metrics"))
    plan = _dict(result.get("plan"))
    compliance = _dict(result.get("compliance"))
    workflow_ids = [str(item["id"]) for item in (selection, listing, review, market) if item]
    selection_id = str(selection["id"]) if selection else ""
    listing_id = str(listing["id"]) if listing else ""
    review_id = str(review["id"]) if review else ""
    handoff = selection_handoff
    handoff_id = str(handoff.get("id") or "") if handoff else ""
    sku = str(root.get("sku") or (listing or {}).get("sku") or (review or {}).get("sku") or "")
    product_name = str(result.get("product_name") or (listing or {}).get("result", {}).get("product_name") or (review or {}).get("result", {}).get("sku") or sku)
    channel = str(root.get("channel") or (listing or {}).get("channel") or "")
    title = f"{sku} · {product_name}" if sku and product_name and product_name != sku else (root.get("title") or sku or "运营案件")
    if kind == "market":
        title = str(root.get("title") or "市场对比")
    tasks_for_case = [task for task in tasks if str(task.workflow_id or "") in workflow_ids]
    dataset_id = str(_dict((selection or root).get("context")).get("dataset_id") or "")
    dataset_ids = [str(item) for item in _dict((selection or root).get("context")).get("dataset_ids") or [] if item]
    if dataset_id and dataset_id not in dataset_ids:
        dataset_ids.insert(0, dataset_id)
    evidence_count = sum(len(item.get("evidence") or []) for item in (selection, listing, review, market) if item)
    artifact_count = sum(len(item.get("artifacts") or []) for item in (selection, listing, review, market) if item)
    pending_approvals = []
    for item in (selection, listing, review, market):
        if item:
            pending_approvals.extend([approval for approval in item.get("approvals") or [] if approval.get("status") == "pending"])
    updated_candidates = [str(item.get("updated_at") or "") for item in (selection, listing, review, market) if item]
    updated_at = max(updated_candidates) if updated_candidates else str(root.get("updated_at") or "")
    created_candidates = [str(item.get("created_at") or "") for item in (selection, listing, review, market) if item]
    created_at = min(created_candidates) if created_candidates else str(root.get("created_at") or "")
    next_role = stage.get("next_role")
    sla = {"operator": policy["operator_sla_hours"], "manager": policy["manager_sla_hours"], "listing": policy["listing_sla_hours"]}.get(str(next_role or ""), 24.0)
    updated_dt = _parse_dt(updated_at) or now
    due_dt = updated_dt + timedelta(hours=sla)
    overdue = bool(stage.get("status") == "open" and now > due_dt)
    risk_total = metrics.get("risk_total")
    risk_level = "high" if isinstance(risk_total, (int, float)) and risk_total >= 3 else "warning" if isinstance(risk_total, (int, float)) and risk_total >= 1 else str(plan.get("risk_level") or "low")
    return {
        "id": str(root["id"]),
        "kind": kind,
        "title": title,
        "sku": sku,
        "product_name": product_name,
        "channel": channel,
        **stage,
        "summary": _short_summary(result.get("final_answer") or result.get("agent_summary") or plan.get("summary") or _dict(result.get("recommendation")).get("summary") or ""),
        "risk_level": risk_level,
        "created_by": root.get("created_by") or "",
        "created_at": created_at,
        "updated_at": updated_at,
        "age_hours": _hours_since(updated_at, now),
        "due_at": due_dt.isoformat(),
        "sla_hours": sla,
        "overdue": overdue,
        "evidence_count": evidence_count,
        "artifact_count": artifact_count,
        "pending_approval_count": len(pending_approvals),
        "selection_workflow_id": selection_id or None,
        "selection_session_id": str((_dict((selection or {}).get("context")).get("session_id")) or "") or None,
        "handoff_id": handoff_id or None,
        "listing_workflow_id": listing_id or None,
        "review_workflow_id": review_id or None,
        "market_workflow_id": str(market["id"]) if market else None,
        "workflow_ids": workflow_ids,
        "policy_checks": case_policy.policy_checks(metrics, policy),
        "policy_status": case_policy.policy_status(case_policy.policy_checks(metrics, policy)),
        "key_metrics": {
            "gross_margin_rate": metrics.get("gross_margin_rate"),
            "expected_gross_margin_rate": metrics.get("expected_gross_margin_rate"),
            "risk_total": risk_total,
            "recommend_count": metrics.get("recommend_count"),
            "sku_count": metrics.get("sku_count"),
            "readiness_score": plan.get("readiness_score"),
            "compliance_status": compliance.get("status"),
            "actual_units_sold": (result.get("variance") or {}).get("actual_units"),
            "return_rate_delta": (result.get("variance") or {}).get("return_rate_delta"),
        },
        "dataset_id": dataset_id or None,
        "dataset_name": str(_dict((selection or root).get("context")).get("dataset_name") or ""),
        "dataset": None,
        "dataset_ids": dataset_ids,
        "datasets": [],
        "tasks": [_task_item(task) for task in tasks_for_case],
    }


def _enrich_dataset_source(item: dict[str, Any], org: str, policy: dict[str, Any]) -> None:
    ids = item.get("dataset_ids") or ([item["dataset_id"]] if item.get("dataset_id") else [])
    ids = [str(value) for value in ids if value]
    item["dataset_ids"] = ids
    item["datasets"] = [dataset for dataset in (dataset_service.dataset_for_case(org, value) for value in ids) if dataset]
    product = next((dataset for dataset in item["datasets"] if dataset.get("kind") == "product"), None)
    item["dataset"] = product or (item["datasets"][0] if item["datasets"] else None)
    item["dataset_name"] = item["dataset"]["name"] if item["dataset"] else ""
    if ids and item.get("key_metrics", {}).get("gross_margin_rate") is None:
        values = dataset_service.metric_values(org, ids)
        margin = values.get("gross_margin_rate")
        if margin is not None:
            item["key_metrics"]["gross_margin_rate"] = margin
            item["policy_checks"] = case_policy.policy_checks(item["key_metrics"], policy)
            item["policy_status"] = case_policy.policy_status(item["policy_checks"])


def list_cases(user: dict[str, Any], *, scope: str = "mine") -> dict[str, Any]:
    now = datetime.now(timezone.utc)
    snapshot = _load_snapshot()
    workflows = snapshot["workflows"]
    handoffs = snapshot["handoffs"]
    org = str((user.get("scope") or {}).get("org") or "demo")
    tasks = _load_tasks(org)
    comments = comments_by_case(org)
    policy = case_policy.get_policy(org)
    by_selection: dict[str, dict[str, Any]] = {}
    for handoff in handoffs:
        key = str(handoff.get("selection_workflow_id") or "")
        if key and key not in by_selection:
            by_selection[key] = handoff
    listing_by_id = {key: item for key, item in workflows.items() if item.get("type") == "listing"}
    review_by_listing: dict[str, dict[str, Any]] = {}
    attached_listings: set[str] = set()
    attached_reviews: set[str] = set()
    for handoff in handoffs:
        selection_id = str(handoff.get("selection_workflow_id") or "")
        listing_id = str(handoff.get("listing_workflow_id") or "")
        if selection_id and listing_id and listing_id in listing_by_id:
            attached_listings.add(listing_id)
    for key, item in workflows.items():
        if item.get("type") != "post_launch_review":
            continue
        source_listing = str(_dict(item.get("result")).get("source_listing_workflow_id") or _dict(item.get("context")).get("source_listing_workflow_id") or "")
        if source_listing and source_listing in listing_by_id:
            review_by_listing.setdefault(source_listing, item)
            attached_reviews.add(key)
    cases: list[dict[str, Any]] = []
    for key, item in workflows.items():
        if item.get("type") != "selection":
            continue
        handoff = by_selection.get(key)
        listing_id = str((handoff or {}).get("listing_workflow_id") or "")
        listing = listing_by_id.get(listing_id) if listing_id else None
        if listing is None and handoff and handoff.get("status") == "accepted":
            listing = next((candidate for candidate in listing_by_id.values() if str(_dict(candidate.get("context")).get("handoff_id") or "") == str(handoff.get("id") or "")), None)
        review = review_by_listing.get(str(listing["id"])) if listing else None
        cases.append(_build_case("selection", selection=item, selection_handoff=handoff, listing=listing, review=review, market=None, all_handoffs=by_selection, tasks=tasks, policy=policy))
    for key, item in workflows.items():
        if item.get("type") == "listing" and key not in attached_listings:
            review = review_by_listing.get(key)
            cases.append(_build_case("listing", selection=None, selection_handoff=None, listing=item, review=review, market=None, all_handoffs=by_selection, tasks=tasks, policy=policy))
        elif item.get("type") == "market_comparison":
            cases.append(_build_case("market", selection=None, selection_handoff=None, listing=None, review=None, market=item, all_handoffs=by_selection, tasks=tasks, policy=policy))
        elif item.get("type") == "post_launch_review" and key not in attached_reviews:
            cases.append(_build_case("review", selection=None, selection_handoff=None, listing=None, review=item, market=None, all_handoffs=by_selection, tasks=tasks, policy=policy))
    user_id = str(user.get("id") or user.get("username") or "")
    for item in cases:
        _enrich_dataset_source(item, org, policy)
        item["my_action"] = bool(item.get("next_role") == user.get("role"))
        item["comment_count"] = len(comments.get(item["id"], []))
        item["mentions_me"] = sum(1 for comment in comments.get(item["id"], []) if comment.get("author_id") != user_id and any(mention.get("id") == user_id for mention in comment.get("mentions") or []))
    filtered = [item for item in cases if not scope or scope == "all" or item["my_action"]]
    filtered.sort(key=lambda item: (not item["overdue"], item.get("status") != "open", -( _parse_dt(item.get("updated_at")) or now).timestamp()))
    summary = {
        "mine": sum(1 for item in cases if item["my_action"] and item.get("status") == "open"),
        "overdue": sum(1 for item in cases if item.get("overdue") and item.get("status") == "open"),
        "open": sum(1 for item in cases if item.get("status") == "open"),
        "completed": sum(1 for item in cases if item.get("status") == "completed"),
        "total": len(cases),
    }
    return {"cases": filtered, "summary": summary, "role": user.get("role"), "scope": scope}


def get_case(case_id: str, user: dict[str, Any]) -> dict[str, Any] | None:
    snapshot = _load_snapshot()
    workflows = snapshot["workflows"]
    root = workflows.get(case_id)
    if not root:
        return None
    org = str((user.get("scope") or {}).get("org") or "demo")
    tasks = _load_tasks(org)
    comments = list_comments(org, case_id)
    policy = case_policy.get_policy(org)
    listing_by_id = {key: item for key, item in workflows.items() if item.get("type") == "listing"}
    review_by_listing: dict[str, dict[str, Any]] = {}
    for key, item in workflows.items():
        if item.get("type") == "post_launch_review":
            source = str(_dict(item.get("result")).get("source_listing_workflow_id") or _dict(item.get("context")).get("source_listing_workflow_id") or "")
            if source:
                review_by_listing[source] = item
    kind = str(root.get("type") or "selection")
    selection = root if kind == "selection" else None
    listing = root if kind == "listing" else None
    review = root if kind == "post_launch_review" else None
    market = root if kind == "market_comparison" else None
    handoffs = [item for item in snapshot["handoffs"] if str(item.get("selection_workflow_id") or "") == case_id]
    handoff = next((item for item in handoffs if item.get("status") != "cancelled"), handoffs[0] if handoffs else None)
    if selection and handoff and handoff.get("listing_workflow_id"):
        listing = listing_by_id.get(str(handoff["listing_workflow_id"]))
    if selection and handoff and listing is None:
        listing = next((candidate for candidate in listing_by_id.values() if str(_dict(candidate.get("context")).get("handoff_id") or "") == str(handoff.get("id") or "")), None)
    if listing:
        review = review_by_listing.get(str(listing["id"]))
    if selection is None and kind == "post_launch_review":
        listing = None
    built = _build_case(
        "selection" if selection else ("listing" if kind == "listing" else ("market" if kind == "market_comparison" else "review")),
        selection=selection, selection_handoff=handoff, listing=listing, review=review, market=market, all_handoffs={case_id: handoff} if handoff else {}, tasks=tasks, policy=policy,
    )
    _enrich_dataset_source(built, org, policy)
    built["lineage"] = dataset_service.lineage_metrics(org, built.get("dataset_ids") or [])
    built["my_action"] = bool(built.get("next_role") == user.get("role"))
    linked = [item for item in (selection, listing, review, market) if item]
    evidence = []
    approvals = []
    timeline = []
    for item in linked:
        evidence.extend(item.get("evidence") or [])
        approvals.extend(item.get("approvals") or [])
        timeline.append({"at": item.get("created_at"), "kind": "workflow", "title": f"创建 {item.get('title')}", "by": item.get("created_by") or ""})
        for event in item.get("events") or []:
            if event.get("event_type") in {"handoff", "operator_confirmed", "selection_confirmed", "approval_requested"}:
                timeline.append({"at": event.get("created_at"), "kind": event.get("event_type"), "title": event.get("event_type"), "by": event.get("agent") or ""})
        for approval in item.get("approvals") or []:
            timeline.append({"at": approval.get("created_at"), "kind": "approval_requested", "title": f"发起审批：{approval.get('title')}", "by": approval.get("requested_by") or ""})
            if approval.get("status") in {"approved", "rejected"}:
                decision_label = "批准" if approval.get("status") == "approved" else "驳回"
                reason = str(approval.get("comment") or "").strip()
                timeline.append({"at": approval.get("decided_at"), "kind": "approval_decided", "title": f"{decision_label}：{approval.get('title')}" + (f" · {reason}" if reason else ""), "by": approval.get("decided_by") or ""})
    for hand in handoffs:
        timeline.append({"at": hand.get("created_at"), "kind": "handoff", "title": "创建上新交接", "by": hand.get("created_by") or ""})
        if hand.get("accepted_at"):
            timeline.append({"at": hand.get("accepted_at"), "kind": "handoff_accepted", "title": "上新接手", "by": hand.get("accepted_by") or ""})
    for task in built.get("tasks") or []:
        timeline.append({"at": task.get("created_at"), "kind": "ai_task", "title": f"AI 任务：{task.get('goal')}", "by": task.get("skill_label") or ""})
    timeline = [item for item in timeline if item.get("at")]
    timeline.sort(key=lambda item: item.get("at") or "", reverse=True)
    return {
        **built,
        "handoff": handoff,
        "handoffs": handoffs,
        "approvals": approvals,
        "evidence": evidence,
        "comments": comments,
        "reminders": [item for item in store.list_reminders(limit=500) if str(item.get("workflow_id") or "") in set(built.get("workflow_ids") or []) | {case_id}],
        "timeline": timeline[:80],
        "workflows": [
            {"id": item.get("id"), "type": item.get("type"), "title": item.get("title"), "status": item.get("status"), "current_step": item.get("current_step"), "sku": item.get("sku"), "created_at": item.get("created_at"), "updated_at": item.get("updated_at")}
            for item in linked
        ],
    }
