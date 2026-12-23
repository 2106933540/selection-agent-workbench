"""报告生成：五段式报告、六类待办、待补充清单与空输入兜底。"""

from app.skills.build_report import BuildReportSkill
from tests.helpers import run_full_pipeline, run_gap_pipeline

skill = BuildReportSkill()
SECTIONS = ["市场趋势", "竞品对比", "财务测算", "选品结论", "风险等级"]


def test_report_contains_required_sections_and_conclusions():
    data = run_full_pipeline()
    report = data["report"]
    assert report is not None
    for section in SECTIONS:
        assert section in report["report_md"]
    assert "较中位价" in report["report_md"]
    assert "月 ROI" in report["report_md"]
    assert any(row["diff_to_median"] is not None for row in report["competitor_comparison"])
    conclusions = {item["sku"]: item["verdict"] for item in report["conclusions"]}
    assert conclusions["SKU-E"] == "recommend"
    assert conclusions["SKU-D"] == "reject"


def test_report_generates_six_action_types():
    data = run_full_pipeline()
    titles = " ".join(todo["title"] for todo in data["report"]["todos"])
    for keyword in ("核价", "尺码表", "小单试销", "拍摄", "合规检测", "竞品价格"):
        assert keyword in titles, f"缺少待办类型：{keyword}"
    modes = {todo["mode"] for todo in data["report"]["todos"]}
    assert {"auto", "assist", "review"}.issubset(modes)


def test_report_lists_supplement_checklist_for_missing_docs():
    data = run_full_pipeline()
    checklist = " ".join(data["report"]["supplement_checklist"])
    assert "SKU-C" in checklist and "尺码表" in checklist and "检测" in checklist


def test_gap_report_outputs_supplement_section():
    data = run_gap_pipeline()
    report = data["report"]
    assert "待补充清单" in report["report_md"]
    assert any("成本" in item for item in report["supplement_checklist"])
    assert all(item["verdict"] == "pending" for item in report["conclusions"])


def test_empty_report_still_renders():
    result = skill.safe_run({"extraction": {}, "finance": {}, "findings": [], "parse_summary": {}})
    assert result.ok
    assert "无缺口" in result.data["report_md"]
    assert "风险等级" in result.data["report_md"]


def test_escalate_reason_adds_review_todo():
    result = skill.safe_run({"escalate_reason": "连续 3 次工具调用失败，已转人工复核"})
    assert result.ok
    assert any(todo["mode"] == "review" and "转人工复核" in todo["title"] for todo in result.data["todos"])


def test_report_includes_channel_fit_and_scenarios():
    data = run_full_pipeline()
    report = data["report"]

    # 渠道适配：未指定渠道时按默认渠道给参考，并明确标注口径
    assert report["channel_fit"]
    for row in report["channel_fit"]:
        assert row["basis"] == "经验基准·待校准"
        assert row["price_band"] and row["trial_days"] > 0
        assert row["sell_through_pass"] > row["sell_through_reject"]
    assert any(row["specified"] is False for row in report["channel_fit"])

    # 三档与角色进结论
    assert all("scenarios" in item for item in report["conclusions"])
    assert all(item["role"] in {"引流款", "利润款", "形象款", "待定"} for item in report["conclusions"])
    assert "敏感性测算" in report["report_md"]
    assert "渠道适配" in report["report_md"]
    assert "经验基准·待校准" in report["report_md"]


def test_unrecognised_channel_is_not_silently_treated_as_default():
    from app.schemas import ProductProfile

    product = ProductProfile(sku="S-CH-03", our_price=129, cost=56, channel="平台A")
    rows = skill._channel_fit([product])
    assert len(rows) == 1
    row = rows[0]
    # 未识别渠道必须标注，不能说成「平台A 落在天猫价格带内」
    assert row["matched"] is False
    assert row["specified"] is True
    assert "未识别" in row["status"]
    assert skill._channel_label("平台A") == "平台A（未识别渠道）"
    assert skill._channel_label("tmall") == "天猫"
