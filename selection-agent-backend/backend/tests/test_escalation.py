"""自动升级：超时交接生成幂等提醒、按负责人投递并进入管理总览。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import escalation
from app.main import app
from app.workflows import store


def _approved_selection():
    workflow_id = store.create_workflow(
        "selection_sla_test",
        "selection",
        "选品分析 · SLA",
        status="approved",
        sku="SKU-SLA",
        context={"operator_confirmed": True, "session_id": "sess_sla"},
        result={"sku": "SKU-SLA", "metrics": {"sku_count": 1}},
        created_by="operator",
        owner_role="operator",
    )
    return workflow_id, store.create_handoff_for_selection(workflow_id)


def test_auto_escalation_creates_idempotent_reminder():
    _workflow, handoff = _approved_selection()
    store.update_handoff(handoff["id"], due_at="2020-01-01T00:00:00+00:00")
    first = escalation.run_auto_escalation()
    assert first["created_count"] == 1
    reminders = store.list_reminders(limit=500)
    assert any(item["source"] == "auto_sla" and "尚未分配" in item["message"] for item in reminders)
    count = len(reminders)
    second = escalation.run_auto_escalation()
    assert second["created_count"] == 0
    assert len(store.list_reminders(limit=500)) == count


def test_auto_escalation_targets_assigned_listing_user():
    _workflow, handoff = _approved_selection()
    store.reassign_handoff(handoff["id"], "listing2", "manager")
    store.update_handoff(handoff["id"], due_at="2020-01-01T00:00:00+00:00")
    result = escalation.run_auto_escalation()
    assert result["created_count"] == 1
    listing2 = store.list_reminders(target_role="listing", target_user="listing2", include_unassigned=True)
    listing1 = store.list_reminders(target_role="listing", target_user="listing", include_unassigned=True)
    assert any(item["target_user"] == "listing2" for item in listing2)
    assert all(item["target_user"] != "listing2" for item in listing1)


def test_management_overview_exposes_sla_and_escalation_endpoint():
    client = TestClient(app)
    overview = client.get("/api/management/overview")
    assert overview.status_code == 200
    assert "sla" in overview.json()
    triggered = client.post("/api/management/escalate", json={"note": "手动检查"})
    assert triggered.status_code == 200
    assert "created_count" in triggered.json()
    assert "snapshot" in triggered.json()


def test_management_agent_executes_reassign_remind_and_escalation_commands():
    _workflow, handoff = _approved_selection()
    client = TestClient(app)
    reassigned = client.post(
        "/api/management/agent/chat",
        json={"message": f"改派 {handoff['id']} 给 listing2"},
    )
    assert reassigned.status_code == 200
    assert reassigned.json()["actions"][0]["type"] == "reassign"
    assert store.get_handoff(handoff["id"])["assignee"] == "listing2"

    reminded = client.post("/api/management/agent/chat", json={"message": "催办上新"})
    assert reminded.status_code == 200
    assert reminded.json()["actions"][0]["type"] == "remind"
    assert any(item["source"] == "agent" for item in store.list_reminders(target_role="listing"))

    escalated = client.post("/api/management/agent/chat", json={"message": "运行升级检查"})
    assert escalated.status_code == 200
    assert escalated.json()["actions"][0]["type"] == "escalate"
