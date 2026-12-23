"""RPA 交接脚本：按责任人拆 CSV、话术生成、manifest 校验。"""

import csv
import json

from app.scripts.export_handoff import export_handoff
from tests.helpers import run_full_pipeline


def test_export_handoff_creates_dated_artifacts(tmp_path):
    report = run_full_pipeline()["report"]
    manifest = export_handoff(report, tmp_path)

    assert manifest["todo_total"] == len(report["todos"])
    # 日期目录 + manifest
    manifest_data = json.loads((tmp_path / "20261214" / "manifest.json").read_text(encoding="utf-8"))
    assert manifest_data["owner_count"] >= 2

    # 每个责任人一份 CSV，行数之和等于待办总数
    csv_rows = 0
    for csv_file in manifest["csv_files"]:
        with open(csv_file, encoding="utf-8-sig", newline="") as f:
            csv_rows += sum(1 for _ in csv.DictReader(f))
    assert csv_rows == manifest["todo_total"]

    # 话术文件包含高优场景模板
    script_text = (tmp_path / "20261214" / "选品跟进话术.txt").read_text(encoding="utf-8")
    assert "选品跟进话术" in script_text
    assert "P0" in script_text
