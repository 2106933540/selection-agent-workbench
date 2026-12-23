"""Skill 2: assess_risk —— 选品风险识别（确定性规则引擎）。

覆盖五类风险：毛利空间、库存滞销、高退货率、价格战、供应商交期/合规。
阈值、等级、责任人、待办模板全部来自 rules/selection_rules.json，
LLM 只负责规划与解释，不参与风险判定，保证数字可复现、追问可溯源。
"""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app import industry
from app.schemas import FinanceRow, ProductProfile, RiskFinding, RiskLevel, SkillResult, TaskMode
from app.skills.base import Skill, validate_input

MISSING_COMPLIANCE = {"", "无", "none", "n/a", "-", "暂无"}
LEVEL_ORDER = {RiskLevel.HIGH: 0, RiskLevel.MEDIUM: 1, RiskLevel.LOW: 2}


class RiskInput(BaseModel):
    products: list[dict[str, Any]] | None = None
    finance: dict[str, Any] | None = None


class AssessRiskSkill(Skill):
    name = "assess_risk"
    description = (
        "对候选 SKU 执行选品风险规则：毛利空间不足、库存滞销、高退货率、"
        "价格战、供应商交期/合规风险，输出带等级、证据链、责任人与处置待办的风险清单。"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "products": {
                "type": "array",
                "description": "extract_product_info 输出的 SKU 画像；为空时读取上下文产物",
            },
            "finance": {
                "type": "object",
                "description": "finance_calc 输出；为空时读取上下文产物",
            },
        },
    }

    def run(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> SkillResult:
        inp, err = validate_input(RiskInput, params)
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

        finance_raw = inp.finance if inp.finance is not None else artifacts.get("finance", {})
        finance_rows = {
            row["sku"]: FinanceRow.model_validate(row)
            for row in (finance_raw.get("rows", []) if finance_raw else [])
        }

        rules = {rule["rule_id"]: rule for rule in json.loads(industry.selection_rules_path().read_text(encoding="utf-8"))["rules"]}
        findings: list[RiskFinding] = []
        for rule_id in ("S001", "S002", "S003", "S004", "S005"):
            rule = rules.get(rule_id)
            if not rule or not rule.get("enabled", True):
                continue
            checker = getattr(self, f"_check_{rule_id.lower()}")
            findings.extend(checker(rule, products, finance_rows))

        findings.sort(key=lambda item: LEVEL_ORDER[item.level])
        by_sku: dict[str, int] = {}
        for finding in findings:
            for sku in finding.ref_ids:
                by_sku[sku] = by_sku.get(sku, 0) + 1
        return SkillResult(
            ok=True,
            data={"findings": [f.model_dump() for f in findings], "total": len(findings), "by_sku": by_sku},
        )

    # ------------------------------------------------------------- S001 毛利
    def _check_s001(
        self, rule: dict[str, Any], products: list[ProductProfile], finance: dict[str, FinanceRow]
    ) -> list[RiskFinding]:
        threshold = rule["threshold"]
        findings: list[RiskFinding] = []
        for product in products:
            if not product.our_price or product.cost is None:
                continue
            gross = (product.our_price - product.cost) / product.our_price
            if gross >= threshold["target_gross_margin"]:
                continue
            level = RiskLevel.HIGH if gross < threshold["min_gross_margin"] else RiskLevel.MEDIUM
            target_cost = round(product.our_price * (1 - threshold["target_gross_margin"]), 0)
            findings.append(
                self._finding(
                    rule,
                    level=level,
                    sku=product.sku,
                    evidence=(
                        f"{product.sku}（{product.product_name}）毛利率 {gross:.1%}，"
                        f"低于目标 {threshold['target_gross_margin']:.0%}"
                        + (f"，已跌破红线 {threshold['min_gross_margin']:.0%}" if level == RiskLevel.HIGH else "")
                    ),
                    todo_title=rule["todo_template"].format(sku=product.sku, target_cost=target_cost),
                )
            )
        return findings

    # --------------------------------------------------------- S002 库存滞销
    def _check_s002(
        self, rule: dict[str, Any], products: list[ProductProfile], finance: dict[str, FinanceRow]
    ) -> list[RiskFinding]:
        threshold = rule["threshold"]
        findings: list[RiskFinding] = []
        for product in products:
            days = self._inventory_days(product, finance.get(product.sku))
            if days is None:
                continue
            if days <= threshold["medium_inventory_days"]:
                continue
            level = RiskLevel.HIGH if days > threshold["max_inventory_days"] else RiskLevel.MEDIUM
            suggest_units = min(product.moq or 100, max(50, int((product.monthly_sales or 100) * 1.5)))
            findings.append(
                self._finding(
                    rule,
                    level=level,
                    sku=product.sku,
                    evidence=(
                        f"{product.sku} 起订量 {product.moq} 件、月销预估 {product.monthly_sales} 件，"
                        f"库存周转约 {days:.0f} 天（红线 {threshold['max_inventory_days']} 天）"
                    ),
                    todo_title=rule["todo_template"].format(sku=product.sku, suggest_units=suggest_units),
                    priority=rule["priority"] if level == RiskLevel.HIGH else "P1",
                )
            )
        return findings

    # ------------------------------------------------------- S003 高退货率
    def _check_s003(
        self, rule: dict[str, Any], products: list[ProductProfile], finance: dict[str, FinanceRow]
    ) -> list[RiskFinding]:
        threshold = rule["threshold"]
        findings: list[RiskFinding] = []
        for product in products:
            rate = product.return_rate
            keyword_hit = len(product.negative_keywords) >= threshold["negative_keyword_min"]
            if rate is None and not keyword_hit:
                continue
            if rate is not None and rate < threshold["medium_return_rate"] and not keyword_hit:
                continue
            if rate is not None and rate >= threshold["high_return_rate"]:
                level = RiskLevel.HIGH
            else:
                level = RiskLevel.MEDIUM
            reasons = "、".join(product.return_reasons[:3]) or "无结构化退货原因"
            keywords = "、".join(product.negative_keywords[:4]) or "无"
            rate_text = f"{rate:.1%}" if rate is not None else "未提供"
            findings.append(
                self._finding(
                    rule,
                    level=level,
                    sku=product.sku,
                    evidence=(
                        f"{product.sku} 退货率 {rate_text}（高风险线 {threshold['high_return_rate']:.0%}），"
                        f"主要退货原因：{reasons}；差评关键词：{keywords}"
                    ),
                    todo_title=rule["todo_template"].format(sku=product.sku),
                )
            )
        return findings

    # --------------------------------------------------------- S004 价格战
    def _check_s004(
        self, rule: dict[str, Any], products: list[ProductProfile], finance: dict[str, FinanceRow]
    ) -> list[RiskFinding]:
        threshold = rule["threshold"]
        findings: list[RiskFinding] = []
        for product in products:
            if product.cost is None or not product.competitor_prices:
                continue
            competitor_min = min(product.competitor_prices)
            median = product.competitor_median or min(product.competitor_prices)
            level: RiskLevel | None = None
            if competitor_min < product.cost * threshold["competitor_undercut_cost_ratio"]:
                level = RiskLevel.HIGH
            elif product.our_price and product.our_price > median * threshold["price_over_median_ratio"]:
                level = RiskLevel.MEDIUM
            if level is None:
                continue
            findings.append(
                self._finding(
                    rule,
                    level=level,
                    sku=product.sku,
                    evidence=(
                        f"{product.sku} 竞品最低价 {competitor_min:.0f} 元、中位价 {median:.0f} 元；"
                        f"我方成本 {product.cost:.0f} 元、定价 {product.our_price:.0f} 元，存在被低价挤压风险"
                    ),
                    todo_title=rule["todo_template"].format(
                        sku=product.sku, category=product.category or "该品类"
                    ),
                )
            )
        return findings

    # --------------------------------------------------- S005 交期/合规
    def _check_s005(
        self, rule: dict[str, Any], products: list[ProductProfile], finance: dict[str, FinanceRow]
    ) -> list[RiskFinding]:
        threshold = rule["threshold"]
        findings: list[RiskFinding] = []
        for product in products:
            level: RiskLevel | None = None
            evidence: list[str] = []
            lead = product.lead_time_days
            if lead is not None:
                if lead > threshold["max_lead_days"]:
                    level = RiskLevel.HIGH
                    evidence.append(f"交期 {lead} 天，超过 {threshold['max_lead_days']} 天红线")
                elif lead > threshold["medium_lead_days"]:
                    level = RiskLevel.MEDIUM
                    evidence.append(f"交期 {lead} 天，接近 {threshold['max_lead_days']} 天红线")
            labels = industry.current_pack_labels()
            if (product.size_chart is False) and threshold.get("require_size_chart"):
                level = RiskLevel.HIGH
                evidence.append(f"供应商未提供{threshold.get('size_spec_label') or labels.get('size_spec', '规格表')}")
            if (product.compliance_report or "").strip().lower() in MISSING_COMPLIANCE:
                level = RiskLevel.HIGH
                evidence.append(f"未提供{threshold.get('compliance_label') or labels.get('compliance', '合规检测报告')}")
            if level is None:
                continue
            findings.append(
                self._finding(
                    rule,
                    level=level,
                    sku=product.sku,
                    evidence=f"{product.sku} " + "；".join(evidence),
                    todo_title=rule["todo_template"].format(sku=product.sku),
                    priority=rule["priority"] if level == RiskLevel.HIGH else "P1",
                )
            )
        return findings

    # ------------------------------------------------------------- helpers
    @staticmethod
    def _inventory_days(product: ProductProfile, row: FinanceRow | None) -> float | None:
        if row and row.inventory_days is not None:
            return row.inventory_days
        if product.moq and product.monthly_sales:
            return round(product.moq / product.monthly_sales * 30, 1)
        return None

    @staticmethod
    def _finding(
        rule: dict[str, Any],
        level: RiskLevel,
        sku: str,
        evidence: str,
        todo_title: str,
        priority: str | None = None,
    ) -> RiskFinding:
        return RiskFinding(
            rule_id=rule["rule_id"],
            rule_name=rule["rule_name"],
            level=level,
            evidence=evidence,
            ref_ids=[sku],
            suggestion=rule["suggestion"],
            mode=TaskMode(rule["mode"]),
            todo_title=todo_title,
            owner=rule.get("owner", "商品运营"),
            priority=priority or rule.get("priority", "P1"),
            due_days=int(rule.get("due_days", 3)),
        )
