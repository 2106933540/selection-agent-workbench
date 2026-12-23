"""数据库接入：数据集完整性、字段同构、混合模式去重与解析失败路径。"""

from __future__ import annotations

from pathlib import Path

import pytest

from app.datasource.database import DATASET_TABLES, DatabaseSource, DatabaseSourceError
from app.datasource.files import resolve_selection
from app.scripts.seed_demo_db import seed_demo_db
from app.skills.parse_materials import ParseMaterialsSkill


@pytest.fixture()
def db(tmp_path: Path) -> DatabaseSource:
    path = tmp_path / "selection_test.db"
    seed_demo_db(path)
    return DatabaseSource(database_url=f"sqlite:///{path.as_posix()}")


def test_seeded_database_has_all_datasets(db: DatabaseSource):
    infos = {info.dataset: info for info in db.list_datasets()}
    assert set(infos) == set(DATASET_TABLES)
    assert infos["price_list"].row_count == 5
    assert infos["supplier_quote"].row_count == 5
    assert infos["return_reason"].row_count == 5
    assert infos["review"].row_count == 12
    assert infos["competitor_card"].row_count == 15
    assert infos["trend_note"].row_count == 5


def test_database_digest_is_isomorphic_with_file_digest(db: DatabaseSource):
    quote = db.load("supplier_quote")
    assert quote.source == "database"
    assert quote.material_type == "supplier_quote"
    assert quote.record_count == 5
    assert quote.quotes[0].sku.startswith("SKU-")
    assert quote.quotes[0].cost_price is not None

    review = db.load("review")
    assert review.source == "database"
    assert review.record_count == 12
    assert review.reviews[0].rating is not None

    card = db.load("competitor_card")
    assert card.record_count == 15
    assert card.competitor_cards[0].selling_points


def test_parse_materials_supports_database_source(db: DatabaseSource, monkeypatch):
    monkeypatch.setattr("app.skills.parse_materials.DatabaseSource", lambda: db)
    result = ParseMaterialsSkill().safe_run({"source": "database", "dataset": "price_list"})
    assert result.ok is True
    assert result.data["source"] == "database"
    assert result.data["record_count"] == 5
    assert len(result.data["prices"]) == 5


def test_parse_materials_rejects_unknown_dataset():
    result = ParseMaterialsSkill().safe_run({"source": "database", "dataset": "orders"})
    assert result.ok is False
    assert result.error_type == "validation_error"


def test_unknown_dataset_query_raises(db: DatabaseSource):
    with pytest.raises(DatabaseSourceError):
        db.load("drop_table")


def test_mixed_mode_prefers_files_and_dedupes():
    files, datasets, warnings = resolve_selection(
        "mixed",
        ["价格表.csv", "评论摘录.csv"],
        list(DATASET_TABLES),
    )
    assert "price_list" not in datasets
    assert "review" not in datasets
    assert "supplier_quote" in datasets
    assert warnings and "避免重复统计" in warnings[0]


def test_mixed_mode_respects_uploaded_file_type_override():
    files, datasets, _ = resolve_selection(
        "mixed",
        ["上传资料.csv"],
        ["price_list", "review"],
        {"上传资料.csv": "price_list"},
    )
    assert files == ["上传资料.csv"]
    assert "price_list" not in datasets
    assert "review" in datasets


def test_database_mode_ignores_files():
    files, datasets, _ = resolve_selection("database", ["价格表.csv"], ["price_list"])
    assert files == []
    assert datasets == ["price_list"]


def test_file_mode_ignores_database():
    files, datasets, _ = resolve_selection("file", ["价格表.csv"], ["price_list"])
    assert files == ["价格表.csv"]
    assert datasets == []
