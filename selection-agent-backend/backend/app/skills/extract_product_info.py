"""Skill 1: extract_product_info —— 从解析后的资料包提取 SKU 级选品画像。

输出：SKU、售价/吊牌价、成本、卖点、差评关键词、退货原因、竞品价格带，
并把缺失字段（成本、尺码表、合规报告、价格带等）显式写入数据缺口。
"""

from __future__ import annotations

import statistics
from typing import Any

from pydantic import BaseModel, Field, ValidationError

from app.schemas import (
    CompetitorCard,
    ExtractionResult,
    MaterialDigest,
    ProductProfile,
    SkillResult,
    TrendNote,
)
from app import industry
from app.skills.base import Skill, validate_input

REVIEW_KEYWORDS = {
    "尺码偏小": ["偏小", "太紧", "勒", "穿不上"],
    "尺码偏大": ["偏大", "太松", "太大"],
    "色差": ["色差", "颜色深", "颜色暗", "货不对板", "像旧货"],
    "掉色": ["掉色", "褪色", "染色"],
    "起球": ["起球"],
    "钻绒": ["钻绒", "跑绒"],
    "线头": ["线头", "做工粗糙", "开线"],
    "勾丝": ["勾丝"],
    "面料薄透": ["面料薄", "太薄", "透", "薄"],
    "异味": ["异味", "味道大"],
    "版型问题": ["版型", "肩宽", "版型差"],
}

MISSING_COMPLIANCE = {"", "无", "none", "n/a", "-", "暂无"}


class ExtractInput(BaseModel):
    materials: list[dict[str, Any]] = Field(default_factory=list)


class ExtractProductInfoSkill(Skill):
    name = "extract_product_info"
    description = (
        "从 parse_materials 的解析结果中提取 SKU、价格、成本、卖点、差评关键词、"
        "退货原因和竞品价格带，输出 SKU 画像与数据缺口。缺少成本数据时明确标记，"
        "不编造成本或毛利。"
    )
    input_schema = {
        "type": "object",
        "properties": {
            "materials": {
                "type": "array",
                "description": "parse_materials 输出的资料摘要列表；为空时自动读取上下文产物",
            }
        },
    }

    def run(self, params: dict[str, Any], context: dict[str, Any] | None = None) -> SkillResult:
        inp, err = validate_input(ExtractInput, params)
        if err:
            return err
        assert inp is not None
        raw_materials = inp.materials or (context or {}).get("artifacts", {}).get("materials", [])
        if not raw_materials:
            return SkillResult(
                ok=False,
                error="尚无可提取的资料，请先调用 parse_materials 解析资料包",
                error_type="dependency_missing",
            )

        try:
            materials = [MaterialDigest.model_validate(item) for item in raw_materials]
        except ValidationError as exc:
            return SkillResult(
                ok=False,
                error=f"资料结构校验失败：{exc.errors(include_url=False)}",
                error_type="validation_error",
            )

        products: dict[str, ProductProfile] = {}
        cards: list[CompetitorCard] = []
        trends: list[TrendNote] = []
        gaps: list[str] = []
        coverage: dict[str, int] = {"materials": len(materials)}

        for material in materials:
            coverage[material.material_type] = coverage.get(material.material_type, 0) + 1
            for row in material.prices:
                product = self._get(products, row.sku)
                product.product_name = row.product_name or product.product_name
                product.category = row.category or product.category
                product.list_price = row.list_price if row.list_price is not None else product.list_price
                product.our_price = row.promo_price or row.list_price or product.our_price
                product.monthly_sales = row.monthly_sales or product.monthly_sales
                product.channel = row.channel or product.channel
                product.target_audience = row.target_audience or product.target_audience
                product.colors = row.colors if row.colors is not None else product.colors
                product.sizes = row.sizes if row.sizes is not None else product.sizes
                product.commission_rate = (
                    row.commission_rate if row.commission_rate is not None else product.commission_rate
                )
                self._touch(product, material.file_name, gaps)

            for quote in material.quotes:
                product = self._get(products, quote.sku)
                product.cost = quote.cost_price if quote.cost_price is not None else product.cost
                product.moq = quote.moq if quote.moq is not None else product.moq
                product.lead_time_days = (
                    quote.lead_time_days if quote.lead_time_days is not None else product.lead_time_days
                )
                product.sample_days = quote.sample_days if quote.sample_days is not None else product.sample_days
                product.size_chart = quote.size_chart if quote.size_chart is not None else product.size_chart
                product.compliance_report = quote.compliance_report or product.compliance_report
                product.colors = quote.colors if quote.colors is not None else product.colors
                product.sizes = quote.sizes if quote.sizes is not None else product.sizes
                self._touch(product, material.file_name, gaps)

            for row in material.returns:
                product = self._get(products, row.sku)
                product.return_rate = row.return_rate if row.return_rate is not None else product.return_rate
                for reason in row.reasons:
                    if reason not in product.return_reasons:
                        product.return_reasons.append(reason)
                self._touch(product, material.file_name, gaps)

            for review in material.reviews:
                if not review.sku:
                    continue
                product = self._get(products, review.sku)
                if (review.rating or 5) <= 3:
                    for keyword in self._keywords(review.content):
                        if keyword not in product.negative_keywords:
                            product.negative_keywords.append(keyword)
                self._touch(product, material.file_name, gaps)

            cards.extend(material.competitor_cards)
            trends.extend(material.trends)

        bands = self._price_bands(cards)
        self._apply_material_attributes(products, materials)
        for product in products.values():
            band = bands.get(product.category)
            if band:
                product.competitor_min = band["min"]
                product.competitor_median = band["median"]
                product.competitor_max = band["max"]
                product.competitor_sku_count = int(band["count"])
                product.competitor_prices = [
                    price
                    for card in cards
                    if (card.category or "未分类") == (product.category or "未分类")
                    for price in [card.promo_price or card.price]
                    if price is not None
                ]
            if product.category:
                points: list[str] = []
                for card in cards:
                    if (card.category or "未分类") == product.category:
                        for point in card.selling_points:
                            if point not in points:
                                points.append(point)
                product.selling_points = points[:8]
            # 竞争度按同款竞品数确定性打分，不交给 LLM 主观判断
            product.competition_score = self._competition_score(product.competitor_sku_count)
            product.competition_level = self._competition_level(product.competition_score)

        for product in products.values():
            self._collect_gaps(product, gaps)

        keyword_summary: dict[str, dict[str, Any]] = {}
        for product in products.values():
            for keyword in product.negative_keywords:
                entry = keyword_summary.setdefault(keyword, {"keyword": keyword, "count": 0, "skus": []})
                entry["count"] += 1
                entry["skus"].append(product.sku)
        summary = sorted(keyword_summary.values(), key=lambda item: item["count"], reverse=True)

        result = ExtractionResult(
            products=list(products.values()),
            competitor_cards=cards,
            price_bands=bands,
            negative_keyword_summary=summary,
            trends=trends,
            gaps=list(dict.fromkeys(gaps)),
            ready_for_finance=bool(products)
            and all(p.cost is not None and p.our_price is not None for p in products.values()),
            coverage=coverage,
        )
        return SkillResult(ok=True, data=result.model_dump())

    # ---------------------------------------------------------------- helpers
    @staticmethod
    def _get(products: dict[str, ProductProfile], sku: str) -> ProductProfile:
        if sku not in products:
            products[sku] = ProductProfile(sku=sku)
        return products[sku]

    @staticmethod
    def _touch(product: ProductProfile, file_name: str, gaps: list[str]) -> None:
        if file_name not in product.sources:
            product.sources.append(file_name)

    @staticmethod
    def _keywords(content: str) -> list[str]:
        text = content or ""
        configured = industry.current_pack().get("review_keywords") or REVIEW_KEYWORDS
        return [keyword for keyword, triggers in configured.items() if any(t in text for t in triggers)]

    @staticmethod
    def _apply_material_attributes(
        products: dict[str, ProductProfile], materials: list[MaterialDigest]
    ) -> None:
        """行级没有的选品维度，用资料级 attributes 兜底；只填空，不覆盖行级值。"""
        merged: dict[str, Any] = {}
        for material in materials:
            for key, value in (material.attributes or {}).items():
                if value not in (None, "", []):
                    merged.setdefault(key, value)
        if not merged:
            return
        for product in products.values():
            if not product.channel and merged.get("channel"):
                product.channel = str(merged["channel"])
            if not product.target_audience and merged.get("target_audience"):
                product.target_audience = str(merged["target_audience"])
            if product.colors is None and merged.get("colors") is not None:
                product.colors = int(merged["colors"])
            if product.sizes is None and merged.get("sizes") is not None:
                product.sizes = int(merged["sizes"])
            if product.commission_rate is None and merged.get("commission_rate") is not None:
                product.commission_rate = float(merged["commission_rate"])

    @staticmethod
    def _competition_score(competitor_sku_count: int) -> int | None:
        """竞争度 1—5：按同类竞品数量打分，无竞品数据时返回 None（不猜）。"""
        if competitor_sku_count <= 0:
            return None
        if competitor_sku_count >= 12:
            return 5
        if competitor_sku_count >= 8:
            return 4
        if competitor_sku_count >= 5:
            return 3
        if competitor_sku_count >= 3:
            return 2
        return 1

    @staticmethod
    def _competition_level(score: int | None) -> str:
        if score is None:
            return "未知"
        if score >= 4:
            return "高"
        if score == 3:
            return "中"
        return "低"

    @staticmethod
    def _price_bands(cards: list[CompetitorCard]) -> dict[str, dict[str, float]]:
        grouped: dict[str, list[float]] = {}
        for card in cards:
            price = card.promo_price or card.price
            if price is None:
                continue
            grouped.setdefault(card.category or "未分类", []).append(price)
        bands: dict[str, dict[str, float]] = {}
        for category, prices in grouped.items():
            bands[category] = {
                "min": round(min(prices), 2),
                "median": round(statistics.median(prices), 2),
                "max": round(max(prices), 2),
                "count": len(prices),
            }
        return bands

    def _collect_gaps(self, product: ProductProfile, gaps: list[str]) -> None:
        checks: list[tuple[bool, str]] = [
            (product.our_price is None, f"{product.sku} 缺少售价数据"),
            (product.cost is None, f"{product.sku} 缺少供应商成本报价"),
            (product.moq is None, f"{product.sku} 缺少起订量"),
            (product.lead_time_days is None, f"{product.sku} 缺少供应商交期"),
            (product.monthly_sales is None, f"{product.sku} 缺少月销预估"),
            (product.return_rate is None, f"{product.sku} 缺少退货数据"),
            (product.size_chart is False, f"{product.sku} 供应商未提供{industry.current_pack_labels().get('size_spec', '规格表')}"),
            (
                (product.compliance_report or "").strip().lower() in MISSING_COMPLIANCE,
                f"{product.sku} 缺少{industry.current_pack_labels().get('compliance', '合规检测报告')}",
            ),
            (not product.competitor_prices, f"{product.sku} 缺少竞品价格带数据"),
            (not product.channel, f"{product.sku} 未指定销售渠道"),
            (not product.target_audience, f"{product.sku} 未提供目标人群"),
            (product.colors is None or product.sizes is None, f"{product.sku} 缺少 SKU 宽度（色×码）"),
            (product.competition_score is None, f"{product.sku} 缺少竞品数量，无法评估竞争度"),
        ]
        for failed, message in checks:
            if failed:
                product.data_gaps.append(message)
                if message not in gaps:
                    gaps.append(message)
