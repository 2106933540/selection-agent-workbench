"""只读数据库接入：把表/视图记录转换成与文件解析一致的 MaterialDigest。

默认使用内置 SQLite 演示库；生产环境可把 DATABASE_URL 换成只读副本或数据中台
视图，只需保证表名与字段契约一致。Agent 不执行任意 SQL，数据集与表名均走白名单。
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.config import DEMO_DB_PATH, settings
from app.scenario import load_scenario
from app.schemas import (
    CompetitorCard,
    MaterialDigest,
    PriceRow,
    ReturnRow,
    ReviewSnippet,
    SupplierQuote,
    TrendNote,
)

DATASET_TABLES = {
    "price_list": "product_price",
    "supplier_quote": "supplier_quote",
    "return_reason": "return_reason",
    "review": "review_snippet",
    "competitor_card": "competitor_card",
    "trend_note": "trend_note",
}


class DatabaseSourceError(RuntimeError):
    """数据库不可用 / 数据集非法 / 非 SQLite 连接未适配。"""


class DatasetInfo(BaseModel):
    dataset: str
    label: str
    table: str
    row_count: int
    source: str = "database"


class DatabaseSource:
    def __init__(
        self,
        database_url: str | None = None,
        read_only: bool | None = None,
        row_limit: int | None = None,
    ) -> None:
        self.database_url = database_url or settings.database_url
        self.read_only = settings.db_read_only if read_only is None else read_only
        self.row_limit = row_limit or settings.db_row_limit

    # ------------------------------------------------------------ connection
    @property
    def path(self) -> Path:
        prefix = "sqlite:///"
        if not self.database_url.startswith(prefix):
            raise DatabaseSourceError(
                "当前内置适配器为 SQLite。生产环境可替换为只读副本/数据中台适配器，"
                "或安装对应驱动后扩展 DatabaseSource。"
            )
        return Path(self.database_url[len(prefix) :])

    def _connect(self) -> sqlite3.Connection:
        path = self.path
        if not path.exists():
            raise DatabaseSourceError(
                f"数据库文件不存在：{path}。请先运行 python -m app.scripts.seed_demo_db"
            )
        uri = f"{path.as_uri()}?mode=ro" if self.read_only else str(path)
        conn = sqlite3.connect(uri, uri=True, timeout=5)
        conn.row_factory = sqlite3.Row
        return conn

    def status(self) -> dict[str, Any]:
        try:
            path = self.path
            return {
                "available": path.exists(),
                "database_url": self.database_url,
                "path": str(path),
                "read_only": self.read_only,
            }
        except DatabaseSourceError as exc:
            return {"available": False, "database_url": self.database_url, "error": str(exc)}

    # -------------------------------------------------------------- datasets
    def list_datasets(self) -> list[DatasetInfo]:
        try:
            conn = self._connect()
        except (DatabaseSourceError, sqlite3.Error):
            return []
        try:
            infos: list[DatasetInfo] = []
            for dataset, table in DATASET_TABLES.items():
                try:
                    count = conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                except sqlite3.Error:
                    count = 0
                infos.append(
                    DatasetInfo(
                        dataset=dataset,
                        label=load_scenario().material_label(dataset),
                        table=table,
                        row_count=int(count),
                    )
                )
            return infos
        finally:
            conn.close()

    # ------------------------------------------------------------------ load
    def load(self, dataset: str) -> MaterialDigest:
        if dataset not in DATASET_TABLES:
            raise DatabaseSourceError(f"未知数据集：{dataset}")
        table = DATASET_TABLES[dataset]
        try:
            conn = self._connect()
        except (DatabaseSourceError, sqlite3.Error) as exc:
            raise DatabaseSourceError(str(exc)) from exc
        try:
            try:
                rows = conn.execute(
                    f"SELECT * FROM {table} LIMIT ?", (self.row_limit,)
                ).fetchall()
            except sqlite3.Error as exc:
                raise DatabaseSourceError(f"查询 {table} 失败：{exc}") from exc
        finally:
            conn.close()

        warnings: list[str] = []
        if len(rows) >= self.row_limit:
            warnings.append(f"{table} 达到单次读取上限 {self.row_limit} 行，建议增量同步或缩小范围")

        digest = MaterialDigest(
            file_id=f"db_{dataset}",
            file_name=f"数据库:{load_scenario().material_label(dataset)}",
            source="database",
            material_type=dataset,
            record_count=len(rows),
            warnings=warnings,
            confidence=0.99,
        )
        for row in rows:
            self._append(digest, dataset, row)
        return digest

    # ------------------------------------------------------------- converters
    def _append(self, digest: MaterialDigest, dataset: str, row: sqlite3.Row) -> None:
        if dataset == "price_list":
            digest.prices.append(
                PriceRow(
                    sku=row["sku"],
                    product_name=row["product_name"] or "",
                    category=row["category"] or "",
                    list_price=self._float(row["list_price"]),
                    promo_price=self._float(row["promo_price"]),
                    platform=row["platform"] or "",
                    monthly_sales=self._int(row["monthly_sales"]),
                    rating=self._float(row["rating"]),
                )
            )
        elif dataset == "supplier_quote":
            digest.quotes.append(
                SupplierQuote(
                    sku=row["sku"],
                    supplier=row["supplier"] or "",
                    cost_price=self._float(row["cost_price"]),
                    moq=self._int(row["moq"]),
                    lead_time_days=self._int(row["lead_time_days"]),
                    size_chart=bool(row["size_chart"]) if row["size_chart"] is not None else None,
                    compliance_report=row["compliance_report"] or "",
                    sample_days=self._int(row["sample_days"]),
                )
            )
        elif dataset == "return_reason":
            sales = self._int(row["sales_count"])
            returns = self._int(row["return_count"])
            digest.returns.append(
                ReturnRow(
                    sku=row["sku"],
                    sales_count=sales,
                    return_count=returns,
                    return_rate=round(returns / sales, 4) if sales and returns is not None else None,
                    reasons=self._split(row["main_reasons"]),
                )
            )
        elif dataset == "review":
            digest.reviews.append(
                ReviewSnippet(
                    review_id=row["review_id"],
                    sku=row["sku"] or "",
                    rating=self._int(row["rating"]),
                    platform=row["platform"] or "",
                    content=row["content"] or "",
                )
            )
        elif dataset == "competitor_card":
            digest.competitor_cards.append(
                CompetitorCard(
                    competitor_sku=row["competitor_sku"],
                    platform=row["platform"] or "",
                    category=row["category"] or "",
                    title=row["title"] or "",
                    price=self._float(row["price"]),
                    promo_price=self._float(row["promo_price"]),
                    monthly_sales=self._int(row["monthly_sales"]),
                    rating=self._float(row["rating"]),
                    selling_points=self._split(row["selling_points"]),
                    negative_keywords=self._split(row["negative_keywords"]),
                )
            )
        elif dataset == "trend_note":
            digest.trends.append(
                TrendNote(
                    title=row["title"] or "",
                    category=row["category"] or "",
                    text=row["text"] or "",
                    tags=self._split(row["tags"]),
                )
            )

    @staticmethod
    def _float(value: Any) -> float | None:
        return None if value is None or value == "" else float(value)

    @staticmethod
    def _int(value: Any) -> int | None:
        return None if value is None or value == "" else int(value)

    @staticmethod
    def _split(value: Any) -> list[str]:
        text = str(value or "").strip()
        if not text:
            return []
        return [item.strip() for item in text.replace("；", ";").replace("、", ";").split(";") if item.strip()]


def default_database_source() -> DatabaseSource:
    return DatabaseSource()


__all__ = [
    "DATASET_TABLES",
    "DatabaseSource",
    "DatabaseSourceError",
    "DatasetInfo",
    "DEMO_DB_PATH",
]
