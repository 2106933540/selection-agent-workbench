"""信息提取：SKU 画像、竞品价格带、差评关键词与数据缺口。"""

from tests.helpers import DEFAULT_FILES, GAP_FILES, parse_all
from app.skills.extract_product_info import ExtractProductInfoSkill

skill = ExtractProductInfoSkill()


def _extract(file_names=DEFAULT_FILES):
    parsed = parse_all(file_names)
    result = skill.safe_run({"materials": parsed["materials"]})
    return result


def test_extract_all_skus_and_price_bands():
    result = _extract()
    assert result.ok
    assert result.data["ready_for_finance"] is True
    assert {p["sku"] for p in result.data["products"]} == {"SKU-A", "SKU-B", "SKU-C", "SKU-D", "SKU-E"}
    band = result.data["price_bands"]["羽绒服"]
    assert band["min"] == 339 and band["max"] == 499 and band["count"] == 3


def test_extract_negative_keywords_and_selling_points():
    result = _extract()
    products = {p["sku"]: p for p in result.data["products"]}
    assert "钻绒" in products["SKU-A"]["negative_keywords"]
    assert "掉色" in products["SKU-B"]["negative_keywords"]
    assert products["SKU-E"]["selling_points"]
    assert any(card["monthly_sales"] for card in result.data["competitor_cards"])
    assert any(card["selling_points"] for card in result.data["competitor_cards"])


def test_extract_marks_compliance_gaps():
    result = _extract()
    products = {p["sku"]: p for p in result.data["products"]}
    assert products["SKU-C"]["size_chart"] is False
    assert any("尺码表" in gap for gap in products["SKU-C"]["data_gaps"])
    assert any("合规检测报告" in gap for gap in products["SKU-C"]["data_gaps"])


def test_extract_without_cost_is_not_ready_for_finance():
    result = _extract(GAP_FILES)
    assert result.ok
    assert result.data["ready_for_finance"] is False
    assert any("缺少供应商成本报价" in gap for gap in result.data["gaps"])


def test_extract_without_materials_returns_dependency_error():
    result = skill.safe_run({})
    assert not result.ok
    assert result.error_type == "dependency_missing"


def test_competition_score_is_deterministic_by_competitor_count():
    assert ExtractProductInfoSkill._competition_score(0) is None
    assert ExtractProductInfoSkill._competition_score(2) == 1
    assert ExtractProductInfoSkill._competition_score(3) == 2
    assert ExtractProductInfoSkill._competition_score(5) == 3
    assert ExtractProductInfoSkill._competition_score(8) == 4
    assert ExtractProductInfoSkill._competition_score(12) == 5
    assert ExtractProductInfoSkill._competition_level(None) == "未知"
    assert ExtractProductInfoSkill._competition_level(5) == "高"
    assert ExtractProductInfoSkill._competition_level(3) == "中"
    assert ExtractProductInfoSkill._competition_level(1) == "低"


def test_selection_dimensions_are_reported_as_gaps_when_missing():
    result = _extract()
    gaps = result.data["gaps"]
    assert any("未指定销售渠道" in gap for gap in gaps)
    assert any("未提供目标人群" in gap for gap in gaps)
    assert any("SKU 宽度" in gap for gap in gaps)
    # 有竞品数据的 SKU 必须拿到竞争度评分
    scored = [p for p in result.data["products"] if p["competition_score"] is not None]
    assert scored
    assert all(1 <= p["competition_score"] <= 5 for p in scored)
