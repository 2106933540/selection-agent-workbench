"""本机运营工作区 API：材料、任务、反馈、归因与 Agent 对话上下文。"""

from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.config import settings
from app.main import app

client = TestClient(app)


def _isolate_workspace(tmp_path, monkeypatch):
    monkeypatch.setattr("app.workspace_store.LEGACY_STORE_PATH", tmp_path / "ops_workspace.json")


def test_workspace_storage_round_trip(tmp_path, monkeypatch):
    _isolate_workspace(tmp_path, monkeypatch)

    empty = client.get("/api/ops/workspace").json()
    assert empty["materials"] == [] and empty["tasks"] == [] and empty["feedback"] == []
    assert empty["products"] == []

    materials = client.put(
        "/api/ops/materials",
        json={"items": [{"name": "商品资料", "source": "本机文件", "state": "已识别"}]},
    )
    assert materials.status_code == 200
    assert materials.json()["sources"][0]["label"] == "本机文件"

    tasks = client.put(
        "/api/ops/tasks",
        json={"items": [{"id": "t1", "title": "补齐尺码表", "source": "商品上新"}]},
    )
    assert tasks.status_code == 200
    assert tasks.json()["items"][0]["status"] == "待处理"

    run = client.post(
        "/api/ops/runs",
        json={"agent": "选品分析", "summary": "完成一轮分析"},
    )
    assert run.status_code == 200

    feedback = client.put(
        "/api/ops/feedback",
        json={"items": [{"id": "f1", "kind": "商品评价", "text": "尺码偏小"}]},
    )
    assert feedback.status_code == 200
    assert feedback.json()["count"] == 1

    workspace = client.get("/api/ops/workspace").json()
    assert workspace["tasks"][0]["title"] == "补齐尺码表"
    assert workspace["runs"][0]["agent"] == "选品分析"
    assert workspace["sources"][-1]["kind"] == "客服样本"


def test_voice_analyze_filters_by_kind():
    resp = client.post(
        "/api/ops/voice/analyze",
        json={
            "kind": "商品评价",
            "items": [
                {"id": "f1", "kind": "商品评价", "text": "尺码偏小"},
                {"id": "r1", "kind": "退货原因", "text": "尺码偏小"},
            ],
        },
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["sample_count"] == 1
    assert payload["themes"][0]["name"] == "尺码偏小或信息不清"
    assert payload["summary"] and payload["workflow_id"].startswith("voice_")
    workflow = client.get(f"/api/workflows/{payload['workflow_id']}").json()
    assert workflow["type"] == "voice_analysis" and workflow["artifacts"]


def test_voice_analyze_uses_deepseek_summary_when_configured(monkeypatch):
    monkeypatch.setattr(settings, "llm_mode", "deepseek")
    monkeypatch.setattr(settings, "deepseek_api_key", "test-key")
    monkeypatch.setattr(
        "app.ops.get_real_llm_client",
        lambda: SimpleNamespace(chat=lambda messages, tools: SimpleNamespace(content="Agent 摘要：尺码问题最集中，建议先补齐尺码表。")),
    )
    resp = client.post(
        "/api/ops/voice/analyze",
        json={"kind": "全部", "items": [{"id": "f1", "kind": "商品评价", "text": "尺码偏小"}]},
    )
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["summary"].startswith("Agent 摘要")
    assert payload["method"] == "关键词主题 + LLM 摘要"
    assert payload["model"] == settings.model_name


def test_agent_chat_reads_selected_sample_and_missing_file_is_404(tmp_path, monkeypatch):
    monkeypatch.setattr("app.ops.SAMPLE_DIR", tmp_path)
    (tmp_path / "商品资料.txt").write_text("SKU-A 连衣裙 售价 199", encoding="utf-8")
    monkeypatch.setattr(
        "app.ops.get_real_llm_client",
        lambda: SimpleNamespace(chat=lambda messages, tools: SimpleNamespace(content="基于资料的回答")),
    )

    ok = client.post(
        "/api/ops/agent/chat",
        json={"domain": "选品分析", "message": "怎么定价？", "file_names": ["商品资料.txt"]},
    )
    assert ok.status_code == 200
    assert ok.json()["answer"] == "基于资料的回答"
    assert ok.json()["source_count"] == 1

    missing = client.post(
        "/api/ops/agent/chat",
        json={"domain": "选品分析", "message": "怎么定价？", "file_names": ["不存在.txt"]},
    )
    assert missing.status_code == 404


def test_workspace_uses_relational_tables(tmp_path, monkeypatch):
    _isolate_workspace(tmp_path, monkeypatch)
    client.put("/api/ops/materials", json={"items": [{"name": "商品资料", "source": "本机文件", "state": "已识别"}]})
    client.put("/api/ops/tasks", json={"items": [{"id": "t1", "title": "补齐尺码表", "source": "商品上新"}]})
    client.post("/api/ops/runs", json={"agent": "选品分析", "summary": "关系型存储验证"})
    client.put("/api/ops/feedback", json={"items": [{"id": "f1", "kind": "商品评价", "text": "尺码偏小"}]})

    from app import workspace_store

    with workspace_store._connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] >= 1
        assert conn.execute("SELECT COUNT(*) FROM materials").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM tasks").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM agent_runs").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM feedback").fetchone()[0] == 1
    assert client.get("/api/ops/workspace").json()["products"][0]["id"] == "SKU-A"


def test_legacy_workspace_json_migrates_once(tmp_path, monkeypatch):
    legacy = tmp_path / "legacy_workspace.json"
    legacy.write_text(
        '{"products": [], "materials": [{"id": "m1", "name": "旧材料", "source": "旧文件", "state": "已识别"}], '
        '"tasks": [{"id": "t1", "title": "旧任务", "source": "选品分析"}], '
        '"runs": [{"id": "r1", "agent": "选品分析", "status": "完成", "summary": "旧运行", "product_id": "SKU-A"}], '
        '"feedback": [{"id": "f1", "kind": "商品评价", "text": "旧评价"}]}',
        encoding="utf-8",
    )
    monkeypatch.setattr("app.workspace_store.LEGACY_STORE_PATH", legacy)
    workspace = client.get("/api/ops/workspace").json()
    assert workspace["materials"][0]["name"] == "旧材料"
    assert workspace["tasks"][0]["title"] == "旧任务"
    assert workspace["runs"][0]["summary"] == "旧运行"
    assert workspace["feedback"][0]["text"] == "旧评价"
    assert workspace["products"][0]["id"] == "SKU-A"
