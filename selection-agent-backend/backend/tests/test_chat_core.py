"""chat 链路核心逻辑单测：口语归一化、意图、财务、规则检索、thread 记忆。"""

from __future__ import annotations

from app.agent.state import AgentState
from app.chat.knowledge import search_policy
from app.chat.memory import ThreadMemory, ThreadStore
from app.chat.nodes import (
    build_agent_suggestions,
    build_slot_suggestions,
    calc_finance,
    detect_intent,
    detect_multi_sku,
    fork_state_for_recalc,
    normalize_slots,
)

EXAMPLE = "姐妹帮我瞅瞅这个针织开衫能不能上，卖89，成本41，评论区都说起球，退货5%左右，能赚钱不？"


def test_normalize_slots_extracts_all_key_slots():
    slots = normalize_slots(EXAMPLE)

    assert slots.category == "针织开衫"
    assert slots.price == 89.0
    assert slots.cost == 41.0
    assert slots.return_rate == 5.0
    assert slots.bad_keywords == ["起球"]
    assert slots.missing() == []
    assert slots.evidence["price"] == "卖89"
    assert slots.evidence["cost"] == "成本41"
    assert slots.evidence["return_rate"] == "退货5%"


def test_normalize_slots_supports_param_change_and_invalid_values():
    followup = normalize_slots("如果成本降到45呢")
    assert followup.cost == 45.0
    assert followup.price is None
    assert set(followup.missing()) == {"品类", "售价", "退货率"}

    invalid = normalize_slots("开衫卖0，成本-3，退货120%")
    assert invalid.price is None
    assert invalid.cost is None
    assert invalid.return_rate is None


def test_detect_intent_three_routes():
    assert detect_intent(EXAMPLE, "") == "selection_analysis"
    assert detect_intent("如果成本降到45呢", "") == "followup_param_change"
    assert detect_intent("帮我看看这批资料", "") == "provide_material"
    assert detect_intent("帮我看看这批资料", "连衣裙 卖159 成本62") == "provide_material"


def test_normalize_slots_picks_category_by_position_not_alias_order():
    # 别名表第一项是针织开衫，但正文里先出现的是连衣裙：必须按位置取
    slots = normalize_slots("连衣裙卖159成本62，另外还有一件开衫")
    assert slots.category == "连衣裙"


def test_detect_multi_sku_flags_multi_product_material():
    single = detect_multi_sku("针织开衫 售价89 成本41 退货率5%")
    assert single["is_multi_sku"] is False

    multi = detect_multi_sku("S-DRESS-01 连衣裙 卖129\nS-JEANS-01 牛仔裤 卖119\nS-CARDIGAN-01 开衫 卖89.9")
    assert multi["is_multi_sku"] is True
    assert len(multi["sku_codes"]) == 3

    cards = detect_multi_sku("商品卡1：连衣裙 售价129\n商品卡2：牛仔裤 售价119")
    assert cards["is_multi_sku"] is True

    assert detect_multi_sku("")["is_multi_sku"] is False


def test_calc_finance_matches_expected_numbers():
    finance = calc_finance(normalize_slots(EXAMPLE))

    assert finance.gross_margin_rate == 0.5393
    assert finance.net_profit_per_unit == 30.8
    assert finance.net_margin_rate == 0.3461
    assert finance.break_even_units == 260


def test_search_policy_returns_scored_hits():
    hits = search_policy("针织开衫 退货率 毛利 成本 起球", top_k=3)

    assert len(hits) == 3
    assert all({"source", "snippet", "score"} <= set(hit) for hit in hits)
    assert all(0 < hit["score"] <= 0.98 for hit in hits)
    scores = [hit["score"] for hit in hits]
    assert scores == sorted(scores, reverse=True)
    assert any(hit["source"] == "女装选品红线" for hit in hits)


def test_thread_store_roundtrip_and_sanitize(tmp_path):
    store = ThreadStore(root=tmp_path / "threads")
    memory = ThreadMemory(
        thread_id="thread_unit_01",
        slots={"category": "针织开衫", "price": 89.0, "cost": 45.0, "return_rate": 5.0},
        messages=[{"role": "user", "content": "如果成本降到45呢"}],
    )
    store.save(memory)

    loaded = store.load("thread_unit_01")
    assert loaded is not None
    assert loaded.slots["cost"] == 45.0
    assert loaded.messages[-1]["role"] == "user"

    # 非法字符被清洗，不会写出目录外文件
    tricky = ThreadMemory(thread_id="../evil id", slots={}, messages=[])
    store.save(tricky)
    assert store.load("../evil id") is not None
    assert not (tmp_path / "evil id.json").exists()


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
    # 成本建议按毛利率最低的 SKU 给，且数值来自报告里的真实成本
    assert "如果把 S-DRESS-01 的成本降到 50 呢？" in items
    assert any("GB18401" in item for item in items)
    assert any("S-DRESS-01 和 S-JEANS-01" in item for item in items)
    assert len(items) <= 4


def test_agent_suggestions_empty_without_report():
    assert build_agent_suggestions({}) == []


def test_slot_suggestions_use_current_numbers():
    slots = normalize_slots(EXAMPLE)
    finance = calc_finance(slots)

    items = build_slot_suggestions(slots, finance, [])

    assert "如果成本降到 37 呢" in items
    assert "如果售价提到 98 呢" in items
    assert len(items) <= 4


def test_fork_state_for_recalc_keeps_previous_report_on_disk():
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

    # 新会话：换 session_id、记下父会话、轨迹与结论清空
    assert forked.session_id != previous.session_id
    assert forked.parent_session_id == "sess_prev"
    assert forked.trace == []
    assert forked.final_answer == ""
    assert forked.status == "running"
    # 要重算的三项必须清掉，否则模型会直接复述上一轮数字
    for key in ("finance", "findings", "report"):
        assert key not in forked.artifacts
    # 资料与画像必须保留，避免重新解析资料
    assert forked.artifacts["materials"] == {"skus": 3}
    assert forked.artifacts["extraction"] == {"skus": []}
    assert forked.raw_text == "资料正文"
    assert forked.file_names == ["价格表.csv"]
    assert forked.data_source == "mixed"
    assert forked.db_datasets == ["price_list"]
    assert forked.messages == [{"role": "user", "content": "帮我看看"}]
    # 深拷贝：改派生会话不能污染上一轮（上一轮报告要留作对比）
    forked.artifacts["materials"] = {"skus": 99}
    forked.messages.append({"role": "assistant", "content": "新结论"})
    assert previous.artifacts["materials"] == {"skus": 3}
    assert previous.artifacts["report"] == {"conclusions": [{"sku": "S-JEANS-01"}]}
    assert previous.final_answer == "上一轮结论"
    assert len(previous.messages) == 1
