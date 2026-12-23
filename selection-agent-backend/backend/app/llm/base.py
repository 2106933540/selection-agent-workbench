"""LLM 通信协议与消息结构（OpenAI 兼容语义的最小子集）。"""

from __future__ import annotations

from typing import Any, Protocol


class ToolCall:
    """模型请求执行的一次工具调用。"""

    def __init__(self, call_id: str, name: str, arguments: dict[str, Any]) -> None:
        self.call_id = call_id
        self.name = name
        self.arguments = arguments

    def model_dump(self) -> dict[str, Any]:
        return {"id": self.call_id, "name": self.name, "arguments": self.arguments}


class ChatMessage:
    def __init__(
        self,
        role: str,
        content: str = "",
        tool_calls: list[ToolCall] | None = None,
        tool_call_id: str | None = None,
        name: str | None = None,
        usage: dict[str, Any] | None = None,
    ) -> None:
        self.role = role
        self.content = content
        self.tool_calls = tool_calls or []
        self.tool_call_id = tool_call_id
        self.name = name
        self.usage = usage

    def to_wire(self) -> dict[str, Any]:
        """转成 OpenAI 兼容接口的请求体格式。"""
        msg: dict[str, Any] = {"role": self.role, "content": self.content or ""}
        if self.tool_calls:
            msg["tool_calls"] = [
                {
                    "id": tc.call_id,
                    "type": "function",
                    "function": {"name": tc.name, "arguments": __import__("json").dumps(tc.arguments, ensure_ascii=False)},
                }
                for tc in self.tool_calls
            ]
        if self.tool_call_id:
            msg["tool_call_id"] = self.tool_call_id
        if self.name:
            msg["name"] = self.name
        return msg

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "ChatMessage":
        """从落盘的 model_dump 结果还原；tool_calls 必须还原成 ToolCall 对象。"""
        calls = [
            ToolCall(
                call_id=item.get("id", ""),
                name=item.get("name", ""),
                arguments=item.get("arguments") or {},
            )
            for item in raw.get("tool_calls") or []
        ]
        return cls(
            role=raw.get("role", ""),
            content=raw.get("content", "") or "",
            tool_calls=calls,
            tool_call_id=raw.get("tool_call_id"),
            name=raw.get("name"),
            usage=raw.get("usage"),
        )

    def model_dump(self) -> dict[str, Any]:
        data = {
            "role": self.role,
            "content": self.content,
            "tool_calls": [tc.model_dump() for tc in self.tool_calls],
            "tool_call_id": self.tool_call_id,
            "name": self.name,
        }
        if self.usage:
            data["usage"] = self.usage
        return data


class LLMClient(Protocol):
    def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]],
        context: dict[str, Any] | None = None,
    ) -> ChatMessage: ...
