"""Real CSV data onboarding: parse → map → validate → import → selection input."""

from __future__ import annotations

import csv
import io
import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from app import industry
from app.config import RUNS_DIR, SAMPLE_DIR, settings
from app.platform_db import ImportedDataset, session_scope

UPLOAD_DIR = RUNS_DIR / "dataset_uploads"
MAX_ROWS = 2000

FIELD_SPECS: list[dict[str, Any]] = [
    {"key": "sku", "label": "SKU", "required": True, "aliases": ["sku", "商品id", "商品编号", "货号", "款号", "商品编码"], "description": "唯一商品编号"},
    {"key": "product_name", "label": "商品名称", "required": True, "aliases": ["商品名称", "商品名", "商品", "标题", "product_name", "name"], "description": "用于报告的商品名"},
    {"key": "price", "label": "实际售价", "required": True, "aliases": ["活动价", "售价", "到手价", "价格", "price", "promo_price"], "description": "用户实际支付价格"},
    {"key": "cost", "label": "成本价", "required": True, "aliases": ["成本价", "成本", "进价", "cost", "cost_price"], "description": "单件采购成本"},
    {"key": "category", "label": "类目", "required": False, "aliases": ["类目", "品类", "分类", "category"]},
    {"key": "list_price", "label": "吊牌价", "required": False, "aliases": ["吊牌价", "原价", "划线价", "list_price"]},
    {"key": "channel", "label": "平台/渠道", "required": False, "aliases": ["平台", "渠道", "channel", "platform"]},
    {"key": "monthly_sales", "label": "月销", "required": False, "aliases": ["月销", "月销量", "销量", "monthly_sales"]},
    {"key": "rating", "label": "评分", "required": False, "aliases": ["评分", "评价分", "rating"]},
    {"key": "return_rate", "label": "退货率", "required": False, "aliases": ["退货率", "return_rate"]},
    {"key": "stock", "label": "库存", "required": False, "aliases": ["库存", "stock"]},
    {"key": "supplier", "label": "供应商", "required": False, "aliases": ["供应商", "supplier"]},
    {"key": "moq", "label": "起订量", "required": False, "aliases": ["起订量", "MOQ", "moq"]},
    {"key": "lead_time_days", "label": "交期天数", "required": False, "aliases": ["交期天数", "交期", "lead_time_days", "lead_time"]},
    {"key": "size_chart", "label": "尺码表", "required": False, "aliases": ["尺码表", "size_chart"]},
    {"key": "compliance_report", "label": "合规报告", "required": False, "aliases": ["合规报告", "合规资质", "compliance_report"]},
    {"key": "sample_days", "label": "打样天数", "required": False, "aliases": ["打样天数", "sample_days"]},
]
SPEC_BY_KEY = {item["key"]: item for item in FIELD_SPECS}


def _norm(value: str) -> str:
    return re.sub(r"[\s_\-（）()【】\[\]·/]+", "", str(value or "").lower())


def suggest_mapping(headers: list[str]) -> dict[str, str]:
    by_norm = {_norm(header): header for header in headers if str(header).strip()}
    used: set[str] = set()
    mapping: dict[str, str] = {}
    for spec in FIELD_SPECS:
        candidates = [spec["key"], spec["label"], *spec.get("aliases", [])]
        for alias in candidates:
            header = by_norm.get(_norm(alias))
            if header and header not in used:
                mapping[spec["key"]] = header
                used.add(header)
                break
    return mapping


def _decode(content: bytes) -> str:
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            return content.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 编码无法识别，请导出为 UTF-8 或 GB18030")


def _read_rows(content: bytes) -> tuple[list[str], list[tuple[int, list[str]]]]:
    text = _decode(content)
    reader = csv.reader(io.StringIO(text))
    all_rows = [row for row in reader]
    if not all_rows:
        raise ValueError("CSV 为空")
    header_index = next((index for index, row in enumerate(all_rows) if any(str(cell).strip() for cell in row)), None)
    if header_index is None:
        raise ValueError("CSV 缺少表头")
    headers = [str(cell).strip() for cell in all_rows[header_index]]
    if not headers or not any(headers):
        raise ValueError("CSV 缺少表头")
    if len([item for item in headers if item]) != len(set(item for item in headers if item)):
        raise ValueError("CSV 表头存在重复列名，请先改名")
    rows = []
    for index, row in enumerate(all_rows[header_index + 1:], start=header_index + 2):
        if not any(str(cell).strip() for cell in row):
            continue
        rows.append((index, row))
    if not rows:
        raise ValueError("CSV 只有表头，没有数据行")
    if len(rows) > MAX_ROWS:
        raise ValueError(f"CSV 超过 {MAX_ROWS} 行上限，请拆分为多个数据集")
    return headers, rows


def _number(value: Any, *, percent: bool = False) -> float | None:
    text = str(value or "").strip()
    if not text:
        return None
    is_percent = text.endswith("%")
    text = text.replace(",", "").replace("¥", "").replace("￥", "").replace("$", "").replace("元", "").replace("%", "").strip()
    try:
        parsed = float(text)
    except ValueError as exc:
        raise ValueError(f"不是合法数字：{value}") from exc
    if percent:
        if is_percent or parsed > 1:
            parsed = parsed / 100
        if parsed < 0 or parsed > 1:
            raise ValueError(f"退货率应在 0% 到 100% 之间：{value}")
    return parsed


def _integer(value: Any, name: str) -> int | None:
    parsed = _number(value)
    if parsed is None:
        return None
    if parsed < 0 or int(parsed) != parsed:
        raise ValueError(f"{name}应为非负整数：{value}")
    return int(parsed)


def _yes(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return ""
    return "有" if text.lower() in {"有", "是", "true", "1", "yes", "y", "已提供"} else "无"


def _error(row: int, field: str, code: str, message: str, sku: str = "", value: Any = None) -> dict[str, Any]:
    return {"row": row, "sku": sku, "field": field, "code": code, "message": message, "value": value}


def _validate(headers: list[str], raw_rows: list[tuple[int, list[str]]], mapping: dict[str, str]) -> dict[str, Any]:
    missing_required: list[str] = []
    mapping_errors: list[dict[str, Any]] = []
    for spec in FIELD_SPECS:
        header = mapping.get(spec["key"], "")
        if header and header not in headers:
            mapping_errors.append(_error(0, spec["key"], "mapping", f"映射列不存在：{header}"))
            header = ""
        if spec["required"] and not header:
            missing_required.append(spec["label"])
    if missing_required and not mapping_errors:
        mapping_errors.append(_error(0, "mapping", "required", f"缺少必填映射：{'、'.join(missing_required)}"))
    errors = list(mapping_errors)
    preview: list[dict[str, Any]] = []
    valid_rows: list[dict[str, Any]] = []
    seen: set[str] = set()
    invalid_rows = 0
    if not missing_required and not mapping_errors:
        for line, cells in raw_rows:
            row = {header: (cells[index].strip() if index < len(cells) else "") for index, header in enumerate(headers)}
            values = {key: (row.get(mapping.get(key, ""), "") if mapping.get(key) else "") for key in SPEC_BY_KEY}
            row_errors: list[dict[str, Any]] = []
            sku = values.get("sku", "").strip()
            if not sku:
                row_errors.append(_error(line, "sku", "required", "SKU 不能为空"))
            if not values.get("product_name", "").strip():
                row_errors.append(_error(line, "product_name", "required", "商品名称不能为空"))
            price = cost = None
            try:
                price = _number(values.get("price"))
                if price is None:
                    row_errors.append(_error(line, "price", "required", "实际售价不能为空", sku, values.get("price")))
                elif price <= 0:
                    row_errors.append(_error(line, "price", "range", "实际售价必须大于 0", sku, values.get("price")))
            except ValueError as exc:
                row_errors.append(_error(line, "price", "number", str(exc), sku, values.get("price")))
            try:
                cost = _number(values.get("cost"))
                if cost is None:
                    row_errors.append(_error(line, "cost", "required", "成本价不能为空", sku, values.get("cost")))
                elif cost <= 0:
                    row_errors.append(_error(line, "cost", "range", "成本价必须大于 0", sku, values.get("cost")))
            except ValueError as exc:
                row_errors.append(_error(line, "cost", "number", str(exc), sku, values.get("cost")))
            if price is not None and cost is not None and price > 0 and cost > price:
                row_errors.append(_error(line, "cost", "business", "成本价高于实际售价，请确认口径", sku, values.get("cost")))
            list_price = None
            try:
                list_price = _number(values.get("list_price"))
                if list_price is not None and list_price <= 0:
                    row_errors.append(_error(line, "list_price", "range", "吊牌价必须大于 0", sku, values.get("list_price")))
            except ValueError as exc:
                row_errors.append(_error(line, "list_price", "number", str(exc), sku, values.get("list_price")))
            monthly_sales = rating = return_rate = stock = None
            try: monthly_sales = _integer(values.get("monthly_sales"), "月销")
            except ValueError as exc: row_errors.append(_error(line, "monthly_sales", "number", str(exc), sku, values.get("monthly_sales")))
            if monthly_sales is not None and monthly_sales < 0:
                row_errors.append(_error(line, "monthly_sales", "range", "月销不能为负数", sku, values.get("monthly_sales")))
            try:
                rating = _number(values.get("rating"))
                if rating is not None and (rating < 0 or rating > 5):
                    row_errors.append(_error(line, "rating", "range", "评分应在 0 到 5 之间", sku, values.get("rating")))
            except ValueError as exc: row_errors.append(_error(line, "rating", "number", str(exc), sku, values.get("rating")))
            try: return_rate = _number(values.get("return_rate"), percent=True)
            except ValueError as exc: row_errors.append(_error(line, "return_rate", "range", str(exc), sku, values.get("return_rate")))
            try: stock = _integer(values.get("stock"), "库存")
            except ValueError as exc: row_errors.append(_error(line, "stock", "number", str(exc), sku, values.get("stock")))
            if sku:
                if sku in seen:
                    row_errors.append(_error(line, "sku", "duplicate", f"SKU 重复：{sku}", sku, sku))
                seen.add(sku)
            good = not row_errors
            if good:
                categories = values.get("category") or "未分类"
                normalized = {
                    "sku": sku, "product_name": values["product_name"].strip(), "category": categories,
                    "price": price, "list_price": list_price or price, "cost": cost,
                    "channel": values.get("channel") or "未指定", "monthly_sales": monthly_sales,
                    "rating": rating, "return_rate": return_rate, "stock": stock,
                    "supplier": values.get("supplier") or "未提供", "moq": values.get("moq") or "",
                    "lead_time_days": values.get("lead_time_days") or "", "size_chart": _yes(values.get("size_chart")),
                    "compliance_report": values.get("compliance_report") or "", "sample_days": values.get("sample_days") or "",
                }
                valid_rows.append(normalized)
            else:
                invalid_rows += 1
            for item in row_errors:
                errors.append(item)
            if len(preview) < 50:
                preview.append({"row": line, "status": "valid" if good else "error", "values": {key: values.get(key) for key in ("sku", "product_name", "category", "price", "cost", "channel", "rating", "return_rate")}, "errors": row_errors})
    else:
        invalid_rows = len(raw_rows)
    quality = round((len(valid_rows) / len(raw_rows) * 100) if raw_rows else 0, 1)
    return {
        "headers": headers, "mapping": mapping, "missing_required": missing_required, "mapping_errors": mapping_errors,
        "row_count": len(raw_rows), "valid_count": len(valid_rows), "invalid_count": invalid_rows, "error_count": len(errors),
        "quality_score": quality, "errors": errors[:500], "preview": preview,
        "valid_rows": valid_rows,
    }


def _public_validation(result: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in result.items() if key != "valid_rows"}


def _store_upload(content: bytes, file_name: str, pack_id: str) -> str:
    upload_id = uuid4().hex
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    (UPLOAD_DIR / f"{upload_id}.csv").write_bytes(content)
    (UPLOAD_DIR / f"{upload_id}.json").write_text(json.dumps({"file_name": Path(file_name).name, "pack_id": pack_id, "created_at": datetime.now(timezone.utc).isoformat()}, ensure_ascii=False), encoding="utf-8")
    return upload_id


def _load_upload(upload_id: str) -> tuple[bytes, dict[str, Any]]:
    if not re.fullmatch(r"[a-f0-9]{32}", upload_id):
        raise ValueError("上传凭证无效")
    csv_path = UPLOAD_DIR / f"{upload_id}.csv"
    meta_path = UPLOAD_DIR / f"{upload_id}.json"
    if not csv_path.exists() or not meta_path.exists():
        raise ValueError("上传文件不存在或已过期，请重新上传")
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        meta = {}
    return csv_path.read_bytes(), meta


def preview_upload(content: bytes, file_name: str, pack_id: str = "apparel") -> dict[str, Any]:
    if not file_name.lower().endswith(".csv"):
        raise ValueError("只支持 CSV 文件")
    if len(content) > settings.upload_max_mb * 1024 * 1024:
        raise ValueError(f"文件超过 {settings.upload_max_mb}MB 上限")
    headers, rows = _read_rows(content)
    upload_id = _store_upload(content, file_name, pack_id or "apparel")
    mapping = suggest_mapping(headers)
    validation = _validate(headers, rows, mapping)
    return {"upload_id": upload_id, "file_name": Path(file_name).name, "pack_id": pack_id or "apparel", "headers": headers, "sample_rows": [cells[:12] for _, cells in rows[:5]], "mapping": mapping, **_public_validation(validation)}


def validate_upload(upload_id: str, mapping: dict[str, str]) -> dict[str, Any]:
    content, meta = _load_upload(upload_id)
    headers, rows = _read_rows(content)
    clean_mapping = {key: str(value) for key, value in (mapping or {}).items() if key in SPEC_BY_KEY and value}
    validation = _validate(headers, rows, clean_mapping)
    return {"upload_id": upload_id, "file_name": meta.get("file_name", ""), "pack_id": meta.get("pack_id", "apparel"), **_public_validation(validation)}


def _sample_dir(pack_id: str) -> Path:
    resolved = industry.resolve_pack_id(pack_id)
    return SAMPLE_DIR if resolved == "apparel" else industry.pack_path(resolved, "samples", "app/data/samples")


def _write_selection_files(dataset: ImportedDataset, rows: list[dict[str, Any]], pack_id: str) -> list[str]:
    directory = _sample_dir(pack_id)
    directory.mkdir(parents=True, exist_ok=True)
    price_name = f"dataset_{dataset.id}_价格表.csv"
    quote_name = f"dataset_{dataset.id}_供应商报价.csv"
    with (directory / price_name).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["sku", "商品名称", "类目", "吊牌价", "活动价", "平台", "月销", "评分"])
        for row in rows:
            writer.writerow([row["sku"], row["product_name"], row["category"], row["list_price"], row["price"], row["channel"], row.get("monthly_sales") if row.get("monthly_sales") is not None else "", row.get("rating") if row.get("rating") is not None else ""])
    with (directory / quote_name).open("w", encoding="utf-8-sig", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(["sku", "供应商", "成本价", "起订量", "交期天数", "尺码表", "合规报告", "打样天数"])
        for row in rows:
            writer.writerow([row["sku"], row["supplier"], row["cost"], row["moq"], row["lead_time_days"], row["size_chart"], row["compliance_report"], row["sample_days"]])
    return [price_name, quote_name]


def import_upload(upload_id: str, name: str, mapping: dict[str, str], user: dict[str, Any]) -> dict[str, Any]:
    content, meta = _load_upload(upload_id)
    headers, rows = _read_rows(content)
    validation = _validate(headers, rows, {key: str(value) for key, value in (mapping or {}).items() if key in SPEC_BY_KEY and value})
    if validation["missing_required"] or validation["mapping_errors"]:
        raise ValueError("字段映射不完整：" + "、".join(validation["missing_required"]))
    if not validation["valid_rows"]:
        raise ValueError("没有通过校验的数据行，无法导入")
    org = str((user.get("scope") or {}).get("org") or "demo")
    dataset_id = f"ds_{uuid4().hex[:16]}"
    dataset = ImportedDataset(
        id=dataset_id, org_id=org, name=(name.strip() or Path(str(meta.get("file_name") or "未命名数据集")).stem)[:160],
        pack_id=str(meta.get("pack_id") or "apparel"), file_name=str(meta.get("file_name") or ""),
        row_count=validation["row_count"], valid_count=validation["valid_count"], error_count=validation["invalid_count"],
        quality_score=validation["quality_score"], columns_json=json.dumps(headers, ensure_ascii=False),
        mapping_json=json.dumps(validation["mapping"], ensure_ascii=False), rows_json=json.dumps(validation["valid_rows"], ensure_ascii=False),
        errors_json=json.dumps(validation["errors"][:500], ensure_ascii=False), source_upload_id=upload_id,
        created_by=str(user.get("name") or user.get("username") or ""),
    )
    files = _write_selection_files(dataset, validation["valid_rows"], dataset.pack_id)
    dataset.selection_files_json = json.dumps(files, ensure_ascii=False)
    with session_scope() as db:
        db.add(dataset)
        db.commit()
        db.refresh(dataset)
        return dataset_summary(dataset)


def dataset_summary(dataset: ImportedDataset) -> dict[str, Any]:
    try:
        files = json.loads(dataset.selection_files_json or "[]")
    except json.JSONDecodeError:
        files = []
    return {
        "id": dataset.id, "name": dataset.name, "pack_id": dataset.pack_id, "file_name": dataset.file_name,
        "row_count": dataset.row_count, "valid_count": dataset.valid_count, "error_count": dataset.error_count,
        "quality_score": dataset.quality_score, "created_by": dataset.created_by,
        "created_at": dataset.created_at.isoformat() if dataset.created_at else "",
        "selection_files": files,
    }


def list_datasets(org: str) -> list[dict[str, Any]]:
    with session_scope() as db:
        rows = db.query(ImportedDataset).filter(ImportedDataset.org_id == org).order_by(ImportedDataset.created_at.desc()).limit(200).all()
        return [dataset_summary(row) for row in rows]


def get_dataset(org: str, dataset_id: str) -> ImportedDataset | None:
    with session_scope() as db:
        return db.query(ImportedDataset).filter(ImportedDataset.org_id == org, ImportedDataset.id == dataset_id).first()


def dataset_detail(org: str, dataset_id: str) -> dict[str, Any] | None:
    dataset = get_dataset(org, dataset_id)
    if not dataset:
        return None
    result = dataset_summary(dataset)
    result.update({"rows": json.loads(dataset.rows_json or "[]"), "errors": json.loads(dataset.errors_json or "[]"), "mapping": json.loads(dataset.mapping_json or "{}")})
    return result


def dataset_for_case(org: str, dataset_id: str) -> dict[str, Any] | None:
    dataset = get_dataset(org, dataset_id)
    if not dataset:
        return None
    summary = dataset_summary(dataset)
    return {"id": summary["id"], "name": summary["name"], "row_count": summary["row_count"], "valid_count": summary["valid_count"], "quality_score": summary["quality_score"], "file_name": summary["file_name"]}
