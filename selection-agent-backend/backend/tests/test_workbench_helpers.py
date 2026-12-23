"""当前 /api/run 仍使用的建议生成和重算分叉辅助函数回归。"""

from __future__ import annotations

from app.agent.state import AgentState
from app.workbench_helpers import build_agent_suggestions, fork_state_for_recalc


def test_agent_suggestions_are_grounded_in_report():
    artifacts = {
        "extraction": {"products": [{"sku": "S-DRESS-01", "cost": 56, "data_gaps": ["缺少 GB18401 检测报告"]}]},
        "finance": {"rows": [{"sku": "S-DRESS-01", "cost": 56, "gross_margin_rate": 0.31}]},
        "report": {
            "conclusions": [
                {"sku": "S-DRESS-01", "verdict": "reject", "verdict_label": "暂缓", "risk_level": "high"},
                {"sku": "S-JEANS-01", "verdict": "trial", "verdict_label": "谨慎试销", "risk_level": "medium"},
            ],
            "todos": [{"title": "核价"}],
        },
    }
    items = build_agent_suggestions(artifacts)
    assert items[0] == "为什么 S-DRESS-01 被判暂缓？"
    assert "如果把 S-DRESS-01 的成本降到 50 呢？" in items
    assert any("GB18401" in item for item in items)
    assert any("S-DRESS-01 和 S-JEANS-01" in item for item in items)
    assert len(items) <= 4


def test_agent_suggestions_empty_without_report():
    assert build_agent_suggestions({}) == []


def test_fork_state_for_recalc_keeps_previous_report_and_inputs():
    previous = AgentState(
        session_id="sess_prev",
        raw_text="资料正文",
        file_names=["价格表.csv"],
        data_source="mixed",
        db_datasets=["price_list"],
        messages=[{"role": "user", "content": "帮我看看"}],
        final_answer="上一轮结论",
        artifacts={
            "materials": {"skus": 3},
            "extraction": {"skus": []},
            "finance": {"rows": [{"sku": "S-JEANS-01"}]},
            "findings": [{"sku": "S-JEANS-01"}],
            "report": {"conclusions": [{"sku": "S-JEANS-01"}]},
        },
    )
    forked = fork_state_for_recalc(previous)
    assert forked.session_id != previous.session_id
    assert forked.parent_session_id == "sess_prev"
    assert forked.trace == []
    assert forked.final_answer == ""
    assert forked.status == "running"
    for key in ("finance", "findings", "report"):
        assert key not in forked.artifacts
    assert forked.artifacts["materials"] == {"skus": 3}
    assert forked.artifacts["extraction"] == {"skus": []}
    assert forked.raw_text == "资料正文"
    assert forked.file_names == ["价格表.csv"]
    assert forked.data_source == "mixed"
    assert forked.db_datasets == ["price_list"]
    assert forked.messages == [{"role": "user", "content": "帮我看看"}]
    forked.artifacts["materials"] = {"skus": 99}
    forked.messages.append({"role": "assistant", "content": "新结论"})
    assert previous.artifacts["materials"] == {"skus": 3}
    assert previous.artifacts["report"] == {"conclusions": [{"sku": "S-JEANS-01"}]}
