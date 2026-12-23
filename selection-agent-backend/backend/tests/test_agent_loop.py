"""Agent 主循环：自主规划、RAG 追问、坏文件容错、连续失败与熔断降级。"""

from app.agent.loop import AgentRunner
from app.agent.registry import SkillRegistry
from app.agent.state import AgentState
from app.llm.base import ChatMessage
from app.llm.mock import MockLLMClient
from tests.helpers import DEFAULT_FILES


def _runner() -> AgentRunner:
    return AgentRunner(MockLLMClient(), SkillRegistry())


def test_mock_planner_uses_user_selected_file_type():
    messages = [
        ChatMessage(role="system", content="system"),
        ChatMessage(role="user", content="分析上传的资料"),
    ]
    response = MockLLMClient().chat(
        messages,
        [],
        {
            "artifacts": {},
            "data_source": "file",
            "file_names": ["上传文件.csv"],
            "file_types": {"上传文件.csv": "review"},
        },
    )
    call = response.tool_calls[0]
    assert call.arguments["source"] == "file"
    assert call.arguments["material_type"] == "review"


def test_full_run_plans_all_six_skills_and_builds_report():
    events = []
    state = _runner().run(
        user_message="请分析这批选品资料，给出选品结论、市场趋势与风险报告",
        file_names=DEFAULT_FILES,
        on_event=lambda e: events.append(e),
    )
    assert state.status == "done"
    called = {t.tool_name for t in state.trace if t.type == "tool_start"}
    assert called == {
        "parse_materials",
        "extract_product_info",
        "finance_calc",
        "assess_risk",
        "search_knowledge",
        "build_report",
    }
    report = state.artifacts["report"]
    assert report["metrics"]["risk_total"] > 0
    assert report["metrics"]["recommend_count"] >= 1
    assert state.final_answer and "风险" in state.final_answer
    assert any(e.type == "llm_call" for e in events)
    assert AgentRunner.load_state(state.session_id) is not None


def test_bad_file_does_not_break_pipeline():
    state = _runner().run(
        user_message="资料里混了一个损坏文件，照样帮我分析",
        file_names=DEFAULT_FILES + ["unsupported_sample.bin"],
    )
    assert state.status == "done"
    failed = [e for e in state.trace if e.type == "tool_end" and e.ok is False]
    assert any(e.error_type == "unsupported_file" for e in failed)
    assert any(m["role"] == "tool" and "hint" in (m["content"] or "") for m in state.messages)
    assert state.artifacts.get("report")


def test_followup_uses_rag_and_citations():
    runner = _runner()
    first = runner.run(user_message="先跑一遍完整选品分析", file_names=DEFAULT_FILES)
    second = runner.run(
        user_message="这个半身裙会不会压货？",
        state=AgentRunner.load_state(first.session_id),
    )
    assert second.session_id == first.session_id
    new_tools = [t.tool_name for t in second.trace[len(first.trace):] if t.type == "tool_start"]
    assert new_tools == ["assess_risk", "search_knowledge"]
    assert "库存" in second.final_answer
    assert "检索依据" in second.final_answer


def test_followup_p0_uses_tool_without_retrieval():
    runner = _runner()
    first = runner.run(user_message="先跑一遍完整分析", file_names=DEFAULT_FILES)
    second = runner.run(
        user_message="把高优 P0 待办筛出来",
        state=AgentRunner.load_state(first.session_id),
    )
    assert "P0" in second.final_answer
    new_tools = [t.tool_name for t in second.trace[len(first.trace):] if t.type == "tool_start"]
    assert new_tools == ["build_report"]
    assert second.route == "tool"


def test_consecutive_failures_degrade_to_manual_review():
    state = _runner().run(
        user_message="这些文件都不存在，直接分析",
        file_names=["missing_1.bin", "missing_2.bin", "missing_3.bin"],
    )
    assert state.status == "degraded"
    assert any(e.type == "fallback" for e in state.trace)
    assert "人工复核" in state.final_answer
    report = state.artifacts.get("report")
    assert report and any(todo["mode"] == "review" for todo in report["todos"])


def test_circuit_breaker_triggers_degraded_fallback(monkeypatch):
    monkeypatch.setattr("app.agent.loop.settings.max_agent_steps", 3)
    state = _runner().run(user_message="步数受限的选品分析", file_names=DEFAULT_FILES)
    assert state.status == "degraded"
    assert any(e.type == "fallback" for e in state.trace)
    assert state.artifacts.get("report")
    assert "兜底" in state.final_answer or "人工复核" in state.final_answer


def test_verdict_conflict_detection():
    conclusions = [
        {"sku": "S-A", "verdict_label": "谨慎试销"},
        {"sku": "S-B", "verdict_label": "待补充资料"},
        {"sku": "S-C", "verdict_label": "待补充资料"},
    ]
    # 整体断言与数据不符
    bad = "三个 SKU 均为「谨慎试销」，建议先小单试销。"
    assert AgentRunner._verdict_conflicts(bad, conclusions)
    # 逐 SKU 断言与数据不符
    bad2 = "S-B 判为「谨慎试销」，可以先上。"
    assert AgentRunner._verdict_conflicts(bad2, conclusions)
    # 与数据一致则不报冲突
    good = "S-A 为「谨慎试销」；S-B、S-C 缺售价，属于「待补充资料」。"
    assert AgentRunner._verdict_conflicts(good, conclusions) == []


def test_grounded_answer_uses_report_data_only():
    report = {
        "conclusions": [
            {
                "sku": "S-A",
                "product_name": "连衣裙",
                "verdict_label": "谨慎试销",
                "reason": "存在高风险：供应商交期/合规风险",
                "role": "利润款",
                "channel_label": "平台A（未识别渠道）",
                "target_audience": "",
                "sku_width": "",
                "competition_score": None,
                "competition_level": "未知",
            }
        ],
        "finance_rows": [
            {
                "sku": "S-A",
                "scenarios": [
                    {"net_margin_rate": 0.208},
                    {"net_margin_rate": 0.275},
                    {"net_margin_rate": 0.336},
                ],
            }
        ],
        "findings": [{"level": "high", "rule_name": "供应商交期/合规风险", "rule_id": "S005", "evidence": "交期 15 天"}],
        "todos": [{"priority": "P0", "title": "补齐合规检测", "owner": "质检", "due": "2026-12-17"}],
        "data_gaps": ["S-A 缺少合规检测报告"],
    }
    answer = AgentRunner._grounded_answer(report)
    assert "谨慎试销" in answer
    assert "20.8% / 27.5% / 33.6%" in answer
    assert "S005" in answer
    assert "补齐合规检测" in answer
    assert "经验基准·待校准" in answer
    # 不得出现报告里没有的结论
    assert "建议主推" not in answer
