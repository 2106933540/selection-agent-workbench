"""统一工作流 API：审批队列、步骤回放、选品导入、上新 SSE 与上线复盘。"""

from __future__ import annotations

import json
import queue
import threading
import time
from typing import Any, Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.auth import get_current_user, require_permission
from app.listing import ListingWorkflowRequest, execute_listing_workflow
from app import industry, case_policy
from app.workflows import store
from app.audit import record_audit
from app.platform_db import AssistantTask, session_scope
from app.workflows.adapters import import_selection_session, persist_listing_result
from app.workflows.review import ReviewRequest, run_review

router = APIRouter(prefix="/api/workflows", tags=["workflows"])


class ApprovalDecision(BaseModel):
    decision: Literal["approved", "rejected"]
    comment: str = Field(default="", max_length=2000)
    decided_by: str = Field(default="human", max_length=80)


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False, default=str)}\n\n"


@router.get("")
def list_workflow_records(type: str | None = None, limit: int = 30, user: dict = Depends(get_current_user)) -> dict[str, Any]:
    permissions = set(user.get("permissions") or [])
    if "workflow:read_all" in permissions:
        return {"workflows": store.list_workflows(type, limit)}
    if type == "listing" and "listing:read" in permissions:
        return {"workflows": store.list_workflows(type, limit)}
    return {"workflows": store.list_workflows(type, limit, owner_role=user.get("role"))}


@router.get("/approvals")
def list_approval_queue(status: str | None = "pending", _user: dict = Depends(require_permission("approval:read_all"))) -> dict[str, Any]:
    return {"approvals": store.list_approvals(status)}


class BatchApprovalDecision(BaseModel):
    approval_ids: list[str] = Field(min_length=1, max_length=100)
    decision: Literal["approved", "rejected"]
    comment: str = Field(default="", max_length=2000)
    decided_by: str = Field(default="human", max_length=80)


def _require_rejection_reason(decision: str, comment: str) -> None:
    if decision == "rejected" and not comment.strip():
        raise HTTPException(status_code=422, detail="驳回必须填写原因")


def _advance_assistant_tasks(
    user: dict[str, Any],
    workflow_ids: list[str],
    from_statuses: set[str],
    to_status: str,
    *,
    set_workflow_id: str | None = None,
) -> None:
    ids = [item for item in workflow_ids if item]
    if not ids:
        return
    org = str((user.get("scope") or {}).get("org") or "demo")
    with session_scope() as db:
        rows = (
            db.query(AssistantTask)
            .filter(
                AssistantTask.org_id == org,
                AssistantTask.workflow_id.in_(ids),
                AssistantTask.status.in_(from_statuses),
            )
            .all()
        )
        for row in rows:
            row.status = to_status
            if set_workflow_id:
                row.workflow_id = set_workflow_id


def _policy_exception_required(approval_id: str, user: dict[str, Any]) -> bool:
    try:
        approval = store.get_approval(approval_id)
        workflow = store.get_workflow(str(approval.get("workflow_id") or ""))
    except KeyError:
        return False
    org = str((user.get("scope") or {}).get("org") or "demo")
    return case_policy.approval_requires_exception(workflow, case_policy.get_policy(org))


def _ensure_policy_exception(approval_ids: list[str], user: dict[str, Any], decision: str, comment: str) -> None:
    if decision != "approved" or comment.strip():
        return
    if any(_policy_exception_required(approval_id, user) for approval_id in approval_ids):
        raise HTTPException(status_code=422, detail="该选品未通过组织风险策略，批准必须填写特批说明")


def _after_approval(approval: dict[str, Any], user: dict[str, Any]) -> None:
    workflow_id = str(approval.get("workflow_id") or "")
    status = approval.get("status")
    if status == "rejected":
        _advance_assistant_tasks(user, [workflow_id], {"waiting_approval"}, "cancelled")
        return
    if status != "approved":
        return
    workflow = store.get_workflow(workflow_id)
    if not workflow or workflow.get("status") != "approved":
        # 一个 workflow 可能有多个审批项（如上新的清单、内容、合规），
        # 只有全部通过、工作流进入 approved 后才能推进/完成 AI 任务。
        return
    workflow_type = str(workflow.get("type") or "")
    if workflow_type == "selection":
        try:
            store.create_handoff_for_selection(workflow["id"], actor=str(user.get("name") or user.get("username") or "manager"))
        except (KeyError, ValueError):
            pass
        _advance_assistant_tasks(user, [workflow_id], {"waiting_approval"}, "waiting_handoff")
        return
    if workflow_type in {"listing", "market_comparison", "post_launch_review"}:
        # 这三类任务的审批通过就是任务终点，不应错误停在“待上新接手”。
        _advance_assistant_tasks(user, [workflow_id], {"waiting_approval"}, "completed")
        return
    _advance_assistant_tasks(user, [workflow_id], {"waiting_approval"}, "waiting_handoff")


@router.post("/approvals/batch")
def decide_batch(request: BatchApprovalDecision, user: dict = Depends(require_permission("approval:decide"))) -> dict[str, Any]:
    decided: list[dict[str, Any]] = []
    missing: list[str] = []
    blocked: list[str] = []
    _require_rejection_reason(request.decision, request.comment)
    _ensure_policy_exception(request.approval_ids, user, request.decision, request.comment)
    for approval_id in request.approval_ids:
        try:
            decided.append(store.decide_approval(
                approval_id,
                request.decision,
                decided_by=str(user.get("name") or user.get("username") or request.decided_by),
                comment=request.comment,
            ))
            _after_approval(decided[-1], user)
        except KeyError:
            missing.append(approval_id)
        except ValueError:
            blocked.append(approval_id)
    record_audit("workflow.approval.batch_decide", user=user, resource_type="approval", resource_id=",".join(request.approval_ids[:10]), detail={
        "decision": request.decision, "decided": [item.get("id") for item in decided], "missing": missing, "blocked": blocked,
    })
    return {"decided": decided, "missing": missing, "blocked": blocked}


@router.post("/approvals/{approval_id}/decision")
def decide(approval_id: str, decision: ApprovalDecision, user: dict = Depends(require_permission("approval:decide"))) -> dict[str, Any]:
    _require_rejection_reason(decision.decision, decision.comment)
    _ensure_policy_exception([approval_id], user, decision.decision, decision.comment)
    try:
        approval = store.decide_approval(
            approval_id,
            decision.decision,
            decided_by=str(user.get("name") or user.get("username") or decision.decided_by),
            comment=decision.comment,
        )
        _after_approval(approval, user)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="审批记录不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    workflow = store.get_workflow(approval["workflow_id"])
    record_audit("workflow.approval.decide", user=user, resource_type="approval", resource_id=approval_id, detail={
        "decision": decision.decision, "comment": decision.comment, "workflow_id": approval.get("workflow_id"), "status": approval.get("status"),
    })
    return {"approval": approval, "workflow": workflow}


class WorkflowControl(BaseModel):
    actor: str = Field(default="human", max_length=80)
    reason: str = Field(default="", max_length=500)


@router.post("/{workflow_id}/pause")
def pause(workflow_id: str, control: WorkflowControl, user: dict = Depends(require_permission("workflow:control"))) -> dict[str, Any]:
    try:
        result = store.pause_workflow(workflow_id, control.actor, control.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="工作流不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit("workflow.pause", user=user, resource_type="workflow", resource_id=workflow_id, detail={"reason": control.reason})
    return result


@router.post("/{workflow_id}/resume")
def resume(workflow_id: str, control: WorkflowControl, user: dict = Depends(require_permission("workflow:control"))) -> dict[str, Any]:
    try:
        result = store.resume_workflow(workflow_id, control.actor, control.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="工作流不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit("workflow.resume", user=user, resource_type="workflow", resource_id=workflow_id, detail={"reason": control.reason})
    return result


@router.post("/{workflow_id}/takeover")
def takeover(workflow_id: str, control: WorkflowControl, user: dict = Depends(require_permission("workflow:control"))) -> dict[str, Any]:
    try:
        result = store.manual_takeover(workflow_id, control.actor, control.reason)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="工作流不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    record_audit("workflow.takeover", user=user, resource_type="workflow", resource_id=workflow_id, detail={"reason": control.reason})
    return result


@router.get("/handoffs")
def list_handoffs(status: str | None = None, user: dict = Depends(get_current_user)) -> dict[str, Any]:
    permissions = set(user.get("permissions") or [])
    if "task:read_all" in permissions:
        return {"handoffs": store.list_handoffs(status)}
    if user.get("role") == "listing":
        return {"handoffs": store.list_handoffs(status, to_role="listing", assignee=str(user.get("username") or ""), include_unassigned=True)}
    return {"handoffs": store.list_handoffs(status, selection_created_by=str(user.get("username") or ""))}


@router.post("/handoffs/{handoff_id}/accept")
def accept_handoff(handoff_id: str, user: dict = Depends(require_permission("listing:prepare"))) -> dict[str, Any]:
    handoff = store.get_handoff(handoff_id)
    if not handoff:
        raise HTTPException(status_code=404, detail="上新任务不存在")
    if handoff.get("to_role") != "listing":
        raise HTTPException(status_code=403, detail="该任务不属于上新岗位")
    if handoff.get("assignee") and handoff.get("assignee") != user.get("username"):
        raise HTTPException(status_code=403, detail="该任务已改派给其他上新负责人")
    try:
        item = store.accept_handoff(handoff_id, str(user.get("name") or user.get("username") or "listing"), str(user.get("username") or ""))
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _advance_assistant_tasks(
        user,
        [str(item.get("selection_workflow_id") or "")],
        {"waiting_handoff"},
        "completed",
    )
    record_audit("handoff.accept", user=user, resource_type="handoff", resource_id=handoff_id, detail={"status": item.get("status"), "assignee": item.get("assignee")})
    return {"handoff": item}


@router.get("/{workflow_id}")
def get_workflow(workflow_id: str, user: dict = Depends(get_current_user)) -> dict[str, Any]:
    workflow = store.get_workflow(workflow_id)
    if not workflow:
        raise HTTPException(status_code=404, detail="工作流不存在")
    return workflow


@router.post("/selection/{session_id}/import")
def import_selection(session_id: str, user: dict = Depends(require_permission("selection:run"))) -> dict[str, Any]:
    try:
        return import_selection_session(session_id, actor=str(user.get("name") or user.get("username") or ""))
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="选品会话不存在") from exc


@router.post("/selection/{session_id}/confirm")
def confirm_selection(session_id: str, user: dict = Depends(require_permission("selection:confirm"))) -> dict[str, Any]:
    workflow_id = f"selection_{session_id}"
    actor = str(user.get("name") or user.get("username") or "operator")
    if not store.get_workflow(workflow_id):
        try:
            import_selection_session(session_id, actor=actor)
        except KeyError as exc:
            raise HTTPException(status_code=404, detail="选品会话不存在") from exc
    try:
        workflow = store.confirm_selection(workflow_id, actor)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="选品工作流不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    _advance_assistant_tasks(
        user,
        [session_id, workflow_id],
        {"waiting_confirmation"},
        "waiting_approval",
        set_workflow_id=workflow_id,
    )
    record_audit("selection.confirm", user=user, resource_type="workflow", resource_id=workflow_id, detail={"status": workflow.get("status")})
    return {"workflow": workflow}


@router.post("/listing/run")
def run_listing_stream(request: ListingWorkflowRequest, user: dict = Depends(require_permission("listing:prepare"))) -> StreamingResponse:
    """上新工作流 SSE：实时 handoff、暂停/恢复、人工接管，结束后写入统一存储。"""
    workflow_id = f"listing_{uuid4().hex[:12]}"
    sku = request.selected_sku or "SKU-A"
    handoff_id = request.handoff_id
    if user.get("role") == "listing" and not handoff_id:
        raise HTTPException(status_code=400, detail="上新任务需要由选品审批交接生成")
    if handoff_id:
        handoff = store.get_handoff(handoff_id)
        if not handoff:
            raise HTTPException(status_code=404, detail="上新任务不存在")
        if handoff.get("to_role") != "listing":
            raise HTTPException(status_code=403, detail="该任务不属于上新岗位")
        if handoff.get("assignee") and handoff.get("assignee") != user.get("username"):
            raise HTTPException(status_code=403, detail="该任务已改派给其他上新负责人")
        if handoff.get("status") in {"completed", "cancelled"}:
            raise HTTPException(status_code=400, detail="上新任务已结束")
        store.accept_handoff(handoff_id, str(user.get("name") or user.get("username") or "listing"), str(user.get("username") or ""))
    store.create_workflow(
        workflow_id,
        "listing",
        f"上新方案 · {sku}",
        status="running",
        sku=sku,
        channel=request.channel,
        context={"selection_session_id": request.selection_session_id, "pack_id": industry.resolve_pack_id(request.pack_id), "handoff_id": handoff_id or ""},
        created_by=str(user.get("name") or user.get("username") or ""),
        owner_role="listing",
    )
    events_queue: queue.Queue[tuple[str, Any]] = queue.Queue()
    collected: list[dict[str, Any]] = []

    def control_event(status: str, agent: str, summary: str) -> None:
        payload = {"type": "control", "agent": "system", "status": status, "summary": summary, "at_step": agent}
        store.add_event(workflow_id, "control", "system", payload)
        events_queue.put(("handoff", payload))

    def before_step(agent: str) -> None:
        paused_announced = False
        while True:
            workflow = store.get_workflow(workflow_id)
            status = (workflow or {}).get("status", "running")
            if status == "paused":
                if not paused_announced:
                    control_event("paused", agent, f"工作流已暂停，等待恢复（下一步：{agent}）")
                    paused_announced = True
                time.sleep(0.3)
                continue
            if status == "manual_takeover":
                raise RuntimeError("工作流已转人工接管，自动执行已停止")
            if status in {"rejected", "failed", "cancelled"}:
                raise RuntimeError(f"工作流状态为 {status}，自动执行已停止")
            if paused_announced:
                control_event("resumed", agent, f"工作流已恢复，继续执行：{agent}")
            return

    def worker() -> None:
        try:
            def on_event(event: dict[str, Any]) -> None:
                collected.append(event)
                events_queue.put(("handoff", event))

            result = execute_listing_workflow(
                request,
                on_event=on_event,
                workflow_id=workflow_id,
                before_step=before_step,
            )
            persist_listing_result(result, collected, actor=str(user.get("name") or user.get("username") or ""), handoff_id=handoff_id)
            if handoff_id:
                store.complete_handoff(handoff_id, workflow_id)
            events_queue.put(("done", result))
        except Exception as exc:  # 流式响应必须把异常转成可读错误
            current = store.get_workflow(workflow_id) or {}
            if current.get("status") == "running":
                store.update_workflow(workflow_id, status="failed", error=f"{exc.__class__.__name__}: {exc}")
            events_queue.put(("error", f"{exc.__class__.__name__}: {exc}"))
        finally:
            events_queue.put(("end", None))

    threading.Thread(target=worker, daemon=True).start()

    def event_stream():
        yield _sse("started", {"workflow_id": workflow_id, "sku": sku, "channel": request.channel})
        while True:
            kind, payload = events_queue.get()
            if kind == "end":
                break
            if kind == "handoff":
                yield _sse("handoff", payload)
            elif kind == "done":
                yield _sse("done", payload)
            elif kind == "error":
                yield _sse("error", {"message": str(payload)})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.post("/review")
def review(request: ReviewRequest, _user: dict = Depends(require_permission("review:run"))) -> dict[str, Any]:
    try:
        return run_review(request)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail="上新工作流不存在") from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
