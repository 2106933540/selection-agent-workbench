"""文件 / 数据库混合接入的选择规则。

混合模式（mixed）下同类资料以文件优先、数据库补齐缺失类型，避免同一 SKU
在价格表、退货表里被重复统计。
"""

from __future__ import annotations

from app.datasource.database import DATASET_TABLES
from app.scenario import load_scenario

DATA_SOURCE_MODES = {"file", "database", "mixed"}


def infer_material_type(file_name: str) -> str:
    name = (file_name or "").lower()
    for spec in load_scenario().materials:
        if any(keyword.lower() in name for keyword in spec.keywords):
            return spec.type
    return "generic"


def resolve_selection(
    data_source: str,
    file_names: list[str] | None,
    db_datasets: list[str] | None,
    file_types: dict[str, str] | None = None,
) -> tuple[list[str], list[str], list[str]]:
    """返回 (实际文件列表, 实际数据库数据集, 提示信息)。"""
    mode = data_source if data_source in DATA_SOURCE_MODES else "file"
    files = list(dict.fromkeys(file_names or [])) if mode != "database" else []
    datasets = list(dict.fromkeys(db_datasets or [])) if mode != "file" else []
    warnings: list[str] = []
    type_overrides = file_types or {}

    unknown = [dataset for dataset in datasets if dataset not in DATASET_TABLES]
    if unknown:
        warnings.append(f"未知数据集已忽略：{', '.join(unknown)}")
        datasets = [dataset for dataset in datasets if dataset in DATASET_TABLES]

    if mode == "mixed" and files and datasets:
        covered = {
            type_overrides.get(name) or infer_material_type(name)
            for name in files
        }
        skipped = [dataset for dataset in datasets if dataset in covered]
        datasets = [dataset for dataset in datasets if dataset not in covered]
        if skipped:
            warnings.append(
                f"混合模式：{', '.join(skipped)} 已由文件资料提供，数据库同类数据自动跳过以避免重复统计"
            )
    return files, datasets, warnings
