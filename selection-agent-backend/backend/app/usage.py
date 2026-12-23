"""模型用量与成本估算。用量来自模型响应 usage；成本按本机费率估算。"""

from __future__ import annotations

from typing import Any

from app.config import settings

_TOKEN_KEYS = (
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "prompt_cache_hit_tokens",
    "prompt_cache_miss_tokens",
)


def merge_usage(target: dict[str, Any], extra: dict[str, Any] | None) -> dict[str, Any]:
    """把一次模型调用的 usage 累加到目标字典。"""
    if not isinstance(extra, dict):
        return target
    for key in _TOKEN_KEYS:
        value = extra.get(key)
        if isinstance(value, (int, float)):
            target[key] = target.get(key, 0) + value
    return target


def usage_cost(usage: dict[str, Any] | None) -> float:
    """按本机配置的输入/输出百万 token 单价估算成本。"""
    if not usage:
        return 0.0
    prompt = float(usage.get("prompt_tokens") or 0)
    completion = float(usage.get("completion_tokens") or 0)
    return round(
        prompt * float(settings.llm_input_price_per_million) / 1_000_000
        + completion * float(settings.llm_output_price_per_million) / 1_000_000,
        6,
    )


def usage_summary(usage: dict[str, Any] | None) -> dict[str, Any]:
    data = dict(usage or {})
    data["cost"] = usage_cost(data)
    data["currency"] = settings.llm_price_currency
    data["pricing_configured"] = bool(
        settings.llm_input_price_per_million or settings.llm_output_price_per_million
    )
    return data
