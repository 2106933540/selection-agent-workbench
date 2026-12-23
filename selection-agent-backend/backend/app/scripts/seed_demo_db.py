"""从样本资料包播种 SQLite 演示库，验证数据库接入与文件接入同构。

用法：
    python -m app.scripts.seed_demo_db
    python -m app.scripts.seed_demo_db --db-path runs/selection_test.db
"""

from __future__ import annotations

import argparse
import sqlite3
from pathlib import Path

from app.config import DEMO_DB_PATH
from app.datasource.database import DATASET_TABLES
from app.schemas import MaterialDigest
from app.skills.parse_materials import ParseMaterialsSkill

SEED_FILES = [
    "竞品商品卡.txt",
    "评论摘录.csv",
    "价格表.csv",
    "供应商报价.csv",
    "退货原因.csv",
    "类目趋势笔记.md",
]

DDL = """
CREATE TABLE product_price (
    sku TEXT PRIMARY KEY,
    product_name TEXT,
    category TEXT,
    list_price REAL,
    promo_price REAL,
    platform TEXT,
    monthly_sales INTEGER,
    rating REAL
);
CREATE TABLE supplier_quote (
    sku TEXT PRIMARY KEY,
    supplier TEXT,
    cost_price REAL,
    moq INTEGER,
    lead_time_days INTEGER,
    size_chart INTEGER,
    compliance_report TEXT,
    sample_days INTEGER
);
CREATE TABLE return_reason (
    sku TEXT PRIMARY KEY,
    sales_count INTEGER,
    return_count INTEGER,
    main_reasons TEXT
);
CREATE TABLE review_snippet (
    review_id TEXT PRIMARY KEY,
    sku TEXT,
    rating INTEGER,
    platform TEXT,
    content TEXT
);
CREATE TABLE competitor_card (
    competitor_sku TEXT PRIMARY KEY,
    platform TEXT,
    category TEXT,
    title TEXT,
    price REAL,
    promo_price REAL,
    monthly_sales INTEGER,
    rating REAL,
    selling_points TEXT,
    negative_keywords TEXT
);
CREATE TABLE trend_note (
    title TEXT PRIMARY KEY,
    category TEXT,
    text TEXT,
    tags TEXT
);
"""


def _load_digests() -> list[MaterialDigest]:
    skill = ParseMaterialsSkill()
    digests: list[MaterialDigest] = []
    for file_name in SEED_FILES:
        result = skill.safe_run({"source": "file", "file_name": file_name})
        if not result.ok:
            raise RuntimeError(f"播种失败：{file_name} 解析异常：{result.error}")
        digests.append(MaterialDigest.model_validate(result.data))
    return digests


def seed_demo_db(db_path: Path | None = None) -> dict[str, int]:
    """重建演示库并返回各表行数。"""
    path = Path(db_path or DEMO_DB_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    digests = _load_digests()
    counts = {table: 0 for table in DATASET_TABLES.values()}

    conn = sqlite3.connect(str(path))
    try:
        conn.executescript(
            "\n".join(
                f"DROP TABLE IF EXISTS {table};" for table in DATASET_TABLES.values()
            )
            + "\n"
            + DDL
        )
        for digest in digests:
            if digest.prices:
                conn.executemany(
                    "INSERT OR REPLACE INTO product_price VALUES (?,?,?,?,?,?,?,?)",
                    [
                        (
                            row.sku,
                            row.product_name,
                            row.category,
                            row.list_price,
                            row.promo_price,
                            row.platform,
                            row.monthly_sales,
                            row.rating,
                        )
                        for row in digest.prices
                    ],
                )
                counts["product_price"] += len(digest.prices)
            if digest.quotes:
                conn.executemany(
                    "INSERT OR REPLACE INTO supplier_quote VALUES (?,?,?,?,?,?,?,?)",
                    [
                        (
                            row.sku,
                            row.supplier,
                            row.cost_price,
                            row.moq,
                            row.lead_time_days,
                            None if row.size_chart is None else int(row.size_chart),
                            row.compliance_report,
                            row.sample_days,
                        )
                        for row in digest.quotes
                    ],
                )
                counts["supplier_quote"] += len(digest.quotes)
            if digest.returns:
                conn.executemany(
                    "INSERT OR REPLACE INTO return_reason VALUES (?,?,?,?)",
                    [
                        (row.sku, row.sales_count, row.return_count, ";".join(row.reasons))
                        for row in digest.returns
                    ],
                )
                counts["return_reason"] += len(digest.returns)
            if digest.reviews:
                conn.executemany(
                    "INSERT OR REPLACE INTO review_snippet VALUES (?,?,?,?,?)",
                    [
                        (row.review_id, row.sku, row.rating, row.platform, row.content)
                        for row in digest.reviews
                    ],
                )
                counts["review_snippet"] += len(digest.reviews)
            if digest.competitor_cards:
                conn.executemany(
                    "INSERT OR REPLACE INTO competitor_card VALUES (?,?,?,?,?,?,?,?,?,?)",
                    [
                        (
                            row.competitor_sku,
                            row.platform,
                            row.category,
                            row.title,
                            row.price,
                            row.promo_price,
                            row.monthly_sales,
                            row.rating,
                            ";".join(row.selling_points),
                            ";".join(row.negative_keywords),
                        )
                        for row in digest.competitor_cards
                    ],
                )
                counts["competitor_card"] += len(digest.competitor_cards)
            if digest.trends:
                conn.executemany(
                    "INSERT OR REPLACE INTO trend_note VALUES (?,?,?,?)",
                    [
                        (row.title, row.category, row.text, ";".join(row.tags))
                        for row in digest.trends
                    ],
                )
                counts["trend_note"] += len(digest.trends)
        conn.commit()
    finally:
        conn.close()
    return counts


def ensure_demo_db() -> dict[str, int]:
    """默认演示库缺失或为空时自动播种；自定义数据库不自动写入。"""
    if DEMO_DB_PATH.exists():
        try:
            conn = sqlite3.connect(str(DEMO_DB_PATH))
            try:
                count = conn.execute("SELECT COUNT(*) FROM product_price").fetchone()[0]
            finally:
                conn.close()
            if count > 0:
                return {"skipped": 1}
        except sqlite3.Error:
            pass
    return seed_demo_db()


def main() -> None:
    parser = argparse.ArgumentParser(description="播种选品演示数据库")
    parser.add_argument("--db-path", type=Path, default=None)
    args = parser.parse_args()
    counts = seed_demo_db(args.db_path)
    print("演示库播种完成：")
    for table, count in counts.items():
        print(f"  {table}: {count}")


if __name__ == "__main__":
    main()
