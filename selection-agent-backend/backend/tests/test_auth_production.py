"""生产认证模式与组织隔离回归。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import auth
from app.config import settings
from app.main import app
from app.org_scope import organization
from app.workflows import store


def _proxy_headers(secret: str = "proxy-secret", org: str = "acme"):
    return {
        "X-Ops-Proxy-Secret": secret,
        "X-Auth-Request-User": "alice",
        "X-Forwarded-Name": "Alice",
        "X-Ops-Role": "manager",
        "X-Ops-Org": org,
    }


def test_proxy_auth_requires_secret_and_role(monkeypatch):
    monkeypatch.setattr(settings, "auth_disabled", False)
    monkeypatch.setattr(settings, "auth_mode", "proxy")
    monkeypatch.setattr(settings, "auth_proxy_secret", "proxy-secret")
    client = TestClient(app)
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers=_proxy_headers(secret="wrong")).status_code == 401
    assert client.post("/api/auth/login", json={"username": "operator", "password": "operator123"}).status_code == 403
    assert client.get("/api/auth/demo-accounts").json()["accounts"] == []
    ok = client.get("/api/auth/me", headers=_proxy_headers())
    assert ok.status_code == 200
    user = ok.json()["user"]
    assert user["role"] == "manager"
    assert user["scope"]["org"] == "acme"
    assert client.get("/api/auth/config").json()["mode"] == "proxy"


def test_store_workflows_are_isolated_by_organization():
    with organization("acme"):
        store.create_workflow("wf_org_a", "selection", "A 组织选品", status="approved", org_id="acme")
        assert store.get_workflow("wf_org_a")
    with organization("other"):
        assert store.list_workflows(limit=100) == []
        assert store.get_workflow("wf_org_a") is None
    with organization("acme"):
        assert [item["id"] for item in store.list_workflows(limit=100)] == ["wf_org_a"]
        assert "acme" in store.list_organizations()


def test_production_refuses_demo_and_test_bypass(monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "auth_disabled", True)
    try:
        auth.validate_auth_settings()
    except RuntimeError as exc:
        assert "AUTH_DISABLED" in str(exc)
    else:
        raise AssertionError("production must reject auth bypass")
    monkeypatch.setattr(settings, "auth_disabled", False)
    monkeypatch.setattr(settings, "auth_demo_enabled", False)
    monkeypatch.setattr(settings, "auth_mode", "proxy")
    monkeypatch.setattr(settings, "auth_proxy_secret", "proxy-secret")
    monkeypatch.setattr(settings, "auth_secret", "x" * 40)
    auth.validate_auth_settings()


def test_workspace_rows_are_isolated_by_organization():
    from app import workspace_store

    with organization("acme"):
        workspace_store.replace_materials([{"id": "mat_a", "name": "A 材料", "source": "test", "state": "已识别"}])
        assert [item["id"] for item in workspace_store.read_workspace()["materials"]] == ["mat_a"]
    with organization("other"):
        assert workspace_store.read_workspace()["materials"] == []
