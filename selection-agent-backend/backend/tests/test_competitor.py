"""竞品监控单 Agent：历史快照、价格带、变化提醒、工作流和 API。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import competitor_monitor, workspace_store
from app.main import app
from app.workflows import store


def _snapshots() -> list[dict]:
    return [
        {"id": "c1@2026-12-20", "sku": "C-1", "name": "竞品 A", "price": 300, "rating": 4.6, "reviews_count": 1000, "source": "test", "captured_at": "2026-12-20T00:00:00+00:00"},
        {"id": "c1@2026-12-21", "sku": "C-1", "name": "竞品 A", "price": 260, "rating": 4.3, "reviews_count": 1300, "source": "test", "captured_at": "2026-12-21T00:00:00+00:00"},
        {"id": "c2@2026-12-21", "sku": "C-2", "name": "竞品 B", "price": 199, "rating": 4.8, "reviews_count": 800, "source": "test", "captured_at": "2026-12-21T00:00:00+00:00"},
    ]


def test_competitor_analysis_detects_price_rating_reviews_and_band():
    result = competitor_monitor.analyze_snapshots(_snapshots(), own_price=240, own_sku="SKU-OWN")
    types = {alert["type"] for alert in result["alerts"]}
    assert {"price_drop", "rating_drop", "review_growth"} <= types
    assert result["price_band"]["low"] == 199 and result["price_band"]["high"] == 260
    assert result["position"] == "above_median"
    assert result["snapshot_count"] == 2 and result["history_count"] == 3


def test_competitor_monitor_creates_workflow_artifact_and_reminder():
    workspace_store.append_competitor_snapshots(_snapshots())
    result = competitor_monitor.run_monitor(sync=False, own_price=240, own_sku="SKU-OWN")
    assert result["status"] == "ok" and result["workflow_id"].startswith("competitor_")
    workflow = store.get_workflow(result["workflow_id"])
    assert workflow and workflow["type"] == "competitor_monitor" and workflow["artifacts"]
    reminders = store.list_reminders(limit=100)
    assert any(item.get("source") == "auto_competitor" for item in reminders)


def test_competitor_api_overview_and_analyze():
    workspace_store.append_competitor_snapshots(_snapshots())
    client = TestClient(app)
    overview = client.get("/api/ops/competitor/overview")
    assert overview.status_code == 200
    assert overview.json()["snapshots"]
    response = client.post("/api/ops/competitor/analyze", json={"sync": False, "own_price": 240, "own_sku": "SKU-OWN"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["agent"] == "competitor_monitor"
    assert payload["workflow_id"].startswith("competitor_")
