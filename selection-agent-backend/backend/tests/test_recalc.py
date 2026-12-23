"""改参数重算：口语解析、落到 SKU 画像、确定性兜底重算。"""

from app.agent.state import AgentState
from app.recalc import (
    apply_param_change,
    build_instruction,
    ensure_recomputed,
    parse_param_change,
    recompute,
)
from app.skills.extract_product_info import ExtractProductInfoSkill
from tests.helpers import DEFAULT_FILES, parse_all

PRODUCTS = ExtractProductInfoSkill().safe_run({"materials": parse_all(DEFAULT_FILES)["materials"]}).data["products"]


def _state_with_products(products=None) -> AgentState:
    return AgentState(
        session_id="sess_prev",
        artifacts={"extraction": {"products": products if products is not None else PRODUCTS}},
    )


def test_parse_absolute_param_change():
    change = parse_param_change("把退货率改成 12% 重新算", PRODUCTS)
    assert change is not None
    assert change.product_fields == {"return_rate": 0.12}
    assert change.targets == []
    assert "退货率 12%" in change.summary(len(PRODUCTS))


def test_parse_multiple_fields_and_channel():
    change = parse_param_change("售价降到 109，佣金按 20% 重算", PRODUCTS)
    assert change is not None
    assert change.product_fields["our_price"] == 109.0
    assert change.product_fields["commission_rate"] == 0.2

    channel = parse_param_change("如果走抖音直播、佣金 25%，重新测算", PRODUCTS)
    assert channel is not None
    assert channel.channel == "douyin_live"
    assert channel.product_fields["commission_rate"] == 0.25


def test_parse_targets_single_sku():
    change = parse_param_change("SKU-B 的退货率改成 15%", PRODUCTS)
    assert change is not None
    assert change.targets == ["SKU-B"]


def test_parse_ignores_conflict_question_and_unknown_channel():
    # 「成本到底是 56 还是 58」是口径追问，不是改参数
    assert parse_param_change("连衣裙成本到底是 56 还是 58？", PRODUCTS) is None
    # 未识别渠道只给告警，不触发重算
    assert parse_param_change("按平台A的扣点算一下", PRODUCTS) is None


def test_parse_relative_change():
    change = parse_param_change("成本降 10% 呢", PRODUCTS)
    assert change is not None
    assert change.product_fields["cost"] == ("relative", 0.9)
    updated, applied = apply_param_change(PRODUCTS, change)
    assert applied == [product["sku"] for product in PRODUCTS]
    for before, after in zip(PRODUCTS, updated):
        assert after["cost"] == round(before["cost"] * 0.9, 2)


def test_apply_only_touches_targets():
    change = parse_param_change("SKU-B 的退货率改成 15%", PRODUCTS)
    assert change is not None
    updated, applied = apply_param_change(PRODUCTS, change)
    assert applied == ["SKU-B"]
    by_sku = {product["sku"]: product for product in updated}
    assert by_sku["SKU-B"]["return_rate"] == 0.15
    assert by_sku["SKU-A"]["return_rate"] != 0.15


def test_instruction_forbids_asking_for_measured_data():
    change = parse_param_change("把退货率改成 12% 重新算", PRODUCTS)
    assert change is not None
    instruction = build_instruction("把退货率改成 12% 重新算", change, len(PRODUCTS))
    assert "假设值" in instruction
    assert "不要反问需要实测数据" in instruction


def test_ensure_recomputed_runs_fallback_when_agent_did_nothing():
    change = parse_param_change("把退货率改成 12% 重新算", PRODUCTS)
    assert change is not None
    updated, _ = apply_param_change(PRODUCTS, change)
    state = _state_with_products(updated)
    state.final_answer = "需要哪个 SKU 的实测退货率？"

    assert ensure_recomputed(state, change, updated) is True
    assert state.artifacts["report"]["conclusions"]
    assert "按假设值重算" in state.final_answer
    assert "实测" in state.final_answer
    rows = {row["sku"]: row for row in state.artifacts["finance"]["rows"]}
    assert rows["SKU-A"]["scenarios"][1]["return_rate"] == 0.12


def test_ensure_recomputed_keeps_agent_answer_when_numbers_match():
    change = parse_param_change("把退货率改成 12% 重新算", PRODUCTS)
    assert change is not None
    updated, _ = apply_param_change(PRODUCTS, change)
    state = _state_with_products(updated)
    recompute(state, updated)
    state.final_answer = "## 1. 结论先行\n- SKU-A 谨慎试销"

    assert ensure_recomputed(state, change, updated) is False
    assert state.final_answer.startswith("## 1. 结论先行")
    assert "按假设值重算" in state.final_answer


def test_recompute_writes_finance_risk_and_report():
    state = _state_with_products()
    results = recompute(state, PRODUCTS)
    assert all(result.ok for result in results.values())
    assert state.artifacts["finance"]["rows"]
    assert "report" in state.artifacts
    assert state.trace and state.trace[-1].type == "tool_end"
