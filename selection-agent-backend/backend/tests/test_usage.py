"""模型 usage 上下文与 DeepSeek 响应统计。"""

from __future__ import annotations

from app.llm.base import ChatMessage
from app.llm.deepseek import DeepSeekClient
from app.usage import usage_summary
from app.usage_tracker import record_usage, usage_scope


def test_usage_scope_accumulates_multiple_calls():
    with usage_scope() as usage:
        record_usage({"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15})
        record_usage({"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27})
    assert usage["prompt_tokens"] == 30
    assert usage["completion_tokens"] == 12
    assert usage_summary(usage)["total_tokens"] == 42


def test_deepseek_client_captures_usage(monkeypatch):
    client = DeepSeekClient("test-key", "https://example.test", "deepseek-chat")

    def fake_post(payload, headers):
        return {
            "choices": [{"message": {"content": "ok", "tool_calls": []}}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        }

    monkeypatch.setattr(client, "_post_with_retry", fake_post)
    with usage_scope() as usage:
        reply = client.chat([ChatMessage("user", "hello")], [])
    assert reply.content == "ok"
    assert reply.usage["total_tokens"] == 120
    assert usage["prompt_tokens"] == 100
    assert usage["completion_tokens"] == 20


def test_agent_runner_attaches_request_usage():
    from app.agent.loop import AgentRunner
    from app.llm.base import ChatMessage
    from app.usage_tracker import record_usage

    class FakeLLM:
        label = "fake"

        def chat(self, messages, tools, context=None):
            record_usage({"prompt_tokens": 7, "completion_tokens": 3, "total_tokens": 10})
            return ChatMessage(role="assistant", content="完成")

    state = AgentRunner(FakeLLM()).run("请分析这批资料并给出选品结论")
    assert state.usage["prompt_tokens"] == 7
    assert state.usage["completion_tokens"] == 3
