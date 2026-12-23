"""6 个 Skill 的统一注册表，Agent 运行时与测试共用。"""

from app.skills.assess_risk import AssessRiskSkill
from app.skills.build_report import BuildReportSkill
from app.skills.extract_product_info import ExtractProductInfoSkill
from app.skills.finance_calc import FinanceCalcSkill
from app.skills.parse_materials import ParseMaterialsSkill
from app.skills.search_knowledge import SearchKnowledgeSkill


def build_default_skills() -> dict[str, object]:
    skills = [
        ParseMaterialsSkill(),
        ExtractProductInfoSkill(),
        FinanceCalcSkill(),
        AssessRiskSkill(),
        SearchKnowledgeSkill(),
        BuildReportSkill(),
    ]
    return {s.name: s for s in skills}


__all__ = [
    "AssessRiskSkill",
    "BuildReportSkill",
    "ExtractProductInfoSkill",
    "FinanceCalcSkill",
    "ParseMaterialsSkill",
    "SearchKnowledgeSkill",
    "build_default_skills",
]
