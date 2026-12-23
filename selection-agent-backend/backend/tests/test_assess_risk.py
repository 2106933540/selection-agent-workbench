"""风险识别：五类规则、等级、证据链、责任人与待办标题。"""

from app.skills.assess_risk import AssessRiskSkill
from tests.helpers import run_full_pipeline

skill = AssessRiskSkill()


def _run():
    data = run_full_pipeline()
    return data, skill.safe_run({"products": data["extraction"]["products"], "finance": data["finance"]})


def test_all_five_rule_types_are_covered():
    _, result = _run()
    assert result.ok
    assert result.data["total"] >= 10
    assert {finding["rule_id"] for finding in result.data["findings"]} == {"S001", "S002", "S003", "S004", "S005"}


def test_price_war_flags_undercut_cost_sku():
    _, result = _run()
    matched = [f for f in result.data["findings"] if f["rule_id"] == "S004"]
    assert matched and matched[0]["ref_ids"] == ["SKU-D"]
    assert matched[0]["level"] == "high"


def test_supplier_compliance_flags_missing_size_chart():
    _, result = _run()
    matched = [f for f in result.data["findings"] if f["rule_id"] == "S005" and "SKU-C" in f["ref_ids"]]
    assert matched
    assert "尺码表" in matched[0]["evidence"]
    assert matched[0]["mode"] == "review"


def test_findings_carry_todo_and_owner():
    _, result = _run()
    for finding in result.data["findings"]:
        assert finding["todo_title"]
        assert finding["owner"]
        assert finding["priority"] in {"P0", "P1", "P2"}


def test_risk_requires_products():
    result = skill.safe_run({"products": []})
    assert not result.ok
    assert result.error_type == "dependency_missing"
