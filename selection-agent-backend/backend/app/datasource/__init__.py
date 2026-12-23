"""数据接入层：文件与数据库两种 Source 并行，统一产出 MaterialDigest。"""

from app.datasource.database import DATASET_TABLES, DatabaseSource, DatabaseSourceError, DatasetInfo
from app.datasource.files import infer_material_type, resolve_selection

__all__ = [
    "DATASET_TABLES",
    "DatabaseSource",
    "DatabaseSourceError",
    "DatasetInfo",
    "infer_material_type",
    "resolve_selection",
]
