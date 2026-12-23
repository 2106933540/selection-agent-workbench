"""入口四路由：分类规则、工具集合约束与 Hybrid 执行顺序。"""

from __future__ import annotations

import pytest

from app.agent.loop import AgentRunner
from app.agent.registry import SkillRegistry
from app.llm.mock import MockLLMClient
from app.router import classify_query
from tests.helpers import DEFAULT_FILES


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("你好", "chitchat"),
        ("你是谁？", "chitchat"),
        ("谢谢", "chitchat"),
        ("毛利红线是多少", "retrieval"),
        ("选品 SOP 对退货率有什么要求", "retrieval"),
        ("类目趋势怎么样", "retrieval"),
        ("算一下 SKU-A 的毛利", "tool"),
        ("把 P0 待办筛出来", "tool"),
        ("请分析这批资料并输出选品报告", "tool"),
        ("这个半身裙会不会压货", "hybrid"),
        ("价格战风险怎么规避", "hybrid"),
        ("请分析这批资料，输出市场趋势、风险与建议", "hybrid"),
    ],
)
def test_route_classification(message: str, expected: str):
    decision = classify_query(message)
    assert decision.route == expected
    assert decision.label
    assert decision.reason


def _runner() -> AgentRunner:
    return AgentRunner(MockLLMClient(), SkillRegistry())


def _tools(state) -> list[str]:
    return [event.tool_name for event in state.trace if event.type == "tool_start"]


def test_chitchat_replies_directly_without_tools():
    state = _runner().run("你好")
    assert state.status == "done"
    assert state.route == "chitchat"
    assert _tools(state) == []
    assert not any(event.type == "llm_call" for event in state.trace)
    assert "选品分析智能体" in state.final_answer
    assert any(event.type == "route" for event in state.trace)


def test_retrieval_route_only_calls_knowledge_tool():
    state = _runner().run("毛利红线是多少", file_names=DEFAULT_FILES)
    assert state.status == "done"
    assert state.route == "retrieval"
    assert _tools(state) == ["search_knowledge"]
    assert "检索依据" in state.final_answer
    assert not state.artifacts.get("report")


def test_tool_route_excludes_retrieval():
    state = _runner().run("请分析这批资料并输出选品报告", file_names=DEFAULT_FILES)
    assert state.status == "done"
    assert state.route == "tool"
    tools = _tools(state)
    assert "parse_materials" in tools
    assert "extract_product_info" in tools
    assert "finance_calc" in tools
    assert "assess_risk" in tools
    assert "build_report" in tools
    assert "search_knowledge" not in tools
    assert state.artifacts["report"]["metrics"]["sku_count"] == 5


def test_hybrid_route_runs_tools_before_retrieval():
    state = _runner().run(
        "请分析这批选品资料包，输出市场趋势、竞品对比、财务测算、选品结论、风险等级与待办清单",
        file_names=DEFAULT_FILES,
    )
    assert state.status == "done"
    assert state.route == "hybrid"
    tools = _tools(state)
    assert "search_knowledge" in tools
    assert tools.index("assess_risk") < tools.index("search_knowledge")
    assert tools.index("search_knowledge") < tools.index("build_report")
    assert state.artifacts.get("knowledge_hits")


def test_hybrid_followup_uses_existing_tools_output_then_retrieval():
    runner = _runner()
    first = runner.run("请分析这批资料并输出选品报告", file_names=DEFAULT_FILES)
    second = runner.run(
        "这个半身裙会不会压货",
        state=AgentRunner.load_state(first.session_id),
    )
    assert second.route == "hybrid"
    new_tools = _tools(second)[len(_tools(first)) :]
    assert new_tools == ["assess_risk", "search_knowledge"]
    assert "库存" in second.final_answer
    assert "检索依据" in second.final_answer
