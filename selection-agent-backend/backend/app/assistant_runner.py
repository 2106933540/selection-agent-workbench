"""Synchronous execution adapters for AI assistant skills.

The runner reuses the same services as the professional workbench. It never
approves or publishes; approval boundaries remain in the underlying workflows.
"""

from __future__ import annotations

from typing import Any


def _selection_run(goal: str, context: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    from app.agent.loop import AgentRunner
    from app.llm import get_llm_client
    from app.usage import usage_summary
    from app.workflows.adapters import import_selection_session

    pack_id = str(context.get("industry_pack") or "apparel")
    raw_text = str(context.get("selection_raw_text") or context.get("raw_text") or "")
    file_names = context.get("file_names") if isinstance(context.get("file_names"), list) else []
    if not raw_text and not file_names:
        from app.main import list_samples
        samples = list_samples(pack_id, _user=user).get("samples") or []
        preferred = ["竞品商品卡.txt", "评论摘录.csv", "价格表.csv", "供应商报价.csv", "退货原因.csv", "类目趋势笔记.md"]
        available = {str(item.get("file_name")) for item in samples}
        file_names = [name for name in preferred if name in available] or [
            str(item.get("file_name")) for item in samples
            if not item.get("is_dirty_sample") and item.get("material_type") != "unsupported"
        ][:6]
    if not raw_text and not file_names:
        raise ValueError("没有可用于选品分析的商品资料")
    message = str(context.get("selection_message") or goal or "请分析当前资料，输出选品结论、风险和待办")
    runner = AgentRunner(get_llm_client())
    state = runner.run(
        user_message=message,
        file_names=file_names,
        file_types=context.get("file_types") if isinstance(context.get("file_types"), dict) else {},
        data_source="file",
        raw_text=raw_text or None,
    )
    report = state.artifacts.get("report") if isinstance(state.artifacts, dict) else None
    if not isinstance(report, dict) or not report:
        raise ValueError("选品 Agent 未返回结构化报告")
    actor = str(user.get("name") or user.get("username") or "assistant")
    imported = import_selection_session(state.session_id, actor=actor)
    workflow_id = str(imported.get("id") or f"selection_{state.session_id}")
    dataset_id = str(context.get("dataset_id") or "")
    dataset_ids = [str(item) for item in (context.get("dataset_ids") or []) if item] or ([dataset_id] if dataset_id else [])
    if dataset_id or dataset_ids:
        from app.workflows import store
        workflow = store.get_workflow(workflow_id)
        if workflow:
            workflow_context = dict(workflow.get("context") or {})
            workflow_context.update({
                "dataset_id": dataset_id, "dataset_name": str(context.get("dataset_name") or ""),
                "dataset_row_count": int(context.get("dataset_row_count") or 0),
                "dataset_quality_score": float(context.get("dataset_quality_score") or 0),
                "dataset_ids": dataset_ids, "datasets": context.get("datasets") or [],
            })
            store.update_workflow(workflow_id, context=workflow_context)
    usage = usage_summary(state.usage)
    trace = [event.model_dump() for event in state.trace]
    selection = {
        "sessionId": state.session_id,
        "status": state.status,
        "finalAnswer": state.final_answer,
        "report": report,
        "usage": usage,
        "trace": trace,
        "inputLabel": f"数据集 · {context.get('dataset_name')}" if dataset_id else ("AI 助理 · 当前上传资料" if raw_text else "AI 助理 · 内置合成样例"),
        "packId": pack_id,
    }
    return {
        "status": "waiting_confirmation",
        "workflow_id": workflow_id,
        "result": {
            "selection": selection,
            "selection_workflow_id": workflow_id,
        },
    }


def _listing_run(goal: str, context: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    from app.listing import ListingWorkflowRequest, run_listing_workflow

    selection = context.get("selection") if isinstance(context.get("selection"), dict) else {}
    report = context.get("selection_report") or selection.get("report")
    if not isinstance(report, dict) or not report:
        raise ValueError("上新需要已确认的选品报告")
    sku = str(context.get("listing_sku") or (context.get("listing") or {}).get("sku") or "")
    channel = str(context.get("channel") or (context.get("listing") or {}).get("channel") or "")
    materials = context.get("materials") if isinstance(context.get("materials"), list) else []
    request = ListingWorkflowRequest(
        selection_report=report,
        selected_sku=sku,
        channel=channel,
        materials=materials,
        pack_id=str(context.get("industry_pack") or "apparel"),
        selection_session_id=selection.get("session_id"),
        handoff_id=context.get("handoff_id"),
    )
    result = run_listing_workflow(request, user=user)
    return {"status": "waiting_approval", "workflow_id": result.get("workflow_id"), "result": {"listing": result}}


def _market_run(goal: str, context: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    from app.market import MarketCompareRequest, compare_market

    market = context.get("market") if isinstance(context.get("market"), dict) else {}
    segments = market.get("segments") if isinstance(market.get("segments"), list) else context.get("market_segments")
    if not isinstance(segments, list) or len(segments) < 2:
        raise ValueError("市场对比需要两组 CSV")
    request = MarketCompareRequest(
        platform=str(market.get("platform") or "淘宝"),
        category=str(market.get("category") or "运营对比"),
        segments=segments,
        source_note=str(market.get("source_note") or ""),
        pack_id=str(context.get("industry_pack") or "apparel"),
    )
    result = compare_market(request, _user=user)
    return {"status": "waiting_approval", "workflow_id": result.get("workflow_id"), "result": {"market": result}}


def _voice_run(goal: str, context: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    from app.ops import FeedbackPayload, analyze_voice

    feedback = context.get("feedback") if isinstance(context.get("feedback"), list) else []
    if not feedback:
        raise ValueError("客服归因需要客服样本")
    payload = FeedbackPayload(items=feedback, kind="全部", pack_id=str(context.get("industry_pack") or "apparel"))
    result = analyze_voice(payload, user=user)
    return {"status": "completed", "workflow_id": result.get("workflow_id"), "result": {"voice": result}}


def _review_run(goal: str, context: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    from app.workflows.review import ReviewRequest, run_review

    review = context.get("review") if isinstance(context.get("review"), dict) else {}
    if not review.get("workflow_id"):
        raise ValueError("上线复盘需要一条已生成的上新方案")
    if review.get("actual_units_sold") is None or review.get("actual_return_rate") is None:
        raise ValueError("上线复盘需要实际销量和退货率")
    request = ReviewRequest(
        workflow_id=str(review["workflow_id"]),
        actual_units_sold=int(review["actual_units_sold"]),
        actual_return_rate=float(review["actual_return_rate"]),
        actual_rating=review.get("actual_rating"),
        period_days=int(review.get("period_days") or 30),
        notes=str(review.get("notes") or ""),
    )
    result = run_review(request)
    return {"status": "waiting_approval", "workflow_id": result.get("workflow_id"), "result": {"review": result}}


def execute_skill(skill_id: str, goal: str, context: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    runners = {
        "selection": _selection_run,
        "listing": _listing_run,
        "market": _market_run,
        "voice": _voice_run,
        "review": _review_run,
    }
    runner = runners.get(skill_id)
    if not runner:
        raise ValueError(f"技能 {skill_id} 不可以自动执行")
    return runner(goal, context, user)
