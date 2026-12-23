"""Skill 3: finance_calc —— 选品财务测算。

确定性公式，保证数字可复现：
- 毛利额/毛利率 = 售价 - 成本；
- 单件期望净利 = 售价×(1-退货率) - 成本×(1-退货率) - 平台佣金 - 履约成本 - 退货处理成本；
- 盈亏平衡件数 = 上市固定投入 / 单件净利；
- 月 ROI = 月利润 / 上市固定投入；
- 库存周转天数 = 起订量 / 月销 × 30；
- 结论按毛利率、净利率、库存周转、回本周期四道阈值给出。
"""

from __future__ import annotations

import math
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app.scenario import load_channel_benchmarks, load_scenario
from app.schemas import FinanceResult, FinanceRow, ProductProfile, ScenarioResult, SkillResult, Verdict
from app.skills.base import Skill, validate_input

SCENARIO_ORDER = ("conservative", "neutral", "optimistic")
SCENARIO_LABEL = {"conservative": "保守", "neutral": "中性", "optimistic": "乐观"}


class FinanceInput(BaseModel):
    products: list[dict[str, Any]] | None = None
    assumptions: dict[str, float] | None = None


class FinanceCalcSkill(Skill):
    name = "finance_calc"
    description = (
        "对每个候选 SKU 做财务测算：毛利率、单件期望净利、月 ROI、盈亏平衡件数、"
        "回本周期、库存周转天数，并给出建议主推/谨慎试销/暂缓结论与原因。"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "products": {
                "type": "array",
                "description": "extract_product_info 输出的 SKU 画像列表；为空时读取上下文产物",
            },
            "assumptions": {
                "type": "object",
                "description": "可选，覆盖平台佣金、履约成本等财务假设",
            },
        },
    }

    def run(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> SkillResult:
        inp, err = validate_input(FinanceInput, params)
        if err:
            return err
        assert inp is not None

        artifacts = (context or {}).get("artifacts", {})
        raw_products = inp.products
        if raw_products is None:
            raw_products = artifacts.get("extraction", {}).get("products", [])
        if not raw_products:
            return SkillResult(
                ok=False,
                error="缺少 SKU 画像，请先调用 extract_product_info",
                error_type="dependency_missing",
            )
        try:
            products = [ProductProfile.model_validate(item) for item in raw_products]
        except ValidationError as exc:
            return SkillResult(
                ok=False,
                error=f"SKU 画像校验失败：{exc.errors(include_url=False)}",
                error_type="validation_error",
            )

        scenario_finance = load_scenario().finance.model_dump()
        assumptions = {**scenario_finance, **(inp.assumptions or {})}
        overridden = set(inp.assumptions or {})

        rows = [self._calc(product, assumptions, overridden) for product in products]
        summary = {
            "sku_count": len(rows),
            "recommended": sum(1 for r in rows if r.verdict == Verdict.RECOMMEND),
            "trial": sum(1 for r in rows if r.verdict == Verdict.TRIAL),
            "rejected": sum(1 for r in rows if r.verdict == Verdict.REJECT),
            "pending": sum(1 for r in rows if r.verdict == Verdict.PENDING),
            "avg_gross_margin": round(
                sum(r.gross_margin_rate or 0 for r in rows) / max(len(rows), 1), 4
            ),
            "total_monthly_profit": round(sum(r.monthly_profit or 0 for r in rows), 2),
        }
        gaps = [
            f"{row.sku} 缺少{'成本' if row.cost is None else '售价'}，无法完成财务测算"
            for row in rows
            if row.verdict == Verdict.PENDING
        ]
        result = FinanceResult(
            rows=rows,
            summary=summary,
            assumptions={k: float(v) for k, v in assumptions.items()},
            gaps=gaps,
        )
        return SkillResult(ok=True, data=result.model_dump())

    def _calc(
        self,
        product: ProductProfile,
        assumptions: dict[str, float],
        overridden: set[str] | None = None,
    ) -> FinanceRow:
        price, cost = product.our_price, product.cost
        if price is None or cost is None:
            missing = "售价" if price is None else "成本"
            return FinanceRow(
                sku=product.sku,
                product_name=product.product_name,
                price=price,
                cost=cost,
                monthly_sales=product.monthly_sales,
                verdict=Verdict.PENDING,
                reason=f"缺少{missing}数据，需补充后再测算",
            )

        base = self._base_params(product, assumptions, overridden or set())
        fixed_cost = float(assumptions["fixed_launch_cost"])
        fulfillment = float(assumptions["fulfillment_cost"])
        return_handling_cost = float(assumptions["return_handling_cost"])

        neutral = self._compute(
            price=price,
            cost=cost,
            return_rate=base["return_rate"],
            monthly_sales=base["monthly_sales"],
            fee_rate=base["fee_rate"],
            commission_rate=base["commission_rate"],
            fulfillment=fulfillment,
            return_handling_cost=return_handling_cost,
            fixed_cost=fixed_cost,
        )
        inventory_days = (
            round(product.moq / base["monthly_sales"] * 30, 1)
            if product.moq and base["monthly_sales"]
            else None
        )

        verdict, reason = self._verdict(
            gross_rate=neutral["gross_rate"],
            net=neutral["net"],
            net_rate=neutral["net_rate"],
            inventory_days=inventory_days,
            payback_months=neutral["payback_months"],
            assumptions=assumptions,
        )
        return FinanceRow(
            sku=product.sku,
            product_name=product.product_name,
            price=round(price, 2),
            cost=round(cost, 2),
            gross_margin=round(price - cost, 2),
            gross_margin_rate=round(neutral["gross_rate"], 4),
            net_margin_per_unit=round(neutral["net"], 2),
            net_margin_rate=round(neutral["net_rate"], 4),
            monthly_sales=base["monthly_sales"],
            monthly_profit=round(neutral["monthly_profit"], 2),
            monthly_roi=neutral["monthly_roi"],
            breakeven_units=neutral["breakeven_units"],
            payback_months=neutral["payback_months"],
            inventory_days=inventory_days,
            verdict=verdict,
            reason=reason,
            scenarios=self._scenarios(
                price=price,
                cost=cost,
                base=base,
                assumptions=assumptions,
                fulfillment=fulfillment,
                return_handling_cost=return_handling_cost,
                fixed_cost=fixed_cost,
            ),
        )

    @staticmethod
    def _base_params(
        product: ProductProfile, assumptions: dict[str, float], overridden: set[str]
    ) -> dict[str, float]:
        """确定中性档参数：资料有值用资料，没有就按渠道基准，再没有用全局默认。

        渠道必须精确匹配：未识别的渠道名（如「平台A」）不能静默套用默认渠道的佣金与退货率，
        否则算出来的净利看似有依据、实则失真。显式传入的 assumptions 优先级最高。
        """
        benchmarks = load_channel_benchmarks()
        channel = benchmarks.get(product.channel) if product.channel else None

        if product.return_rate is not None:
            return_rate = product.return_rate
        elif channel is not None:
            return_rate = channel.return_rate_assumption
        else:
            return_rate = float(assumptions["default_return_rate"])

        monthly_sales = product.monthly_sales or int(assumptions["default_monthly_sales"])

        if product.commission_rate is not None:
            commission_rate = product.commission_rate
        elif channel is not None:
            commission_rate = channel.commission_rate
        else:
            commission_rate = float(assumptions.get("default_commission_rate", 0.0))

        if "platform_fee_rate" in overridden:
            fee_rate = float(assumptions["platform_fee_rate"])
        elif channel is not None:
            fee_rate = channel.platform_fee_rate
        else:
            fee_rate = float(assumptions["platform_fee_rate"])

        return {
            "return_rate": float(return_rate),
            "monthly_sales": int(monthly_sales),
            "fee_rate": float(fee_rate),
            "commission_rate": float(commission_rate),
        }

    @staticmethod
    def _compute(
        *,
        price: float,
        cost: float,
        return_rate: float,
        monthly_sales: int,
        fee_rate: float,
        commission_rate: float,
        fulfillment: float,
        return_handling_cost: float,
        fixed_cost: float,
    ) -> dict[str, Any]:
        keep = 1 - return_rate
        revenue = price * keep
        cogs = cost * keep
        platform_fee = revenue * fee_rate
        commission = revenue * commission_rate
        net = revenue - cogs - platform_fee - commission - fulfillment - return_rate * return_handling_cost

        gross_rate = (price - cost) / price if price else 0.0
        net_rate = net / price if price else 0.0
        monthly_profit = net * monthly_sales
        return {
            "gross_rate": gross_rate,
            "net": net,
            "net_rate": net_rate,
            "monthly_profit": monthly_profit,
            "monthly_roi": round(monthly_profit / fixed_cost, 4) if fixed_cost > 0 else None,
            "breakeven_units": math.ceil(fixed_cost / net) if net > 0 else None,
            "payback_months": round(fixed_cost / monthly_profit, 2) if monthly_profit > 0 else None,
        }

    def _scenarios(
        self,
        *,
        price: float,
        cost: float,
        base: dict[str, float],
        assumptions: dict[str, float],
        fulfillment: float,
        return_handling_cost: float,
        fixed_cost: float,
    ) -> list[ScenarioResult]:
        """保守 / 中性 / 乐观三档：只动退货率、月销与佣金，其余口径不变。"""
        multipliers = load_scenario().scenarios
        max_return_rate = float(assumptions.get("max_return_rate", 0.9))
        results: list[ScenarioResult] = []
        for name in SCENARIO_ORDER:
            spec = multipliers.get(name)
            if spec is None:
                continue
            return_rate = min(max(base["return_rate"] * spec.return_rate_multiplier, 0.0), max_return_rate)
            monthly_sales = max(int(round(base["monthly_sales"] * spec.sales_multiplier)), 1)
            commission_rate = min(max(base["commission_rate"] + spec.commission_delta, 0.0), 1.0)
            computed = self._compute(
                price=price,
                cost=cost,
                return_rate=return_rate,
                monthly_sales=monthly_sales,
                fee_rate=base["fee_rate"],
                commission_rate=commission_rate,
                fulfillment=fulfillment,
                return_handling_cost=return_handling_cost,
                fixed_cost=fixed_cost,
            )
            results.append(
                ScenarioResult(
                    name=name,
                    label=SCENARIO_LABEL[name],
                    return_rate=round(return_rate, 4),
                    monthly_sales=monthly_sales,
                    commission_rate=round(commission_rate, 4),
                    net_margin_per_unit=round(computed["net"], 2),
                    net_margin_rate=round(computed["net_rate"], 4),
                    monthly_profit=round(computed["monthly_profit"], 2),
                    breakeven_units=computed["breakeven_units"],
                    payback_months=computed["payback_months"],
                )
            )
        return results

    @staticmethod
    def _verdict(
        gross_rate: float,
        net: float,
        net_rate: float,
        inventory_days: float | None,
        payback_months: float | None,
        assumptions: dict[str, float],
    ) -> tuple[Verdict, str]:
        if gross_rate < float(assumptions["min_gross_margin"]):
            return Verdict.REJECT, f"毛利率 {gross_rate:.1%} 低于红线 {assumptions['min_gross_margin']:.0%}"
        if net <= 0:
            return Verdict.REJECT, "扣除平台佣金、履约与退货成本后单件净利为负"
        if gross_rate < float(assumptions["target_gross_margin"]):
            return Verdict.TRIAL, f"毛利率 {gross_rate:.1%} 未达目标 {assumptions['target_gross_margin']:.0%}"
        if net_rate < float(assumptions["target_net_margin"]):
            return Verdict.TRIAL, f"净利率 {net_rate:.1%} 未达目标 {assumptions['target_net_margin']:.0%}"
        if inventory_days is not None and inventory_days > float(assumptions["max_inventory_days"]):
            return Verdict.TRIAL, f"库存周转 {inventory_days:.0f} 天，超过 {assumptions['max_inventory_days']:.0f} 天"
        if payback_months is not None and payback_months > 2:
            return Verdict.TRIAL, f"上市投入回本需 {payback_months:.1f} 个月，回款偏慢"
        return Verdict.RECOMMEND, (
            f"毛利率 {gross_rate:.1%}、净利率 {net_rate:.1%}、"
            f"库存 {inventory_days or 0:.0f} 天，达到主推标准"
        )
