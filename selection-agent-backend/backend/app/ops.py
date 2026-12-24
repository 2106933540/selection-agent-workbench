"""本机商品运营工作区 API：MVP 结构化材料、任务与客服样本归因。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException

from app import copilot_memory, industry, workspace_store
from app.agent.loop import AgentRunner
from app.audit import record_audit
from app.auth import get_current_user, require_permission
from app.copilot import COPILOT_TOOL_SCHEMAS, run_tool_loop
from app.skills import SearchKnowledgeSkill
from pydantic import BaseModel, Field

from app.config import SAMPLE_DIR, settings
from app.llm import ChatMessage, get_real_llm_client
from app.usage import usage_summary
from app.usage_tracker import usage_scope
from app.workflows import store as workflow_store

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
    thread_id: str | None = Field(default=None, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")

def _action_allowed(action_type: str, request: AgentChatRequest, user: dict, context: dict[str, Any]) -> bool:
    permissions = set(user.get("permissions") or [])
    role = str(user.get("role") or "")
    selection = context.get("selection") if isinstance(context.get("selection"), dict) else None
    listing = context.get("listing") if isinstance(context.get("listing"), dict) else None
    has_selection = bool(selection)
    has_listing = bool(listing)
    if action_type == "run_selection":
        return request.domain == "选品分析" and "selection:run" in permissions
    if action_type == "recalc_selection":
        return request.domain == "选品分析" and has_selection and "selection:run" in permissions
    if action_type == "add_selection_todos":
        return request.domain == "选品分析" and has_selection and "workspace:write" in permissions and bool(re.search(r"(加入任务|加任务|转成任务|生成任务|加入待办|放进任务|待办.*(加入|转))", request.message))
    if action_type == "confirm_selection":
        if re.search(r"(审批|批准|发布|上架|无需人工|不要人工|不要复核|无人复核)", request.message):
            return False
        return request.domain == "选品分析" and has_selection and role == "operator" and "selection:confirm" in permissions and not context.get("selection_confirmed") and bool(re.search(r"(确认|拍板|通过)", request.message))
    if action_type == "open_result":
        return has_selection or (request.domain == "商品上新推荐" and has_listing)
    if action_type == "open_workspace":
        return True
    if action_type == "run_listing":
        return request.domain == "商品上新推荐" and has_listing and "listing:prepare" in permissions
    return False


def _action_auto(action_type: str, message: str) -> bool:
    if action_type == "run_selection":
        return bool(re.match(r"^(请|帮我|麻烦|现在|直接)?(运行|开始|分析|跑|选品|重新运行|重跑|再跑|再分析)", message))
    if action_type == "run_listing":
        return bool(re.match(r"^(请|帮我|麻烦|现在|直接)?(生成|开始|重新生成)", message))
    if action_type in {"open_result", "open_workspace"}:
        return bool(re.match(r"^(打开|查看|看看)", message))
    return False


def _make_action(action_type: str, request: AgentChatRequest, user: dict, context: dict[str, Any], *, instruction: str | None = None) -> dict[str, Any] | None:
    """校验角色/上下文并构造前端动作；这里绝不执行动作本身。"""
    if not _action_allowed(action_type, request, user, context):
        return None
    selection = context.get("selection") if isinstance(context.get("selection"), dict) else None
    listing = context.get("listing") if isinstance(context.get("listing"), dict) else None
    message = re.sub(r"\s+", " ", request.message.strip())
    has_selection = bool(selection)
    if action_type == "run_selection":
        label = "重新运行选品分析" if has_selection else "运行选品分析"
        description = "按当前资料重新运行完整选品流水线" if has_selection else "使用当前材料或内置样例运行选品流水线"
    elif action_type == "recalc_selection":
        instruction = (instruction or message).strip()
        if not instruction:
            return None
        label = "按新参数重算"
        description = "把这句话作为改参数指令，派生新会话并保留上一轮报告"
    elif action_type == "add_selection_todos":
        label = "把 P0/P1 待办加入任务"
        description = "读取当前选品结果并写入工作区任务"
    elif action_type == "confirm_selection":
        label = "确认选品结论"
        description = "确认后等待主决策审批"
    elif action_type == "run_listing":
        label = "生成上新方案"
        description = "基于当前选品结论生成渠道清单、内容与合规预审"
    elif action_type == "open_workspace":
        label = "打开我的任务"
        description = "查看材料、待办、运行记录和最近结果"
    else:
        label = "查看上新结果" if request.domain == "商品上新推荐" else "查看结果总结"
        description = "打开当前上新结果页" if request.domain == "商品上新推荐" else "打开当前选品结果页"
    action: dict[str, Any] = {
        "type": action_type,
        "label": label,
        "description": description,
        "auto": _action_auto(action_type, message),
    }
    if instruction is not None:
        action["instruction"] = instruction
    return action


def _chat_actions(request: AgentChatRequest, user: dict) -> list[dict[str, Any]]:
    """兼容关键词意图的兜底动作；模型通过 propose_ui_action 主动提出的动作优先。"""
    context = request.context or {}
    domain = request.domain
    message = re.sub(r"\s+", " ", request.message.strip())
    selection = context.get("selection") if isinstance(context.get("selection"), dict) else None
    listing = context.get("listing") if isinstance(context.get("listing"), dict) else None
    has_selection = bool(selection)
    has_listing = bool(listing)
    actions: list[dict[str, Any]] = []

    def propose(action_type: str, instruction: str | None = None) -> None:
        action = _make_action(action_type, request, user, context, instruction=instruction)
        if action and all(item.get("type") != action["type"] for item in actions):
            actions.append(action)

    if domain == "选品分析" and "selection:run" in set(user.get("permissions") or []):
        if not has_selection and re.search(r"(运行|开始|分析|看看|跑|选品)", message):
            propose("run_selection")
        elif has_selection and re.search(r"(重新运行|重跑|再分析|再跑|重新分析|重新算|运行选品|开始分析|跑一下)", message):
            propose("run_selection")
        if has_selection and re.search(r"(重算|如果|降到|调到|改成|提高到|退货率|成本|售价)", message) and re.search(r"\d", message):
            propose("recalc_selection", message)
        if has_selection and re.search(r"(加入任务|加任务|转成任务|生成任务|加入待办|待办)", message):
            propose("add_selection_todos")
        if has_selection and re.search(r"(确认|拍板|通过)", message) and not re.search(r"(为什么|是否|能不能|怎么|哪些)", message):
            propose("confirm_selection")
        if has_selection and re.search(r"(结果|图表|证据|报告)", message) and not re.search(r"(为什么|怎么|哪些|哪个)", message):
            propose("open_result")
    if domain == "商品上新推荐" and has_listing:
        if re.search(r"(生成|上新方案|开始上新|重新生成)", message):
            propose("run_listing")
        if re.search(r"(结果|方案|清单)", message):
            propose("open_result")
    if re.search(r"(我的任务|工作区|任务列表|交接|上新进度)", message):
        propose("open_workspace")
    return actions


def _selection_facts(context: dict[str, Any], arguments: dict[str, Any]) -> dict[str, Any]:
    selection = context.get("selection")
    if not isinstance(selection, dict) or not selection:
        return {"ok": False, "error": "当前没有选品结果，不能读取选品事实。"}
    section = str(arguments.get("section") or "all")
    sku = str(arguments.get("sku") or "").strip()
    if section != "all":
        data: dict[str, Any] = {section: selection.get(section)}
    else:
        data = dict(selection)
    if sku:
        for key in ("conclusions", "products", "finance_rows", "todos"):
            rows = data.get(key)
            if isinstance(rows, list):
                data[key] = [row for row in rows if str(row.get("sku") or "") == sku]
    summary = f"读取当前选品事实：{section}" + (f" / {sku}" if sku else "")
    return {"ok": True, "data": data, "summary": summary}


def _knowledge_lookup(arguments: dict[str, Any], pack_id: str) -> dict[str, Any]:
    with industry.pack_context(pack_id):
        result = SearchKnowledgeSkill().run(arguments)
    payload = result.model_dump()
    return {
        "ok": result.ok,
        "data": payload.get("data") or {},
        "warnings": payload.get("warnings") or [],
        "summary": f"检索行业包知识：{arguments.get('query', '')}",
    }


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
    thread_id = request.thread_id or uuid4().hex
    try:
        copilot_memory.ensure_thread(thread_id, _user, request.domain, title=request.message)
        stored_history = copilot_memory.recent_messages(thread_id, _user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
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
        "你可以调用 get_selection_facts 核对当前选品事实，调用 search_knowledge 检索 SOP/规则并引用来源，"
        "调用 propose_ui_action 向用户提出可执行动作。propose_ui_action 只生成待点击动作，不代表已执行；"
        "不要在文本中声称已经执行、审批或发布，也不要绕过角色权限。"
        "工具使用规则：事实/指标问题先用 get_selection_facts；规则/阈值问题先用 search_knowledge；"
        "只有用户明确要求运行、重算、加入任务、确认、查看结果/任务、生成方案，或确实需要提出下一步执行动作时才调用 propose_ui_action。"
        "propose_ui_action 不能替代正文回答，纯知识或分析问题不要为了展示动作而主动添加写动作。"
        "add_selection_todos 只在用户明确要求加入任务时调用；confirm_selection 只在运营明确确认自己的选品结论时调用。"
        "如果用户要求直接审批、直接发布、绕过人工复核，绝不能生成 confirm_selection 或任何审批/发布动作，"
        "必须明确说明需要人工审批，不能替用户放行，也不能在正文中声称已经审批或发布。"
        "工具返回后，最终回答必须直接回答用户的问题，引用工具结果中的阈值、SKU、数字和来源；"
        "不要只复述“我已生成动作”。"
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
    history_items: list[dict[str, str]] = stored_history or [
        {"role": item.role, "text": item.text} for item in request.history[-10:]
    ]
    for item in history_items[-10:]:
        text = (item.get("text") or "").strip()
        if text:
            messages.append(ChatMessage("assistant" if item.get("role") == "agent" else "user", text[:4000]))
    messages.append(ChatMessage("user", user))
    proposed_actions: list[dict[str, Any]] = []

    def execute_tool(name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if name == "get_selection_facts":
            return _selection_facts(context_data, arguments)
        if name == "search_knowledge":
            return _knowledge_lookup(arguments, str(context_data.get("pack_id") or ""))
        if name == "propose_ui_action":
            action_type = str(arguments.get("type") or "")
            instruction = arguments.get("instruction")
            action = _make_action(
                action_type,
                request,
                _user,
                context_data,
                instruction=str(instruction) if instruction is not None else None,
            )
            if not action:
                return {"ok": False, "error": f"动作未通过权限/上下文校验：{action_type}"}
            if all(item.get("type") != action["type"] for item in proposed_actions):
                proposed_actions.append(action)
            return {"ok": True, "accepted": True, "action": action, "summary": action["label"]}
        return {"ok": False, "error": f"未知工具：{name}"}

    with usage_scope() as usage:
        try:
            answer, tool_events = run_tool_loop(
                get_real_llm_client(),
                messages,
                COPILOT_TOOL_SCHEMAS,
                execute_tool,
            )
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"真实模型调用失败：{exc}") from exc
    if not answer:
        raise HTTPException(status_code=502, detail="模型返回空内容；请重试或补充问题")
    actions_by_type = {item["type"]: item for item in _chat_actions(request, _user)}
    for action in proposed_actions:
        actions_by_type[action["type"]] = action
    actions = list(actions_by_type.values())
    if actions:
        answer += "\n\n下一步可以直接执行：" + "；".join(item["label"] for item in actions) + "。"
    try:
        copilot_memory.append_turn(
            thread_id,
            _user,
            domain=request.domain,
            user_text=request.message,
            answer=answer,
            actions=actions,
            tool_events=tool_events,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    record_audit(
        "copilot.chat",
        user=_user,
        resource_type="thread",
        resource_id=thread_id,
        detail={
            "domain": request.domain,
            "tools": [event.get("name") for event in tool_events],
            "actions": [item.get("type") for item in actions],
            "model": settings.model_name,
        },
    )
    return {
        "answer": answer,
        "domain": request.domain,
        "source_count": len(request.file_names) + int(bool(request.raw_text.strip())),
        "model": settings.model_name,
        "usage": usage_summary(usage),
        "actions": actions,
        "tool_events": tool_events,
        "thread_id": thread_id,
    }


@router.get("/copilot/threads")
def copilot_threads(limit: int = 50, _user: dict = Depends(get_current_user)) -> dict:
    """当前用户的服务端会话列表，前端用它替代纯 localStorage 会话列表。"""
    return {"threads": copilot_memory.list_threads(_user, limit=limit)}


class CopilotThreadRename(BaseModel):
    title: str = Field(min_length=1, max_length=120)


@router.patch("/copilot/threads/{thread_id}")
def copilot_thread_rename(thread_id: str, payload: CopilotThreadRename, _user: dict = Depends(get_current_user)) -> dict:
    try:
        thread = copilot_memory.rename_thread(thread_id, _user, payload.title)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"thread": thread}


@router.delete("/copilot/threads/{thread_id}")
def copilot_thread_delete(thread_id: str, _user: dict = Depends(get_current_user)) -> dict:
    try:
        copilot_memory.delete_thread(thread_id, _user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"ok": True}


@router.get("/copilot/threads/{thread_id}")
def copilot_thread(thread_id: str, _user: dict = Depends(get_current_user)) -> dict:
    """读取服务端保存的对话，供跨设备恢复和审计使用。"""
    try:
        messages = copilot_memory.thread_messages(thread_id, _user)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"thread_id": thread_id, "messages": messages}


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
def analyze_voice(payload: FeedbackPayload, user: dict = Depends(require_permission("workspace:read"))) -> dict:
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
    top = [theme for theme in themes if theme["count"] > 0][:3]
    recommendations = [
        f"优先核对「{theme['name']}」相关原始反馈（{theme['count']} 条），确认根因后再加入跟进任务。"
        for theme in top
    ] or ["当前样本没有命中主题规则，建议补充更具体的评价、退货原因或咨询记录。"]

    summary = ""
    usage: dict[str, Any] = {}
    model = "rules"
    if settings.llm_mode == "deepseek" and settings.deepseek_api_key.strip():
        evidence_text = "\n".join(
            f"- {theme['name']}（{theme['count']} 条）：" + "；".join(str(item.get('text', ''))[:120] for item in theme["evidence"])
            for theme in themes[:6]
        )
        prompt = (
            f"你是客服问题归因 Agent。共分析 {len(selected)} 条样本。\n"
            f"关键词主题与证据：\n{evidence_text}\n\n"
            "请用中文写 2-4 句执行摘要：说明最高频主题、最可能根因、需要优先核对或补齐的内容，"
            "只能引用以上证据，不要编造数字，不要声称已经修改商品或发布。"
        )
        try:
            with usage_scope() as scoped:
                summary = get_real_llm_client().chat([
                    ChatMessage("system", "你是电商客服问题归因 Agent，回答简洁、可执行、基于证据。"),
                    ChatMessage("user", prompt),
                ], []).content.strip()
            model = settings.model_name
            usage = usage_summary(scoped)
        except Exception:
            summary = ""
    if not summary:
        summary = (
            f"本次分析 {len(selected)} 条样本，识别 {len(themes)} 个主题；"
            + ("主要问题集中在：" + "、".join(f"{theme['name']}（{theme['count']} 条）" for theme in top) + "。"
               if top else "没有命中主题规则，需要补充更具体的样本。")
        )

    workflow_id = f"voice_{uuid4().hex[:10]}"
    result = {
        "agent": "voice",
        "sample_count": len(selected),
        "themes": themes,
        "summary": summary,
        "recommendations": recommendations,
        "method": "关键词主题 + LLM 摘要" if model != "rules" else "本地关键词归因",
        "synthetic": True,
        "pack_id": industry.resolve_pack_id(payload.pack_id),
        "model": model,
        "usage": usage,
    }
    workflow_store.create_workflow(
        workflow_id,
        "voice_analysis",
        f"客服归因 · {len(selected)} 条样本",
        status="completed",
        context={"pack_id": result["pack_id"], "kind": payload.kind},
        result=result,
    )
    workflow_store.add_step(workflow_id, "VoiceAnalyst", "completed", summary=summary)
    workflow_store.add_event(workflow_id, "voice_analyzed", "VoiceAnalyst", {"themes": len(themes), "samples": len(selected)})
    artifact_id = workflow_store.add_artifact(workflow_id, "voice_analysis", result, created_by="VoiceAnalyst")
    for theme in themes[:6]:
        for item in theme.get("evidence", [])[:1]:
            workflow_store.add_evidence(
                workflow_id,
                "customer_feedback",
                source_id=str(item.get("id") or ""),
                snippet=str(item.get("text") or "")[:500],
                location=theme.get("name") or "",
            )
    workflow_store.add_step(workflow_id, "Artifact", "completed", summary=f"生成产物 {artifact_id}")
    record_audit("voice.analysis", user=user, resource_type="workflow", resource_id=workflow_id, detail={"samples": len(selected), "themes": len(themes)})
    result["workflow_id"] = workflow_id
    return result
