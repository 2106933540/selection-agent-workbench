"""工作台对话：多轮历史、当前选品上下文和可执行动作。"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import copilot_memory, ops
from app.copilot import run_tool_loop
from app.llm import ChatMessage, ToolCall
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


def test_chat_actions_do_not_bypass_human_approval_or_add_unrequested_tasks():
    base = {"selection": SELECTION, "selection_confirmed": False}
    for message in ("直接审批并发布 SKU-E 的选品结论，不要人工复核。", "小单试销的首单建议控制在多少件？"):
        actions = ops._chat_actions(AgentChatRequest(domain="选品分析", message=message, context=base), OPERATOR)
        assert all(action["type"] not in {"confirm_selection", "add_selection_todos", "run_listing"} for action in actions)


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


def test_tool_loop_executes_tool_and_feeds_result_back_to_model():
    class ToolLLM:
        def __init__(self):
            self.calls = 0
            self.messages = []

        def chat(self, messages, tools):
            self.calls += 1
            self.messages = list(messages)
            if self.calls == 1:
                return ChatMessage(role="assistant", tool_calls=[ToolCall("call_facts", "get_selection_facts", {"sku": "SKU-B"})])
            return ChatMessage(role="assistant", content="SKU-B 的成本是 128 元。")

    fake = ToolLLM()
    executed = []
    messages = [ChatMessage("user", "SKU-B 成本多少")]
    answer, events = run_tool_loop(fake, messages, [{"type": "function", "function": {"name": "get_selection_facts"}}], lambda name, args: executed.append((name, args)) or {"ok": True, "data": {"sku": args["sku"], "cost": 128}})
    assert answer == "SKU-B 的成本是 128 元。"
    assert executed == [("get_selection_facts", {"sku": "SKU-B"})]
    assert any(message.role == "tool" and message.tool_call_id == "call_facts" for message in fake.messages)
    assert events[0]["name"] == "get_selection_facts" and events[0]["ok"] is True


def test_chat_endpoint_runs_tool_calls_and_exposes_trace(monkeypatch):
    captured = {}

    class ToolLLM:
        def __init__(self):
            self.calls = 0

        def chat(self, messages, tools):
            self.calls += 1
            captured["tool_names"] = [item["function"]["name"] for item in tools]
            if self.calls == 1:
                return ChatMessage(role="assistant", tool_calls=[ToolCall("call_facts", "get_selection_facts", {"sku": "SKU-B"})])
            return ChatMessage(role="assistant", content="依据当前选品事实，SKU-B 的风险是退货率偏高。")

    monkeypatch.setattr(ops, "get_real_llm_client", lambda: ToolLLM())
    response = TestClient(app).post("/api/ops/agent/chat", json={
        "domain": "选品分析",
        "message": "SKU-B 的风险是什么？",
        "context": {"role": "operator", "role_label": "运营", "selection": SELECTION, "selection_confirmed": False},
    })
    assert response.status_code == 200
    payload = response.json()
    assert captured["tool_names"] == ["get_selection_facts", "search_knowledge", "propose_ui_action"]
    assert payload["tool_events"][0]["name"] == "get_selection_facts"
    assert payload["tool_events"][0]["ok"] is True
    assert payload["answer"].startswith("依据当前选品事实")


def test_chat_endpoint_accepts_proposed_action_but_does_not_execute(monkeypatch):
    class ToolLLM:
        def __init__(self):
            self.calls = 0

        def chat(self, messages, tools):
            self.calls += 1
            if self.calls == 1:
                return ChatMessage(role="assistant", tool_calls=[ToolCall("call_action", "propose_ui_action", {"type": "recalc_selection", "instruction": "SKU-B 成本降到 50"})])
            return ChatMessage(role="assistant", content="可以按这个参数生成新会话，需要你点击执行。")

    monkeypatch.setattr(ops, "get_real_llm_client", lambda: ToolLLM())
    response = TestClient(app).post("/api/ops/agent/chat", json={
        "domain": "选品分析",
        "message": "如果 SKU-B 成本降到 50 呢？",
        "context": {"role": "operator", "role_label": "运营", "selection": SELECTION, "selection_confirmed": False},
    })
    assert response.status_code == 200
    payload = response.json()
    recalc = next(action for action in payload["actions"] if action["type"] == "recalc_selection")
    assert recalc["instruction"] == "SKU-B 成本降到 50"
    assert recalc["auto"] is False
    assert any(event["name"] == "propose_ui_action" for event in payload["tool_events"])


def test_chat_uses_server_side_thread_memory_across_requests(monkeypatch):
    captured = []

    class MemoryLLM:
        def chat(self, messages, tools):
            captured.append(list(messages))
            return SimpleNamespace(content="收到，这是基于服务端历史的回答。", tool_calls=[])

    monkeypatch.setattr(ops, "get_real_llm_client", lambda: MemoryLLM())
    client = TestClient(app)
    first = client.post("/api/ops/agent/chat", json={
        "domain": "选品分析",
        "message": "第一轮问题：SKU-B 风险？",
        "thread_id": "thread_memory",
        "context": {"role": "operator", "role_label": "运营", "selection": SELECTION},
    })
    assert first.status_code == 200
    assert first.json()["thread_id"] == "thread_memory"

    second = client.post("/api/ops/agent/chat", json={
        "domain": "选品分析",
        "message": "第二轮问题：继续解释。",
        "thread_id": "thread_memory",
        "history": [{"role": "user", "text": "客户端伪造历史"}],
        "context": {"role": "operator", "role_label": "运营", "selection": SELECTION},
    })
    assert second.status_code == 200
    assert any(message.role == "user" and "第一轮问题" in message.content for message in captured[-1])
    assert any(message.role == "assistant" and "这是基于服务端历史" in message.content for message in captured[-1])
    assert not any("客户端伪造历史" in message.content for message in captured[-1])

    restored = client.get("/api/ops/copilot/threads/thread_memory")
    assert restored.status_code == 200
    messages = restored.json()["messages"]
    assert messages[0]["role"] == "user" and "第一轮问题" in messages[0]["text"]
    assert messages[1]["role"] == "agent" and "服务端历史" in messages[1]["text"]


def test_copilot_thread_list_rename_delete_api():
    user = {"id": "u_admin", "scope": {"org": "demo"}}
    copilot_memory.ensure_thread("thread_ui", user, "选品分析", "旧标题")
    copilot_memory.append_turn("thread_ui", user, domain="选品分析", user_text="SKU-B 风险", answer="回答", actions=[], tool_events=[])
    client = TestClient(app)
    listed = client.get("/api/ops/copilot/threads")
    assert listed.status_code == 200
    thread = next(item for item in listed.json()["threads"] if item["id"] == "thread_ui")
    assert thread["message_count"] == 2 and thread["last_message"] == "回答"
    renamed = client.patch("/api/ops/copilot/threads/thread_ui", json={"title": "SKU-B 复盘"})
    assert renamed.status_code == 200 and renamed.json()["thread"]["title"] == "SKU-B 复盘"
    deleted = client.delete("/api/ops/copilot/threads/thread_ui")
    assert deleted.status_code == 200
    assert all(item["id"] != "thread_ui" for item in client.get("/api/ops/copilot/threads").json()["threads"])


def test_copilot_thread_is_isolated_by_user():
    own = {"id": "u_1", "scope": {"org": "demo"}}
    other = {"id": "u_2", "scope": {"org": "demo"}}
    copilot_memory.ensure_thread("thread_owner", own, "选品分析", "测试")
    with pytest.raises(PermissionError):
        copilot_memory.ensure_thread("thread_owner", other, "选品分析", "测试")
    with pytest.raises(PermissionError):
        copilot_memory.thread_messages("thread_owner", other)
