"""DeepSeek 客户端：OpenAI 兼容 function calling，httpx 直连无重型 SDK。

含超时控制、瞬时错误重试一次、工具参数 JSON 解析失败的容错回灌，
与 MockLLMClient 输出同构的 ChatMessage。
"""

from __future__ import annotations

import json
import uuid
from typing import Any

import httpx

from app.config import settings
from app.llm.base import ChatMessage, ToolCall
from app.usage_tracker import record_usage


class DeepSeekClient:
    label = "deepseek"

    def __init__(self, api_key: str, base_url: str, model: str) -> None:
        self._api_key = api_key
        self._url = base_url.rstrip("/") + "/chat/completions"
        self._model = model

    def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]],
        context: dict[str, Any] | None = None,
    ) -> ChatMessage:
        payload = {
            "model": self._model,
            "messages": [m.to_wire() for m in messages],
            "tools": tools,
            "tool_choice": "auto",
            "temperature": 0.2,
            "stream": False,
        }
        headers = {"Authorization": f"Bearer {self._api_key}", "Content-Type": "application/json"}

        raw = self._post_with_retry(payload, headers)
        usage = raw.get("usage")
        record_usage(usage)
        choice = raw["choices"][0]["message"]
        return self._to_chat_message(choice, usage)

    def _post_with_retry(self, payload: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(settings.llm_max_retry + 1):
            try:
                with httpx.Client(timeout=settings.llm_timeout_seconds) as client:
                    resp = client.post(self._url, json=payload, headers=headers)
                resp.raise_for_status()
                return resp.json()
            except (httpx.TimeoutException, httpx.TransportError) as exc:
                last_exc = exc  # 网络/超时类瞬时错误可重试
            except httpx.HTTPStatusError as exc:
                if exc.response.status_code in (429, 500, 502, 503, 504):
                    last_exc = exc
                else:
                    raise
        raise ConnectionError(f"DeepSeek 调用重试后仍失败：{last_exc}")

    @staticmethod
    def _to_chat_message(raw_msg: dict[str, Any], usage: dict[str, Any] | None = None) -> ChatMessage:
        tool_calls: list[ToolCall] = []
        for raw_call in raw_msg.get("tool_calls") or []:
            fn = raw_call.get("function", {})
            name = fn.get("name", "")
            try:
                arguments = json.loads(fn.get("arguments") or "{}")
            except json.JSONDecodeError:
                # 参数非法：给空参，由 Skill 校验返回结构化错误后回灌模型修正
                arguments = {"_parse_error": True, "_raw": fn.get("arguments", "")}
            tool_calls.append(
                ToolCall(call_id=raw_call.get("id") or f"call_{uuid.uuid4().hex[:10]}", name=name, arguments=arguments)
            )
        return ChatMessage(
            role="assistant",
            content=raw_msg.get("content") or "",
            tool_calls=tool_calls,
            usage=usage,
        )
