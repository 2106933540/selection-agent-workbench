"""外部连接器：发布门禁、客服 feed 同步、竞品快照同步。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import integrations
from app.config import settings
from app.main import app
from app.workflows import store

client = TestClient(app)


def _approved_listing_result(*, official: bool = True) -> dict:
    return {
        "workflow_id": "wf_publish",
        "sku": "SKU-A",
        "product_name": "轻薄短款羽绒服",
        "channel": "淘宝",
        "plan": {"checklist": [], "gaps": []},
        "content": {
            "title": "轻薄短款羽绒服",
            "selling_points": ["尺码表见详情页"],
            "attributes": {"人群": "通勤"},
            "image_brief": "主图 5 张",
            "detail_outline": ["尺码表"],
            "claims": [],
        },
        "compliance": {"status": "warning", "issues": []},
        "rules_meta": {"official": official, "name": "测试规则包", "verified_at": "2026-12-23"},
        "rules_version": "test",
    }


def _create_approved_workflow(official: bool = True) -> None:
    store.create_workflow(
        "wf_publish",
        "listing",
        "上新方案 · SKU-A",
        status="approved",
        sku="SKU-A",
        channel="淘宝",
        result=_approved_listing_result(official=official),
    )


def test_publish_requires_official_verified_rules_and_manual_package(monkeypatch):
    monkeypatch.setattr(settings, "publish_webhook_url", "")
    _create_approved_workflow(official=False)
    blocked = client.post("/api/integrations/publish/wf_publish", json={"operator": "tester"})
    assert blocked.status_code == 200
    assert blocked.json()["status"] == "rules_not_verified"

    _create_approved_workflow(official=True)
    manual = client.post("/api/integrations/publish/wf_publish", json={"operator": "tester"})
    assert manual.status_code == 200
    assert manual.json()["status"] == "manual_required"
    assert manual.json()["package"]["title"] == "轻薄短款羽绒服"


def test_publish_calls_configured_webhook(monkeypatch):
    _create_approved_workflow(official=True)
    monkeypatch.setattr(settings, "publish_webhook_url", "https://publish.test/hook")
    seen: dict = {}

    def fake_http(method, url, payload=None):
        seen.update({"method": method, "url": url, "payload": payload})
        return {"accepted": True, "task_id": "ext-1"}

    monkeypatch.setattr(integrations, "_http_json", fake_http)
    response = client.post("/api/integrations/publish/wf_publish", json={"operator": "tester", "note": "发布"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "submitted" and payload["external_publish"] is True
    assert seen["url"] == "https://publish.test/hook"
    assert seen["payload"]["workflow_id"] == "wf_publish"


def test_customer_feed_sync_redacts_and_persists(monkeypatch):
    monkeypatch.setattr(settings, "customer_feed_url", "https://feed.test/customer")
    monkeypatch.setattr(
        integrations,
        "_http_json",
        lambda method, url, payload=None: {
            "items": [{"id": "f-sync", "kind": "商品评价", "text": "手机13800138000，尺码偏小"}]
        },
    )
    response = client.post("/api/integrations/customer/sync")
    assert response.status_code == 200
    assert response.json()["count"] == 1
    workspace = client.get("/api/ops/workspace").json()
    assert workspace["feedback"][0]["text"] == "手机[手机号]，尺码偏小"
    assert any(run["agent"] == "客服问题归因" for run in workspace["runs"])


def test_competitor_feed_sync_persists_snapshots(monkeypatch):
    monkeypatch.setattr(settings, "competitor_feed_url", "https://feed.test/competitor")
    monkeypatch.setattr(
        integrations,
        "_http_json",
        lambda method, url, payload=None: {
            "items": [{"sku": "C-1", "name": "竞品 A", "price": 299, "rating": 4.6, "reviews_count": 1200, "source": "test"}]
        },
    )
    response = client.post("/api/integrations/competitor/sync")
    assert response.status_code == 200
    assert response.json()["count"] == 1
    snapshots = client.get("/api/integrations/competitor").json()["items"]
    assert snapshots[0]["sku"] == "C-1"
    assert snapshots[0]["rating"] == 4.6


def test_integration_status_does_not_expose_token(monkeypatch):
    monkeypatch.setattr(settings, "integration_token", "super-secret-token")
    payload = client.get("/api/integrations/status").json()
    assert "super-secret-token" not in str(payload)
