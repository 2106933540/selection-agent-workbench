"""本机商品运营工作区 API：MVP 结构化材料、任务与客服样本归因。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException

from app import industry, workspace_store
from app.agent.loop import AgentRunner
from app.auth import get_current_user, require_permission
from pydantic import BaseModel, Field

from app.config import SAMPLE_DIR, settings
from app.llm import ChatMessage, get_real_llm_client
from app.usage import usage_summary
from app.usage_tracker import usage_scope

router = APIRouter(prefix="/api/ops", tags=["operations-workspace"])

class ChatHistoryItem(BaseModel):
    role: Literal["user", "agent"]
    text: str = Field(default="", max_length=4000)


class AgentChatRequest(BaseModel):
    domain: Literal["通用问题", "选品分析", "商品上新推荐", "客服问题归因"]
    message: str = Field(min_length=1, max_length=4000)
    raw_text: str = Field(default="", max_length=20000)
    file_names: list[str] = Field(default_factory=list, max_length=10)
    history: list[ChatHistoryItem] = Field(default_factory=list, max_length=16)
    context: dict[str, Any] = Field(default_factory=dict)

def _chat_actions(request: AgentChatRequest, user: dict) -> list[dict[str, Any]]:
    """根据明确指令给出前端可执行动作；不在模型输出中自动执行写操作。"""
    context = request.context or {}
    domain = request.domain
    message = re.sub(r"\s+", " ", request.message.strip())
    permissions = set(user.get("permissions") or [])
    role = str(user.get("role") or "")
    selection = context.get("selection") if isinstance(context.get("selection"), dict) else None
    listing = context.get("listing") if isinstance(context.get("listing"), dict) else None
    has_selection = bool(selection)
    has_listing = bool(listing)
    actions: list[dict[str, Any]] = []

    def add(action_type: str, label: str, description: str, *, auto: bool = False, **extra: Any) -> None:
        if all(item.get("type") != action_type for item in actions):
            actions.append({"type": action_type, "label": label, "description": description, "auto": auto, **extra})

    if domain == "选品分析" and "selection:run" in permissions:
        if not has_selection and re.search(r"(运行|开始|分析|看看|跑|选品)", message):
            add("run_selection", "运行选品分析", "使用当前材料或内置样例运行选品流水线", auto=bool(re.match(r"^(请|帮我|麻烦|现在|直接)?(运行|开始|分析|跑|选品)", message)))
        elif has_selection and re.search(r"(重新运行|重跑|再分析|再跑|重新分析|重新算|运行选品|开始分析|跑一下)", message):
            add("run_selection", "重新运行选品分析", "按当前资料重新运行完整选品流水线", auto=bool(re.match(r"^(请|帮我|麻烦|现在|直接)?(重新|重跑|再分析|再跑|重新运行)", message)))
        if has_selection and re.search(r"(重算|如果|降到|调到|改成|提高到|退货率|成本|售价)", message) and re.search(r"\d", message):
            add("recalc_selection", "按新参数重算", "把这句话作为改参数指令，派生新会话并保留上一轮报告", instruction=message)
        if has_selection and re.search(r"(加入任务|加任务|转成任务|生成任务|加入待办|待办)", message) and "workspace:write" in permissions:
            add("add_selection_todos", "把 P0/P1 待办加入任务", "读取当前选品结果并写入工作区任务")
        if has_selection and role == "operator" and "selection:confirm" in permissions and not context.get("selection_confirmed") and re.search(r"(确认|拍板|通过)", message) and not re.search(r"(为什么|是否|能不能|怎么|哪些)", message):
            add("confirm_selection", "确认选品结论", "确认后等待主决策审批")
        if has_selection and re.search(r"(结果|图表|证据|报告)", message) and not re.search(r"(为什么|怎么|哪些|哪个)", message):
            add("open_result", "查看结果总结", "打开当前选品结果页", auto=bool(re.match(r"^(打开|查看|看看)", message)))
    if domain == "商品上新推荐" and has_listing and "listing:prepare" in permissions:
        if re.search(r"(生成|上新方案|开始上新|重新生成)", message):
            add("run_listing", "生成上新方案", "基于当前选品结论生成渠道清单、内容与合规预审", auto=bool(re.match(r"^(请|帮我|麻烦|现在|直接)?(生成|开始|重新生成)", message)))
        if re.search(r"(结果|方案|清单)", message):
            add("open_result", "查看上新结果", "打开当前上新结果页", auto=bool(re.match(r"^(打开|查看|看看)", message)))
    if re.search(r"(我的任务|工作区|任务列表|交接|上新进度)", message):
        add("open_workspace", "打开我的任务", "查看材料、待办、运行记录和最近结果", auto=bool(re.match(r"^(打开|查看)", message)))
    return actions


@router.post("/agent/chat")
def agent_chat(request: AgentChatRequest, _user: dict = Depends(get_current_user)) -> dict:
    """Use configured real LLM with only current user supplied material."""
    material_context = request.raw_text.strip()
    for name in request.file_names:
        safe = Path(name).name
        if safe != name:
            raise HTTPException(status_code=400, detail="文件名无效")
        path = (SAMPLE_DIR / safe).resolve()
        if not str(path).startswith(str(SAMPLE_DIR.resolve())) or not path.is_file():
            raise HTTPException(status_code=404, detail=f"上传资料不存在：{safe}")
        material_context += f"\n\n--- 用户上传文件：{safe} ---\n" + path.read_text(encoding="utf-8-sig", errors="replace")[:12000]
    context_data = dict(request.context or {})
    selection_context = context_data.get("selection")
    if isinstance(selection_context, dict) and selection_context.get("session_id"):
        state = AgentRunner.load_state(str(selection_context.get("session_id") or ""))
        if state:
            artifacts = state.artifacts or {}
            products = (artifacts.get("extraction") or {}).get("products") or []
            finance_rows = (artifacts.get("finance") or {}).get("rows") or []
            selection_context["products"] = products[:10] if isinstance(products, list) else []
            selection_context["finance_rows"] = finance_rows[:10] if isinstance(finance_rows, list) else []
            context_data["selection"] = selection_context
    context_json = json.dumps(context_data, ensure_ascii=False, default=str)
    system = (
        "你是多行业商品运营工作台的岗位 Copilot。当前用户角色："
        + str((request.context or {}).get("role_label") or (request.context or {}).get("role") or "未知")
        + "；当前领域：" + request.domain + "。你已接入当前岗位上下文（选品结果、材料、任务、交接、行业包等），"
        "必须优先基于这些上下文回答，引用具体 SKU、指标、风险、证据和待办；不得编造数字或证据。"
        "如果用户要求执行动作，系统会返回可点击动作；不要在文本中声称已经执行或已经完成。"
        "回答分为事实、判断/建议、限制或下一步；缺少上下文时明确说明缺什么。"
    )
    user = request.message
    if context_json and context_json != "{}":
        user += "\n\n当前工作台上下文（JSON）：\n" + context_json[:16000]
    if material_context:
        user += "\n\n用户提供的材料：\n" + material_context
    elif not (request.context or {}).get("selection"):
        user += "\n\n用户尚未提供资料；如果问题依赖具体商品数据，请先追问，不得套用示例数据。"
    messages = [ChatMessage("system", system)]
    for item in request.history[-10:]:
        text = (item.text or "").strip()
        if text:
            messages.append(ChatMessage("assistant" if item.role == "agent" else "user", text[:4000]))
    messages.append(ChatMessage("user", user))
    with usage_scope() as usage:
        try:
            answer = get_real_llm_client().chat(messages, []).content.strip()
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"真实模型调用失败：{exc}") from exc
    if not answer:
        raise HTTPException(status_code=502, detail="模型返回空内容；请重试或补充问题")
    actions = _chat_actions(request, _user)
    if actions:
        answer += "\n\n下一步可以直接执行：" + "；".join(item["label"] for item in actions) + "。"
    return {
        "answer": answer,
        "domain": request.domain,
        "source_count": len(request.file_names) + int(bool(request.raw_text.strip())),
        "model": settings.model_name,
        "usage": usage_summary(usage),
        "actions": actions,
    }


class MaterialItem(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    product_id: str = "SKU-A"
    name: str
    source: str
    state: Literal["已识别", "待确认", "缺失"]
    detail: str = ""


class MaterialsPayload(BaseModel):
    items: list[MaterialItem] = Field(default_factory=list)


class TaskItem(BaseModel):
    id: str
    title: str
    source: str
    sku: str = "SKU-A"
    product_id: str = "SKU-A"
    source_ids: list[str] = Field(default_factory=list)
    status: Literal["待处理", "已完成"] = "待处理"


class TasksPayload(BaseModel):
    items: list[TaskItem] = Field(default_factory=list)


class RunRecord(BaseModel):
    id: str = Field(default_factory=lambda: uuid4().hex[:12])
    agent: Literal["选品分析", "商品上新", "客服问题归因"]
    status: Literal["完成", "失败"] = "完成"
    summary: str = Field(min_length=1, max_length=500)
    product_id: str = "SKU-A"
    source_ids: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class FeedbackItem(BaseModel):
    id: str
    kind: Literal["商品评价", "退货原因", "咨询记录"]
    text: str = Field(min_length=1, max_length=4000)


class FeedbackPayload(BaseModel):
    items: list[FeedbackItem] = Field(min_length=1, max_length=5000)
    kind: Literal["全部", "商品评价", "退货原因", "咨询记录"] = "全部"
    pack_id: str = "apparel"


class FeedbackStorePayload(BaseModel):
    items: list[FeedbackItem] = Field(default_factory=list, max_length=10000)


@router.get("/workspace")
def get_workspace(_user: dict = Depends(require_permission("workspace:read"))) -> dict:
    return workspace_store.read_workspace()


@router.put("/materials")
def put_materials(payload: MaterialsPayload, _user: dict = Depends(require_permission("workspace:write"))) -> dict:
    return workspace_store.replace_materials([item.model_dump() for item in payload.items])


@router.put("/tasks")
def put_tasks(payload: TasksPayload, _user: dict = Depends(require_permission("workspace:write"))) -> dict:
    return workspace_store.replace_tasks([item.model_dump() for item in payload.items])


@router.post("/runs")
def create_run(record: RunRecord, _user: dict = Depends(require_permission("workspace:write"))) -> dict:
    return workspace_store.insert_run(record.model_dump())


@router.put("/feedback")
def put_feedback(payload: FeedbackStorePayload, _user: dict = Depends(require_permission("workspace:write"))) -> dict:
    return workspace_store.replace_feedback([item.model_dump() for item in payload.items])


@router.post("/voice/analyze")
def analyze_voice(payload: FeedbackPayload, _user: dict = Depends(require_permission("workspace:read"))) -> dict:
    selected = [item for item in payload.items if payload.kind == "全部" or item.kind == payload.kind]
    if not selected:
        raise HTTPException(status_code=422, detail="筛选条件下没有可分析的样本")
    with industry.pack_context(payload.pack_id):
        pack = industry.current_pack()
        if pack.get("id") == "apparel":
            definitions = [
                ("尺码偏小或信息不清", ("尺码", "腰围", "偏小", "大一码")),
                ("版型预期不一致", ("版型", "宽松", "修身")),
                ("页面资料需补充", ("尺码表", "描述", "参考")),
            ]
        else:
            definitions = [
                (name, tuple(terms))
                for name, terms in (pack.get("review_themes") or {}).items()
                if isinstance(terms, list)
            ]
    themes = []
    for name, terms in definitions:
        matches = [item.model_dump() for item in selected if any(term in item.text for term in terms)]
        themes.append({"name": name, "count": len(matches), "evidence": matches[:3]})
    themes.sort(key=lambda item: item["count"], reverse=True)
    return {"sample_count": len(selected), "themes": themes, "method": "本地关键词匹配", "synthetic": True, "pack_id": industry.resolve_pack_id(payload.pack_id)}
