"""统一工作流、审批、证据、复盘与实时 handoff 测试。"""

from __future__ import annotations

import json
from types import SimpleNamespace

from fastapi.testclient import TestClient

from app.agent.state import AgentState, TraceEvent
from app.config import settings
from app.main import app

client = TestClient(app)


def _report() -> dict:
    return {
        "conclusions": [
            {
                "sku": "SKU-A",
                "product_name": "轻薄短款羽绒服",
                "category": "羽绒服",
                "verdict": "recommend",
                "verdict_label": "建议主推",
                "risk_level": "medium",
                "gross_margin_rate": 0.47,
                "target_audience": "通勤女性",
                "role": "主推",
                "reason": "毛利空间充足，需要关注退货",
            }
        ],
        "findings": [
            {
                "rule_id": "S006",
                "rule_name": "高退货率",
                "level": "medium",
                "evidence": "退货率 18%，高于目标",
                "ref_ids": ["SKU-A"],
            }
        ],
        "finance_rows": [
            {
                "sku": "SKU-A",
                "product_name": "轻薄短款羽绒服",
                "price": 399.0,
                "monthly_sales": 180,
                "gross_margin_rate": 0.47,
                "net_margin_rate": 0.31,
                "scenarios": [{"name": "neutral", "return_rate": 0.18, "monthly_sales": 180}],
            }
        ],
        "competitor_comparison": [{"sku": "SKU-A", "position": "价格中位"}],
    }


def _create_listing(tmp_path, monkeypatch) -> dict:
    monkeypatch.setattr("app.listing.LISTING_DIR", tmp_path / "listing")
    resp = client.post(
        "/api/ops/listing/workflow",
        json={
            "selection_report": _report(),
            "selected_sku": "SKU-A",
            "channel": "淘宝",
            "materials": [{"name": "商品基础信息", "source": "文件", "state": "已识别"}],
        },
    )
    assert resp.status_code == 200
    return resp.json()


def test_listing_workflow_is_persisted_with_approvals_and_transitions(tmp_path, monkeypatch):
    payload = _create_listing(tmp_path, monkeypatch)
    workflow = client.get(f"/api/workflows/{payload['workflow_id']}").json()
    assert workflow["type"] == "listing"
    assert workflow["status"] == "pending_approval"
    assert len(workflow["approvals"]) == 3
    assert all(item["status"] == "pending" for item in workflow["approvals"])
    assert workflow["result"]["baseline"]["expected_monthly_sales"] == 180
    assert workflow["steps"]

    for approval in workflow["approvals"]:
        decision = client.post(
            f"/api/workflows/approvals/{approval['id']}/decision",
            json={"decision": "approved", "comment": "ok"},
        )
        assert decision.status_code == 200
    approved = client.get(f"/api/workflows/{payload['workflow_id']}").json()
    assert approved["status"] == "approved"


def test_post_launch_review_compares_baseline_and_creates_proposals(tmp_path, monkeypatch):
    listing = _create_listing(tmp_path, monkeypatch)
    resp = client.post(
        "/api/workflows/review",
        json={
            "workflow_id": listing["workflow_id"],
            "actual_units_sold": 80,
            "actual_return_rate": 0.3,
            "actual_rating": 4.0,
            "period_days": 30,
            "notes": "首批评价出现尺码问题",
        },
    )
    assert resp.status_code == 200
    review = resp.json()
    assert review["sku"] == "SKU-A"
    assert review["agent_summary"] and "审批" in review["agent_summary"]
    assert review["model"] == "rules"
    assert review["variance"]["units_variance_rate"] < -0.5
    assert review["variance"]["return_rate_delta"] > 0.05
    codes = {item["code"] for item in review["findings"]}
    assert {"sales_below_plan", "return_rate_above_plan", "rating_low"} <= codes
    assert review["proposals"]
    workflow = client.get(f"/api/workflows/{review['workflow_id']}").json()
    assert workflow["type"] == "post_launch_review"
    assert workflow["status"] == "pending_approval"
    assert workflow["approvals"][0]["title"] == "审批上线复盘与规则修正建议"


def test_post_launch_review_uses_deepseek_summary_when_configured(tmp_path, monkeypatch):
    listing = _create_listing(tmp_path, monkeypatch)
    monkeypatch.setattr(settings, "llm_mode", "deepseek")
    monkeypatch.setattr(settings, "deepseek_api_key", "test-key")
    monkeypatch.setattr(
        "app.workflows.review.get_real_llm_client",
        lambda: SimpleNamespace(chat=lambda messages, tools: SimpleNamespace(content="Agent 复盘摘要：销量和退货率偏离基线，建议先补齐尺码信息。")),
    )
    resp = client.post(
        "/api/workflows/review",
        json={
            "workflow_id": listing["workflow_id"],
            "actual_units_sold": 80,
            "actual_return_rate": 0.3,
            "actual_rating": 4.0,
            "period_days": 30,
        },
    )
    assert resp.status_code == 200
    review = resp.json()
    assert review["agent_summary"].startswith("Agent 复盘摘要")
    assert review["model"] == settings.model_name
    assert review["approval_status"] == "pending"


def test_selection_session_import_creates_workflow_and_approval(tmp_path, monkeypatch):
    monkeypatch.setattr("app.agent.loop.RUNS_DIR", tmp_path)
    report = _report()
    state = AgentState(
        session_id="sess_import_test",
        status="done",
        final_answer="选品分析完成",
        artifacts={"report": report, "materials": [{"file_name": "价格表.csv", "warnings": [], "missing": []}]},
        usage={"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
        trace=[
            TraceEvent(
                event_id="e1",
                seq=0,
                type="tool_end",
                tool_name="finance_calc",
                ok=True,
                summary="完成财务测算",
                duration_ms=12,
                timestamp="12:00:00",
            )
        ],
    )
    (tmp_path / "sess_import_test.json").write_text(state.model_dump_json(indent=2), encoding="utf-8")
    resp = client.post("/api/workflows/selection/sess_import_test/import")
    assert resp.status_code == 200
    workflow = resp.json()
    assert workflow["type"] == "selection"
    assert workflow["status"] == "pending_approval"
    assert workflow["steps"][0]["agent"] == "finance_calc"
    assert workflow["approvals"][0]["artifact_type"] == "selection_report"
    assert workflow["usage"]["prompt_tokens"] == 100


def test_ai_task_follows_selection_approval_and_handoff(tmp_path, monkeypatch):
    monkeypatch.setattr("app.agent.loop.RUNS_DIR", tmp_path)
    state = AgentState(
        session_id="sess_ai_task",
        status="done",
        final_answer="选品分析完成",
        artifacts={"report": _report(), "materials": []},
        usage={"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        trace=[],
    )
    (tmp_path / "sess_ai_task.json").write_text(state.model_dump_json(indent=2), encoding="utf-8")

    created = client.post("/api/assistant/tasks", json={"message": "帮我分析这批羽绒服能不能上"})
    assert created.status_code == 200
    task = created.json()["task"]
    assert task["status"] == "routed"

    waiting = client.patch(
        f"/api/assistant/tasks/{task['id']}",
        json={"status": "waiting_confirmation", "workflow_id": "sess_ai_task"},
    )
    assert waiting.status_code == 200
    assert waiting.json()["task"]["status"] == "waiting_confirmation"

    confirmed = client.post("/api/workflows/selection/sess_ai_task/confirm")
    assert confirmed.status_code == 200
    workflow = confirmed.json()["workflow"]
    rows = client.get("/api/assistant/tasks?limit=20").json()["tasks"]
    current = next(item for item in rows if item["id"] == task["id"])
    assert current["status"] == "waiting_approval"
    assert current["workflow_id"] == workflow["id"]

    approval = workflow["approvals"][0]
    approved = client.post(
        f"/api/workflows/approvals/{approval['id']}/decision",
        json={"decision": "approved", "comment": "通过", "decided_by": "测试"},
    )
    assert approved.status_code == 200
    rows = client.get("/api/assistant/tasks?limit=20").json()["tasks"]
    current = next(item for item in rows if item["id"] == task["id"])
    assert current["status"] == "waiting_handoff"

    handoffs = client.get("/api/workflows/handoffs?status=pending").json()["handoffs"]
    handoff = next(item for item in handoffs if item.get("selection_workflow_id") == workflow["id"])
    accepted = client.post(f"/api/workflows/handoffs/{handoff['id']}/accept")
    assert accepted.status_code == 200
    rows = client.get("/api/assistant/tasks?limit=20").json()["tasks"]
    current = next(item for item in rows if item["id"] == task["id"])
    assert current["status"] == "completed"


def test_listing_stream_emits_handoff_events_and_done(tmp_path, monkeypatch):
    monkeypatch.setattr("app.listing.LISTING_DIR", tmp_path / "listing")
    events: list[tuple[str, dict]] = []
    with client.stream(
        "POST",
        "/api/workflows/listing/run",
        json={
            "selection_report": _report(),
            "selected_sku": "SKU-A",
            "channel": "淘宝",
            "materials": [],
        },
    ) as resp:
        assert resp.status_code == 200
        event_name = ""
        for line in resp.iter_lines():
            if line.startswith("event: "):
                event_name = line[7:]
            elif line.startswith("data: "):
                events.append((event_name, json.loads(line[6:])))
    names = [name for name, _ in events]
    assert "started" in names and "handoff" in names and "done" in names
    agents = [payload.get("agent") for name, payload in events if name == "handoff"]
    assert "Listing Planner" in agents and "Content Creator" in agents and "Compliance Reviewer" in agents
    done = next(payload for name, payload in events if name == "done")
    assert done["workflow_id"].startswith("listing_")
    assert client.get(f"/api/workflows/{done['workflow_id']}").status_code == 200


def test_workflow_pause_resume_takeover_and_batch_approval(tmp_path, monkeypatch):
    listing = _create_listing(tmp_path, monkeypatch)
    workflow_id = listing["workflow_id"]
    paused = client.post(f"/api/workflows/{workflow_id}/pause", json={"actor": "tester", "reason": "检查"})
    assert paused.status_code == 200 and paused.json()["status"] == "paused"

    approvals = client.get(f"/api/workflows/{workflow_id}").json()["approvals"]
    first = client.post(
        f"/api/workflows/approvals/{approvals[0]['id']}/decision",
        json={"decision": "approved", "comment": "同意"},
    )
    assert first.status_code == 200
    # 暂停期间的审批不会把工作流提前改成 approved
    assert client.get(f"/api/workflows/{workflow_id}").json()["status"] == "paused"

    resumed = client.post(f"/api/workflows/{workflow_id}/resume", json={"actor": "tester", "reason": "继续"})
    assert resumed.status_code == 200 and resumed.json()["status"] == "pending_approval"
    batch = client.post(
        "/api/workflows/approvals/batch",
        json={
            "approval_ids": [item["id"] for item in approvals[1:]],
            "decision": "approved",
            "comment": "批量通过",
        },
    )
    assert batch.status_code == 200
    assert len(batch.json()["decided"]) == 2
    assert client.get(f"/api/workflows/{workflow_id}").json()["status"] == "approved"

    second = _create_listing(tmp_path, monkeypatch)
    takeover = client.post(
        f"/api/workflows/{second['workflow_id']}/takeover",
        json={"actor": "tester", "reason": "转人工"},
    )
    assert takeover.status_code == 200
    assert takeover.json()["status"] == "manual_takeover"
    assert takeover.json()["manual_owner"] == "tester"
