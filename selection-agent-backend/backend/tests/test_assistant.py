from fastapi.testclient import TestClient

from app.assistant import SKILLS, public_skill
from app.main import app


client = TestClient(app)


def test_assistant_skills_expose_registry():
    response = client.get("/api/assistant/skills")
    assert response.status_code == 200
    payload = response.json()
    ids = {skill["id"] for skill in payload["skills"]}
    assert {"selection", "listing", "market", "voice", "management", "approvals", "review", "general"} <= ids
    assert payload["model"]
    selection = next(skill for skill in payload["skills"] if skill["id"] == "selection")
    assert "商品资料" in selection["required_inputs"][0]


def test_assistant_routes_selection_goal():
    response = client.post("/api/assistant/plan", json={"message": "帮我分析这批羽绒服能不能上"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["skill_id"] == "selection"
    assert payload["route"] == "selection"
    assert payload["available"] is True
    assert payload["auto_run"] is True
    assert payload["planner"] == "keyword"


def test_assistant_routes_approval_question():
    response = client.post("/api/assistant/plan", json={"message": "看看现在有哪些待审批，SLA 有没有超时"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["skill_id"] == "approvals"
    assert payload["route"] == "approvals"
    assert payload["auto_run"] is False


def test_assistant_falls_back_to_general_question():
    response = client.post("/api/assistant/plan", json={"message": "你好，能解释一下经营指标吗"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["skill_id"] == "general"
    assert payload["confidence"] == 0.35


def test_assistant_respects_explicit_skill_choice():
    response = client.post("/api/assistant/plan", json={"message": "随便看看", "skill_id": "market"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["skill_id"] == "market"
    assert payload["route"] == "market"


def test_assistant_marks_unavailable_skill_read_only_for_role():
    operator = {"role": "operator", "role_label": "运营", "permissions": ["selection:run", "selection:read"]}
    approvals = next(skill for skill in SKILLS if skill["id"] == "approvals")
    selection = next(skill for skill in SKILLS if skill["id"] == "selection")
    assert public_skill(approvals, operator)["available"] is False
    assert public_skill(selection, operator)["available"] is True


def test_assistant_rejects_empty_message():
    response = client.post("/api/assistant/plan", json={"message": "   "})
    assert response.status_code == 422


def test_assistant_task_is_persisted_and_listed():
    created = client.post("/api/assistant/tasks", json={"message": "帮我分析这批羽绒服能不能上"})
    assert created.status_code == 200
    payload = created.json()
    task = payload["task"]
    assert task["id"].startswith("task_")
    assert task["skill_id"] == "selection"
    assert task["status"] == "routed"
    assert payload["plan"]["auto_run"] is True

    listed = client.get("/api/assistant/tasks").json()["tasks"]
    assert any(item["id"] == task["id"] for item in listed)


def test_assistant_task_needs_input_for_listing():
    created = client.post("/api/assistant/tasks", json={"message": "把这个 SKU 准备成上新方案"})
    assert created.status_code == 200
    task = created.json()["task"]
    assert task["skill_id"] == "listing"
    assert task["status"] == "needs_input"


def test_assistant_task_update_status():
    created = client.post("/api/assistant/tasks", json={"message": "帮我分析这批羽绒服能不能上"}).json()["task"]
    updated = client.patch(f"/api/assistant/tasks/{created['id']}", json={"status": "waiting_confirmation", "workflow_id": "wf-1"})
    assert updated.status_code == 200
    payload = updated.json()["task"]
    assert payload["status"] == "waiting_confirmation"
    assert payload["workflow_id"] == "wf-1"


def test_assistant_task_update_rejects_invalid_status():
    created = client.post("/api/assistant/tasks", json={"message": "看看有哪些待审批"}).json()["task"]
    response = client.patch(f"/api/assistant/tasks/{created['id']}", json={"status": "not-a-status"})
    assert response.status_code == 422


def test_assistant_task_rejects_skipping_human_steps():
    created = client.post("/api/assistant/tasks", json={"message": "帮我分析这批羽绒服能不能上"}).json()["task"]
    response = client.patch(f"/api/assistant/tasks/{created['id']}", json={"status": "completed"})
    assert response.status_code == 409


def test_demo_accounts_expose_permission_sets():
    response = client.get("/api/auth/demo-accounts")
    assert response.status_code == 200
    accounts = response.json()["accounts"]
    if accounts:
        assert "permissions" in accounts[0]
        assert "role" in accounts[0]

def test_login_rejects_mismatched_role():
    response = client.post("/api/auth/login", json={"username": "operator", "password": "operator123", "role": "listing"})
    assert response.status_code == 403
    assert "身份" in response.json()["detail"]


def test_login_accepts_matching_role():
    response = client.post("/api/auth/login", json={"username": "operator", "password": "operator123", "role": "operator"})
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "operator"
