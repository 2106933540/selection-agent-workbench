"""请求级 LLM usage 上下文：覆盖路由、聊天、Agent 主循环和运营对话。"""

from __future__ import annotations

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

from app.usage import merge_usage

_CURRENT_USAGE: ContextVar[dict[str, Any] | None] = ContextVar("llm_usage_scope", default=None)


@contextmanager
def usage_scope() -> Iterator[dict[str, Any]]:
    """在请求/运行内收集所有 DeepSeek 调用的 usage。

    嵌套作用域共享最外层字典，避免聊天内调用 AgentRunner 时丢失用量。
    """
    current = _CURRENT_USAGE.get()
    if current is not None:
        yield current
        return
    data: dict[str, Any] = {}
    token = _CURRENT_USAGE.set(data)
    try:
        yield data
    finally:
        try:
            _CURRENT_USAGE.reset(token)
        except ValueError:
            # Starlette 的同步流可能在不同上下文中迭代；此时清理当前上下文即可。
            _CURRENT_USAGE.set(None)


def record_usage(usage: dict[str, Any] | None) -> None:
    if not isinstance(usage, dict):
        return
    target = _CURRENT_USAGE.get()
    if target is not None:
        merge_usage(target, usage)
