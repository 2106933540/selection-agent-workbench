"""Real CSV onboarding API and dataset-driven selection launch."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from app import case_service, dataset_service
from app.assistant import AssistantTaskCreate, create_assistant_task
from app.audit import record_audit
from app.auth import get_current_user, require_permission
from app.workflows import store

router = APIRouter(prefix="/api/data-imports", tags=["data-imports"])


class DatasetMapping(BaseModel):
    mapping: dict[str, str] = Field(default_factory=dict)


class DatasetImport(DatasetMapping):
    upload_id: str
    name: str = Field(default="", max_length=160)
    family_id: str = ""


class ComposeSelection(BaseModel):
    dataset_ids: list[str] = Field(min_length=1, max_length=20)


def _org(user: dict[str, Any]) -> str:
    return str((user.get("scope") or {}).get("org") or "demo")


@router.get("")
def list_imported_datasets(include_archived: bool = False, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"datasets": dataset_service.list_datasets(_org(user), str(user.get("role") or ""), include_archived and user.get("role") == "admin")}


@router.post("/preview")
async def preview_csv(file: UploadFile = File(...), pack_id: str | None = Form(None), kind: str = Form("product"), user: dict[str, Any] = Depends(require_permission("data:manage"))) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名为空")
    content = await file.read()
    try:
        return dataset_service.preview_upload(content, file.filename, pack_id or "apparel", kind)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/{upload_id}/validate")
def validate_mapping(upload_id: str, payload: DatasetMapping, user: dict[str, Any] = Depends(require_permission("data:manage"))) -> dict[str, Any]:
    try:
        return dataset_service.validate_upload(upload_id, payload.mapping)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("")
def import_dataset(payload: DatasetImport, user: dict[str, Any] = Depends(require_permission("data:manage"))) -> dict[str, Any]:
    try:
        dataset = dataset_service.import_upload(payload.upload_id, payload.name, payload.mapping, user, payload.family_id)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record_audit("dataset.import", user=user, resource_type="dataset", resource_id=dataset["id"], detail={"name": dataset["name"], "rows": dataset["row_count"], "valid": dataset["valid_count"], "quality_score": dataset["quality_score"]})
    return {"dataset": dataset}


@router.get("/requirements")
def dataset_requirements(pack_id: str = "apparel", kind: str = "product", user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"requirements": dataset_service.requirements(pack_id, kind)}


@router.get("/template.csv")
def dataset_template(kind: str = "product", user: dict[str, Any] = Depends(get_current_user)) -> Response:
    if kind == "review":
        content = "评论ID,sku,评分,平台,评论内容\nRV-001,SKU-示例,4,淘宝,实际评价文本\n"
    elif kind == "return_reason":
        content = "sku,销量,退货数,主要退货原因\nSKU-示例,180,22,尺码偏小;面料起球\n"
    else:
        content = "sku,商品名称,类目,吊牌价,活动价,成本价,平台,月销,评分,退货率,供应商,起订量,交期天数,尺码表,合规报告,打样天数\nSKU-示例,轻量短款羽绒服,羽绒服,469,399,210,淘宝,180,4.6,8%,示例供应商,300,20,有,GB18401-B,7\n"
    return Response(content="\ufeff" + content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=dataset_import_template.csv"})


@router.get("/{dataset_id}")
def get_imported_dataset(dataset_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    dataset = dataset_service.dataset_detail(_org(user), dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="dataset not found")
    if user.get("role") != "admin" and str(user.get("role") or "") not in dataset.get("allowed_roles", []):
        raise HTTPException(status_code=403, detail="当前角色无权查看该数据集")
    references = []
    try:
        for case in case_service.list_cases(user, scope="all")["cases"]:
            if dataset_id in (case.get("dataset_ids") or []):
                references.append({"id": case["id"], "title": case["title"], "stage": case["stage"], "status": case["status"], "updated_at": case["updated_at"]})
    except Exception:
        references = []
    return {"dataset": dataset, "references": references}


def _launch_selection(ids: list[str], user: dict[str, Any]) -> dict[str, Any]:
    org = _org(user)
    try:
        bundle = dataset_service.selection_bundle(org, ids, str(user.get("role") or ""))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not bundle["files"]:
        raise HTTPException(status_code=409, detail="数据集缺少标准化选品资料，请重新导入")
    primary = bundle["primary"]
    names = "、".join(item["name"] for item in bundle["datasets"])
    message = f"使用已校验数据集 {names} 分析 {bundle['valid_count']} 条数据，输出选品结论、风险和待办"
    context = {
        "dataset_id": primary["id"], "dataset_ids": bundle["dataset_ids"], "datasets": bundle["datasets"],
        "dataset_name": primary["name"], "dataset_row_count": bundle["valid_count"], "dataset_quality_score": bundle["quality_score"],
        "file_names": bundle["files"], "industry_pack": primary.get("pack_id") or "apparel",
        "selection_message": f"只使用数据集 {names} 的 {bundle['valid_count']} 条已校验数据（商品价格、供应商报价与可选评价/退货原因）进行选品分析。不要改用内置其他商品样例；未提供的资料标记为缺口。",
    }
    result = create_assistant_task(AssistantTaskCreate(message=message, skill_id="selection", context=context), user)
    task = result.get("task") or {}
    record_audit("dataset.selection.start", user=user, resource_type="dataset", resource_id=primary["id"], detail={"task_id": task.get("id"), "workflow_id": task.get("workflow_id"), "valid_rows": bundle["valid_count"], "dataset_ids": bundle["dataset_ids"]})
    return {"task": task, "plan": result.get("plan"), "dataset": primary, "datasets": bundle["datasets"]}


@router.post("/selection")
def start_combined_selection(payload: ComposeSelection, user: dict[str, Any] = Depends(require_permission("selection:run"))) -> dict[str, Any]:
    return _launch_selection(payload.dataset_ids, user)


@router.post("/{dataset_id}/selection")
def start_selection(dataset_id: str, user: dict[str, Any] = Depends(require_permission("selection:run"))) -> dict[str, Any]:
    org = _org(user)
    dataset = dataset_service.get_dataset(org, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="dataset not found")
    return _launch_selection([dataset_id], user)


@router.post("/{dataset_id}/voice")
def start_voice(dataset_id: str, user: dict[str, Any] = Depends(require_permission("workspace:write"))) -> dict[str, Any]:
    org = _org(user)
    dataset = dataset_service.get_dataset(org, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="dataset not found")
    if dataset.kind not in {"review", "return_reason"}:
        raise HTTPException(status_code=422, detail="只有评价或退货原因数据集可启动客服归因")
    if dataset.archived_at:
        raise HTTPException(status_code=409, detail="数据集已归档，不能继续用于新任务")
    detail = dataset_service.dataset_detail(org, dataset_id) or {}
    if user.get("role") != "admin" and str(user.get("role") or "") not in detail.get("allowed_roles", []):
        raise HTTPException(status_code=403, detail="当前角色无权使用该数据集")
    rows = dataset_service.dataset_detail(org, dataset_id)["rows"]
    kind = "商品评价" if dataset.kind == "review" else "退货原因"
    feedback = [{"id": row.get("feedback_id") or f"{dataset_id}-{index}", "kind": kind, "text": str(row.get("text") or "")} for index, row in enumerate(rows, 1)]
    context = {"feedback": feedback, "industry_pack": dataset.pack_id, "dataset_id": dataset.id, "dataset_name": dataset.name}
    result = create_assistant_task(AssistantTaskCreate(message=f"对数据集「{dataset.name}」的 {len(feedback)} 条客服样本做问题归因", skill_id="voice", context=context), user)
    return {"task": result.get("task"), "plan": result.get("plan"), "dataset": dataset_service.dataset_summary(dataset)}


class DatasetAccessUpdate(BaseModel):
    allowed_roles: list[str] = Field(min_length=1, max_length=4)


@router.patch("/{dataset_id}/access")
def update_dataset_access(dataset_id: str, payload: DatasetAccessUpdate, user: dict[str, Any] = Depends(require_permission("data:manage"))) -> dict[str, Any]:
    try:
        dataset = dataset_service.update_access(_org(user), dataset_id, payload.allowed_roles)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not dataset:
        raise HTTPException(status_code=404, detail="dataset not found")
    record_audit("dataset.access.update", user=user, resource_type="dataset", resource_id=dataset_id, detail={"allowed_roles": dataset["allowed_roles"]})
    return {"dataset": dataset}


@router.post("/{dataset_id}/archive")
def archive_imported_dataset(dataset_id: str, user: dict[str, Any] = Depends(require_permission("data:manage"))) -> dict[str, Any]:
    dataset = dataset_service.archive_dataset(_org(user), dataset_id, True)
    if not dataset:
        raise HTTPException(status_code=404, detail="dataset not found")
    record_audit("dataset.archive", user=user, resource_type="dataset", resource_id=dataset_id)
    return {"dataset": dataset}


@router.post("/{dataset_id}/restore")
def restore_imported_dataset(dataset_id: str, user: dict[str, Any] = Depends(require_permission("data:manage"))) -> dict[str, Any]:
    dataset = dataset_service.archive_dataset(_org(user), dataset_id, False)
    if not dataset:
        raise HTTPException(status_code=404, detail="dataset not found")
    record_audit("dataset.restore", user=user, resource_type="dataset", resource_id=dataset_id)
    return {"dataset": dataset}
