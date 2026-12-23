"""行业包注册与运行时上下文：服装 / 美妆个护 / 3C 数码 / 通用。"""

from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from pathlib import Path
from typing import Any, Iterator

from app.config import BACKEND_DIR

PACK_ROOT = Path(__file__).resolve().parent / "industry_packs"
DEFAULT_PACK_ID = "apparel"
_CURRENT_PACK: ContextVar[str] = ContextVar("industry_pack", default=DEFAULT_PACK_ID)


def _raw_pack(pack_id: str) -> dict[str, Any]:
    path = PACK_ROOT / pack_id / "pack.json"
    return json.loads(path.read_text(encoding="utf-8"))


def available_pack_ids() -> list[str]:
    return sorted(
        path.parent.name for path in PACK_ROOT.glob("*/pack.json")
    )


def resolve_pack_id(pack_id: str | None) -> str:
    return pack_id if pack_id in available_pack_ids() else DEFAULT_PACK_ID


def current_pack_id() -> str:
    return _CURRENT_PACK.get()


@contextmanager
def pack_context(pack_id: str | None) -> Iterator[str]:
    resolved = resolve_pack_id(pack_id)
    token = _CURRENT_PACK.set(resolved)
    try:
        yield resolved
    finally:
        _CURRENT_PACK.reset(token)


def _resolve_relative(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else BACKEND_DIR / path


def get_pack(pack_id: str | None = None) -> dict[str, Any]:
    resolved = resolve_pack_id(pack_id or current_pack_id())
    raw = _raw_pack(resolved)
    pack = {**raw, "id": resolved}
    pack["paths"] = {
        key: _resolve_relative(value) for key, value in (raw.get("paths") or {}).items()
    }
    return pack


def pack_path(pack_id: str | None, key: str, default: str = "") -> Path:
    pack = get_pack(pack_id)
    path = pack.get("paths", {}).get(key)
    if path is None:
        return _resolve_relative(default) if default else Path()
    return path


def list_packs_public() -> list[dict[str, Any]]:
    items = []
    for pack_id in available_pack_ids():
        pack = get_pack(pack_id)
        items.append({
            "id": pack_id,
            "name": pack.get("name", pack_id),
            "short_name": pack.get("short_name", pack_id),
            "description": pack.get("description", ""),
            "demo_product": pack.get("demo_product") or {},
            "labels": pack.get("labels") or {},
            "review_themes": pack.get("review_themes") or {},
            "market_template": pack.get("market_template") or {},
            "review": pack.get("review") or {},
            "review_keywords": pack.get("review_keywords") or {},
        })
    return items


def current_pack() -> dict[str, Any]:
    return get_pack()


def current_pack_labels() -> dict[str, Any]:
    return current_pack().get("labels") or {}


def scenario_path() -> Path:
    return pack_path(None, "scenario", "app/scenario.json")


def selection_rules_path() -> Path:
    return pack_path(None, "selection_rules", "app/rules/selection_rules.json")


def listing_rules_path() -> Path:
    return pack_path(None, "listing_rules", "app/rules/listing_rules.json")


def sample_dir() -> Path:
    return pack_path(None, "samples", "app/data/samples")


def knowledge_dir() -> Path:
    return pack_path(None, "knowledge", "app/data/knowledge")
