"""Skill: build_report —— 汇总中间产物，一次同源生成结构化选品报告与待办。

报告固定包含：市场趋势、竞品对比、财务测算、选品结论、风险等级，
并附风险清单、待办清单、待补充清单与数据缺口说明。
待办从风险规则 + 选品结论 + 数据缺口三路生成，标注 auto/assist/review 边界。
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app import industry
from app.config import settings
from app.scenario import load_channel_benchmarks, load_scenario
from app.schemas import (
    FinanceRow,
    ProductProfile,
    Report,
    RiskFinding,
    RiskLevel,
    SkillResult,
    TaskMode,
    TodoItem,
    Verdict,
)
from app.skills.base import Skill, validate_input

VERDICT_LABEL = {
    Verdict.RECOMMEND.value: "建议主推",
    Verdict.TRIAL.value: "谨慎试销",
    Verdict.REJECT.value: "暂缓/放弃",
    Verdict.PENDING.value: "待补充资料",
}
LEVEL_LABEL = {RiskLevel.HIGH.value: "高", RiskLevel.MEDIUM.value: "中", RiskLevel.LOW.value: "低"}
PRIORITY_RANK = {"P0": 0, "P1": 1, "P2": 2}
BENCHMARK_BASIS = "经验基准·待校准"


class ReportInput(BaseModel):
    extraction: dict[str, Any] | None = None
    finance: dict[str, Any] | None = None
    findings: list[dict[str, Any]] | None = None
    knowledge_hits: list[dict[str, Any]] | None = None
    parse_summary: dict[str, Any] | None = None
    escalate_reason: str = ""


class BuildReportSkill(Skill):
    name = "build_report"
    description = (
        "根据 SKU 画像、财务测算、风险清单、知识库依据和数据缺口，生成包含"
        "市场趋势、竞品对比、财务测算、选品结论、风险等级的结构化报告，"
        "并输出责任到人的待办清单与待补充清单。"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "extraction": {"type": "object", "description": "extract_product_info 输出"},
            "finance": {"type": "object", "description": "finance_calc 输出"},
            "findings": {"type": "array", "description": "assess_risk 输出的风险清单"},
            "knowledge_hits": {"type": "array", "description": "search_knowledge 召回的知识片段"},
            "parse_summary": {"type": "object", "description": "解析阶段汇总与脏数据情况"},
            "escalate_reason": {"type": "string", "description": "连续失败或熔断时转人工复核的原因"},
        },
    }

    def run(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> SkillResult:
        inp, err = validate_input(ReportInput, params)
        if err:
            return err
        assert inp is not None
        artifacts = (context or {}).get("artifacts", {})

        extraction = inp.extraction if inp.extraction is not None else artifacts.get("extraction", {})
        finance_raw = inp.finance if inp.finance is not None else artifacts.get("finance", {})
        findings_raw = inp.findings if inp.findings is not None else artifacts.get("findings", [])
        knowledge_hits = (
            inp.knowledge_hits if inp.knowledge_hits is not None else artifacts.get("knowledge_hits", [])
        )
        parse_summary = inp.parse_summary if inp.parse_summary is not None else artifacts.get("parse_summary", {})

        try:
            products = [ProductProfile.model_validate(item) for item in extraction.get("products", [])]
            finance_rows = [FinanceRow.model_validate(item) for item in finance_raw.get("rows", [])]
            findings = [RiskFinding.model_validate(item) for item in findings_raw]
        except ValidationError as exc:
            return SkillResult(
                ok=False,
                error=f"报告入参结构校验失败：{exc.errors(include_url=False)}",
                error_type="validation_error",
            )

        finance_by_sku = {row.sku: row for row in finance_rows}
        risk_by_sku = self._risk_by_sku(findings)
        sku_risk_level = {sku: self._max_level(items) for sku, items in risk_by_sku.items()}

        conclusions = self._conclusions(products, finance_by_sku, risk_by_sku)
        overall_risk = self._overall_risk(conclusions)
        market_trend = self._market_trend(products, extraction, knowledge_hits)
        comparison = self._competitor_comparison(products)
        channel_fit = self._channel_fit(products)
        todos = self._todos(findings, products, conclusions, extraction, inp.escalate_reason)
        gaps = self._gaps(parse_summary, extraction, finance_raw, inp.escalate_reason)
        supplements = self._supplements(gaps)
        metrics = self._metrics(products, conclusions, findings, finance_rows, overall_risk, gaps, todos)

        report = Report(
            title=f"{industry.current_pack().get('name', '电商')}选品分析报告",
            generated_at=settings.clock.strftime("%Y-%m-%d %H:%M"),
            metrics=metrics,
            market_trend=market_trend,
            competitor_comparison=comparison,
            finance_rows=[row.model_dump() for row in finance_rows],
            conclusions=conclusions,
            risk_level=overall_risk,
            findings=findings,
            todos=todos,
            data_gaps=gaps,
            supplement_checklist=supplements,
            channel_fit=channel_fit,
            report_md="",
        )
        report.report_md = self._render_markdown(report)
        return SkillResult(ok=True, data=report.model_dump())

    # ------------------------------------------------------------ conclusions
    def _conclusions(
        self,
        products: list[ProductProfile],
        finance: dict[str, FinanceRow],
        risk_by_sku: dict[str, list[RiskFinding]],
    ) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for product in products:
            finance_row = finance.get(product.sku)
            risks = risk_by_sku.get(product.sku, [])
            high = sum(1 for item in risks if item.level == RiskLevel.HIGH)
            medium = sum(1 for item in risks if item.level == RiskLevel.MEDIUM)

            if finance_row is None or finance_row.verdict == Verdict.PENDING:
                verdict = Verdict.PENDING
                reason = finance_row.reason if finance_row else "缺少财务测算数据，需先补齐成本与售价"
            elif finance_row.verdict == Verdict.REJECT:
                verdict = Verdict.REJECT
                reason = finance_row.reason
            elif high >= 2:
                verdict = Verdict.REJECT
                reason = f"存在 {high} 项高风险（{self._risk_names(risks, RiskLevel.HIGH)}），暂缓上架"
            elif high == 1:
                verdict = Verdict.TRIAL
                reason = f"存在高风险：{self._risk_names(risks, RiskLevel.HIGH)}，整改后再试销"
            else:
                verdict = finance_row.verdict
                reason = finance_row.reason
                if medium:
                    reason += f"；需关注：{self._risk_names(risks, RiskLevel.MEDIUM)}"

            rows.append(
                {
                    "sku": product.sku,
                    "product_name": product.product_name,
                    "category": product.category,
                    "verdict": verdict.value,
                    "verdict_label": VERDICT_LABEL[verdict.value],
                    "risk_level": self._max_level(risks).value if risks else RiskLevel.LOW.value,
                    "high_risk_count": high,
                    "medium_risk_count": medium,
                    "gross_margin_rate": finance_row.gross_margin_rate if finance_row else None,
                    "inventory_days": finance_row.inventory_days if finance_row else None,
                    "reason": reason,
                    # 选品方案维度：缺失时留空并进 data_gaps，不在这里编造
                    "channel": product.channel,
                    "channel_label": self._channel_label(product.channel),
                    "target_audience": product.target_audience,
                    "sku_width": self._sku_width(product),
                    "competition_score": product.competition_score,
                    "competition_level": product.competition_level,
                    "role": self._sku_role(product, finance_row),
                    "scenarios": [item.model_dump() for item in finance_row.scenarios] if finance_row else [],
                }
            )
        return rows

    @staticmethod
    def _channel_label(channel: str) -> str:
        if not channel:
            return ""
        benchmark = load_channel_benchmarks().get(channel)
        # 未识别渠道原样保留并标注，不能显示成默认渠道名
        return benchmark.label if benchmark else f"{channel}（未识别渠道）"

    @staticmethod
    def _sku_width(product: ProductProfile) -> str:
        if product.colors is None or product.sizes is None:
            return ""
        return f"{product.colors}色×{product.sizes}码"

    @staticmethod
    def _sku_role(product: ProductProfile, finance_row: FinanceRow | None) -> str:
        """SKU 角色按价格位置与毛利率确定性判定，不交给 LLM 主观分配。

        引流款：定价不高于竞品中位 90%，且毛利率不破红线；
        形象款：定价不低于竞品中位 110%，且毛利率达目标；
        利润款：毛利率达目标；
        其余标待定，避免把不达标的款硬塞进组合。
        """
        if finance_row is None or finance_row.gross_margin_rate is None or product.our_price is None:
            return "待定"
        finance = load_scenario().finance
        gross = finance_row.gross_margin_rate
        median = product.competitor_median
        if median:
            if product.our_price <= median * 0.9 and gross >= finance.min_gross_margin:
                return "引流款"
            if product.our_price >= median * 1.1 and gross >= finance.target_gross_margin:
                return "形象款"
        if gross >= finance.target_gross_margin:
            return "利润款"
        return "待定"

    def _channel_fit(self, products: list[ProductProfile]) -> list[dict[str, Any]]:
        """渠道适配：按 SKU 实际渠道给基准。

        未指定或未识别的渠道一律退回默认渠道基准，并明确标注是「参考」而非「匹配」，
        避免把「平台A」这类未识别渠道说成天猫价格带。
        """
        benchmarks = load_channel_benchmarks()
        grouped: dict[str, list[ProductProfile]] = {}
        for product in products:
            grouped.setdefault(product.channel or "", []).append(product)

        rows: list[dict[str, Any]] = []
        for channel_key, items in grouped.items():
            matched = benchmarks.get(channel_key) if channel_key else None
            benchmark = matched or benchmarks.get(benchmarks.default_channel)
            if benchmark is None:
                continue
            if not channel_key:
                status = "未指定渠道，按默认渠道基准给参考"
            elif matched is None:
                status = f"渠道「{channel_key}」未识别，按默认渠道基准给参考"
            else:
                status = "渠道已匹配"

            prices = [p.our_price for p in items if p.our_price is not None]
            low, high = (benchmark.price_band + [0, 0])[:2] if benchmark.price_band else (0, 0)
            if not prices:
                fit = "缺少售价，无法判断价格带匹配度"
            elif min(prices) < low:
                fit = f"低于该渠道价格带下限 {low:.0f} 元，可能被判定为低端货"
            elif max(prices) > high:
                fit = f"高于该渠道价格带上限 {high:.0f} 元，转化可能承压"
            else:
                fit = f"落在该渠道价格带 {low:.0f}-{high:.0f} 元内"
            rows.append(
                {
                    "channel": channel_key or benchmarks.default_channel,
                    "label": benchmark.label,
                    "specified": bool(channel_key),
                    "matched": matched is not None,
                    "status": status,
                    "basis": BENCHMARK_BASIS,
                    "price_band": benchmark.price_band,
                    "platform_fee_rate": benchmark.platform_fee_rate,
                    "commission_rate": benchmark.commission_rate,
                    "return_rate_assumption": benchmark.return_rate_assumption,
                    "trial_days": benchmark.trial_days,
                    "sell_through_pass": benchmark.sell_through_pass,
                    "sell_through_reject": benchmark.sell_through_reject,
                    "first_order_units": benchmark.first_order_units,
                    "content_requirements": benchmark.content_requirements,
                    "note": benchmark.note,
                    "skus": [p.sku for p in items],
                    "price_fit": fit,
                }
            )
        return rows

    @staticmethod
    def _risk_names(risks: list[RiskFinding], level: RiskLevel) -> str:
        names = [risk.rule_name for risk in risks if risk.level == level]
        return "、".join(dict.fromkeys(names)) or "无"

    @staticmethod
    def _risk_by_sku(findings: list[RiskFinding]) -> dict[str, list[RiskFinding]]:
        grouped: dict[str, list[RiskFinding]] = {}
        for finding in findings:
            for sku in finding.ref_ids:
                grouped.setdefault(sku, []).append(finding)
        return grouped

    @staticmethod
    def _max_level(risks: list[RiskFinding]) -> RiskLevel:
        if any(risk.level == RiskLevel.HIGH for risk in risks):
            return RiskLevel.HIGH
        if any(risk.level == RiskLevel.MEDIUM for risk in risks):
            return RiskLevel.MEDIUM
        return RiskLevel.LOW

    @staticmethod
    def _overall_risk(conclusions: list[dict[str, Any]]) -> str:
        if not conclusions:
            return RiskLevel.MEDIUM.value
        recommended = [c for c in conclusions if c["verdict"] == Verdict.RECOMMEND.value]
        if any(c["risk_level"] == RiskLevel.HIGH.value for c in recommended):
            return RiskLevel.HIGH.value
        if any(c["risk_level"] == RiskLevel.HIGH.value for c in conclusions):
            return RiskLevel.MEDIUM.value
        if any(c["risk_level"] == RiskLevel.MEDIUM.value for c in conclusions):
            return RiskLevel.MEDIUM.value
        return RiskLevel.LOW.value

    # ------------------------------------------------------------- market
    @staticmethod
    def _market_trend(
        products: list[ProductProfile],
        extraction: dict[str, Any],
        knowledge_hits: list[dict[str, Any]],
    ) -> list[str]:
        lines: list[str] = []
        for trend in extraction.get("trends", []):
            text = (trend.get("text") or "").replace("\n", " ")
            lines.append(f"{trend.get('title', '类目趋势')}：{text[:110]}")

        bands = extraction.get("price_bands", {})
        for product in products:
            band = bands.get(product.category)
            if not band or product.our_price is None:
                continue
            price = product.our_price
            if price < band["min"]:
                position = "低于竞品价格带下限"
            elif price > band["max"]:
                position = "高于竞品价格带上限"
            else:
                position = "位于竞品价格带内"
            lines.append(
                f"{product.category or '未分类'}竞品价格带 {band['min']:.0f}-{band['max']:.0f} 元"
                f"（中位 {band['median']:.0f}），{product.sku} 定价 {price:.0f} 元，{position}"
            )

        for hit in knowledge_hits[:2]:
            lines.append(f"知识库依据：{hit.get('title', '')}（{hit.get('source', '')}）")
        return lines or ["本次未提供类目趋势与竞品价格带，市场判断需补充资料。"]

    @staticmethod
    def _competitor_comparison(products: list[ProductProfile]) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for product in products:
            median = product.competitor_median
            diff = None
            if median and product.our_price:
                diff = round((product.our_price - median) / median, 4)
            position = "暂无竞品数据"
            if product.competitor_min is not None and product.competitor_max is not None and product.our_price:
                if product.our_price < product.competitor_min:
                    position = "低于竞品下限"
                elif product.our_price > product.competitor_max:
                    position = "高于竞品上限"
                else:
                    position = "价格带内"
            rows.append(
                {
                    "sku": product.sku,
                    "product_name": product.product_name,
                    "category": product.category,
                    "our_price": product.our_price,
                    "competitor_min": product.competitor_min,
                    "competitor_median": product.competitor_median,
                    "competitor_max": product.competitor_max,
                    "competitor_sku_count": product.competitor_sku_count,
                    "diff_to_median": diff,
                    "position": position,
                }
            )
        return rows

    # ---------------------------------------------------------------- todos
    def _todos(
        self,
        findings: list[RiskFinding],
        products: list[ProductProfile],
        conclusions: list[dict[str, Any]],
        extraction: dict[str, Any],
        escalate_reason: str,
    ) -> list[TodoItem]:
        scenario = load_scenario()
        templates = {item.id: item for item in scenario.todo_templates}
        todos: list[TodoItem] = []
        seen: set[str] = set()

        def add(
            title: str,
            owner: str,
            priority: str,
            due_days: int,
            mode: TaskMode,
            source: str,
            refs: list[str],
        ) -> None:
            key = title.strip()
            if not key or key in seen:
                return
            seen.add(key)
            due = (settings.clock + timedelta(days=due_days)).strftime("%Y-%m-%d")
            todos.append(
                TodoItem(
                    title=key,
                    owner=owner,
                    due=due,
                    priority=priority,  # type: ignore[arg-type]
                    mode=mode,
                    source_rule=source,
                    ref_ids=refs,
                )
            )

        for finding in findings:
            add(
                finding.todo_title or finding.evidence,
                finding.owner,
                finding.priority,
                finding.due_days,
                finding.mode,
                finding.rule_id,
                finding.ref_ids,
            )

        labels = industry.current_pack_labels()
        size_spec = labels.get("size_spec", "规格表")
        cost_basis = labels.get("cost_basis", "物料/加工/包装")
        by_sku = {item["sku"]: item for item in conclusions}
        product_by_sku = {product.sku: product for product in products}
        for sku, conclusion in by_sku.items():
            product = product_by_sku.get(sku)
            if conclusion["verdict"] == Verdict.RECOMMEND.value and "T_SHOOT" in templates:
                self._add_template(add, templates["T_SHOOT"], product, sku=sku)
            if conclusion["verdict"] == Verdict.TRIAL.value and "T_TRIAL" in templates:
                units = min(product.moq or 100, 100) if product else 100
                self._add_template(add, templates["T_TRIAL"], product, sku=sku, units=units)
            if product and product.size_chart is False:
                add(
                    f"补齐 {sku} {size_spec}与试穿数据",
                    "商品运营",
                    "P1",
                    2,
                    TaskMode.ASSIST,
                    "SIZE",
                    [sku],
                )
            if product and (product.compliance_report or "").strip().lower() in {"", "无", "none", "n/a", "-"}:
                if "T_COMPLIANCE" in templates:
                    self._add_template(add, templates["T_COMPLIANCE"], product, sku=sku)

        cost_missing = [gap for gap in extraction.get("gaps", []) if "缺少供应商成本报价" in gap]
        for gap in cost_missing:
            sku = gap.split()[0]
            if any(f.rule_id == "S001" and sku in f.ref_ids for f in findings):
                continue
            add(
                f"联系供应商补齐 {sku} 成本报价（{cost_basis}拆分）",
                "采购",
                "P0",
                2,
                TaskMode.ASSIST,
                "COST",
                [sku],
            )

        if "T_PRICE" in templates:
            for category in dict.fromkeys(p.category for p in products if p.category):
                template = templates["T_PRICE"]
                add(
                    template.title.format(category=category, sku=""),
                    template.owner,
                    template.priority,
                    template.due_days,
                    TaskMode(template.mode),
                    template.id,
                    [],
                )

        if escalate_reason:
            add(
                f"转人工复核：{escalate_reason}",
                "商品主管",
                "P0",
                0,
                TaskMode.REVIEW,
                "ESCALATE",
                [],
            )

        todos.sort(key=lambda item: (PRIORITY_RANK[item.priority], item.due))
        return todos

    @staticmethod
    def _add_template(add: Any, template: Any, product: ProductProfile | None, **kwargs: Any) -> None:
        sku = kwargs.get("sku", product.sku if product else "")
        title = template.title.format(
            sku=sku,
            category=(product.category if product else "") or kwargs.get("category", ""),
            units=kwargs.get("units", 100),
        )
        add(
            title,
            template.owner,
            template.priority,
            template.due_days,
            TaskMode(template.mode),
            template.id,
            [sku] if sku else [],
        )

    # ------------------------------------------------------------ gaps
    @staticmethod
    def _gaps(
        parse_summary: dict[str, Any],
        extraction: dict[str, Any],
        finance: dict[str, Any],
        escalate_reason: str,
    ) -> list[str]:
        gaps: list[str] = list(parse_summary.get("warnings", []))
        gaps.extend(extraction.get("gaps", []))
        gaps.extend(finance.get("gaps", []) if finance else [])
        if escalate_reason:
            gaps.append(f"运行降级：{escalate_reason}")
        return list(dict.fromkeys(gaps))

    @staticmethod
    def _supplements(gaps: list[str]) -> list[str]:
        actions: list[str] = []
        labels = industry.current_pack_labels()
        size_spec = labels.get("size_spec", "规格表")
        compliance = labels.get("compliance", "合规检测报告")
        cost_basis = labels.get("cost_basis", "物料/加工/包装")
        for gap in gaps:
            sku = gap.split()[0] if gap.split() else ""
            if "缺少供应商成本报价" in gap:
                actions.append(f"向供应商索取 {sku} 成本报价（{cost_basis}拆分）")
            elif f"未提供{size_spec}" in gap:
                actions.append(f"补齐 {sku} {size_spec}与试穿数据")
            elif f"缺少{compliance}" in gap:
                actions.append(f"补齐 {sku} {compliance}")
            elif "缺少竞品价格带" in gap:
                actions.append(f"补采 {sku} 同款竞品价格与促销信息")
            elif "缺少售价数据" in gap:
                actions.append(f"确认 {sku} 吊牌价与活动价")
            elif "缺少退货数据" in gap:
                actions.append(f"补充 {sku} 历史退货率与退货原因")
        return list(dict.fromkeys(actions))

    # ------------------------------------------------------------ metrics
    @staticmethod
    def _metrics(
        products: list[ProductProfile],
        conclusions: list[dict[str, Any]],
        findings: list[RiskFinding],
        finance_rows: list[FinanceRow],
        risk_level: str,
        gaps: list[str],
        todos: list[TodoItem],
    ) -> dict[str, Any]:
        levels = {level: sum(1 for f in findings if f.level.value == level) for level in ("high", "medium", "low")}
        verdicts = {verdict: sum(1 for c in conclusions if c["verdict"] == verdict) for verdict in VERDICT_LABEL}
        margins = [row.gross_margin_rate for row in finance_rows if row.gross_margin_rate is not None]
        best = max(
            conclusions,
            key=lambda c: c.get("gross_margin_rate") or 0,
            default=None,
        )
        return {
            "sku_count": len(products),
            "recommend_count": verdicts[Verdict.RECOMMEND.value],
            "trial_count": verdicts[Verdict.TRIAL.value],
            "reject_count": verdicts[Verdict.REJECT.value],
            "pending_count": verdicts[Verdict.PENDING.value],
            "avg_gross_margin": round(sum(margins) / max(len(margins), 1), 4) if margins else 0.0,
            "best_sku": best["sku"] if best else "",
            "risk_total": len(findings),
            "high": levels["high"],
            "medium": levels["medium"],
            "low": levels["low"],
            "risk_level": risk_level,
            "data_gap_count": len(gaps),
            "todo_count": len(todos),
        }

    # ------------------------------------------------------------ markdown
    def _render_markdown(self, report: Report) -> str:
        m = report.metrics
        lines = [
            f"# {report.title}",
            f"\n> 生成时间：{report.generated_at}（演示时钟）\n",
            "## 一、市场趋势",
        ]
        lines.extend(f"- {item}" for item in report.market_trend)

        lines.append("\n## 二、竞品对比")
        lines.append("| SKU | 商品 | 我方定价 | 竞品最低 | 竞品中位 | 竞品最高 | 较中位价 | 价格位置 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- | --- |")
        for row in report.competitor_comparison:
            lines.append(
                f"| {row['sku']} | {row['product_name'] or '-'} | {self._money(row['our_price'])} | "
                f"{self._money(row['competitor_min'])} | {self._money(row['competitor_median'])} | "
                f"{self._money(row['competitor_max'])} | {self._pct(row['diff_to_median'])} | {row['position']} |"
            )

        lines.append("\n## 三、财务测算")
        if report.finance_rows:
            lines.append("| SKU | 售价 | 成本 | 毛利率 | 单件净利 | 月 ROI | 盈亏平衡 | 回本周期 | 库存周转 | 财务结论 |")
            lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
            for row in report.finance_rows:
                lines.append(
                    f"| {row['sku']} | {self._money(row['price'])} | {self._money(row['cost'])} | "
                    f"{self._pct(row['gross_margin_rate'])} | {self._money(row['net_margin_per_unit'])} | "
                    f"{self._pct(row['monthly_roi'])} | {row['breakeven_units'] or '-'} 件 | "
                    f"{row['payback_months'] or '-'} 个月 | {row['inventory_days'] or '-'} 天 | "
                    f"{VERDICT_LABEL.get(row['verdict'], row['verdict'])} |"
                )
        else:
            lines.append("- 缺少成本或售价数据，未执行财务测算，请先补齐待补充清单。")

        lines.append("\n## 四、选品结论")
        for item in report.conclusions:
            lines.append(
                f"- **{item['sku']} {item['product_name'] or ''}**：{item['verdict_label']}"
                f"（风险等级：{LEVEL_LABEL.get(item['risk_level'], item['risk_level'])}）"
                f" — {item['reason']}"
            )
            extra = [
                f"角色 {item['role']}" if item.get("role") else "",
                f"渠道 {item['channel_label']}" if item.get("channel_label") else "渠道未指定",
                f"人群 {item['target_audience']}" if item.get("target_audience") else "人群未提供",
                f"SKU 宽度 {item['sku_width']}" if item.get("sku_width") else "SKU 宽度缺失",
                (
                    f"竞争度 {item['competition_score']}/5（{item['competition_level']}）"
                    if item.get("competition_score")
                    else "竞争度未知（缺竞品数量）"
                ),
            ]
            lines.append("   - " + "；".join(part for part in extra if part))
        if not report.conclusions:
            lines.append("- 暂无可评估 SKU，请先补充价格表与供应商报价。")

        lines.append("\n## 五、风险等级")
        lines.append(
            f"- 组合整体风险：**{LEVEL_LABEL.get(report.risk_level, report.risk_level)}**；"
            f"风险 {m['risk_total']} 条（高 {m['high']} / 中 {m['medium']} / 低 {m['low']}）"
        )
        lines.append(
            f"- 选品结构：建议主推 {m['recommend_count']} 个 / 谨慎试销 {m['trial_count']} 个 / "
            f"暂缓 {m['reject_count']} 个 / 待补充 {m['pending_count']} 个"
        )

        lines.append("\n## 六、风险清单（含证据链）")
        if report.findings:
            for index, finding in enumerate(report.findings, 1):
                lines.append(
                    f"{index}. **[{LEVEL_LABEL.get(finding.level.value, finding.level.value)}] "
                    f"{finding.rule_name}（{finding.rule_id}）** — 边界：{finding.mode.value}\n"
                    f"   - 证据：{finding.evidence}\n   - 建议：{finding.suggestion}"
                )
        else:
            lines.append("- 本次未命中风险规则。")

        lines.append("\n## 七、待办清单")
        lines.append("| 优先级 | 待办 | 责任人 | 截止 | AI 边界 | 来源 |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        mode_label = {"auto": "AI 自动执行", "assist": "AI 辅助", "review": "人工复核"}
        for todo in report.todos:
            lines.append(
                f"| {todo.priority} | {todo.title} | {todo.owner} | {todo.due} | "
                f"{mode_label[todo.mode.value]} | {todo.source_rule} |"
            )

        if report.supplement_checklist:
            lines.append("\n## 八、待补充清单")
            lines.extend(f"- {item}" for item in report.supplement_checklist)

        lines.append("\n## 九、数据缺口说明")
        if report.data_gaps:
            lines.extend(f"- {gap}" for gap in report.data_gaps)
        else:
            lines.append("- 本次资料完整，无缺口")

        lines.append("\n## 十、敏感性测算（保守 / 中性 / 乐观）")
        lines.append("> 三档只调整退货率、月销与佣金率，其余口径与中性档一致。")
        scenario_rows = [row for row in report.finance_rows if row.get("scenarios")]
        if scenario_rows:
            lines.append("| SKU | 档位 | 退货率 | 月销 | 佣金率 | 单件净利 | 净利率 | 月利润 | 盈亏平衡 |")
            lines.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- |")
            for row in scenario_rows:
                for item in row["scenarios"]:
                    lines.append(
                        f"| {row['sku']} | {item['label']} | {self._pct(item['return_rate'])} | "
                        f"{item['monthly_sales']} | {self._pct(item['commission_rate'])} | "
                        f"{self._money(item['net_margin_per_unit'])} | {self._pct(item['net_margin_rate'])} | "
                        f"{self._money(item['monthly_profit'])} | {item['breakeven_units'] or '亏损'} |"
                    )
        else:
            lines.append("- 缺少成本或售价，未生成敏感性测算。")

        lines.append("\n## 十一、渠道适配")
        lines.append(f"> 渠道基准为{BENCHMARK_BASIS}，非平台官方口径，需按自有经营数据校准。")
        if report.channel_fit:
            for row in report.channel_fit:
                lines.append(f"- **{row['label']}**（{row['status']}）：{row['price_fit']}")
                band = row["price_band"]
                lines.append(
                    f"   - 价格带 {band[0]:.0f}-{band[1]:.0f} 元；平台扣点 {row['platform_fee_rate']:.0%}；"
                    f"佣金 {row['commission_rate']:.0%}；退货率假设 {row['return_rate_assumption']:.0%}"
                )
                lines.append(
                    f"   - 测款 {row['trial_days']} 天；动销率达标 ≥{row['sell_through_pass']:.0%}、"
                    f"淘汰 <{row['sell_through_reject']:.0%}；首单 {row['first_order_units'][0]}-{row['first_order_units'][1]} 件"
                )
                lines.append(f"   - 素材要求：{row['content_requirements']}")
                if row["note"]:
                    lines.append(f"   - 提示：{row['note']}")
        else:
            lines.append("- 暂无可评估 SKU，未生成渠道适配。")
        return "\n".join(lines)

    @staticmethod
    def _money(value: Any) -> str:
        return f"{value:.0f}" if isinstance(value, (int, float)) else "-"

    @staticmethod
    def _pct(value: Any) -> str:
        return f"{value:.1%}" if isinstance(value, (int, float)) else "-"
