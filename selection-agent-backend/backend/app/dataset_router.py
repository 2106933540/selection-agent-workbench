"""Real CSV onboarding API and dataset-driven selection launch."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile
from pydantic import BaseModel, Field

from app import dataset_service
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


def _org(user: dict[str, Any]) -> str:
    return str((user.get("scope") or {}).get("org") or "demo")


@router.get("")
def list_imported_datasets(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    return {"datasets": dataset_service.list_datasets(_org(user))}


@router.post("/preview")
async def preview_csv(file: UploadFile = File(...), pack_id: str | None = Form(None), user: dict[str, Any] = Depends(require_permission("selection:run"))) -> dict[str, Any]:
    if not file.filename:
        raise HTTPException(status_code=400, detail="文件名为空")
    content = await file.read()
    try:
        return dataset_service.preview_upload(content, file.filename, pack_id or "apparel")
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/{upload_id}/validate")
def validate_mapping(upload_id: str, payload: DatasetMapping, user: dict[str, Any] = Depends(require_permission("selection:run"))) -> dict[str, Any]:
    try:
        return dataset_service.validate_upload(upload_id, payload.mapping)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("")
def import_dataset(payload: DatasetImport, user: dict[str, Any] = Depends(require_permission("selection:run"))) -> dict[str, Any]:
    try:
        dataset = dataset_service.import_upload(payload.upload_id, payload.name, payload.mapping, user)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    record_audit("dataset.import", user=user, resource_type="dataset", resource_id=dataset["id"], detail={"name": dataset["name"], "rows": dataset["row_count"], "valid": dataset["valid_count"], "quality_score": dataset["quality_score"]})
    return {"dataset": dataset}


@router.get("/template.csv")
def dataset_template(user: dict[str, Any] = Depends(get_current_user)) -> Response:
    content = "sku,商品名称,类目,吊牌价,活动价,成本价,平台,月销,评分,退货率,供应商,起订量,交期天数,尺码表,合规报告,打样天数\nSKU-示例,轻量短款羽绒服,羽绒服,469,399,210,淘宝,180,4.6,8%,示例供应商,300,20,有,GB18401-B,7\n"
    return Response(content="\ufeff" + content, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": "attachment; filename=dataset_import_template.csv"})


@router.get("/{dataset_id}")
def get_imported_dataset(dataset_id: str, user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    dataset = dataset_service.dataset_detail(_org(user), dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="dataset not found")
    return {"dataset": dataset}


@router.post("/{dataset_id}/selection")
def start_selection(dataset_id: str, user: dict[str, Any] = Depends(require_permission("selection:run"))) -> dict[str, Any]:
    org = _org(user)
    dataset = dataset_service.get_dataset(org, dataset_id)
    if not dataset:
        raise HTTPException(status_code=404, detail="dataset not found")
    if dataset.valid_count <= 0:
        raise HTTPException(status_code=409, detail="数据集没有通过校验的行，不能启动选品")
    files = dataset_service.dataset_summary(dataset).get("selection_files") or []
    if not files:
        raise HTTPException(status_code=409, detail="数据集缺少标准化选品资料，请重新导入")
    message = f"使用已校验数据集「{dataset.name}」分析 {dataset.valid_count} 条商品，输出选品结论、风险和待办"
    context = {
        "dataset_id": dataset.id, "dataset_name": dataset.name, "dataset_row_count": dataset.valid_count,
        "dataset_quality_score": dataset.quality_score, "file_names": files,
        "industry_pack": dataset.pack_id,
        "selection_message": f"只使用数据集「{dataset.name}」的 {dataset.valid_count} 条已校验商品数据（价格表与供应商报价）进行选品分析。不要改用内置其他商品样例；未提供的评论/退货资料标记为缺口。",
    }
    result = create_assistant_task(AssistantTaskCreate(message=message, skill_id="selection", context=context), user)
    task = result.get("task") or {}
    record_audit("dataset.selection.start", user=user, resource_type="dataset", resource_id=dataset.id, detail={"task_id": task.get("id"), "workflow_id": task.get("workflow_id"), "valid_rows": dataset.valid_count})
    return {"task": task, "plan": result.get("plan"), "dataset": dataset_service.dataset_summary(dataset)}
