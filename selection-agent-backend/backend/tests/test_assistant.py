from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.assistant import SKILLS, public_skill
from app.config import settings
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
    assert task["status"] == "waiting_confirmation"
    assert task["workflow_id"]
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

def _selection_report() -> dict:
    return {
        "conclusions": [{"sku": "SKU-A", "product_name": "轻薄短款羽绒服", "verdict": "recommend", "gross_margin_rate": 0.47}],
        "findings": [],
        "finance_rows": [{"sku": "SKU-A", "price": 399, "monthly_sales": 180, "gross_margin_rate": 0.47}],
    }


def test_assistant_planner_uses_llm_with_context(monkeypatch):
    monkeypatch.setattr(settings, "llm_mode", "deepseek")
    monkeypatch.setattr(settings, "deepseek_api_key", "test-key")
    monkeypatch.setattr(
        "app.assistant_planner.get_real_llm_client",
        lambda: SimpleNamespace(chat=lambda messages, tools: SimpleNamespace(content='{"skill_id":"market","confidence":0.91,"message":"对比两组市场 CSV","missing_inputs":["两组平台导出的商品 CSV"],"questions":["请上传 A/B 两组 CSV"]}')),
    )
    response = client.post("/api/assistant/plan", json={
        "message": "帮我看看这周的市场竞争情况",
        "context": {"industry_pack": "apparel", "selection_report": _selection_report()},
    })
    assert response.status_code == 200
    payload = response.json()
    assert payload["skill_id"] == "market"
    assert payload["planner"] == "llm"
    assert payload["missing_inputs"] == ["两组平台导出的商品 CSV"]
    assert payload["questions"] == ["请上传 A/B 两组 CSV"]
    assert payload["auto_run"] is False


def test_assistant_tasks_support_server_pagination():
    for index in range(7):
        client.post("/api/assistant/tasks", json={"message": f"看看现在有哪些待审批 {index}"})
    page = client.get("/api/assistant/tasks?page=2&page_size=3").json()
    assert page["page"] == 2 and page["page_size"] == 3
    assert page["total"] >= 7
    assert len(page["tasks"]) == 3
    assert page["has_more"] is True
    assert page["summary"]["total"] >= 7
    filtered = client.get("/api/assistant/tasks?page=1&page_size=3&status=needs_input").json()
    assert all(item["status"] == "needs_input" for item in filtered["tasks"])


def test_assistant_listing_task_runs_after_context_is_supplied():
    created = client.post("/api/assistant/tasks", json={"message": "把 SKU-A 做成淘宝上新方案", "skill_id": "listing"}).json()["task"]
    assert created["status"] == "needs_input"
    continued = client.post(f"/api/assistant/tasks/{created['id']}/continue", json={
        "message": "资料已补齐",
        "context": {
            "selection_report": _selection_report(),
            "listing_sku": "SKU-A",
            "channel": "淘宝",
            "materials": [{"name": "商品基础信息", "source": "文件", "state": "已识别"}],
        },
    })
    assert continued.status_code == 200
    task = continued.json()["task"]
    assert task["status"] == "waiting_approval"
    assert task["workflow_id"].startswith("listing_")
    assert task["result"]["listing"]["sku"] == "SKU-A"


def test_assistant_market_voice_and_review_runners():
    market = client.post("/api/assistant/tasks", json={
        "message": "对比两组市场 CSV", "skill_id": "market",
        "context": {"market": {
            "platform": "淘宝", "category": "测试类目",
            "segments": [
                {"name": "A", "file_name": "a.csv", "headers": ["标题", "价格", "销量", "评分"], "rows": [["A1", "100", "50", "4.5"], ["A2", "120", "30", "4.4"]]},
                {"name": "B", "file_name": "b.csv", "headers": ["标题", "价格", "销量", "评分"], "rows": [["B1", "90", "80", "4.3"], ["B2", "110", "60", "4.2"]]},
            ],
        }},
    }).json()["task"]
    assert market["status"] == "waiting_approval" and market["workflow_id"]
    voice = client.post("/api/assistant/tasks", json={
        "message": "分析客服样本", "skill_id": "voice",
        "context": {"feedback": [{"id": "f1", "kind": "商品评价", "text": "尺码偏小"}]},
    }).json()["task"]
    assert voice["status"] == "completed" and voice["workflow_id"]
    listing = client.post("/api/assistant/tasks", json={
        "message": "生成上新方案", "skill_id": "listing",
        "context": {
            "selection_report": _selection_report(), "listing_sku": "SKU-A", "channel": "淘宝",
            "materials": [{"name": "商品基础信息", "source": "文件", "state": "已识别"}],
        },
    }).json()["task"]
    assert listing["status"] == "waiting_approval"
    review = client.post("/api/assistant/tasks", json={
        "message": "复盘这条上新方案", "skill_id": "review",
        "context": {"review": {"workflow_id": listing["workflow_id"], "actual_units_sold": 20, "actual_return_rate": 0.2, "actual_rating": 4.1}},
    }).json()["task"]
    assert review["status"] == "waiting_approval" and review["workflow_id"].startswith("review_")

    for task in (listing, market, review):
        approvals = client.get("/api/workflows/approvals?status=pending").json()["approvals"]
        pending = [item for item in approvals if item["workflow_id"] == task["workflow_id"]]
        assert pending
        for approval in pending:
            decided = client.post(f"/api/workflows/approvals/{approval['id']}/decision", json={"decision": "approved", "comment": "通过", "decided_by": "测试"})
            assert decided.status_code == 200
        rows = client.get("/api/assistant/tasks?limit=50").json()["tasks"]
        current = next(item for item in rows if item["id"] == task["id"])
        assert current["status"] == "completed"

def test_assistant_query_skills_are_completed_after_navigation():
    for message in ("看看现在有哪些待审批", "看看全局进度和催办"):
        created = client.post("/api/assistant/tasks", json={"message": message}).json()["task"]
        assert created["status"] == "completed"

