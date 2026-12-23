"""市场对比：官方导出 CSV 一键导入、指标比较与审批工作流。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

HEADERS = ["商品标题", "价格", "月销量", "评分", "评价数", "评价内容", "店铺", "商品链接", "退货率"]


def _rows(prefix: str, sales: list[str], ratings: list[str], returns: list[str], price: str = "299") -> list[list[str]]:
    rows = []
    for index, (sale, rating, returned) in enumerate(zip(sales, ratings, returns)):
        rows.append([
            f"{prefix} 商品 {index + 1}", price, sale, rating, str(300 + index * 20),
            "尺码偏小，版型宽松" if index % 2 == 0 else "面料舒适，颜色好看",
            "示例店铺", f"https://example.com/{index}", returned,
        ])
    return rows


def test_market_compare_recommends_and_creates_workflow(tmp_path):
    wide = _rows("阔腿", ["1.2万", "1.5万", "1.1万", "1.3万", "1.4万", "1.6万", "1.2万", "1.3万"], ["4.7", "4.8", "4.7", "4.7", "4.8", "4.7", "4.7", "4.8"], ["18%", "17%", "16%", "18%", "17%", "16%", "17%", "18%"])
    tight = _rows("紧身", ["5000", "6000", "5500", "5200", "5800", "5400", "5600", "6000"], ["4.4", "4.5", "4.4", "4.5", "4.4", "4.5", "4.4", "4.5"], ["28%", "27%", "29%", "28%", "27%", "28%", "29%", "28%"])
    resp = client.post(
        "/api/ops/market/compare",
        json={
            "platform": "淘宝",
            "category": "牛仔裤",
            "source_note": "生意参谋导出，2026-12-23",
            "segments": [
                {"name": "阔腿牛仔裤", "file_name": "阔腿.csv", "headers": HEADERS, "rows": wide},
                {"name": "紧身牛仔裤", "file_name": "紧身.csv", "headers": HEADERS, "rows": tight},
            ],
        },
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["recommendation"]["segment"] == "阔腿牛仔裤"
    assert payload["recommendation"]["summary_source"] == "rules"
    assert payload["scoring"]["confidence"] in {"high", "medium"}
    assert payload["segments"][0]["metrics"]["sales"]["median"] == 13000.0
    assert payload["segments"][0]["metrics"]["return_rate"]["avg"] == 0.1713
    assert payload["segments"][0]["review_themes"]
    assert payload["approval_status"] == "pending"

    workflow = client.get(f"/api/workflows/{payload['workflow_id']}").json()
    assert workflow["type"] == "market_comparison"
    assert workflow["status"] == "pending_approval"
    assert len(workflow["approvals"]) == 1
    assert workflow["approvals"][0]["artifact_type"] == "market_comparison"
    assert workflow["steps"][0]["agent"] == "Market Data Normalizer"


def test_market_compare_rejects_csv_without_numeric_columns():
    resp = client.post(
        "/api/ops/market/compare",
        json={
            "platform": "京东",
            "category": "牛仔裤",
            "segments": [
                {"name": "组 A", "file_name": "a.csv", "headers": ["商品标题"], "rows": [["A"], ["B"]]},
                {"name": "组 B", "file_name": "b.csv", "headers": ["商品标题"], "rows": [["C"], ["D"]]},
            ],
        },
    )
    assert resp.status_code == 422


def test_market_template_has_expected_columns():
    resp = client.get("/api/ops/market/template.csv")
    assert resp.status_code == 200
    text = resp.text.lstrip("\ufeff")
    assert "商品标题" in text and "月销量" in text and "退货率" in text
    assert "商品标题" in text.splitlines()[0]
