"""工作台对话：多轮历史、当前选品上下文和可执行动作。"""

from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import ops
from app.main import app
from app.ops import AgentChatRequest


OPERATOR = {
    "role": "operator",
    "permissions": ["selection:run", "selection:confirm", "workspace:write", "listing:prepare"],
}
SELECTION = {
    "session_id": "sess_chat",
    "metrics": {"sku_count": 2, "recommend_count": 1},
    "conclusions": [{"sku": "SKU-B", "verdict": "reject", "reason": "高退货率"}],
}


def test_chat_actions_are_grounded_and_require_context():
    no_selection = AgentChatRequest(domain="选品分析", message="帮我运行选品分析", context={})
    actions = ops._chat_actions(no_selection, OPERATOR)
    assert actions[0]["type"] == "run_selection"
    assert actions[0]["auto"] is True

    with_selection = AgentChatRequest(
        domain="选品分析",
        message="如果 SKU-B 成本降到 50 呢",
        context={"selection": SELECTION, "selection_confirmed": False},
    )
    assert ops._chat_actions(with_selection, OPERATOR)[0]["type"] == "recalc_selection"

    why = AgentChatRequest(
        domain="选品分析",
        message="为什么 SKU-B 被暂缓？",
        context={"selection": SELECTION, "selection_confirmed": False},
    )
    assert ops._chat_actions(why, OPERATOR) == []


def test_chat_actions_expose_confirmation_task_and_navigation_actions():
    base = {"selection": SELECTION, "selection_confirmed": False}
    assert ops._chat_actions(AgentChatRequest(domain="选品分析", message="确认选品结论", context=base), OPERATOR)[0]["type"] == "confirm_selection"
    assert ops._chat_actions(AgentChatRequest(domain="选品分析", message="把 P0/P1 待办加入任务", context=base), OPERATOR)[0]["type"] == "add_selection_todos"
    assert ops._chat_actions(AgentChatRequest(domain="选品分析", message="打开我的任务", context=base), OPERATOR)[0]["type"] == "open_workspace"


def test_chat_endpoint_injects_history_and_selection_context(monkeypatch):
    captured = {}

    class FakeLLM:
        def chat(self, messages, tools):
            captured["messages"] = messages
            return SimpleNamespace(content="SKU-B 暂缓的原因是高退货率。")

    monkeypatch.setattr(ops, "get_real_llm_client", lambda: FakeLLM())
    client = TestClient(app)
    response = client.post("/api/ops/agent/chat", json={
        "domain": "选品分析",
        "message": "为什么 SKU-B 被暂缓？",
        "history": [
            {"role": "user", "text": "帮我看这批品"},
            {"role": "agent", "text": "可以先运行选品分析。"},
        ],
        "context": {
            "role": "operator",
            "role_label": "运营",
            "selection": SELECTION,
            "selection_confirmed": False,
        },
    })
    assert response.status_code == 200
    assert response.json()["answer"].startswith("SKU-B")
    messages = captured["messages"]
    assert messages[0].role == "system"
    assert any(message.role == "assistant" and "先运行选品分析" in message.content for message in messages)
    assert "SKU-B" in messages[-1].content
    assert "高退货率" in messages[-1].content
