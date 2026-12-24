"""Real CSV onboarding → validation → import → selection → Case provenance."""

from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import RUNS_DIR, SAMPLE_DIR, settings
from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def _clean_dataset_artifacts():
    before_samples = set(SAMPLE_DIR.glob("dataset_*"))
    upload_dir = RUNS_DIR / "dataset_uploads"
    before_uploads = set(upload_dir.glob("*")) if upload_dir.exists() else set()
    yield
    for path in set(SAMPLE_DIR.glob("dataset_*")) - before_samples:
        path.unlink(missing_ok=True)
    for path in (set(upload_dir.glob("*")) - before_uploads) if upload_dir.exists() else set():
        path.unlink(missing_ok=True)


BAD_CSV = """sku,商品名称,类目,活动价,成本价,平台,月销,评分,退货率,供应商,交期天数
SKU-100,轻量羽绒服,羽绒服,399,210,淘宝,180,4.6,8%,杭州暖阳服饰,20
SKU-101,加绒卫衣,卫衣,199,,淘宝,80,4.3,5%,广州纺服,15
SKU-102,毛呢半身裙,半身裙,-80,60,淘宝,30,4.1,3%,苏州面料行,18
SKU-103,基础打底衫,打底衫,89,120,淘宝,500,4.8,2%,义乌工厂,10
SKU-100,重复商品,羽绒服,399,210,淘宝,10,4.0,0%,杭州暖阳服饰,20
"""

GOOD_CSV = """sku,商品名称,类目,活动价,成本价,平台,月销,评分,退货率,供应商,交期天数
DS-100,轻量短款羽绒服,羽绒服,399,210,淘宝,180,4.6,8%,杭州暖阳服饰,20
DS-101,加绒连帽卫衣,卫衣,219,118,淘宝,160,4.4,5%,广州纺服,15
"""


def _preview(csv_text: str, name: str = "products.csv"):
    return client.post("/api/data-imports/preview", files={"file": (name, csv_text.encode("utf-8"), "text/csv")}, data={"pack_id": "apparel"})


def test_csv_preview_maps_fields_and_reports_errors():
    preview = _preview(BAD_CSV)
    assert preview.status_code == 200
    payload = preview.json()
    assert payload["upload_id"]
    assert payload["mapping"]["sku"] == "sku"
    assert payload["mapping"]["product_name"] == "商品名称"
    assert payload["mapping"]["price"] == "活动价"
    assert payload["mapping"]["cost"] == "成本价"
    assert payload["row_count"] == 5 and payload["valid_count"] == 1
    invalid = [item for item in payload["errors"] if item["code"] != "mapping"]
    assert {"required", "range", "business", "duplicate"} <= {item["code"] for item in invalid}
    assert any(item["row"] == 4 for item in invalid)
    bad_rows = [item for item in payload["preview"] if item["status"] == "error"]
    assert len(bad_rows) == 4 and all(item["errors"] for item in bad_rows)


def test_validate_mapping_requires_fields_and_imports_only_valid_rows():
    preview = _preview(GOOD_CSV).json()
    missing = client.post(f"/api/data-imports/{preview['upload_id']}/validate", json={"mapping": {"sku": "sku"}}).json()
    assert "商品名称" in missing["missing_required"] and missing["valid_count"] == 0
    mapping = dict(preview["mapping"])
    mapping["cost"] = "平台"
    invalid = client.post(f"/api/data-imports/{preview['upload_id']}/validate", json={"mapping": mapping}).json()
    assert invalid["valid_count"] == 0
    imported = client.post("/api/data-imports", json={"upload_id": preview["upload_id"], "name": "冬季试点商品", "mapping": preview["mapping"]})
    assert imported.status_code == 200
    dataset = imported.json()["dataset"]
    assert dataset["name"] == "冬季试点商品" and dataset["valid_count"] == 2 and dataset["quality_score"] == 100.0
    assert len(dataset["selection_files"]) == 2
    listed = client.get("/api/data-imports").json()["datasets"]
    assert any(item["id"] == dataset["id"] for item in listed)
    detail = client.get(f"/api/data-imports/{dataset['id']}").json()["dataset"]
    assert detail["rows"][0]["sku"] == "DS-100" and detail["rows"][0]["cost"] == 210
    assert (SAMPLE_DIR / dataset["selection_files"][0]).exists()
    imported_file = (SAMPLE_DIR / dataset["selection_files"][0]).read_text(encoding="utf-8-sig")
    assert "DS-100" in imported_file and "DS-101" in imported_file


def test_dataset_rejects_bad_csv_and_empty_import():
    assert _preview("a,b\n1,2\n", "bad.csv").status_code == 200
    rejected = _preview("sku,商品名称,活动价,成本价\n", "empty.csv")
    assert rejected.status_code == 422
    not_csv = _preview("hello", "data.txt")
    assert not_csv.status_code == 422


def test_dataset_selection_uses_generated_files_and_shows_source_in_case():
    preview = _preview(GOOD_CSV, "winter.csv").json()
    dataset = client.post("/api/data-imports", json={"upload_id": preview["upload_id"], "name": "冬季真实选品数据", "mapping": preview["mapping"]}).json()["dataset"]
    started = client.post(f"/api/data-imports/{dataset['id']}/selection")
    assert started.status_code == 200, started.text
    payload = started.json()
    task = payload["task"]
    assert task["status"] == "waiting_confirmation" and task["workflow_id"]
    selection = task["result"]["selection"]
    session = client.get(f"/api/sessions/{selection['sessionId']}").json()
    assert session["file_names"] == dataset["selection_files"]
    assert "DS-100" in (SAMPLE_DIR / dataset["selection_files"][0]).read_text(encoding="utf-8-sig")
    case = client.get(f"/api/cases/{task['workflow_id']}").json()
    assert case["dataset_id"] == dataset["id"]
    assert case["dataset"]["name"] == "冬季真实选品数据"
    assert case["dataset"]["valid_count"] == 2 and case["dataset"]["quality_score"] == 100.0
    assert case["summary"] and len(case["summary"]) <= 261
    rows = client.get("/api/cases?scope=all").json()["cases"]
    row = next(item for item in rows if item["id"] == task["workflow_id"])
    assert row["dataset"]["id"] == dataset["id"]

def test_pack_requirements_are_pack_specific():
    csv = "sku,商品名称,活动价,成本价\nP-1,基础商品,100,50\n"
    preview = client.post("/api/data-imports/preview", files={"file": ("minimal.csv", csv.encode(), "text/csv")}, data={"pack_id": "apparel", "kind": "product"}).json()
    assert "类目" in preview["missing_required"] and "交期天数" in preview["missing_required"]
    assert "lead_time_days" in preview["required_fields"]
    general = client.post("/api/data-imports/preview", files={"file": ("minimal.csv", csv.encode(), "text/csv")}, data={"pack_id": "general", "kind": "product"}).json()
    assert general["missing_required"] == []


def test_review_dataset_import_voice_and_combined_case_lineage():
    review_csv = "评论ID,sku,评分,平台,评论内容\nRV-1,DS-100,2,淘宝,尺码偏小，效果一般\nRV-2,DS-101,4,淘宝,面料很舒服但是味道大\n"
    preview = client.post("/api/data-imports/preview", files={"file": ("reviews.csv", review_csv.encode(), "text/csv")}, data={"pack_id": "apparel", "kind": "review"})
    assert preview.status_code == 200
    assert preview.json()["kind"] == "review" and preview.json()["required_fields"] == ["text"]
    review = client.post("/api/data-imports", json={"upload_id": preview.json()["upload_id"], "name": "真实评价样本", "mapping": preview.json()["mapping"]}).json()["dataset"]
    assert review["kind"] == "review" and review["selection_files"][0].endswith("评论摘录.csv")
    voice = client.post(f"/api/data-imports/{review['id']}/voice")
    assert voice.status_code == 200 and voice.json()["task"]["status"] == "completed", voice.text

    product_preview = _preview(GOOD_CSV, "combined_products.csv").json()
    product = client.post("/api/data-imports", json={"upload_id": product_preview["upload_id"], "name": "组合主数据", "mapping": product_preview["mapping"]}).json()["dataset"]
    started = client.post("/api/data-imports/selection", json={"dataset_ids": [product["id"], review["id"]]})
    assert started.status_code == 200, started.text
    task = started.json()["task"]
    assert task["status"] == "waiting_confirmation" and task["workflow_id"]
    session = client.get(f"/api/sessions/{task['result']['selection']['sessionId']}").json()
    assert set(session["file_names"]) == set(product["selection_files"] + review["selection_files"])
    case = client.get(f"/api/cases/{task['workflow_id']}").json()
    assert case["dataset_ids"] == [product["id"], review["id"]]
    assert {item["kind"] for item in case["datasets"]} == {"product", "review"}
    assert case["lineage"]["gross_margin_rate"]["sources"][0]["row"] == 2
    assert case["key_metrics"]["gross_margin_rate"] > 0
    references = client.get(f"/api/data-imports/{product['id']}").json()["references"]
    assert any(item["id"] == task["workflow_id"] for item in references)


def test_dataset_reimport_creates_version_and_keeps_old_family_history():
    preview = _preview(GOOD_CSV, "v1.csv").json()
    first = client.post("/api/data-imports", json={"upload_id": preview["upload_id"], "name": "版本化商品数据", "mapping": preview["mapping"]}).json()["dataset"]
    preview2 = _preview(GOOD_CSV.replace("DS-101,加绒连帽卫衣", "DS-102,升级版连帽卫衣"), "v2.csv").json()
    second = client.post("/api/data-imports", json={"upload_id": preview2["upload_id"], "name": "版本化商品数据", "mapping": preview2["mapping"], "family_id": first["id"]}).json()["dataset"]
    assert second["lineage_id"] == first["lineage_id"] and second["version"] == 2
    detail = client.get(f"/api/data-imports/{first['id']}").json()["dataset"]
    assert detail["is_latest"] is False and len(detail["versions"]) == 2
    latest = client.get(f"/api/data-imports/{second['id']}").json()["dataset"]
    assert latest["is_latest"] is True and latest["rows"][1]["sku"] == "DS-102"
    listed = client.get("/api/data-imports").json()["datasets"]
    assert next(item for item in listed if item["id"] == first["id"])["is_latest"] is False
