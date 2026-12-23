"""RPA 脚本：选品分析结果交接导出。

企业内网常见的"文件交换型 RPA"：Agent 跑完后，把待办按责任人拆成 CSV、
按日期归档到共享目录（NAS 场景），并生成商品/采购团队可直接跟进的沟通话术。
不依赖 UI 模拟，比 pyautogui 稳定，可被 Windows 计划任务定时调用。

用法：
    python -m app.scripts.export_handoff --run-json runs/<session>.json --out runs/handoff
"""

from __future__ import annotations

import argparse
import csv
import json
from datetime import datetime
from pathlib import Path
from typing import Any

MODE_LABEL = {"auto": "AI 自动执行", "assist": "AI 辅助", "review": "人工复核"}

FOLLOWUP_TEMPLATE = {
    "S001": "您好，关于 {title}：我们正在与供应商重新核算成本与报价，目标在保证品质的前提下把毛利做到选品红线以上，确认后同步最终方案。",
    "S002": "您好，关于 {title}：首单将改为小单试销并压降起订量，先验证动销与退货率，再决定是否追单。",
    "S003": "您好，关于 {title}：我们会复核退货原因和差评关键词，补齐规格与详情页说明后再安排上架。",
    "S004": "您好，关于 {title}：该品类存在低价竞争，我们会用差异化卖点和组合装应对，不做正面降价。",
    "S005": "您好，关于 {title}：请供应商确认交期并补齐规格、合规检测资料后再进入主推池。",
}


def export_handoff(report: dict[str, Any], out_dir: str | Path) -> dict[str, Any]:
    """把报告中的待办按责任人拆 CSV 归档，并生成话术与清单文件。"""
    out_root = Path(out_dir)
    date_folder = datetime.strptime(report["generated_at"], "%Y-%m-%d %H:%M").strftime("%Y%m%d")
    target = out_root / date_folder
    target.mkdir(parents=True, exist_ok=True)

    todos = report.get("todos", [])
    grouped: dict[str, list[dict[str, Any]]] = {}
    for todo in todos:
        grouped.setdefault(todo["owner"], []).append(todo)

    csv_files: list[str] = []
    for owner, items in grouped.items():
        safe_owner = owner.replace("/", "、").replace("\\", "、")
        file_path = target / f"待办_{safe_owner}.csv"
        with file_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(
                f, fieldnames=["priority", "title", "owner", "due", "mode", "source_rule", "ref_ids"]
            )
            writer.writeheader()
            for item in items:
                writer.writerow(
                    {
                        "priority": item["priority"],
                        "title": item["title"],
                        "owner": item["owner"],
                        "due": item["due"],
                        "mode": MODE_LABEL.get(item["mode"], item["mode"]),
                        "source_rule": item["source_rule"],
                        "ref_ids": " ".join(item.get("ref_ids", [])),
                    }
                )
        csv_files.append(str(file_path))

    scripts_path = target / "选品跟进话术.txt"
    with scripts_path.open("w", encoding="utf-8") as f:
        f.write(f"# 选品跟进话术（生成于 {report['generated_at']}）\n\n")
        for todo in todos:
            template = FOLLOWUP_TEMPLATE.get(
                todo["source_rule"],
                "您好，关于 {title}：我们已纳入本轮选品待办，正在按责任人和截止时间跟进。",
            )
            f.write(f"[{todo['priority']}] {todo['title']}\n{template.format(title=todo['title'])}\n\n")

    manifest = {
        "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "report_generated_at": report["generated_at"],
        "todo_total": len(todos),
        "owner_count": len(grouped),
        "csv_files": csv_files,
        "script_file": str(scripts_path),
    }
    manifest_path = target / "manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    manifest["manifest_file"] = str(manifest_path)
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description="选品 Agent 结果交接导出（RPA）")
    parser.add_argument("--run-json", required=True, help="Agent 会话产出的报告 JSON 路径")
    parser.add_argument("--out", default="runs/handoff", help="归档根目录")
    args = parser.parse_args()

    report = json.loads(Path(args.run_json).read_text(encoding="utf-8"))
    manifest = export_handoff(report, args.out)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
