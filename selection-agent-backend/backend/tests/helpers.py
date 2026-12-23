"""测试与评测共用的确定性管线串联（不经过 LLM，纯 Skill 编排）。"""

from __future__ import annotations

from typing import Any

from app.skills.assess_risk import AssessRiskSkill
from app.skills.build_report import BuildReportSkill
from app.skills.extract_product_info import ExtractProductInfoSkill
from app.skills.finance_calc import FinanceCalcSkill
from app.skills.parse_materials import ParseMaterialsSkill
from app.skills.search_knowledge import SearchKnowledgeSkill

DEFAULT_FILES = [
    "竞品商品卡.txt",
    "评论摘录.csv",
    "价格表.csv",
    "供应商报价.csv",
    "退货原因.csv",
    "类目趋势笔记.md",
]

GAP_FILES = [
    "竞品商品卡.txt",
    "评论摘录.csv",
    "价格表.csv",
    "供应商报价_缺成本.csv",
    "退货原因.csv",
]


def parse_all(file_names: list[str] | None = None) -> dict[str, Any]:
    skill = ParseMaterialsSkill()
    bundle: dict[str, Any] = {
        "materials": [],
        "warnings": [],
        "missing_fields": [],
        "dirty": 0,
        "confidences": [],
        "files": 0,
        "raw": [],
    }
    for name in file_names or DEFAULT_FILES:
        result = skill.safe_run({"file_name": name, "material_type": "auto"})
        bundle["raw"].append(result)
        if not result.ok:
            bundle["warnings"].append(f"{name} 解析失败：{result.error}")
            continue
        data = result.data
        bundle["files"] += 1
        bundle["materials"].append(data)
        bundle["warnings"].extend(data.get("warnings", []))
        bundle["missing_fields"].extend(data.get("missing", []))
        bundle["dirty"] += len(data.get("dirty_rows", []))
        bundle["confidences"].append(data.get("confidence", 1.0))
    return bundle


def _parse_summary(parsed: dict[str, Any]) -> dict[str, Any]:
    return {
        "parsed_files": parsed["files"],
        "dirty_row_count": parsed["dirty"],
        "missing_fields": parsed["missing_fields"],
        "warnings": parsed["warnings"],
        "avg_confidence": round(
            sum(parsed["confidences"]) / max(len(parsed["confidences"]), 1), 2
        ),
        "material_types": [m["material_type"] for m in parsed["materials"]],
    }


def run_full_pipeline() -> dict[str, Any]:
    parsed = parse_all()
    extraction_result = ExtractProductInfoSkill().safe_run({"materials": parsed["materials"]})
    extraction = extraction_result.data
    finance_result = FinanceCalcSkill().safe_run({"products": extraction.get("products", [])})
    finance = finance_result.data
    risk_result = AssessRiskSkill().safe_run(
        {"products": extraction.get("products", []), "finance": finance}
    )
    findings = risk_result.data.get("findings", [])
    search_result = SearchKnowledgeSkill().safe_run({"query": "这个半身裙会不会压货", "top_k": 3})
    report_result = BuildReportSkill().safe_run(
        {
            "extraction": extraction,
            "finance": finance,
            "findings": findings,
            "knowledge_hits": search_result.data.get("chunks", []),
            "parse_summary": _parse_summary(parsed),
        }
    )
    return {
        "parsed": parsed,
        "extraction": extraction,
        "finance": finance,
        "findings": findings,
        "search": search_result.data,
        "report": report_result.data,
    }


def run_gap_pipeline() -> dict[str, Any]:
    parsed = parse_all(GAP_FILES)
    extraction_result = ExtractProductInfoSkill().safe_run({"materials": parsed["materials"]})
    extraction = extraction_result.data
    report_result = BuildReportSkill().safe_run(
        {
            "extraction": extraction,
            "finance": {},
            "findings": [],
            "knowledge_hits": [],
            "parse_summary": _parse_summary(parsed),
        }
    )
    return {"parsed": parsed, "extraction": extraction, "report": report_result.data}
