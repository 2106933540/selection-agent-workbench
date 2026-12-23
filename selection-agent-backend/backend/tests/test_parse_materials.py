"""资料解析：六类资料、脏数据隔离、缺失列、路径安全与 Pydantic 校验。"""

from app.skills.parse_materials import ParseMaterialsSkill

skill = ParseMaterialsSkill()


def test_parse_price_list():
    result = skill.safe_run({"file_name": "价格表.csv"})
    assert result.ok
    assert result.data["material_type"] == "price_list"
    assert result.data["record_count"] == 5
    skus = {row["sku"] for row in result.data["prices"]}
    assert skus == {"SKU-A", "SKU-B", "SKU-C", "SKU-D", "SKU-E"}


def test_parse_competitor_cards():
    result = skill.safe_run({"file_name": "竞品商品卡.txt"})
    assert result.ok
    assert result.data["material_type"] == "competitor_card"
    assert result.data["record_count"] == 15
    assert {card["category"] for card in result.data["competitor_cards"]} == {
        "羽绒服",
        "牛仔裤",
        "针织开衫",
        "半身裙",
        "打底衫",
    }


def test_parse_reviews_and_returns():
    reviews = skill.safe_run({"file_name": "评论摘录.csv"})
    returns = skill.safe_run({"file_name": "退货原因.csv"})
    assert reviews.ok and len(reviews.data["reviews"]) == 12
    assert returns.ok and len(returns.data["returns"]) == 5
    assert returns.data["returns"][0]["return_rate"] > 0


def test_parse_trend_note():
    result = skill.safe_run({"file_name": "类目趋势笔记.md"})
    assert result.ok
    assert result.data["material_type"] == "trend_note"
    assert len(result.data["trends"]) == 5


def test_missing_cost_column_reports_gap():
    result = skill.safe_run({"file_name": "供应商报价_缺成本.csv"})
    assert result.ok
    assert "cost_price" in result.data["missing"]
    assert any("缺少必备列" in warning for warning in result.warnings)


def test_dirty_csv_rows_are_isolated():
    result = skill.safe_run({"file_name": "价格表_脏数据.csv"})
    assert result.ok
    assert len(result.data["dirty_rows"]) >= 3
    reasons = " ".join(row["reason"] for row in result.data["dirty_rows"])
    assert "重复主键" in reasons and "为空" in reasons


def test_unsupported_file_returns_structured_error():
    result = skill.safe_run({"file_name": "unsupported_sample.bin"})
    assert not result.ok
    assert result.error_type == "unsupported_file"


def test_missing_file_name_fails_pydantic_validation():
    result = skill.safe_run({})
    assert not result.ok
    assert result.error_type == "validation_error"


def test_path_traversal_is_rejected():
    result = skill.safe_run({"file_name": "../../app/config.py"})
    assert not result.ok
    assert result.error_type == "parse_error"
