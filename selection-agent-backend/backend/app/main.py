"""FastAPI 入口：资料包列表、资料上传、RAG 检索、SSE 流式运行与会话回放。

启动：uvicorn app.main:app --reload --port 8000
"""

from __future__ import annotations

import asyncio
import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from app import escalation, industry, platform_db
from app.auth import get_current_user, organization_ids, require_permission, validate_auth_settings
from app.assistant import router as assistant_router
from app.auth_router import router as auth_router
from app.cases_router import router as cases_router
from app.dataset_router import router as dataset_router
from app.access_router import router as access_router
from app.policy_router import router as policy_router
from app.agents_router import router as agents_router
from app.audit_router import router as audit_router
from app.automation_router import router as automation_router
from app.competitor_router import router as competitor_router
from app.jobs_router import router as jobs_router
from app.observability import setup_observability
from app.agent.loop import AgentRunner
from app.workbench_helpers import build_agent_suggestions, fork_state_for_recalc
from app.config import SAMPLE_DIR, settings
from app.org_scope import organization
from app.datasource.database import DatabaseSource
from app.datasource.files import infer_material_type
from app.listing import router as listing_router
from app.management import router as management_router
from app.llm import get_llm_client
from app.ops import router as ops_router
from app.recalc import apply_param_change, build_instruction, ensure_recomputed, parse_param_change
from app.report_export import build_markdown, build_pdf
from app.scenario import load_scenario
from app.skills.parse_materials import OPTIONAL_EXT, SUPPORTED_EXT
from app.skills.search_knowledge import SearchKnowledgeSkill
from app.usage import usage_summary
from app.integrations_router import router as integrations_router
from app.market import router as market_router
from app.workflows.router import router as workflows_router
from app.workflows import store as workflow_store

logger = logging.getLogger(__name__)
validate_auth_settings()
scenario = load_scenario()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """后台 SLA 巡检：只写提醒，不执行审批、发布或规则变更。"""
    if settings.environment != "production":
        platform_db.create_all()
    task: asyncio.Task[Any] | None = None
    if settings.auto_escalation_enabled and settings.sla_scheduler_mode == "inline":
        async def monitor() -> None:
            while True:
                try:
                    organizations = sorted(set(await asyncio.to_thread(workflow_store.list_organizations)) | set(organization_ids())) or ["demo"]
                    for org in organizations:
                        with organization(org):
                            await asyncio.to_thread(escalation.run_auto_escalation)
                except asyncio.CancelledError:
                    raise
                except Exception:
                    logger.exception("自动 SLA 巡检失败")
                await asyncio.sleep(max(1, settings.escalation_interval_minutes) * 60)

        task = asyncio.create_task(monitor())
    try:
        yield
    finally:
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass


app = FastAPI(title=scenario.name, version="0.3.0", lifespan=lifespan)

# 开发期跨域：显式允许 Vite 5173，并放行本机其它端口（如 5179 演示页）
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_origin_regex=r"http://(localhost|127\.0\.0\.1):\d+",
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
app.include_router(cases_router)
app.include_router(dataset_router)
app.include_router(access_router)
app.include_router(policy_router)
app.include_router(assistant_router)
app.include_router(agents_router)
app.include_router(audit_router)
app.include_router(automation_router)
app.include_router(competitor_router)
app.include_router(jobs_router)
app.include_router(ops_router)
app.include_router(listing_router)
app.include_router(workflows_router)
app.include_router(management_router)
app.include_router(integrations_router)
app.include_router(market_router)
setup_observability(app)

DIRTY_KEYWORDS = ("broken", "unsupported", "dirty", "脏", "缺")


class RunRequest(BaseModel):
    message: str
    file_names: list[str] = Field(default_factory=list)
    file_types: dict[str, str] = Field(default_factory=dict)
    data_source: Literal["file", "database", "mixed"] = "file"
    db_datasets: list[str] = Field(default_factory=list)
    raw_text: str = Field(default="", max_length=20000, description="用户直接粘贴的资料正文")
    simulate_error: bool = Field(default=False, description="演示：首次工具输出不完整，触发校验失败与错误回灌")
    session_id: str | None = None
    pack_id: str | None = None


class SearchRequest(BaseModel):
    query: str = Field(min_length=1)
    top_k: int = 4
    pack_id: str | None = None


def _sample_dir(pack_id: str | None = None) -> Path:
    resolved = industry.resolve_pack_id(pack_id)
    # 测试会 monkeypatch app.main.SAMPLE_DIR；服装包沿用该路径，其他包读取行业包样例。
    if resolved == "apparel":
        return SAMPLE_DIR
    return industry.pack_path(resolved, "samples", "app/data/samples")


def _material_type(file_name: str, pack_id: str | None = None) -> tuple[str, str]:
    with industry.pack_context(pack_id):
        material_type = infer_material_type(file_name)
        return material_type, load_scenario(pack_id).material_label(material_type)


@app.get("/api/industry/packs")
def list_industry_packs() -> dict[str, Any]:
    return {"packs": industry.list_packs_public(), "default": industry.DEFAULT_PACK_ID}


@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "llm_mode": settings.llm_mode,
        "model": settings.model_name,
        "database": DatabaseSource().status(),
    }


@app.get("/api/scenario")
def get_scenario(pack_id: str | None = None, _user: dict = Depends(get_current_user)) -> dict[str, Any]:
    """返回声明式业务场景，前端据此展示资料类型与技能编排。"""
    return {**load_scenario(pack_id).model_dump(), "pack_id": industry.resolve_pack_id(pack_id)}


@app.get("/api/samples")
def list_samples(pack_id: str | None = None, _user: dict = Depends(get_current_user)) -> dict[str, Any]:
    """列出可分析的资料包，标注资料类型与是否为容错演示专用脏样本。"""
    items = []
    sample_root = _sample_dir(pack_id)
    if not sample_root.exists():
        return {"samples": [], "pack_id": industry.resolve_pack_id(pack_id)}
    for path in sorted(sample_root.iterdir()):
        if not path.is_file():
            continue
        material_type, label = _material_type(path.name, pack_id)
        items.append(
            {
                "file_name": path.name,
                "size": path.stat().st_size,
                "material_type": material_type,
                "material_label": label,
                "is_dirty_sample": any(k in path.name.lower() for k in DIRTY_KEYWORDS),
            }
        )
    return {"samples": items, "pack_id": industry.resolve_pack_id(pack_id)}


@app.get("/api/datasets")
def list_datasets(_user: dict = Depends(get_current_user)) -> dict[str, Any]:
    """列出可接入的数据库数据集；与文件资料返回同构的 MaterialDigest。"""
    source = DatabaseSource()
    datasets = source.list_datasets()
    status = source.status()
    return {
        "datasets": [dataset.model_dump() for dataset in datasets],
        "database": status,
        "warning": None if datasets else "数据库暂不可用，请检查 DATABASE_URL 或运行演示库播种脚本",
    }


@app.post("/api/upload")
async def upload(file: UploadFile = File(...), pack_id: str | None = Form(None), _user: dict = Depends(get_current_user)) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名为空")
    suffix = Path(file.filename).suffix.lower()
    if suffix not in SUPPORTED_EXT and suffix not in OPTIONAL_EXT:
        raise HTTPException(status_code=400, detail=f"不支持的文件类型：{suffix}")
    safe_name = Path(file.filename).name  # 去掉任何路径成分
    sample_root = _sample_dir(pack_id)
    target = (sample_root / safe_name).resolve()
    if not str(target).startswith(str(sample_root.resolve())):
        raise HTTPException(status_code=400, detail="非法文件名")
    if target.exists():
        # 上传目录与内置样本共用，直接写入会覆盖内置样本，造成不可逆的数据丢失。
        raise HTTPException(status_code=409, detail=f"已存在同名资料：{safe_name}，请改名后重新上传")
    content = await file.read()
    if len(content) > settings.upload_max_mb * 1024 * 1024:
        raise HTTPException(status_code=413, detail=f"文件超过 {settings.upload_max_mb}MB 上限")
    target.write_bytes(content)
    material_type, label = _material_type(safe_name, pack_id)
    return {
        "file_name": safe_name,
        "size": target.stat().st_size,
        "material_type": material_type,
        "material_label": label,
    }


@app.delete("/api/samples/{file_name}")
def delete_sample(file_name: str, pack_id: str | None = None, _user: dict = Depends(get_current_user)) -> dict[str, Any]:
    """把资料文件移出资料包。

    软删除：文件移到 samples/.trash/ 并带时间戳，不做物理删除——
    内置样本是演示与测试的基线，误删后需要能原样恢复。
    """
    safe_name = Path(file_name).name  # 去掉任何路径成分
    if not safe_name or safe_name != file_name:
        raise HTTPException(status_code=400, detail="非法文件名")
    sample_root = _sample_dir(pack_id)
    source = (sample_root / safe_name).resolve()
    if not str(source).startswith(str(sample_root.resolve())):
        raise HTTPException(status_code=400, detail="非法文件名")
    if not source.is_file():
        raise HTTPException(status_code=404, detail=f"资料不存在：{safe_name}")

    trash_dir = sample_root / ".trash"
    trash_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    target = trash_dir / f"{stamp}_{safe_name}"
    source.replace(target)
    return {"file_name": safe_name, "trashed_as": target.name}


@app.post("/api/search")
def search(req: SearchRequest, _user: dict = Depends(get_current_user)) -> dict[str, Any]:
    """RAG 口语化检索：前端可直接体验'这个裙子会不会压货'这类问法。"""
    with industry.pack_context(req.pack_id):
        result = SearchKnowledgeSkill().safe_run({"query": req.query, "top_k": req.top_k})
    return result.model_dump()


@app.post("/api/run")
def run(req: RunRequest, _user: dict = Depends(require_permission("selection:run"))) -> StreamingResponse:
    """SSE：每个 Agent 动作推一条 trace 事件，结束推完整 state。"""

    def event_stream():
        import queue
        import threading

        runner = AgentRunner(get_llm_client())
        existing = AgentRunner.load_state(req.session_id) if req.session_id else None

        # 改参数重算：参数变更在代码里解析并落到 SKU 画像，派生新会话保留上一轮报告，
        # 不指望模型自己把「退货率改成 12%」落到工具参数上（实测它会反问要实测数据）。
        prepared = existing
        message = req.message
        change = None
        updated_products: list[dict[str, Any]] = []
        if existing is not None:
            products = (existing.artifacts.get("extraction") or {}).get("products") or []
            change = parse_param_change(req.message, products) if products else None
            if change is not None:
                prepared = fork_state_for_recalc(existing)
                updated_products, applied = apply_param_change(products, change)
                prepared.artifacts.setdefault("extraction", {})["products"] = updated_products
                prepared.param_change = change.to_dict(applied)
                message = build_instruction(req.message, change, len(updated_products))
            else:
                existing.param_change = {}

        q: queue.Queue[Any] = queue.Queue()
        SENTINEL = object()

        def sse(event: str, data: dict[str, Any]) -> str:
            return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        def worker() -> None:
            try:
                state = runner.run(
                    user_message=message,
                    file_names=req.file_names,
                    file_types=req.file_types,
                    data_source=req.data_source,
                    db_datasets=req.db_datasets,
                    raw_text=req.raw_text,
                    simulate_error=req.simulate_error,
                    state=prepared,
                    on_event=lambda trace_event: q.put(trace_event),
                )
                if change is not None:
                    # 模型没按新参数重算时由代码兜底重算，保证 Diff 一定有数
                    ensure_recomputed(
                        state,
                        change,
                        updated_products,
                        on_event=lambda trace_event: q.put(trace_event),
                    )
                    AgentRunner._persist(state)
                q.put(("__done__", state))
            except Exception as exc:  # 兜底：线程异常也要通知前端
                q.put(("__error__", f"{exc.__class__.__name__}: {exc}"))
            finally:
                q.put(SENTINEL)

        threading.Thread(target=worker, daemon=True).start()

        while True:
            item = q.get()
            if item is SENTINEL:
                break
            if isinstance(item, tuple) and item[0] == "__done__":
                state = item[1]
                yield sse("suggestions", {"items": build_agent_suggestions(state.artifacts or {})})
                yield sse(
                    "done",
                    {
                        "session_id": state.session_id,
                        "parent_session_id": state.parent_session_id,
                        "pack_id": state.pack_id,
                        "status": state.status,
                        "route": state.route,
                        "route_label": state.route_label,
                        "route_reason": state.route_reason,
                        "final_answer": state.final_answer,
                        "artifacts": state.artifacts,
                        "usage": usage_summary(state.usage),
                        "param_change": state.param_change,
                        "error": state.error,
                    },
                )
            elif isinstance(item, tuple) and item[0] == "__error__":
                yield sse("error", {"message": item[1]})
            else:
                yield sse("trace", item.model_dump())

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@app.post("/api/analyze")
def analyze(req: RunRequest, _user: dict = Depends(require_permission("selection:run"))) -> StreamingResponse:
    """兼容别名：与 /api/run 完全一致，仅新增路径，不改变原行为。"""
    return run(req)


@app.get("/api/sessions/{session_id}")
def get_session(session_id: str, _user: dict = Depends(get_current_user)) -> dict[str, Any]:
    state = AgentRunner.load_state(session_id)
    if state is None:
        raise HTTPException(status_code=404, detail="会话不存在或已清理")
    return state.model_dump()


@app.get("/api/sessions/{session_id}/report.md")
def download_markdown_report(session_id: str, _user: dict = Depends(get_current_user)) -> Response:
    state = AgentRunner.load_state(session_id)
    if state is None or not state.artifacts.get("report"):
        raise HTTPException(status_code=404, detail="报告不存在或尚未生成")
    return Response(
        content=build_markdown(state).encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="selection_report_{session_id}.md"'
        },
    )


@app.get("/api/sessions/{session_id}/report.pdf")
def download_pdf_report(session_id: str, _user: dict = Depends(get_current_user)) -> Response:
    state = AgentRunner.load_state(session_id)
    if state is None or not state.artifacts.get("report"):
        raise HTTPException(status_code=404, detail="报告不存在或尚未生成")
    try:
        content = build_pdf(state)
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="PDF 导出依赖未安装，请安装 reportlab") from exc
    return Response(
        content=content,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="selection_report_{session_id}.pdf"'
        },
    )
