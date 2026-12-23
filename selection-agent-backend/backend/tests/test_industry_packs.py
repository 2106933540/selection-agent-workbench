"""行业包：服装、美妆、3C、通用包的场景、样例、选品、上新与市场上下文。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.agent.loop import AgentRunner
from app.llm.mock import MockLLMClient
from app.main import app
from tests.helpers import DEFAULT_FILES

client = TestClient(app)


def test_industry_pack_catalog_and_switching_endpoints():
    payload = client.get("/api/industry/packs").json()
    ids = {item["id"] for item in payload["packs"]}
    assert {"apparel", "beauty", "electronics", "generic"} <= ids
    assert payload["default"] == "apparel"

    scenario = client.get("/api/scenario?pack_id=beauty").json()
    assert scenario["pack_id"] == "beauty"
    assert "美妆个护" in scenario["name"]

    samples = client.get("/api/samples?pack_id=electronics").json()
    assert samples["pack_id"] == "electronics"
    names = {item["file_name"] for item in samples["samples"]}
    assert {"竞品商品卡.txt", "评论摘录.csv", "价格表.csv", "供应商报价.csv", "退货原因.csv", "类目趋势笔记.md"} <= names


def test_beauty_and_electronics_selection_pipelines():
    for pack_id, expected_name in (("beauty", "美妆"), ("electronics", "3C"), ("generic", "通用")):
        state = AgentRunner(MockLLMClient()).run(
            "请分析这批资料并输出选品报告",
            file_names=DEFAULT_FILES,
            pack_id=pack_id,
        )
        assert state.status == "done"
        assert state.pack_id == pack_id
        report = state.artifacts.get("report") or {}
        assert expected_name in str(report.get("title", ""))
        assert (report.get("metrics") or {}).get("sku_count") == 5


def test_listing_workflow_uses_beauty_rules_pack(tmp_path, monkeypatch):
    monkeypatch.setattr("app.listing.LISTING_DIR", tmp_path / "listing")
    state = AgentRunner(MockLLMClient()).run(
        "请分析这批资料并输出选品报告", file_names=DEFAULT_FILES, pack_id="beauty"
    )
    report = state.artifacts.get("report") or {}
    resp = client.post(
        "/api/ops/listing/workflow",
        json={
            "selection_report": report,
            "selected_sku": "SKU-A",
            "channel": "淘宝",
            "materials": [],
            "pack_id": "beauty",
        },
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pack_id"] == "beauty"
    labels = [item["label"] for item in payload["plan"]["checklist"]]
    assert "备案与资质资料" in labels
    assert payload["rules_meta"]["official"] is False
    assert payload["compliance"]["disclaimer"]
    workflow = client.get(f"/api/workflows/{payload['workflow_id']}").json()
    assert workflow["context"]["pack_id"] == "beauty"


def test_market_comparison_uses_beauty_review_themes():
    headers = ["商品标题", "价格", "月销量", "评分", "评价数", "评价内容", "退货率"]
    resp = client.post(
        "/api/ops/market/compare",
        json={
            "pack_id": "beauty",
            "platform": "淘宝",
            "category": "精华",
            "segments": [
                {"name": "修护精华", "file_name": "a.csv", "headers": headers, "rows": [["A", "199", "1000", "4.7", "300", "过敏泛红，吸收慢", "6%"], ["B", "189", "800", "4.6", "200", "温和不刺激", "5%"]]},
                {"name": "亮肤精华", "file_name": "b.csv", "headers": headers, "rows": [["C", "220", "700", "4.5", "150", "刺激，效果不明显", "9%"], ["D", "210", "600", "4.5", "120", "味道重", "8%"]]},
            ],
        },
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["pack_id"] == "beauty"
    themes = {item["theme"] for item in payload["segments"][0]["review_themes"]}
    assert "肤质/刺激" in themes
