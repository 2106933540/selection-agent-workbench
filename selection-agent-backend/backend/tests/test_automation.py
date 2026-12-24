"""自动化任务单 Agent：SLA、资料提醒、竞品检查、工作流与 API。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import automation_agent, workspace_store
from app.main import app
from app.workflows import store


def _pending_handoff():
    workflow_id = store.create_workflow("auto-selection", "selection", "自动化选品", status="approved", sku="SKU-T")
    store.add_step(workflow_id, "AutomationTest", "done")
    store.create_handoff_for_selection(workflow_id, actor="manager")
    workspace_store.replace_materials([{"id": "mat-auto", "product_id": "SKU-T", "name": "尺码表", "source": "测试", "state": "待确认"}])
    return workflow_id


def test_automation_checks_material_gaps_and_records_workflow():
    selection_id = _pending_handoff()
    result = automation_agent.run_automation_cycle()
    assert result["agent"] == "automation"
    assert result["no_auto_publish"] is True
    assert result["material_reminders"]
    assert result["material_reminders"][0]["sku"] == "SKU-T"
    workflow = store.get_workflow(result["workflow_id"])
    assert workflow and workflow["type"] == "automation"
    reminders = store.list_reminders(limit=200)
    assert any(item.get("source") == "auto_automation_material" for item in reminders)
    assert any(item.get("workflow_id") == selection_id for item in reminders)


def test_automation_api_overview_and_manual_run():
    _pending_handoff()
    client = TestClient(app)
    overview = client.get("/api/ops/automation/overview")
    assert overview.status_code == 200
    assert any(item["id"] == "materials" for item in overview.json()["rules"])
    response = client.post("/api/ops/automation/run")
    assert response.status_code == 200
    assert response.json()["workflow_id"].startswith("automation_")
