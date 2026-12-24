"""单 Agent 总览：五个 Agent 的可达性、最近运行和导航数据。"""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app


def test_agent_overview_exposes_five_agents_and_latest_voice_run():
    client = TestClient(app)
    voice = client.post(
        "/api/ops/voice/analyze",
        json={"kind": "全部", "items": [{"id": "f1", "kind": "商品评价", "text": "尺码偏小，页面描述不清楚"}]},
    )
    assert voice.status_code == 200
    overview = client.get("/api/agents/overview")
    assert overview.status_code == 200
    payload = overview.json()
    assert {item["id"] for item in payload["agents"]} == {"voice", "review", "competitor", "automation", "general"}
    voice_agent = next(item for item in payload["agents"] if item["id"] == "voice")
    assert voice_agent["status"] == "已接入"
    assert voice_agent["latest"]["id"] == voice.json()["workflow_id"]
    assert all("available" in item for item in payload["agents"])
