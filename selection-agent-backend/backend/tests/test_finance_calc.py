"""财务测算：毛利、净利、盈亏平衡、库存周转与四档结论。"""

from app.skills.finance_calc import FinanceCalcSkill
from app.skills.extract_product_info import ExtractProductInfoSkill
from tests.helpers import DEFAULT_FILES, parse_all

skill = FinanceCalcSkill()


def _products():
    parsed = parse_all(DEFAULT_FILES)
    return ExtractProductInfoSkill().safe_run({"materials": parsed["materials"]}).data["products"]


def _calc(products=None, assumptions=None):
    return skill.safe_run({"products": products if products is not None else _products(), "assumptions": assumptions})


def test_finance_rows_and_verdicts():
    result = _calc()
    assert result.ok
    rows = {row["sku"]: row for row in result.data["rows"]}
    assert rows["SKU-D"]["verdict"] == "reject"
    assert rows["SKU-A"]["verdict"] == "recommend"
    assert rows["SKU-E"]["verdict"] == "recommend"
    assert rows["SKU-B"]["inventory_days"] == 125


def test_finance_breakeven_and_net_margin_are_positive():
    result = _calc()
    rows = {row["sku"]: row for row in result.data["rows"]}
    assert rows["SKU-E"]["breakeven_units"] > 0
    assert rows["SKU-E"]["net_margin_per_unit"] > 0
    assert rows["SKU-E"]["monthly_roi"] > 0
    assert rows["SKU-E"]["payback_months"] > 0
    assert rows["SKU-D"]["gross_margin_rate"] < 0.30


def test_finance_pending_when_cost_missing():
    products = _products()
    products[0]["cost"] = None
    result = _calc(products)
    assert result.ok
    row = next(row for row in result.data["rows"] if row["sku"] == products[0]["sku"])
    assert row["verdict"] == "pending"
    assert "成本" in row["reason"]


def test_finance_assumptions_can_be_overridden():
    result = _calc(assumptions={"target_gross_margin": 0.8, "min_gross_margin": 0.6})
    assert result.ok
    assert all(row["verdict"] == "reject" for row in result.data["rows"])


def test_finance_without_products_returns_dependency_error():
    result = skill.safe_run({"products": []})
    assert not result.ok
    assert result.error_type == "dependency_missing"


def test_three_scenarios_ordered_and_neutral_matches_main_row():
    result = _calc()
    assert result.ok
    for row in result.data["rows"]:
        scenarios = row["scenarios"]
        if row["verdict"] == "pending":
            assert scenarios == []
            continue
        assert [s["name"] for s in scenarios] == ["conservative", "neutral", "optimistic"]
        neutral = next(s for s in scenarios if s["name"] == "neutral")
        # 中性档必须与主字段同源同值，否则报告里会出现两套数字
        assert neutral["net_margin_per_unit"] == row["net_margin_per_unit"]
        assert neutral["net_margin_rate"] == row["net_margin_rate"]
        assert neutral["monthly_profit"] == row["monthly_profit"]
        # 保守档一定不比中性档赚得多
        conservative = next(s for s in scenarios if s["name"] == "conservative")
        assert conservative["net_margin_per_unit"] <= neutral["net_margin_per_unit"]


def test_channel_benchmark_changes_commission_and_return_rate():
    from app.schemas import ProductProfile

    product = ProductProfile(
        sku="S-CH-01",
        product_name="测试款",
        category="连衣裙",
        our_price=129,
        cost=56,
        moq=300,
        monthly_sales=200,
    )
    baseline = skill.safe_run({"products": [product.model_dump()]}).data["rows"][0]
    live = skill.safe_run({"products": [{**product.model_dump(), "channel": "douyin_live"}]}).data["rows"][0]

    # 抖音直播的佣金与退货率假设都高于默认口径，净利必须更低
    assert live["net_margin_per_unit"] < baseline["net_margin_per_unit"]
    neutral = next(s for s in live["scenarios"] if s["name"] == "neutral")
    assert neutral["commission_rate"] == 0.2
    assert neutral["return_rate"] == 0.35


def test_explicit_assumptions_override_channel_benchmark():
    from app.schemas import ProductProfile

    product = ProductProfile(
        sku="S-CH-02", our_price=129, cost=56, moq=300, monthly_sales=200, channel="douyin_live"
    )
    result = skill.safe_run(
        {"products": [product.model_dump()], "assumptions": {"platform_fee_rate": 0.01}}
    )
    assert result.ok
    # 显式传入的扣点优先于渠道基准，不能被渠道覆盖掉
    assert result.data["assumptions"]["platform_fee_rate"] == 0.01
