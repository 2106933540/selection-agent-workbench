"""本机商品运营工作区 API：MVP 结构化材料、任务与客服样本归因。"""

from __future__ import annotations

from pathlib import Path
from datetime import datetime, timezone
from uuid import uuid4
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException

from app import industry, workspace_store
from app.auth import get_current_user, require_permission
from pydantic import BaseModel, Field

from app.config import SAMPLE_DIR, settings
from app.llm import ChatMessage, get_real_llm_client
from app.usage import usage_summary
from app.usage_tracker import usage_scope

router = APIRouter(prefix="/api/ops", tags=["operations-workspace"])

class AgentChatRequest(BaseModel):
    domain: Literal["通用问题", "选品分析", "商品上新推荐", "客服问题归因"]
    message: str = Field(min_length=1, max_length=4000)
    raw_text: str = Field(default="", max_length=20000)
    file_names: list[str] = Field(default_factory=list, max_length=10)

@router.post("/agent/chat")
def agent_chat(request: AgentChatRequest, _user: dict = Depends(get_current_user)) -> dict:
    """Use configured real LLM with only current user supplied material."""
    context = request.raw_text.strip()
    for name in request.file_names:
        safe = Path(name).name
        if safe != name:
            raise HTTPException(status_code=400, detail="文件名无效")
        path = (SAMPLE_DIR / safe).resolve()
        if not str(path).startswith(str(SAMPLE_DIR.resolve())) or not path.is_file():
            raise HTTPException(status_code=404, detail=f"上传资料不存在：{safe}")
        context += f"\n\n--- 用户上传文件：{safe} ---\n" + path.read_text(encoding="utf-8-sig", errors="replace")[:12000]
    system = ("你是电商运营数据分析 Agent。当前领域：" + request.domain + "。只依据用户提供的资料回答；缺少数据时明确追问，不得编造数值、结论或证据。" 
              "选品分析应比较 SKU、经营空间、风险和所需补充数据；商品上新推荐应整理资料完整度、内容建议和平台待确认事项；客服问题归因应归纳评价、退货原因、咨询记录中的主题并引用原文。" 
              "给出简洁结论、数据依据、风险/限制和可执行下一步。")
    user = request.message + ("\n\n用户提供的数据：\n" + context if context else "\n\n用户尚未提供资料。如问题依赖具体商品数据，请先向用户索取，不得套用示例数据。")
    with usage_scope() as usage:
        try:
            answer = get_real_llm_client().chat([ChatMessage("system", system), ChatMessage("user", user)], []).content.strip()
        except Exception as exc:
            raise HTTPException(status_code=503, detail=f"真实模型调用失败：{exc}") from exc
    if not answer:
        raise HTTPException(status_code=502, detail="模型返回空内容；请重试或补充问题")
    return {
        "answer": answer,
        "domain": request.domain,
        "source_count": len(request.file_names) + int(bool(request.raw_text.strip())),
        "model": settings.model_name,
        "usage": usage_summary(usage),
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
