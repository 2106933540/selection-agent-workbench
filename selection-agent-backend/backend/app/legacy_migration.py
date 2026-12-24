"""把旧 SQLite 工作流/工作区数据复制到平台库。

旧库默认是 backend/runs/workflows.sqlite3。脚本可重复执行：已存在的目标主键会跳过，
不会覆盖平台库中后续产生的数据。
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path
from typing import Any

from sqlalchemy import text

from app.config import RUNS_DIR
from app.platform_db import Base, get_engine, session_scope

TABLE_ORDER = [
    "workflows", "workflow_steps", "workflow_events", "artifacts", "evidence",
    "approvals", "handoffs", "reminders", "workspace_meta", "products",
    "materials", "tasks", "agent_runs", "feedback", "competitor_snapshots",
]
PRIMARY_KEYS = {
    "workflows": "id", "workflow_steps": "id", "workflow_events": "id", "artifacts": "id",
    "evidence": "id", "approvals": "id", "handoffs": "id", "reminders": "id",
    "workspace_meta": "key", "products": "id", "materials": "id", "tasks": "id",
    "agent_runs": "id", "feedback": "id", "competitor_snapshots": "id",
}


def migrate_legacy_sqlite(source: str | Path | None = None, *, dry_run: bool = False) -> dict[str, Any]:
    source_path = Path(source) if source else RUNS_DIR / "workflows.sqlite3"
    if not source_path.is_file():
        return {"source": str(source_path), "status": "skipped", "reason": "legacy database not found", "tables": {}}
    source_conn = sqlite3.connect(str(source_path))
    source_conn.row_factory = sqlite3.Row
    tables: dict[str, dict[str, int]] = {}
    try:
        source_tables = {row["name"] for row in source_conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        target_tables = Base.metadata.tables
        for table_name in TABLE_ORDER:
            target = target_tables.get(table_name)
            if target is None or table_name not in source_tables:
                continue
            pk = PRIMARY_KEYS[table_name]
            target_columns = {column.name for column in target.columns}
            rows = source_conn.execute(f"SELECT * FROM {table_name}").fetchall()
            inserted = 0
            skipped = 0
            for row in rows:
                data: dict[str, Any] = {key: row[key] for key in row.keys() if key in target_columns}
                if dry_run:
                    inserted += 1
                    continue
                with session_scope() as db:
                    exists = db.execute(target.select().where(target.c[pk] == data.get(pk))).first()
                    if exists:
                        skipped += 1
                        continue
                    db.execute(target.insert().values(**data))
                    inserted += 1
            tables[table_name] = {"source": len(rows), "inserted": inserted, "skipped": skipped}
    finally:
        source_conn.close()
    engine = get_engine()
    if not dry_run and engine.dialect.name == "postgresql":
        with session_scope() as db:
            for table_name in ("workflow_steps", "workflow_events"):
                db.execute(text(
                    f"SELECT setval(pg_get_serial_sequence('{table_name}', 'id'), "
                    f"COALESCE((SELECT MAX(id) FROM {table_name}), 1), true)"
                ))
    return {"source": str(source_path), "target": str(engine.url), "status": "dry-run" if dry_run else "ok", "tables": tables}


def main() -> None:
    parser = argparse.ArgumentParser(description="迁移旧 workflows.sqlite3 到平台库")
    parser.add_argument("--source", default="", help="旧 SQLite 文件，默认 backend/runs/workflows.sqlite3")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()
    import json
    print(json.dumps(migrate_legacy_sqlite(args.source or None, dry_run=args.dry_run), ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
