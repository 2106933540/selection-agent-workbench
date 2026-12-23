"""chat SSE 接口集成测试：全链路、缺槽、多轮记忆、错误回灌、fallback、旧接口回归。"""

from __future__ import annotations

import json

import pytest
from fastapi.testclient import TestClient

from app.chat.memory import ThreadStore
from app.main import app
from tests.helpers import DEFAULT_FILES

client = TestClient(app)

EXAMPLE = "姐妹帮我瞅瞅这个针织开衫能不能上，卖89，成本41，评论区都说起球，退货5%左右，能赚钱不？"


@pytest.fixture()
def thread_dir(tmp_path, monkeypatch):
    """把 thread 记忆隔离到临时目录，避免污染 runs/threads。"""
    target = tmp_path / "threads"
    monkeypatch.setattr("app.chat.memory.THREAD_DIR", target)
    return target


def stream_chat(payload: dict) -> list[tuple[str, dict]]:
    with client.stream("POST", "/api/chat/stream", json=payload) as resp:
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        events: list[tuple[str, dict]] = []
        name = ""
        for line in resp.iter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                events.append((name, json.loads(line[6:])))
        return events


def payloads(events: list[tuple[str, dict]], name: str) -> list[dict]:
    return [data for kind, data in events if kind == name]


def answer_text(events: list[tuple[str, dict]]) -> str:
    return "".join(data["text"] for data in payloads(events, "token"))


def test_full_flow_emits_all_event_types(thread_dir):
    events = stream_chat({"thread_id": "thread_it_01", "message": EXAMPLE})
    kinds = [kind for kind, _ in events]

    assert {"status", "tool", "card", "citation", "token", "trace", "done"} <= set(kinds)
    assert kinds[-1] == "done"
    assert "retry" not in kinds and "error" not in kinds

    done = events[-1][1]
    assert done["status"] == "success" and done["thread_id"] == "thread_it_01"
    assert "usage" in done

    # 工具事件字段齐全
    tools = payloads(events, "tool")
    assert [tool["tool_name"] for tool in tools] == [
        "understand_message",
        "normalize_slots",
        "extract_product_profile",
        "calculate_finance",
        "assess_risk_rules",
        "rag_search_policy",
        "compose_answer",
    ]
    assert all(tool["status"] == "success" for tool in tools)
    assert all(tool["duration_ms"] >= 0 for tool in tools)

    # 引用角标
    citations = payloads(events, "citation")
    assert len(citations) == 3
    assert [citation["index"] for citation in citations] == [1, 2, 3]
    assert all({"source", "snippet", "score"} <= set(citation) for citation in citations)
    assert all(0 < citation["score"] <= 0.98 for citation in citations)

    # 五张卡片
    cards = payloads(events, "card")
    assert {card["type"] for card in cards} == {"info", "finance", "risk", "proposal", "todo"}

    finance_card = next(card for card in cards if card["type"] == "finance")
    row = finance_card["payload"]["rows"][0]
    assert row["gross_margin"] == "53.9%"
    assert row["break_even_qty"] == 260

    risk_card = next(card for card in cards if card["type"] == "risk")
    assert all(item["evidence"] for item in risk_card["payload"]["rows"])

    proposal_card = next(card for card in cards if card["type"] == "proposal")
    assert proposal_card["payload"]["evidence"]

    answer = answer_text(events)
    assert "结论" in answer and "[1]" in answer

    trace = payloads(events, "trace")[-1]
    assert trace["final_status"] == "success"
    assert len(trace["tool_calls"]) == 7
    business_calls = [
        call
        for call in trace["tool_calls"]
        if call["tool_name"] not in {"understand_message", "compose_answer"}
    ]
    assert all(call["validation"] == "passed" for call in business_calls)
    assert len(trace["rag_hits"]) == 3
    assert len(trace["state_snapshots"]) >= 7
    event_types = {event["type"] for event in trace["events"]}
    assert {"node_enter", "node_exit", "rag_hit", "final"} <= event_types


def test_missing_slots_asks_without_finance_tool(thread_dir):
    events = stream_chat({"thread_id": "thread_it_missing", "message": "这个开衫卖89"})

    done = events[-1][1]
    assert done["status"] == "partial"

    tool_names = [tool["tool_name"] for tool in payloads(events, "tool")]
    assert tool_names == ["understand_message", "normalize_slots", "compose_answer"]

    card_types = {card["type"] for card in payloads(events, "card")}
    assert "finance" not in card_types
    assert "risk" not in card_types

    assert "还差" in answer_text(events)

    trace = payloads(events, "trace")[-1]
    assert trace["final_status"] == "partial"
    normalize_call = next(call for call in trace["tool_calls"] if call["tool_name"] == "normalize_slots")
    assert normalize_call["validation"] == "partial"
    assert set(trace["state_snapshots"][-1]["state"]["missing_slots"]) == {"成本", "退货率"}


def test_followup_reuses_thread_memory(thread_dir):
    first = stream_chat({"thread_id": "thread_it_follow", "message": EXAMPLE})
    assert first[-1][1]["status"] == "success"

    second = stream_chat({"thread_id": "thread_it_follow", "message": "如果成本降到45呢"})
    assert second[-1][1]["status"] == "success" and second[-1][1]["thread_id"] == "thread_it_follow"
    assert "usage" in second[-1][1]

    finance_card = next(card for card in payloads(second, "card") if card["type"] == "finance")
    row = finance_card["payload"]["rows"][0]
    assert row["note"].startswith("售价 89、成本 45")
    assert row["gross_margin"] == "49.4%"
    assert row["break_even_qty"] == 299

    answer = answer_text(second)
    assert "只把成本改成 45" in answer

    normalize_call = next(
        call for call in payloads(second, "trace")[-1]["tool_calls"] if call["tool_name"] == "normalize_slots"
    )
    assert normalize_call["input"]["memory_used"] is True

    # 记忆已落盘且成本被覆盖
    files = list(thread_dir.glob("*.json"))
    assert len(files) == 1
    memory = ThreadStore(root=thread_dir).load("thread_it_follow")
    assert memory is not None
    assert memory.slots["cost"] == 45.0
    assert len(memory.messages) >= 4


def test_followup_without_memory_asks_for_slots(thread_dir):
    events = stream_chat({"thread_id": "thread_it_nomem", "message": "如果成本降到45呢"})

    assert events[-1][1]["status"] == "partial"
    assert answer_text(events).count("还差") == 1
    assert [tool["tool_name"] for tool in payloads(events, "tool")] == [
        "understand_message",
        "normalize_slots",
        "compose_answer",
    ]
    trace = payloads(events, "trace")[-1]
    assert set(trace["state_snapshots"][-1]["state"]["missing_slots"]) == {"品类", "售价", "退货率"}


def test_chitchat_replies_without_slot_questions(thread_dir):
    """寒暄不进入槽位流程：不追问、不出财务卡片，直接回复。"""
    events = stream_chat({"thread_id": "thread_it_hi", "message": "你好"})

    assert events[-1][1]["status"] == "success" and events[-1][1]["thread_id"] == "thread_it_hi"
    assert "usage" in events[-1][1]
    assert [tool["tool_name"] for tool in payloads(events, "tool")] == ["understand_message"]
    assert payloads(events, "card") == []
    assert "还差" not in answer_text(events)
    assert answer_text(events).strip()

    trace = payloads(events, "trace")[-1]
    understand_call = trace["tool_calls"][0]
    assert understand_call["output"]["intent"] == "chitchat"
    # LLM 未配置时走规则兜底，trace 里要能看到降级原因
    assert understand_call["output"]["source"] == "rules"


def test_simulate_error_retries_then_succeeds(thread_dir):
    events = stream_chat(
        {
            "thread_id": "thread_it_err",
            "message": "针织开衫卖89，成本41，退货5%，评论说起球，能上吗",
            "simulate_error": True,
        }
    )

    retries = payloads(events, "retry")
    assert len(retries) == 1
    assert retries[0]["attempt"] == 1
    assert "price_band" in retries[0]["reason"]
    assert "Pydantic" in retries[0]["reason"]
    assert retries[0]["feedback"]

    assert events[-1][1]["status"] == "success"

    trace = payloads(events, "trace")[-1]
    attempt_pairs = [
        (call["attempt"], call["validation"])
        for call in trace["tool_calls"]
        if call["tool_name"] == "extract_product_profile"
    ]
    assert attempt_pairs == [(1, "failed"), (2, "passed")]
    assert trace["final_status"] == "success"
    assert "fallback" not in {event["type"] for event in trace["events"]}


def test_simulate_fallback_returns_manual_review(thread_dir):
    events = stream_chat(
        {
            "thread_id": "thread_it_fb",
            "message": "针织开衫卖89，成本41，退货5%，评论说起球，能上吗",
            "simulate_error": True,
            "simulate_fallback": True,
        }
    )

    retries = payloads(events, "retry")
    assert [retry["attempt"] for retry in retries] == [1, 2]

    assert events[-1][1]["status"] == "fallback"

    cards = payloads(events, "card")
    assert {card["type"] for card in cards} == {"todo"}
    todo_rows = cards[0]["payload"]["rows"]
    assert any("人工复核" in row["task"] for row in todo_rows)
    assert all({"task", "owner", "priority"} <= set(row) for row in todo_rows)

    trace = payloads(events, "trace")[-1]
    assert trace["final_status"] == "fallback"
    failed_attempts = [
        call["attempt"]
        for call in trace["tool_calls"]
        if call["tool_name"] == "extract_product_profile" and call["validation"] == "failed"
    ]
    assert failed_attempts == [1, 2]
    assert "fallback" in {event["type"] for event in trace["events"]}


def test_analyze_alias_and_session_replay_still_work():
    with client.stream(
        "POST",
        "/api/analyze",
        json={"message": "跑一遍完整选品分析", "file_names": DEFAULT_FILES},
    ) as resp:
        assert resp.status_code == 200
        events: list[tuple[str, str]] = []
        name = ""
        for line in resp.iter_lines():
            if line.startswith("event: "):
                name = line[7:]
            elif line.startswith("data: "):
                events.append((name, line[6:]))

    done = json.loads(next(data for kind, data in events if kind == "done"))
    assert done["status"] == "done"
    assert done["artifacts"]["report"]["metrics"]["sku_count"] == 5

    replay = client.get(f"/api/sessions/{done['session_id']}")
    assert replay.status_code == 200
    assert replay.json()["session_id"] == done["session_id"]


def test_cors_allows_vite_5173():
    resp = client.options(
        "/api/chat/stream",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert resp.status_code == 200
    assert resp.headers["access-control-allow-origin"] == "http://localhost:5173"
