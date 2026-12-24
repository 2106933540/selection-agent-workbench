"""岗位 Copilot 的工具调用循环。

这里不绑定具体业务工具：上层传入模型客户端、消息、工具 schema 和执行器。
循环会真实执行模型返回的 tool_calls，把 Tool 消息回灌，直到模型给出最终回答。
"""

from __future__ import annotations

import json
from typing import Any, Callable

from app.llm import ChatMessage

ToolExecutor = Callable[[str, dict[str, Any]], dict[str, Any]]
MAX_TOOL_STEPS = 4
MAX_TOOL_RESULT_CHARS = 16000

COPILOT_TOOL_SCHEMAS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "get_selection_facts",
            "description": "读取当前选品会话的事实，包括指标、SKU 结论、风险、数据缺口、待办、商品成本和财务行。需要核对具体 SKU 或数字时调用，不要凭记忆编造。",
            "parameters": {
                "type": "object",
                "properties": {
                    "section": {
                        "type": "string",
                        "enum": ["all", "metrics", "conclusions", "findings", "data_gaps", "todos", "products", "finance"],
                        "description": "要读取的上下文分区，默认 all",
                    },
                    "sku": {"type": "string", "description": "可选，只读取该 SKU 的结论、商品或财务行"},
                },
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_knowledge",
            "description": "检索当前行业包的选品 SOP、类目趋势和竞品知识库，返回可引用的文档标题、来源和片段。",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "检索问题，例如 这个类目压货的风险阈值是什么"},
                    "top_k": {"type": "integer", "description": "返回条数，默认 3", "default": 3},
                },
                "required": ["query"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "propose_ui_action",
            "description": "向用户提出一个可执行动作。不会直接执行，也不会自动审批或发布；前端会展示按钮，由用户点击确认。只有用户明确要求对应动作时调用；绝不能用于绕过人工审批或发布。",
            "parameters": {
                "type": "object",
                "properties": {
                    "type": {
                        "type": "string",
                        "enum": [
                            "run_selection",
                            "recalc_selection",
                            "add_selection_todos",
                            "confirm_selection",
                            "open_result",
                            "open_workspace",
                            "run_listing",
                        ],
                        "description": "动作类型",
                    },
                    "instruction": {"type": "string", "description": "改参数重算时传入用户的完整参数指令；其他动作可省略"},
                },
                "required": ["type"],
            },
        },
    },
]


def tool_schema_for(name: str) -> dict[str, Any] | None:
    for schema in COPILOT_TOOL_SCHEMAS:
        if schema["function"]["name"] == name:
            return schema
    return None


def run_tool_loop(
    client: Any,
    messages: list[ChatMessage],
    tools: list[dict[str, Any]],
    execute_tool: ToolExecutor,
    *,
    max_steps: int = MAX_TOOL_STEPS,
) -> tuple[str, list[dict[str, Any]]]:
    """执行真实 tool calling 循环，返回最终回答和工具调用轨迹。"""
    events: list[dict[str, Any]] = []

    for _ in range(max_steps):
        response = client.chat(messages, tools)
        tool_calls = getattr(response, "tool_calls", None) or []
        if not tool_calls:
            return (getattr(response, "content", "") or "").strip(), events

        # OpenAI/DeepSeek 协议要求 assistant 的 tool_calls 消息先进入历史，再回灌 tool 结果。
        messages.append(response)
        for call in tool_calls:
            arguments = call.arguments if isinstance(call.arguments, dict) else {}
            try:
                result = execute_tool(call.name, arguments)
                if not isinstance(result, dict):
                    result = {"ok": True, "data": result}
                ok = bool(result.get("ok", True))
            except Exception as exc:  # 工具失败要让模型看到错误并修正，而不是中断整轮对话
                result = {"ok": False, "error": f"{exc.__class__.__name__}: {exc}"}
                ok = False
            events.append({
                "name": call.name,
                "ok": ok,
                "arguments": arguments,
                "summary": result.get("summary") if isinstance(result.get("summary"), str) else None,
            })
            content = json.dumps(result, ensure_ascii=False, default=str)
            messages.append(ChatMessage(
                role="tool",
                content=content[:MAX_TOOL_RESULT_CHARS],
                tool_call_id=call.call_id,
                name=call.name,
            ))

    # 熔断：保留已经产生的工具结果，要求模型在没有工具的情况下收束回答。
    response = client.chat(messages, [])
    return (response.content or "").strip(), events
