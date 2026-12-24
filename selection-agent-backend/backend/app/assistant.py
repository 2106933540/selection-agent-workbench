"""AI assistant skill registry and intent planning.

The assistant does not replace the existing workflows. It exposes them as
permission-aware skills and selects one from a goal. Missing inputs and
approval boundaries stay explicit.
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator

from app.audit import record_audit
from app.auth import get_current_user
from app.config import settings
from app.platform_db import AssistantTask, session_scope

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

TASK_STATUSES = {
    "routed", "needs_input", "waiting_confirmation", "waiting_approval",
    "waiting_handoff", "completed", "failed", "cancelled",
}
TASK_TRANSITIONS = {
    "routed": {"needs_input", "waiting_confirmation", "waiting_approval", "waiting_handoff", "failed", "cancelled"},
    "needs_input": {"routed", "waiting_confirmation", "waiting_approval", "waiting_handoff", "failed", "cancelled"},
    "waiting_confirmation": {"waiting_approval", "failed", "cancelled"},
    "waiting_approval": {"waiting_handoff", "failed", "cancelled"},
    "waiting_handoff": {"completed", "failed", "cancelled"},
    "completed": set(),
    "failed": set(),
    "cancelled": set(),
}

SKILLS: tuple[dict[str, Any], ...] = (
    {
        "id": "selection",
        "label": "选品分析",
        "description": "解析商品资料，输出结论、风险、数据缺口和待办",
        "route": "selection",
        "icon": "selection",
        "permission": "selection:run",
        "permission_label": "选品运行权限",
        "required_inputs": ["商品资料或当前行业样例"],
        "examples": ["帮我分析这批羽绒服能不能上", "对比 SKU-A 和 SKU-B 的毛利与风险"],
        "keywords": ["选品", "能不能上", "值不值得", "毛利", "毛利率", "库存", "选款", "分析这批商品", "测款"],
        "auto_run": True,
    },
    {
        "id": "listing",
        "label": "商品上新",
        "description": "生成渠道清单、内容草案、合规预审和上新任务",
        "route": "listing",
        "icon": "listing",
        "permission": "listing:prepare",
        "permission_label": "上新准备权限",
        "required_inputs": ["已确认的选品结论或当前 SKU"],
        "examples": ["把这个 SKU 准备成上新方案", "生成淘宝渠道的上新清单和内容草案"],
        "keywords": ["上新", "上新方案", "上架", "渠道", "标题", "卖点", "主图", "合规", "内容草案", "listing", "发布准备", "准备成"],
        "auto_run": False,
    },
    {
        "id": "market",
        "label": "市场对比",
        "description": "对比两组平台 CSV 的价格、销量、评分和评价主题",
        "route": "market",
        "icon": "market",
        "permission": "market:run",
        "permission_label": "市场对比权限",
        "required_inputs": ["两组平台商品 CSV"],
        "examples": ["帮我对比两组羽绒服市场数据", "比较 A/B 两组平台关键词表现"],
        "keywords": ["市场", "对比", "竞品", "关键词", "CSV", "平台数据", "生意参谋", "竞争"],
        "auto_run": False,
    },
    {
        "id": "voice",
        "label": "客服归因",
        "description": "汇总评价、退货原因和咨询记录，归纳问题主题与证据",
        "route": "voice",
        "icon": "voice",
        "permission": "workspace:write",
        "permission_label": "工作区写权限",
        "required_inputs": ["客服 CSV 或评价样本"],
        "examples": ["分析最近的退货运费原因", "把差评归纳成可以行动的问题"],
        "keywords": ["客服", "评价", "退货", "咨询", "差评", "投诉", "归因", "用户反馈"],
        "auto_run": False,
    },
    {
        "id": "management",
        "label": "管理调度",
        "description": "查看全局进度、催办、改派交接和处理卡点",
        "route": "management",
        "icon": "management",
        "permission": "management:read_all",
        "permission_label": "全局管理权限",
        "required_inputs": [],
        "examples": ["今天有哪些需要我拍板", "把待接手上新改派给小张", "运行一次升级检查"],
        "keywords": ["进度", "催办", "改派", "交接", "卡点", "全局", "管理", "拍板", "调度", "团队"],
        "auto_run": False,
    },
    {
        "id": "approvals",
        "label": "审批检查",
        "description": "检查待审批事项、审批 diff 和 SLA 超时",
        "route": "approvals",
        "icon": "approvals",
        "permission": "approval:read_all",
        "permission_label": "审批查看权限",
        "required_inputs": [],
        "examples": ["看看现在有哪些待审批", "哪些审批快超时了"],
        "keywords": ["审批", "待审批", "通过", "拒绝", "SLA", "超时", "审批队列"],
        "auto_run": False,
    },
    {
        "id": "review",
        "label": "上线复盘",
        "description": "对比实际销量、退货率和评分与选品基线",
        "route": "review",
        "icon": "review",
        "permission": "review:run",
        "permission_label": "复盘权限",
        "required_inputs": ["一条已生成的上新方案和实际表现"],
        "examples": ["复盘这条上新方案的实际表现", "对比实际销量和选品基线"],
        "keywords": ["复盘", "上线后", "实际销量", "实际退货", "实际评分", "基线", "回看"],
        "auto_run": False,
    },
    {
        "id": "general",
        "label": "运营问答",
        "description": "回答通用运营问题，基于你提供的资料和上下文",
        "route": "general",
        "icon": "chat",
        "permission": "workspace:read",
        "permission_label": "工作区读取权限",
        "required_inputs": [],
        "examples": ["给我一个双十一预热排期思路", "解释一下这个指标"],
        "keywords": [],
        "auto_run": False,
    },
)

SKILLS_BY_ID = {skill["id"]: skill for skill in SKILLS}


class AssistantTaskCreate(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    skill_id: str | None = None

    @field_validator("message")
    @classmethod
    def non_blank(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("message must not be blank")
        return text


class AssistantTaskUpdate(BaseModel):
    status: str | None = None
    workflow_id: str | None = None
    result: dict[str, Any] | None = None


class AssistantPlanRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    skill_id: str | None = None

    @field_validator("message")
    @classmethod
    def non_blank(cls, value: str) -> str:
        text = value.strip()
        if not text:
            raise ValueError("message must not be blank")
        return text


def _available(skill: dict[str, Any], user: dict[str, Any]) -> bool:
    return skill["permission"] in set(user.get("permissions") or [])


def public_skill(skill: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": skill["id"],
        "label": skill["label"],
        "description": skill["description"],
        "route": skill["route"],
        "icon": skill["icon"],
        "permission": skill["permission"],
        "permission_label": skill["permission_label"],
        "required_inputs": list(skill["required_inputs"]),
        "examples": list(skill["examples"]),
        "available": _available(skill, user),
    }


def _score(skill: dict[str, Any], text: str) -> tuple[int, list[str]]:
    matched = [keyword for keyword in skill["keywords"] if keyword.lower() in text]
    return sum(max(1, len(keyword)) for keyword in matched), matched


def _select_skill(text: str, requested: str | None) -> tuple[dict[str, Any], int, list[str]]:
    lower = text.lower()
    if requested:
        skill = SKILLS_BY_ID.get(requested)
        if skill:
            return skill, 99, [requested]
    scored = []
    for skill in SKILLS:
        if skill["id"] == "general":
            continue
        score, matched = _score(skill, lower)
        if score:
            scored.append((score, skill, matched))
    scored.sort(key=lambda item: item[0], reverse=True)
    if scored:
        score, skill, matched = scored[0]
        return skill, score, matched
    return SKILLS_BY_ID["general"], 0, []


def _plan_message(skill: dict[str, Any], available: bool, user: dict[str, Any], matched: list[str]) -> str:
    if not available:
        role = user.get("role_label") or user.get("role") or "当前岗位"
        return f"我识别到这是「{skill['label']}」任务，但它需要{skill['permission_label']}；{role}暂时不能执行。你可以改用当前岗位可用的技能，或切换到有权限的岗位。"
    if skill["id"] == "general":
        return "我理解为一项通用运营问题，会基于当前上下文中已有的资料回答。"
    suffix = f"（识别关键词：{'、'.join(matched[:3])}）" if matched else ""
    return f"我理解为「{skill['label']}」任务{suffix}。{skill['description']}。"


@router.get("/skills")
def list_assistant_skills(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {
        "skills": [public_skill(skill, user) for skill in SKILLS],
        "model": settings.model_name,
        "llm_mode": settings.llm_mode,
    }


def _plan_payload(text: str, requested: str | None, user: dict[str, Any]) -> dict[str, Any]:
    skill, score, matched = _select_skill(text, requested)
    available = _available(skill, user)
    return {
        "skill": public_skill(skill, user),
        "skill_id": skill["id"],
        "available": available,
        "confidence": round(min(0.99, 0.48 + score * 0.07), 2) if score else 0.35,
        "matched_keywords": matched[:5],
        "message": _plan_message(skill, available, user, matched),
        "route": skill["route"],
        "required_inputs": list(skill["required_inputs"]),
        "auto_run": bool(available and skill.get("auto_run") and score > 0),
        "suggested_prompt": text,
        "planner": "keyword",
    }


def _task_payload(task: AssistantTask) -> dict[str, Any]:
    skill = SKILLS_BY_ID.get(task.skill_id, {})
    try:
        plan = json.loads(task.plan_json or "{}")
    except (TypeError, json.JSONDecodeError):
        plan = {}
    try:
        result = json.loads(task.result_json or "{}")
    except (TypeError, json.JSONDecodeError):
        result = {}
    return {
        "id": task.id,
        "title": task.title,
        "goal": task.goal,
        "skill_id": task.skill_id,
        "skill_label": skill.get("label", task.skill_id),
        "route": task.route,
        "status": task.status,
        "message": task.message,
        "workflow_id": task.workflow_id,
        "required_inputs": plan.get("required_inputs") or [],
        "auto_run": bool(plan.get("auto_run")),
        "result": result or None,
        "created_at": task.created_at.isoformat() if isinstance(task.created_at, datetime) else task.created_at,
        "updated_at": task.updated_at.isoformat() if isinstance(task.updated_at, datetime) else task.updated_at,
    }


@router.post("/plan")
def plan_assistant_task(payload: AssistantPlanRequest, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return _plan_payload(payload.message.strip(), payload.skill_id, user)


@router.post("/tasks")
def create_assistant_task(payload: AssistantTaskCreate, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    text = payload.message.strip()
    plan = _plan_payload(text, payload.skill_id, user)
    if not plan["available"]:
        raise HTTPException(status_code=403, detail=plan["message"])
    status = "needs_input" if plan["required_inputs"] and not plan["auto_run"] else "routed"
    org = str((user.get("scope") or {}).get("org") or "demo")
    task = AssistantTask(
        id=f"task_{uuid.uuid4().hex[:12]}",
        org_id=org,
        user_id=str(user.get("id") or user.get("username") or ""),
        title=text[:80],
        goal=text,
        skill_id=plan["skill_id"],
        route=plan["route"],
        status=status,
        message=plan["message"],
        plan_json=json.dumps(plan, ensure_ascii=False),
    )
    with session_scope() as db:
        db.add(task)
    payload = _task_payload(task)
    record_audit(
        "assistant.task.create",
        user=user,
        resource_type="assistant_task",
        resource_id=task.id,
        detail={"skill_id": task.skill_id, "status": task.status, "route": task.route},
    )
    return {"task": payload, "plan": plan}


@router.get("/tasks")
def list_assistant_tasks(limit: int = 20, status: str | None = None, q: str | None = None, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    org = str((user.get("scope") or {}).get("org") or "demo")
    user_id = str(user.get("id") or user.get("username") or "")
    limit = max(1, min(limit, 50))
    with session_scope() as db:
        query = db.query(AssistantTask).filter(AssistantTask.org_id == org, AssistantTask.user_id == user_id)
        if status:
            query = query.filter(AssistantTask.status == status)
        if q:
            needle = f"%{q.strip()}%"
            query = query.filter(AssistantTask.title.ilike(needle) | AssistantTask.goal.ilike(needle))
        rows = query.order_by(AssistantTask.created_at.desc()).limit(limit).all()
        return {"tasks": [_task_payload(row) for row in rows]}


@router.patch("/tasks/{task_id}")
def update_assistant_task(task_id: str, payload: AssistantTaskUpdate, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    org = str((user.get("scope") or {}).get("org") or "demo")
    user_id = str(user.get("id") or user.get("username") or "")
    if payload.status is not None and payload.status not in TASK_STATUSES:
        raise HTTPException(status_code=422, detail="invalid assistant task status")
    old_status = ""
    with session_scope() as db:
        task = (
            db.query(AssistantTask)
            .filter(AssistantTask.id == task_id, AssistantTask.org_id == org, AssistantTask.user_id == user_id)
            .first()
        )
        if not task:
            raise HTTPException(status_code=404, detail="assistant task not found")
        old_status = task.status
        if payload.status is not None and payload.status != task.status:
            if payload.status not in TASK_TRANSITIONS.get(task.status, set()):
                raise HTTPException(status_code=409, detail=f"invalid task transition: {task.status} -> {payload.status}")
            task.status = payload.status
        if payload.workflow_id is not None:
            task.workflow_id = payload.workflow_id
        if payload.result is not None:
            task.result_json = json.dumps(payload.result, ensure_ascii=False)
        db.flush()
        result = _task_payload(task)
    record_audit(
        "assistant.task.update",
        user=user,
        resource_type="assistant_task",
        resource_id=task_id,
        detail={"from": old_status, "to": result["status"], "workflow_id": result.get("workflow_id")},
    )
    return {"task": result}
