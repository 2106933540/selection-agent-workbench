"""旧存储使用的 DB-API 风格适配层。

工作流和工作区代码大量使用 ``conn.execute(sql, ? params)``、``row["col"]`` 和
``INSERT OR REPLACE``。这里把这些调用映射到 SQLAlchemy，并对 PostgreSQL 做最小语法翻译，
从而让同一份业务代码同时运行在 SQLite 和 PostgreSQL。
"""

from __future__ import annotations

import re
from typing import Any

from sqlalchemy import text

from app.platform_db import get_engine

_PRIMARY_KEYS = {
    "workflows": "id",
    "workflow_steps": "id",
    "workflow_events": "id",
    "artifacts": "id",
    "evidence": "id",
    "approvals": "id",
    "handoffs": "id",
    "reminders": "id",
    "workspace_meta": "key",
    "products": "id",
    "materials": "id",
    "tasks": "id",
    "agent_runs": "id",
    "feedback": "id",
    "competitor_snapshots": "id",
}

_UPSERT_RE = re.compile(
    r"(?is)^\s*INSERT\s+OR\s+REPLACE\s+INTO\s+([A-Za-z_]\w*)\s*\(([^)]*)\)\s*VALUES\s*"
)
_IGNORE_RE = re.compile(r"(?is)^\s*INSERT\s+OR\s+IGNORE\s+INTO\s+([A-Za-z_]\w*)\s*")


class CompatRow(dict[str, Any]):
    """同时支持 row["col"]、row[0] 和 dict(row) 的行对象。"""

    def __getitem__(self, key: Any) -> Any:
        if isinstance(key, int):
            return list(self.values())[key]
        return super().__getitem__(key)


class CompatResult:
    def __init__(self, result: Any) -> None:
        self._result = result

    @staticmethod
    def _row(row: Any) -> CompatRow | None:
        if row is None:
            return None
        return CompatRow(dict(row._mapping))

    def fetchone(self) -> CompatRow | None:
        return self._row(self._result.fetchone())

    def fetchall(self) -> list[CompatRow]:
        return [self._row(row) for row in self._result.fetchall() if row is not None]

    def __iter__(self):
        return iter(self.fetchall())

    @property
    def rowcount(self) -> int:
        return int(self._result.rowcount or 0)

    def close(self) -> None:
        self._result.close()


class CompatConnection:
    def __init__(self) -> None:
        self._conn = get_engine().connect()
        self._transaction = self._conn.begin()
        self.dialect = self._conn.dialect.name

    def _translate(self, sql: str) -> str:
        if self.dialect == "postgresql":
            sql = sql.replace("IFNULL(", "COALESCE(")
            upsert = _UPSERT_RE.match(sql)
            if upsert:
                table = upsert.group(1)
                columns = [item.strip() for item in upsert.group(2).split(",") if item.strip()]
                pk = _PRIMARY_KEYS.get(table, "id")
                rest = sql[upsert.end():].lstrip()
                new_sql = f"INSERT INTO {table} ({', '.join(columns)}) VALUES {rest}"
                updates = [f"{column}=EXCLUDED.{column}" for column in columns if column != pk]
                if updates:
                    return new_sql + f" ON CONFLICT ({pk}) DO UPDATE SET " + ", ".join(updates)
                return new_sql + f" ON CONFLICT ({pk}) DO NOTHING"
            ignore = _IGNORE_RE.match(sql)
            if ignore:
                table = ignore.group(1)
                rest = sql[ignore.end():]
                return f"INSERT INTO {table} {rest} ON CONFLICT DO NOTHING"
        return sql

    def execute(self, sql: str, params: Any = None) -> CompatResult:
        statement = self._translate(sql.strip())
        bind: dict[str, Any]
        if isinstance(params, dict):
            bind = dict(params)
        elif params is None:
            bind = {}
        else:
            values = list(params)
            parts = statement.split("?")
            if len(parts) - 1 != len(values):
                raise ValueError("SQL 占位符数量与参数数量不一致")
            statement = "".join(part + f":p{index}" for index, part in enumerate(parts[:-1])) + parts[-1]
            bind = {f"p{index}": value for index, value in enumerate(values)}
        return CompatResult(self._conn.execute(text(statement), bind))

    def __enter__(self) -> "CompatConnection":
        return self

    def __exit__(self, exc_type: Any, exc: Any, _tb: Any) -> bool:
        try:
            if exc_type is None:
                self._transaction.commit()
            else:
                self._transaction.rollback()
        finally:
            self._conn.close()
        return False


def connect() -> CompatConnection:
    return CompatConnection()
