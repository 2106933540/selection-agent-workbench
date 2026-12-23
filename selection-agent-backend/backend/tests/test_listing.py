"""上新多 Agent 工作流：计划、内容草案、合规审核与保存。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.listing import ListingContent, _load_rules, _review_content
from app.main import app

client = TestClient(app)


def _report(verdict: str = "recommend") -> dict:
    return {
        "conclusions": [
            {
                "sku": "SKU-A",
                "product_name": "轻薄短款羽绒服",
                "category": "羽绒服",
                "verdict": verdict,
                "verdict_label": "建议主推" if verdict == "recommend" else "谨慎试销",
                "risk_level": "high",
                "gross_margin_rate": 0.47,
                "target_audience": "通勤女性",
                "role": "主推",
                "reason": "毛利空间充足，需要关注退货和合规风险",
            }
        ],
        "findings": [
            {
                "rule_id": "S005",
                "rule_name": "供应商交期合规风险",
                "level": "high",
                "evidence": "缺少尺码表与检测报告",
                "ref_ids": ["SKU-A"],
            }
        ],
        "finance_rows": [
            {"sku": "SKU-A", "product_name": "轻薄短款羽绒服", "price": 399.0, "gross_margin_rate": 0.47}
        ],
        "competitor_comparison": [
            {"sku": "SKU-A", "position": "价格中位"}
        ],
    }


def _materials() -> list[dict]:
    return [
        {"name": "商品基础信息", "source": "文件", "state": "已识别", "detail": "基础字段"},
        {"name": "SKU 规格与尺码", "source": "文件", "state": "待确认", "detail": "尺码表待核验"},
    ]


def test_listing_workflow_generates_plan_content_and_compliance(tmp_path, monkeypatch):
    monkeypatch.setattr("app.listing.LISTING_DIR", tmp_path / "listing")
    resp = client.post(
        "/api/ops/listing/workflow",
        json={"selection_report": _report(), "selected_sku": "SKU-A", "channel": "淘宝", "materials": _materials()},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["sku"] == "SKU-A"
    assert payload["channel_key"] == "taobao"
    assert payload["approval_required"] is True
    assert payload["plan"]["readiness_score"] < 100
    assert any(item["key"] == "material" and item["status"] == "missing" for item in payload["plan"]["checklist"])
    assert payload["content"]["title"]
    assert len(payload["content"]["selling_points"]) >= 3
    assert payload["content"]["source"] == "rules_fallback"
    assert payload["compliance"]["status"] in {"pass", "warning", "blocked"}
    assert [step["agent"] for step in payload["steps"]] == ["Listing Planner", "Content Creator", "Compliance Reviewer"]

    saved = client.get(f"/api/ops/listing/workflows/{payload['workflow_id']}")
    assert saved.status_code == 200
    assert saved.json()["workflow_id"] == payload["workflow_id"]


def test_listing_workflow_rejects_unknown_sku():
    resp = client.post(
        "/api/ops/listing/workflow",
        json={"selection_report": _report(), "selected_sku": "SKU-X", "channel": "京东", "materials": []},
    )
    assert resp.status_code == 422


def test_compliance_blocks_banned_terms_and_counts_claims():
    rules = _load_rules()["channels"]["taobao"]
    content = ListingContent(
        title="全网最低羽绒服",
        selling_points=["100% 白鸭绒", "版型好看", "面料舒适"],
        attributes={"商品名称": "羽绒服"},
        image_brief="主图一张",
        detail_outline=["商品信息"],
        claims=["100% 白鸭绒"],
    )
    review = _review_content(content, rules, {"gaps": [], "risk_notes": []})
    assert review["status"] == "blocked"
    terms = {issue.get("term") for issue in review["issues"]}
    assert "全网最低" in terms
    assert "100%" in terms
    assert any(issue["field"] == "claims" for issue in review["issues"])
