"""Case-centric workbench: workflow aggregation, role queue and next action."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app import case_service
from app.main import app
from app.workflows import store

client = TestClient(app)


def _user(role: str) -> dict:
    return {"role": role, "role_label": role, "scope": {"org": "demo"}, "permissions": []}


def _seed_selection() -> str:
    store.create_workflow(
        "selection_case_demo", "selection", "选品分析 · SKU-A", status="pending_approval", sku="SKU-A", channel="淘宝",
        context={"session_id": "sess_case_demo", "operator_confirmed": False, "pack_id": "apparel"},
        result={"final_answer": "建议主推 SKU-A", "metrics": {"sku_count": 2, "recommend_count": 1, "risk_total": 2, "gross_margin_rate": 0.34}},
        created_by="运营-小张", owner_role="operator",
    )
    store.add_step("selection_case_demo", "Selection Analyst", "completed", summary="生成选品报告")
    store.add_event("selection_case_demo", "operator_confirmed", "operator", {"source": "case-test"})
    return "selection_case_demo"


def test_case_workbench_role_queue_and_detail():
    case_id = _seed_selection()
    operator = case_service.list_cases(_user("operator"), scope="mine")
    case = next(item for item in operator["cases"] if item["id"] == case_id)
    assert case["next_role"] == "operator" and case["stage_key"] == "operator_confirm"
    assert case["next_action"] == "确认选品结论" and case["my_action"] is True
    assert case["selection_workflow_id"] == case_id
    assert case["summary"] == "建议主推 SKU-A"

    store.confirm_selection(case_id, "运营-小张")
    approval_id = store.create_approval(case_id, "审批选品结论")
    manager = case_service.list_cases(_user("manager"), scope="mine")
    current = next(item for item in manager["cases"] if item["id"] == case_id)
    assert current["next_role"] == "manager" and current["stage_key"] == "manager_selection"
    assert current["pending_approval_count"] == 1 and current["my_action"] is True

    store.decide_approval(approval_id, "approved", decided_by="王总")
    handoff = store.create_handoff_for_selection(case_id, actor="王总")
    listing_queue = case_service.list_cases(_user("listing"), scope="mine")
    handoff_case = next(item for item in listing_queue["cases"] if item["id"] == case_id)
    assert handoff_case["next_role"] == "listing" and handoff_case["stage_key"] == "listing_handoff"
    assert handoff_case["action_type"] == "accept_handoff"
    assert handoff_case["handoff_id"] == handoff["id"]

    store.accept_handoff(handoff["id"], "上新-小李", "listing")
    store.create_workflow(
        "listing_case_demo", "listing", "上新方案 · SKU-A", status="pending_approval", sku="SKU-A", channel="淘宝",
        context={"handoff_id": handoff["id"]}, result={"plan": {"readiness_score": 88, "risk_level": "medium"}},
        created_by="上新-小李", owner_role="listing",
    )
    store.complete_handoff(handoff["id"], "listing_case_demo")
    manager_case = next(item for item in case_service.list_cases(_user("manager"), scope="mine")["cases"] if item["id"] == case_id)
    assert manager_case["next_role"] == "manager" and manager_case["stage_key"] == "manager_listing"

    store.create_workflow(
        "review_case_demo", "post_launch_review", "上线复盘 · SKU-A", status="pending_approval", sku="SKU-A",
        result={"source_listing_workflow_id": "listing_case_demo", "agent_summary": "复盘摘要"},
        created_by="Review Analyst", owner_role="manager",
    )
    detail = case_service.get_case(case_id, _user("manager"))
    assert detail and detail["stage_key"] == "manager_review"
    assert detail["listing_workflow_id"] == "listing_case_demo"
    assert detail["review_workflow_id"] == "review_case_demo"
    assert len(detail["workflows"]) == 3
    assert detail["approvals"] and detail["timeline"]


def test_case_api_exposes_role_aware_queue_and_detail():
    _seed_selection()
    response = client.get("/api/cases?scope=all")
    assert response.status_code == 200
    payload = response.json()
    assert payload["cases"] and payload["summary"]["total"] >= 1
    case_id = next(item["id"] for item in payload["cases"] if item["id"] == "selection_case_demo")
    detail = client.get(f"/api/cases/{case_id}")
    assert detail.status_code == 200
    assert detail.json()["id"] == case_id and detail.json()["title"]

def test_case_rejection_requires_reason_and_is_visible_in_detail():
    case_id = _seed_selection()
    store.confirm_selection(case_id, "运营-小张")
    approval_id = store.create_approval(case_id, "审批选品结论", diff={"kind": "new", "items": [{"field": "预估毛利率", "before": None, "after": "34.0%"}]})
    empty = client.post(f"/api/workflows/approvals/{approval_id}/decision", json={"decision": "rejected", "comment": "   "})
    assert empty.status_code == 422
    batch_empty = client.post("/api/workflows/approvals/batch", json={"approval_ids": [approval_id], "decision": "rejected", "comment": ""})
    assert batch_empty.status_code == 422
    reason = "毛利假设过于乐观，请补齐退货率数据后重新提交"
    decided = client.post(f"/api/workflows/approvals/{approval_id}/decision", json={"decision": "rejected", "comment": reason})
    assert decided.status_code == 200
    assert decided.json()["approval"]["comment"] == reason
    detail = client.get(f"/api/cases/{case_id}").json()
    approval = next(item for item in detail["approvals"] if item["id"] == approval_id)
    assert approval["status"] == "rejected" and approval["comment"] == reason
    assert approval["diff"]["items"][0]["field"] == "预估毛利率"
    assert detail["status"] == "rejected" and detail["next_role"] == "operator"

def test_case_comments_mentions_notify_and_show_in_detail():
    case_id = _seed_selection()
    users = client.get("/api/cases/mentionable-users").json()["users"]
    assert any(item["name"] == "上新-小李" and item["role"] == "listing" for item in users)
    response = client.post(f"/api/cases/{case_id}/comments", json={"body": "@上新-小李 请确认尺码表和主图 brief"})
    assert response.status_code == 200
    comment = response.json()["comment"]
    assert comment["author_name"] and comment["mentions"][0]["name"] == "上新-小李"
    whitespace = client.post(f"/api/cases/{case_id}/comments", json={"body": "   "})
    assert whitespace.status_code == 422
    detail = client.get(f"/api/cases/{case_id}").json()
    assert detail["comments"][0]["body"] == comment["body"]
    reminders = store.list_reminders("open", target_role="listing", target_user="listing", include_unassigned=True)
    mention = next(item for item in reminders if item.get("source") == "case_mention")
    assert "提到你" in mention["message"] and mention["workflow_id"] == case_id
    listed = client.get("/api/cases?scope=all").json()["cases"]
    row = next(item for item in listed if item["id"] == case_id)
    assert row["comment_count"] == 1
    from app import case_service
    listing_user = {"id": "u_listing", "username": "listing", "name": "上新-小李", "role": "listing", "scope": {"org": "demo"}}
    listing_rows = case_service.list_cases(listing_user, scope="all")["cases"]
    assert next(item for item in listing_rows if item["id"] == case_id)["mentions_me"] == 1


def test_case_nudge_creates_targeted_reminder_and_shows_history():
    case_id = _seed_selection()
    response = client.post(f"/api/cases/{case_id}/nudge", json={"message": "请优先确认 SKU-A 的毛利率假设", "urgent": True})
    assert response.status_code == 200
    reminder = response.json()["reminder"]
    assert reminder["target_role"] == "operator" and reminder["level"] == "urgent"
    assert reminder["workflow_id"] == case_id and reminder["source"] == "case_nudge"
    detail = client.get(f"/api/cases/{case_id}").json()
    assert any(item["id"] == reminder["id"] for item in detail["reminders"])

def test_case_policy_drives_sla_and_risk_checks():
    case_id = _seed_selection()
    default_case = next(item for item in client.get("/api/cases?scope=all").json()["cases"] if item["id"] == case_id)
    assert default_case["sla_hours"] == 12.0 and default_case["policy_status"] == "pass"
    assert all(item["passed"] for item in default_case["policy_checks"])
    updated = client.put("/api/policies/case", json={"operator_sla_hours": 2, "manager_sla_hours": 4, "listing_sla_hours": 8, "min_gross_margin": 0.40, "max_risk_total": 1})
    assert updated.status_code == 200
    policy = client.get("/api/policies/case").json()["policy"]
    assert policy["operator_sla_hours"] == 2 and policy["min_gross_margin"] == 0.40
    case = next(item for item in client.get("/api/cases?scope=all").json()["cases"] if item["id"] == case_id)
    assert case["sla_hours"] == 2.0 and case["policy_status"] == "fail"
    assert len([item for item in case["policy_checks"] if item["passed"] is False]) == 2
    detail = client.get(f"/api/cases/{case_id}").json()
    assert detail["policy_status"] == "fail" and detail["sla_hours"] == 2.0


def test_policy_exception_requires_comment_before_approval():
    case_id = _seed_selection()
    store.confirm_selection(case_id, "运营-小张")
    approval_id = store.create_approval(case_id, "审批选品结论")
    client.put("/api/policies/case", json={"operator_sla_hours": 12, "manager_sla_hours": 24, "listing_sla_hours": 24, "min_gross_margin": 0.40, "max_risk_total": 1})
    empty = client.post(f"/api/workflows/approvals/{approval_id}/decision", json={"decision": "approved", "comment": ""})
    assert empty.status_code == 422 and "特批说明" in empty.json()["detail"]
    still_pending = store.get_approval(approval_id)
    assert still_pending["status"] == "pending"
    decided = client.post(f"/api/workflows/approvals/{approval_id}/decision", json={"decision": "approved", "comment": "毛利率低于策略线，负责人特批小单试销"})
    assert decided.status_code == 200
    assert decided.json()["approval"]["comment"] == "毛利率低于策略线，负责人特批小单试销"
    assert decided.json()["workflow"]["status"] == "approved"
