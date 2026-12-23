"""迷你评测集 runner：一条命令输出通过率与 Badcase 归因报告。

    python -m tests.eval.run_eval
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.agent.loop import AgentRunner
from app.config import RUNS_DIR
from app.datasource.database import DATASET_TABLES, DatabaseSource
from app.llm.mock import MockLLMClient
from app.skills.build_report import BuildReportSkill
from app.skills.parse_materials import ParseMaterialsSkill
from app.skills.search_knowledge import SearchKnowledgeSkill
from tests.helpers import run_full_pipeline, run_gap_pipeline

CASES_FILE = Path(__file__).resolve().parent / "cases.json"


def _check(case: dict[str, Any], ctx: dict[str, Any]) -> tuple[bool, str]:
    check, expect = case["check"], case.get("expect", {})
    full, gap = ctx["full"], ctx["gap"]

    if check == "material_count":
        parsed = next(
            (p.data for p in full["parsed"]["raw"] if p.ok and p.data.get("file_name") == case["file"]),
            None,
        )
        if parsed is None:
            return False, "未找到解析结果"
        return parsed["record_count"] >= expect["min"], f"record_count={parsed['record_count']}"

    if check == "extraction_sku_count":
        products = full["extraction"]["products"]
        ready = full["extraction"]["ready_for_finance"]
        return len(products) >= expect["min"] and ready, f"SKU={len(products)}, ready={ready}"

    if check == "price_band":
        band = full["extraction"]["price_bands"].get(expect["category"])
        if not band:
            return False, "价格带缺失"
        ok = band["min"] == expect["min"] and band["max"] == expect["max"]
        return ok, json.dumps(band, ensure_ascii=False)

    if check == "finance_verdict":
        row = next((r for r in full["finance"]["rows"] if r["sku"] == expect["sku"]), None)
        return row is not None and row["verdict"] == expect["verdict"], str(row)

    if check == "risk_rule":
        matched = [
            f for f in full["findings"] if f["rule_id"] == expect["rule_id"] and expect["ref"] in f["ref_ids"]
        ]
        return bool(matched), json.dumps(matched[:1], ensure_ascii=False)

    if check == "report_sections":
        md = full["report"]["report_md"]
        missing = [section for section in expect["sections"] if section not in md]
        return not missing, f"缺失章节：{missing}" if missing else "章节齐全"

    if check == "conclusion":
        row = next((c for c in full["report"]["conclusions"] if c["sku"] == expect["sku"]), None)
        return row is not None and row["verdict"] == expect["verdict"], str(row)

    if check == "todo_contains":
        titles = " ".join(todo["title"] for todo in full["report"]["todos"])
        missing = [item for item in expect["substrings"] if item not in titles]
        return not missing, f"缺失待办类型：{missing}" if missing else "六类待办齐全"

    if check == "search_colloquial":
        result = SearchKnowledgeSkill().safe_run({"query": expect["query"], "top_k": 3})
        text = " ".join(chunk["text"] for chunk in result.data["chunks"])
        ok = result.ok and bool(result.data["chunks"]) and expect["contains"] in text
        return ok, f"expanded={result.data.get('expanded_query')}"

    if check == "parse_warnings":
        result = ParseMaterialsSkill().safe_run({"file_name": case["file"]})
        ok = result.ok and any(expect["substring"] in w for w in result.warnings)
        return ok, str(result.warnings)

    if check == "parse_error":
        result = ParseMaterialsSkill().safe_run({"file_name": case["file"]})
        return (not result.ok and result.error_type == expect["error_type"]), result.error_type or ""

    if check == "dirty_count":
        parsed = next(
            (p.data for p in full["parsed"]["raw"] if p.ok and p.data.get("file_name") == case["file"]),
            None,
        )
        if parsed is None:
            result = ParseMaterialsSkill().safe_run({"file_name": case["file"]})
            parsed = result.data if result.ok else None
        if parsed is None:
            return False, "未找到解析结果"
        return len(parsed["dirty_rows"]) >= expect["min"], f"脏数据 {len(parsed['dirty_rows'])} 行"

    if check == "gap_checklist":
        report = gap["report"]
        titles = " ".join(todo["title"] for todo in report["todos"])
        ok = (
            report is not None
            and "待补充清单" in report["report_md"]
            and bool(report["supplement_checklist"])
            and "成本报价" in titles
            and gap["extraction"]["ready_for_finance"] is False
        )
        return ok, f"supplements={len(report['supplement_checklist'])}"

    if check == "report_empty_ok":
        result = BuildReportSkill().safe_run({"extraction": {}, "finance": {}, "findings": []})
        return result.ok and "无缺口" in result.data["report_md"], "空报告渲染正常"

    if check == "database_datasets":
        infos = DatabaseSource().list_datasets()
        ok = len(infos) == expect["datasets"] and all(info.row_count >= expect["min_rows"] for info in infos)
        return ok, ", ".join(f"{info.dataset}={info.row_count}" for info in infos)

    if check == "database_pipeline":
        state = AgentRunner(MockLLMClient()).run(
            "只从数据库跑一遍选品分析",
            data_source="database",
            db_datasets=list(DATASET_TABLES),
        )
        report = state.artifacts.get("report") or {}
        metrics = report.get("metrics", {})
        ok = (
            state.status == "done"
            and metrics.get("sku_count", 0) >= expect["sku_min"]
            and metrics.get("risk_total", 0) >= expect["risk_min"]
        )
        return ok, f"status={state.status}, metrics={metrics}"

    return False, f"未知检查类型：{check}"


def run() -> dict[str, Any]:
    cases = json.loads(CASES_FILE.read_text(encoding="utf-8"))
    ctx = {"full": run_full_pipeline(), "gap": run_gap_pipeline()}
    results = []
    for case in cases:
        try:
            passed, detail = _check(case, ctx)
        except Exception as exc:  # runner 自身不能被单条 case 炸断
            passed, detail = False, f"runner 异常：{exc.__class__.__name__}: {exc}"
        results.append({**case, "passed": passed, "detail": detail})

    passed_count = sum(1 for result in results if result["passed"])
    summary = {
        "total": len(results),
        "passed": passed_count,
        "failed": len(results) - passed_count,
        "pass_rate": round(passed_count / len(results), 4),
        "by_category": {
            category: {
                "total": sum(1 for result in results if result["category"] == category),
                "passed": sum(
                    1 for result in results if result["category"] == category and result["passed"]
                ),
            }
            for category in sorted({result["category"] for result in results})
        },
        "results": results,
    }

    out_dir = RUNS_DIR / "eval"
    out_dir.mkdir(parents=True, exist_ok=True)
    report_path = out_dir / "eval_report.json"
    report_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    summary["report_path"] = str(report_path)
    return summary


if __name__ == "__main__":
    outcome = run()
    print(json.dumps({k: v for k, v in outcome.items() if k != "results"}, ensure_ascii=False, indent=2))
    for result in outcome["results"]:
        flag = "PASS" if result["passed"] else "FAIL"
        print(f"[{flag}] {result['id']} ({result['category']}) {result['name']} -- {result['detail'][:80]}")
    raise SystemExit(0 if outcome["failed"] == 0 else 1)
