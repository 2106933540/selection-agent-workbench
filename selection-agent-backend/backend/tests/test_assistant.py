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
