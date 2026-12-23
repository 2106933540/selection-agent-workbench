"""角色登录、动作权限、选品审批后交接上新的回归测试。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app
from app.workflows import store

PASSWORD = {
    "operator": "operator123",
    "listing": "listing123",
    "manager": "manager123",
    "admin": "admin123",
    "operator2": "operator123",
    "listing2": "listing123",
}


def _client(role: str | None = None) -> TestClient:
    client = TestClient(app)
    if role:
        response = client.post("/api/auth/login", json={"username": role, "password": PASSWORD[role]})
        assert response.status_code == 200
    return client


def test_login_and_role_workstations(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    anonymous = TestClient(app)
    assert anonymous.get("/api/auth/me").status_code == 401

    operator = _client("operator")
    assert operator.get("/api/auth/me").json()["user"]["role"] == "operator"
    assert operator.get("/api/workflows/approvals").status_code == 403

    listing = _client("listing")
    assert listing.get("/api/workflows/approvals").status_code == 403
    assert listing.post("/api/run", json={"message": "x"}).status_code == 403

    manager = _client("manager")
    assert manager.get("/api/workflows/approvals").status_code == 200
    assert manager.get("/api/management/overview").status_code == 200

    admin = _client("admin")
    assert admin.get("/api/management/overview").status_code == 200
    assert admin.post("/api/workflows/approvals/batch", json={"approval_ids": ["not-exist"], "decision": "rejected"}).status_code == 403


def test_manager_approval_creates_listing_handoff(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    workflow_id = store.create_workflow(
        "selection_sess_test_auth",
        "selection",
        "选品分析 · AUTH",
        status="pending_approval",
        sku="SKU-A",
        context={"session_id": "sess_test_auth", "pack_id": "apparel"},
        result={"sku": "SKU-A", "metrics": {"sku_count": 1}},
        created_by="operator",
        owner_role="operator",
    )
    approval_id = store.create_approval(workflow_id, "确认选品结论", artifact_type="selection_report")
    manager = _client("manager")
    before = manager.post(
        f"/api/workflows/approvals/{approval_id}/decision",
        json={"decision": "approved", "comment": "运营还没确认"},
    )
    assert before.status_code == 400
    operator = _client("operator")
    confirmed = operator.post("/api/workflows/selection/sess_test_auth/confirm")
    assert confirmed.status_code == 200
    assert confirmed.json()["workflow"]["context"]["operator_confirmed"] is True
    decision = manager.post(
        f"/api/workflows/approvals/{approval_id}/decision",
        json={"decision": "approved", "comment": "同意进入上新"},
    )
    assert decision.status_code == 200
    handoffs = store.list_handoffs(to_role="listing")
    assert len(handoffs) == 1
    assert handoffs[0]["selection_workflow_id"] == workflow_id
    assert handoffs[0]["status"] == "pending"

    team = manager.get("/api/management/team?role=listing").json()["members"]
    assert {item["username"] for item in team} == {"listing", "listing2"}
    reassigned = manager.post(
        f"/api/management/handoffs/{handoffs[0]['id']}/reassign",
        json={"assignee": "listing2", "note": "改派给小王"},
    )
    assert reassigned.status_code == 200
    assert reassigned.json()["handoff"]["assignee"] == "listing2"
    assert reassigned.json()["handoff"]["status"] == "pending"

    listing = _client("listing")
    assert all(item["id"] != handoffs[0]["id"] for item in listing.get("/api/workflows/handoffs").json()["handoffs"])
    listing2 = _client("listing2")
    pending = listing2.get("/api/workflows/handoffs").json()["handoffs"]
    assert pending and pending[0]["id"] == handoffs[0]["id"]
    accepted = listing2.post(f"/api/workflows/handoffs/{handoffs[0]['id']}/accept")
    assert accepted.status_code == 200
    assert accepted.json()["handoff"]["status"] == "accepted"
    assert accepted.json()["handoff"]["assignee"] == "listing2"


def test_management_can_remind_and_operator_can_acknowledge(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    manager = _client("manager")
    created = manager.post(
        "/api/management/reminders",
        json={"target_role": "operator", "message": "请补充选品资料", "level": "attention"},
    )
    assert created.status_code == 200
    reminder_id = created.json()["reminder"]["id"]

    operator = _client("operator")
    assert operator.get("/api/management/my-reminders").json()["reminders"]
    acked = operator.post(f"/api/management/reminders/{reminder_id}/ack")
    assert acked.status_code == 200
    assert acked.json()["reminder"]["status"] == "acknowledged"


def test_listing_role_cannot_start_without_handoff(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    listing = _client("listing")
    response = listing.post(
        "/api/workflows/listing/run",
        json={"selection_report": {"conclusions": [{"sku": "SKU-A"}]}, "selected_sku": "SKU-A", "channel": "淘宝"},
    )
    assert response.status_code == 400
    assert "交接" in response.json()["detail"]


def test_management_agent_chat_uses_overview(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    manager = _client("manager")
    response = manager.post("/api/management/agent/chat", json={"message": "现在有哪些需要我拍板的事项？"})
    assert response.status_code == 200
    assert response.json()["answer"]
