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

    return_csv = "sku,销量,退货数,主要退货原因\nDS-100,180,22,尺码偏小\nDS-101,120,9,色差\n"
    return_preview = _preview_for(return_csv, "apparel", "return_reason")
    returns = client.post("/api/data-imports", json={"upload_id": return_preview["upload_id"], "name": "组合退货原因", "mapping": return_preview["mapping"]}).json()["dataset"]
    product_preview = _preview(GOOD_CSV, "combined_products.csv").json()
    product = client.post("/api/data-imports", json={"upload_id": product_preview["upload_id"], "name": "组合主数据", "mapping": product_preview["mapping"]}).json()["dataset"]
    started = client.post("/api/data-imports/selection", json={"dataset_ids": [product["id"], review["id"], returns["id"]]})
    assert started.status_code == 200, started.text
    task = started.json()["task"]
    assert task["status"] == "waiting_confirmation" and task["workflow_id"]
    session = client.get(f"/api/sessions/{task['result']['selection']['sessionId']}").json()
    assert set(session["file_names"]) == set(product["selection_files"] + review["selection_files"] + returns["selection_files"])
    case = client.get(f"/api/cases/{task['workflow_id']}").json()
    assert case["dataset_ids"] == [product["id"], review["id"], returns["id"]]
    assert {item["kind"] for item in case["datasets"]} == {"product", "review", "return_reason"}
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

def _preview_for(csv_text: str, pack_id: str, kind: str = "product"):
    return client.post("/api/data-imports/preview", files={"file": ("pack.csv", csv_text.encode("utf-8"), "text/csv")}, data={"pack_id": pack_id, "kind": kind}).json()


def test_beauty_and_electronics_pack_requirements_escalation():
    base = "sku,商品名称,类目,活动价,成本价,平台,供应商,交期天数\nB-1,精华液,美妆,399,180,天猫,某供应商,10\n"
    beauty = _preview_for(base, "beauty")
    assert "合规报告" in beauty["missing_required"]
    assert beauty["valid_count"] == 0
    beauty_ok = _preview_for("sku,商品名称,类目,活动价,成本价,平台,供应商,交期天数,合规报告\nB-1,精华液,美妆,399,180,天猫,某供应商,10,备案齐全\n", "beauty")
    assert beauty_ok["missing_required"] == [] and beauty_ok["valid_count"] == 1
    electronics = _preview_for(base.replace("精华液,美妆", "蓝牙耳机,3C数码"), "electronics")
    assert "合规报告" in electronics["missing_required"] and "起订量" in electronics["missing_required"]
    electronics_ok = _preview_for("sku,商品名称,类目,活动价,成本价,平台,供应商,交期天数,合规报告,起订量\nE-1,蓝牙耳机,3C数码,399,180,京东,某供应商,10,3C证书,500\n", "electronics")
    assert electronics_ok["missing_required"] == [] and electronics_ok["valid_count"] == 1


def test_reimport_does_not_rewrite_existing_case_version_or_files():
    preview = _preview(GOOD_CSV, "stability_v1.csv").json()
    first = client.post("/api/data-imports", json={"upload_id": preview["upload_id"], "name": "版本稳定性验证", "mapping": preview["mapping"]}).json()["dataset"]
    old_files = {name: (SAMPLE_DIR / name).read_bytes() for name in first["selection_files"]}
    started = client.post(f"/api/data-imports/{first['id']}/selection")
    assert started.status_code == 200, started.text
    case_id = started.json()["task"]["workflow_id"]
    old_case = client.get(f"/api/cases/{case_id}").json()
    assert old_case["dataset_ids"] == [first["id"]]
    assert old_case["datasets"][0]["version"] == 1
    v2_preview = _preview(GOOD_CSV.replace("DS-101,加绒连帽卫衣", "DS-102,重导后升级卫衣"), "stability_v2.csv").json()
    second = client.post("/api/data-imports", json={"upload_id": v2_preview["upload_id"], "name": "版本稳定性验证", "mapping": v2_preview["mapping"], "family_id": first["id"]}).json()["dataset"]
    assert second["version"] == 2 and second["lineage_id"] == first["lineage_id"]
    assert {name: (SAMPLE_DIR / name).read_bytes() for name in first["selection_files"]} == old_files
    assert client.get(f"/api/cases/{case_id}").json()["dataset_ids"] == [first["id"]]
    old_refs = client.get(f"/api/data-imports/{first['id']}").json()["references"]
    assert any(item["id"] == case_id for item in old_refs)
    new_refs = client.get(f"/api/data-imports/{second['id']}").json()["references"]
    assert not any(item["id"] == case_id for item in new_refs)

def test_return_reason_dataset_generates_aggregated_return_file():
    csv = "sku,销量,退货数,主要退货原因\nDS-100,180,22,尺码偏小\nDS-100,180,18,面料起球\nDS-101,120,9,色差\n"
    preview = _preview_for(csv, "apparel", "return_reason")
    assert preview["kind"] == "return_reason" and preview["missing_required"] == [] and preview["valid_count"] == 3
    imported = client.post("/api/data-imports", json={"upload_id": preview["upload_id"], "name": "真实退货原因", "mapping": preview["mapping"]}).json()["dataset"]
    assert imported["selection_files"][0].endswith("退货原因.csv")
    text = (SAMPLE_DIR / imported["selection_files"][0]).read_text(encoding="utf-8-sig")
    assert "DS-100,180,40,尺码偏小;面料起球" in text
    assert "DS-101,120,9,色差" in text

def test_feedback_pii_is_redacted_before_persistence_and_raw_upload_removed():
    from app.dataset_service import UPLOAD_DIR
    csv = "评论ID,sku,评分,平台,评论内容\nRV-PII,DS-100,2,淘宝,尺码偏小请联系13800138000或qa@example.com，订单号 20261224001\n"
    preview = _preview_for(csv, "apparel", "review")
    assert preview["valid_count"] == 1
    imported = client.post("/api/data-imports", json={"upload_id": preview["upload_id"], "name": "隐私脱敏验收", "mapping": preview["mapping"]}).json()["dataset"]
    assert "13800138000" not in str(imported) and "qa@example.com" not in str(imported)
    detail = client.get(f"/api/data-imports/{imported['id']}").json()["dataset"]
    text = detail["rows"][0]["text"]
    assert "13800138000" not in text and "qa@example.com" not in text and "20261224001" not in text
    assert "手机号已脱敏" in text and "邮箱已脱敏" in text and "已脱敏" in text
    assert not (UPLOAD_DIR / f"{preview['upload_id']}.csv").exists()
    assert not (UPLOAD_DIR / f"{preview['upload_id']}.json").exists()


def test_dataset_access_roles_and_archive_are_enforced():
    from app import dataset_service
    preview = _preview(GOOD_CSV, "acl.csv").json()
    imported = client.post("/api/data-imports", json={"upload_id": preview["upload_id"], "name": "访问范围验收", "mapping": preview["mapping"]}).json()["dataset"]
    with pytest.raises(ValueError, match="无权"):
        dataset_service.selection_bundle("demo", [imported["id"]], "listing")
    changed = client.patch(f"/api/data-imports/{imported['id']}/access", json={"allowed_roles": ["listing"]})
    assert changed.status_code == 200 and "listing" in changed.json()["dataset"]["allowed_roles"]
    assert dataset_service.selection_bundle("demo", [imported["id"]], "listing")["files"]
    assert client.post(f"/api/data-imports/{imported['id']}/archive").status_code == 200
    assert all(item["id"] != imported["id"] for item in client.get("/api/data-imports").json()["datasets"])
    archived_list = client.get("/api/data-imports?include_archived=true").json()["datasets"]
    assert any(item["id"] == imported["id"] and item["archived_at"] for item in archived_list)
    with pytest.raises(ValueError, match="已归档"):
        dataset_service.selection_bundle("demo", [imported["id"]], "listing")
    assert client.post(f"/api/data-imports/{imported['id']}/restore").status_code == 200
