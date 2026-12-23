"""把选品/上新/复盘结果适配到统一工作流存储。"""

from __future__ import annotations

from typing import Any

from app.usage import usage_summary
from app.workflows import store


def _diff(new_fields: dict[str, Any], old_fields: dict[str, Any] | None) -> dict[str, Any]:
    old_fields = old_fields or {}
    items = []
    for field, after in new_fields.items():
        before = old_fields.get(field)
        if before != after:
            items.append({"field": field, "before": before, "after": after})
    return {"kind": "update" if old_fields else "new", "items": items}


def _listing_plan_fields(result: dict[str, Any]) -> dict[str, Any]:
    plan = result.get("plan") or {}
    return {
        "准备度": f"{plan.get('readiness_score', 0)}%",
        "资料缺口": "；".join(str(item) for item in plan.get("gaps") or []),
        "任务草案数": len(plan.get("task_drafts") or []),
        "渠道检查": "；".join(
            f"{item.get('label', '')}:{item.get('status', '')}" for item in plan.get("checklist") or []
        ),
    }


def _listing_content_fields(result: dict[str, Any]) -> dict[str, Any]:
    content = result.get("content") or {}
    return {
        "标题": str(content.get("title") or ""),
        "卖点": " / ".join(str(item) for item in content.get("selling_points") or []),
        "主图/详情 brief": str(content.get("image_brief") or ""),
        "待核验宣称": " / ".join(str(item) for item in content.get("claims") or []),
    }


def _listing_compliance_fields(result: dict[str, Any]) -> dict[str, Any]:
    compliance = result.get("compliance") or {}
    return {
        "合规状态": str(compliance.get("status") or ""),
        "问题": "；".join(str(item.get("message") or "") for item in compliance.get("issues") or []),
    }


def persist_listing_result(result: dict[str, Any], events: list[dict[str, Any]] | None = None, actor: str = "", handoff_id: str | None = None) -> str:
    workflow_id = str(result.get("workflow_id") or "")
    if not workflow_id:
        raise ValueError("missing workflow_id")
    sku = str(result.get("sku") or "")
    channel = str(result.get("channel") or "")
    title = f"上新方案 · {sku}"
    store.create_workflow(
        workflow_id,
        "listing",
        title,
        status="pending_approval",
        sku=sku,
        channel=channel,
        context={
            "selection_session_id": result.get("selection_session_id"),
            "pack_id": result.get("pack_id", "apparel"),
            "rules_version": result.get("rules_version", ""),
            "approval_required": result.get("approval_required", True),
            "handoff_id": handoff_id or "",
        },
        result=result,
        usage=result.get("usage") or {},
        created_by=actor,
        owner_role="listing",
    )
    for step in result.get("steps") or []:
        store.add_step(
            workflow_id,
            str(step.get("agent") or ""),
            str(step.get("status") or "completed"),
            float(step.get("duration_ms") or 0),
            str(step.get("summary") or ""),
            str(step.get("source") or ""),
            step.get("usage") or {},
        )
    if events:
        for event in events:
            store.add_event(
                workflow_id,
                str(event.get("type") or "handoff"),
                str(event.get("agent") or ""),
                {key: value for key, value in event.items() if key not in {"type", "agent"}},
            )
    else:
        for step in result.get("steps") or []:
            store.add_event(
                workflow_id,
                "handoff",
                str(step.get("agent") or ""),
                {"status": step.get("status"), "summary": step.get("summary")},
            )

    previous = store.previous_listing_result(sku, channel, workflow_id)
    plan_artifact_id = store.add_artifact(workflow_id, "listing_plan", result.get("plan") or {}, created_by="Listing Planner")
    content_artifact_id = store.add_artifact(workflow_id, "listing_content", result.get("content") or {}, created_by="Content Creator")
    compliance_artifact_id = store.add_artifact(workflow_id, "compliance_review", result.get("compliance") or {}, created_by="Compliance Reviewer")

    for item in (result.get("plan") or {}).get("risk_notes") or []:
        store.add_evidence(workflow_id, "selection_risk", str(item.get("rule") or ""), str(item.get("evidence") or ""), "listing plan")
    for issue in (result.get("compliance") or {}).get("issues") or []:
        store.add_evidence(workflow_id, "compliance_issue", str(issue.get("field") or ""), str(issue.get("message") or ""), "compliance review")

    previous_plan = _listing_plan_fields(previous or {}) if previous else {}
    previous_content = _listing_content_fields(previous or {}) if previous else {}
    previous_compliance = _listing_compliance_fields(previous or {}) if previous else {}
    store.create_approval(
        workflow_id,
        "确认上新检查清单、缺口与任务草案",
        artifact_id=plan_artifact_id,
        artifact_type="listing_plan",
        diff=_diff(_listing_plan_fields(result), previous_plan),
        requested_by="Listing Planner",
    )
    store.create_approval(
        workflow_id,
        "确认标题、卖点、主图/详情 brief 与待核验宣称",
        artifact_id=content_artifact_id,
        artifact_type="listing_content",
        diff=_diff(_listing_content_fields(result), previous_content),
        requested_by="Content Creator",
    )
    store.create_approval(
        workflow_id,
        "确认合规预审结果",
        artifact_id=compliance_artifact_id,
        artifact_type="compliance_review",
        diff=_diff(_listing_compliance_fields(result), previous_compliance),
        requested_by="Compliance Reviewer",
    )
    store.update_workflow(workflow_id, current_step="human_approval")
    return workflow_id


def _selection_diff_fields(result: dict[str, Any]) -> dict[str, Any]:
    metrics = result.get("metrics") or {}
    return {
        "SKU 数": metrics.get("sku_count"),
        "建议主推": metrics.get("recommend_count"),
        "风险": metrics.get("risk_total"),
        "数据缺口": metrics.get("data_gap_count"),
        "待办": metrics.get("todo_count"),
    }


def import_selection_session(session_id: str, actor: str = "") -> dict[str, Any]:
    from app.agent.loop import AgentRunner

    state = AgentRunner.load_state(session_id)
    if state is None:
        raise KeyError(session_id)
    workflow_id = f"selection_{session_id}"
    existing = store.get_workflow(workflow_id)
    if existing:
        return existing
    report = state.artifacts.get("report") or {}
    metrics = report.get("metrics") or {}
    first_conclusion = (report.get("conclusions") or [{}])[0] if report.get("conclusions") else {}
    sku = str(first_conclusion.get("sku") or "")
    usage = usage_summary(state.usage)
    result = {
        "session_id": session_id,
        "pack_id": state.pack_id,
        "status": state.status,
        "sku": sku,
        "product_name": str(first_conclusion.get("product_name") or ""),
        "metrics": metrics,
        "final_answer": state.final_answer,
        "usage": usage,
    }
    store.create_workflow(
        workflow_id,
        "selection",
        f"选品分析 · {sku or session_id}",
        status="pending_approval",
        sku=sku,
        context={"session_id": session_id, "route": state.route, "pack_id": state.pack_id},
        result=result,
        usage=usage,
        created_by=actor,
        owner_role="operator",
    )
    steps = [
        event for event in state.trace
        if event.type == "tool_end" and event.tool_name
    ]
    if not steps:
        store.add_step(workflow_id, "Selection Analyst", "completed" if state.status == "done" else "failed", 0, state.final_answer[:500], "session")
    else:
        for event in steps:
            store.add_step(
                workflow_id,
                event.tool_name or "Selection Analyst",
                "failed" if event.ok is False else "completed",
                event.duration_ms,
                event.summary,
                "trace",
                {},
            )
    for event in state.trace:
        store.add_event(
            workflow_id,
            event.type,
            event.tool_name or "",
            {"summary": event.summary, "ok": event.ok, "duration_ms": event.duration_ms},
        )
    store.add_artifact(workflow_id, "selection_report", report, created_by="Selection Analyst")
    for key, artifact_type in (
        ("materials", "selection_materials"),
        ("extraction", "selection_extraction"),
        ("finance", "selection_finance"),
        ("findings", "selection_findings"),
    ):
        if state.artifacts.get(key) is not None:
            store.add_artifact(workflow_id, artifact_type, {"value": state.artifacts[key]}, created_by="Selection Analyst")
    for finding in report.get("findings") or []:
        store.add_evidence(
            workflow_id,
            "selection_risk",
            str(finding.get("rule_id") or ""),
            str(finding.get("evidence") or ""),
            "selection report",
        )
    for material in state.artifacts.get("materials") or []:
        store.add_evidence(
            workflow_id,
            "material",
            str(material.get("file_name") or material.get("file_id") or ""),
            str(material.get("warnings") or material.get("missing") or ""),
            "material digest",
        )
    store.create_approval(
        workflow_id,
        "确认选品结论与进入上新的目标 SKU",
        artifact_type="selection_report",
        diff=_diff(_selection_diff_fields(result), {}),
        requested_by="Selection Analyst",
    )
    store.update_workflow(workflow_id, current_step="human_approval")
    return store.get_workflow(workflow_id) or {}


def find_listing_for_review(workflow_id: str) -> dict[str, Any]:
    workflow = store.get_workflow(workflow_id)
    if not workflow:
        raise KeyError(workflow_id)
    if workflow.get("type") != "listing":
        raise ValueError("workflow is not a listing workflow")
    return workflow
