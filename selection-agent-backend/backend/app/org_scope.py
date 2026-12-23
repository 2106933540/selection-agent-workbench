"""请求级组织上下文：数据库读写默认落在当前登录用户所属组织。"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar

_org_id: ContextVar[str] = ContextVar("ops_org_id", default="demo")


def current_org() -> str:
    return _org_id.get() or "demo"


def set_org(org_id: str | None) -> None:
    _org_id.set((org_id or "demo").strip() or "demo")


@contextmanager
def organization(org_id: str | None):
    token = _org_id.set((org_id or "demo").strip() or "demo")
    try:
        yield
    finally:
        _org_id.reset(token)
