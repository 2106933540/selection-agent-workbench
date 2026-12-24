"""AI assistant skill registry and intent planning.

The assistant does not replace the existing workflows. It exposes them as
permission-aware skills and selects one from a goal. Missing inputs and
approval boundaries stay explicit.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, field_validator

from app.auth import get_current_user
from app.config import settings

router = APIRouter(prefix="/api/assistant", tags=["assistant"])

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
        "keywords": ["选品", "能不能上", "值不值得", "毛利", "毛利率", "库存", "SKU", "选款", "分析这批商品", "测款"],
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
        "keywords": ["上新", "上架", "渠道", "标题", "卖点", "主图", "合规", "内容草案", "listing", "发布准备"],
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


@router.post("/plan")
def plan_assistant_task(payload: AssistantPlanRequest, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    text = payload.message.strip()
    skill, score, matched = _select_skill(text, payload.skill_id)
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
