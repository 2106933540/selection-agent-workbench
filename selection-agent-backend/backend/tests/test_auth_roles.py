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

def test_admin_is_data_and_access_governance_not_a_business_operator(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    admin = _client("admin")
    me = admin.get("/api/auth/me").json()["user"]
    assert {"data:manage", "user:manage"} <= set(me["permissions"])
    assert "selection:run" not in me["permissions"] and "approval:decide" not in me["permissions"]
    assert "config:manage" in me["permissions"] and "policy:manage" not in me["permissions"]
    csv = "sku,商品名称,活动价,成本价\nA-1,管理员上传的商品,99,50\n"
    preview = admin.post("/api/data-imports/preview", files={"file": ("admin.csv", csv.encode(), "text/csv")}, data={"pack_id": "general"})
    assert preview.status_code == 200
    operator = _client("operator")
    denied = operator.post("/api/data-imports/preview", files={"file": ("operator.csv", csv.encode(), "text/csv")}, data={"pack_id": "general"})
    assert denied.status_code == 403
    assert admin.post("/api/data-imports/selection", json={"dataset_ids": ["not-exist"]}).status_code == 403
    policy = admin.get("/api/policies/case").json()["policy"]
    payload = {key: policy[key] for key in ("operator_sla_hours", "manager_sla_hours", "listing_sla_hours", "min_gross_margin", "max_risk_total")}
    assert admin.put("/api/policies/case", json=payload).status_code == 403
    manager = _client("manager")
    manager_me = manager.get("/api/auth/me").json()["user"]
    assert {"approval:decide", "policy:manage"} <= set(manager_me["permissions"])
    assert not {"market:run", "review:run", "selection:run", "data:manage"} & set(manager_me["permissions"])
    assert manager.put("/api/policies/case", json=payload).status_code == 200


def test_admin_can_edit_role_permissions_within_boundary_and_core_is_protected(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    admin = _client("admin")
    operator = _client("operator")
    assert operator.get("/api/access-control").status_code == 403
    view = admin.get("/api/access-control")
    assert view.status_code == 200
    roles = {item["role"]: item for item in view.json()["roles"]}
    assert roles["admin"]["core_permissions"] == ["audit:read", "config:manage", "data:manage", "user:manage"]
    assert {"approval:decide", "policy:manage"} <= set(roles["manager"]["allowed_permissions"])
    assert not ({"market:run", "review:run", "selection:run", "data:manage"} & set(roles["manager"]["allowed_permissions"]))
    assert "market:run" in roles["operator"]["allowed_permissions"]
    before = roles["listing"]["permissions"]
    admin_before = roles["admin"]["permissions"]
    try:
        without_read = [item for item in before if item != "workspace:read"]
        changed = admin.put("/api/access-control/roles/listing", json={"permissions": without_read})
        assert changed.status_code == 200
        assert "workspace:read" not in next(item for item in changed.json()["roles"] if item["role"] == "listing")["permissions"]
        assert "workspace:read" not in _client("listing").get("/api/auth/me").json()["user"]["permissions"]
        escalated = admin.put("/api/access-control/roles/operator", json={"permissions": ["approval:decide", "selection:run"]})
        assert escalated.status_code == 422
        core_kept = admin.put("/api/access-control/roles/admin", json={"permissions": ["audit:read"]})
        assert core_kept.status_code == 200
        assert {"data:manage", "user:manage", "config:manage"} <= set(next(item for item in core_kept.json()["roles"] if item["role"] == "admin")["permissions"])
    finally:
        admin.put("/api/access-control/roles/listing", json={"permissions": before})
        admin.put("/api/access-control/roles/admin", json={"permissions": admin_before})

def test_connector_configuration_is_separated_from_business_publish_and_sync(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    admin = _client("admin")
    admin_me = admin.get("/api/auth/me").json()["user"]
    assert "connector:manage" in admin_me["permissions"]
    assert not {"integration:publish", "integration:sync"} & set(admin_me["permissions"])
    assert admin.post("/api/integrations/customer/sync").status_code == 403
    assert admin.post("/api/integrations/competitor/sync").status_code == 403
    assert admin.post("/api/integrations/publish/not-exist", json={}).status_code == 403
    listing = _client("listing")
    assert "integration:publish" in listing.get("/api/auth/me").json()["user"]["permissions"]
    assert "connector:manage" not in listing.get("/api/auth/me").json()["user"]["permissions"]
    assert listing.post("/api/integrations/publish/not-exist", json={}).status_code == 404
    operator = _client("operator")
    assert "integration:sync" in operator.get("/api/auth/me").json()["user"]["permissions"]
    assert "integration:publish" not in operator.get("/api/auth/me").json()["user"]["permissions"]


def test_admin_local_account_lifecycle_and_immediate_session_effect(monkeypatch):
    from uuid import uuid4

    monkeypatch.setattr(settings, "auth_disabled", False)
    admin = _client("admin")
    username = f"qa_{uuid4().hex[:6]}"
    created = admin.post("/api/access-control/users", json={"username": username, "name": "QA 新成员", "role": "operator", "password": "temporary-pass-123"})
    assert created.status_code == 200, created.text
    new_id = created.json()["created_user"]["id"]
    assert created.json()["created_user"]["source"] == "local"
    member = _client()
    login = member.post("/api/auth/login", json={"username": username, "password": "temporary-pass-123"})
    assert login.status_code == 200 and login.json()["user"]["role"] == "operator"
    changed = admin.patch(f"/api/access-control/users/{new_id}", json={"role": "listing"})
    assert changed.status_code == 200
    assert member.get("/api/auth/me").json()["user"]["role"] == "listing"
    disabled = admin.patch(f"/api/access-control/users/{new_id}", json={"enabled": False})
    assert disabled.status_code == 200
    assert member.get("/api/auth/me").status_code == 401
    assert member.post("/api/auth/login", json={"username": username, "password": "temporary-pass-123"}).status_code == 401
    demo_accounts = _client().get("/api/auth/demo-accounts").json()["accounts"]
    assert all(item["username"] != username for item in demo_accounts)
    restarted = admin.patch(f"/api/access-control/users/{new_id}", json={"enabled": True})
    assert restarted.status_code == 200
    assert member.post("/api/auth/login", json={"username": username, "password": "temporary-pass-123"}).status_code == 200
    admin.patch(f"/api/access-control/users/{new_id}", json={"enabled": False})

def test_only_admin_can_batch_delete_audit_logs_with_org_scope_and_tombstone(monkeypatch):
    from app import audit

    monkeypatch.setattr(settings, "auth_disabled", False)
    ids = [audit.record_audit("test.audit_delete", org_id="demo", detail={"n": index}) for index in range(3)]
    other_id = audit.record_audit("test.audit_delete", org_id="other-org", detail={"n": 99})
    manager = _client("manager")
    assert "audit:delete" not in manager.get("/api/auth/me").json()["user"]["permissions"]
    assert manager.post("/api/audit/logs/batch-delete", json={"ids": ids}).status_code == 403
    admin = _client("admin")
    response = admin.post("/api/audit/logs/batch-delete", json={"ids": [ids[0], ids[1], other_id]})
    assert response.status_code == 200
    assert response.json()["deleted"] == 2 and response.json()["skipped"] == 1
    remaining = audit.query_audit(org_id="demo", action="test.audit_delete", limit=20)
    assert [item["id"] for item in remaining] == [ids[2]]
    listed = admin.get("/api/audit/logs?action=test.audit_delete&limit=1").json()
    assert listed["total"] == 1 and listed["returned"] == 1 and len(listed["items"]) == 1
    assert audit.query_audit(org_id="other-org", action="test.audit_delete", limit=20)
    tombstone = audit.query_audit(org_id="demo", action="audit.logs.batch_delete", limit=20)
    assert tombstone and tombstone[0]["detail"]["deleted"] == 2
