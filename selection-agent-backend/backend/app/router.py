"""入口路由器：在 Agent 循环前把请求分成四条执行路径。

- retrieval：知识问答，只允许调用 search_knowledge；
- tool：业务工具请求，调用解析/提取/财务/风险/报告工具，不做知识检索；
- hybrid：混合请求，先执行 Tool，再执行 Retrieval；
- chitchat：寒暄或能力询问，不进入工具循环，直接回复。

路由优先由 LLM 判定（模型自己决定走哪条路、闲聊怎么回），
`classify_query` 规则实现保留为离线兜底与单测基线。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Literal

from app import industry
from app.config import settings
from app.llm.base import ChatMessage
from app.llm.deepseek import DeepSeekClient

Route = Literal["retrieval", "tool", "hybrid", "chitchat"]

ROUTE_LABELS: dict[str, str] = {
    "retrieval": "Retrieval · 知识问答",
    "tool": "Tool · 工具调用",
    "hybrid": "Tool → Retrieval · 混合请求",
    "chitchat": "Direct · 直接回复",
}


@dataclass(frozen=True)
class RouteDecision:
    route: Route
    label: str
    reason: str


CHITCHAT_PATTERN = re.compile(
    r"^(你好|您好|哈喽|hi|hello|hey|在吗|在么|早上好|晚上好|谢谢|谢谢你|感谢|"
    r"再见|拜拜|你是谁|你叫什么|你能做什么|你会什么)[呀啊哦呢!！?？。 .~]*$",
    re.IGNORECASE,
)

# 定义、制度类问题优先走纯检索，避免“毛利红线是多少”被误判成混合请求。
DEFINITION_CUES = (
    "红线",
    "标准",
    "规定",
    "要求",
    "什么是",
    "是什么",
    "什么意思",
    "sop",
    "gb18401",
    "知识库",
    "类目趋势",
)
CURRENT_ACTION_CUES = (
    "分析",
    "测算",
    "计算",
    "提取",
    "解析",
    "筛选",
    "过滤",
    "对比",
    "报告",
    "待办",
    "这批",
    "这个",
    "sku-",
    "重跑",
    "重新算",
)
TOOL_CUES = (
    "分析",
    "测算",
    "计算",
    "提取",
    "解析",
    "筛选",
    "过滤",
    "待办",
    "毛利",
    "成本",
    "财务",
    "利润",
    "竞品对比",
    "报告",
    "主推",
    "试销",
    "暂缓",
    "库存周转",
    "回本",
    "报价",
    "价格表",
    "资料包",
    "sku",
    "风险清单",
    "选品结论",
    "压货",
    "滞销",
    "价格战",
    "退货率",
    "库存",
    "风险",
)
KNOWLEDGE_CUES = (
    "趋势",
    "依据",
    "证据链",
    "怎么规避",
    "如何规避",
    "如何",
    "为什么",
    "会不会",
    "压货",
    "滞销",
    "价格战",
    "退货率",
    "供应商",
    "合规",
    "尺码",
    "sop",
    "标准",
    "红线",
    "知识库",
    "建议",
)


def classify_query(message: str) -> RouteDecision:
    """根据业务动词与知识意图分类；规则结果可单测、可回放。"""
    text = (message or "").strip()
    normalized = text.lower()
    if not text:
        return RouteDecision("chitchat", ROUTE_LABELS["chitchat"], "空输入，直接提示可执行能力")
    if CHITCHAT_PATTERN.fullmatch(normalized):
        return RouteDecision("chitchat", ROUTE_LABELS["chitchat"], "命中寒暄/能力询问")

    has_definition = any(cue in normalized for cue in DEFINITION_CUES)
    has_current_action = any(cue in normalized for cue in CURRENT_ACTION_CUES)
    if has_definition and not has_current_action:
        return RouteDecision("retrieval", ROUTE_LABELS["retrieval"], "制度/定义类知识问题")

    has_tool = any(cue in normalized for cue in TOOL_CUES)
    has_knowledge = any(cue in normalized for cue in KNOWLEDGE_CUES)
    if has_tool and has_knowledge:
        return RouteDecision(
            "hybrid",
            ROUTE_LABELS["hybrid"],
            "同时包含业务分析/风险判断与知识依据需求，先 Tool 后 Retrieval",
        )
    if has_tool:
        return RouteDecision("tool", ROUTE_LABELS["tool"], "命中资料处理、测算、筛选或报告工具意图")
    if has_knowledge:
        return RouteDecision("retrieval", ROUTE_LABELS["retrieval"], "命中知识库问答意图")

    return RouteDecision("chitchat", ROUTE_LABELS["chitchat"], "未识别到业务工具或知识检索意图")


def chitchat_response(message: str) -> str:
    text = (message or "").strip().lower()
    pack = industry.current_pack()
    identity = "服装电商选品分析智能体" if pack.get("id") == "apparel" else f"{pack.get('name', '电商商品运营')}选品分析智能体"
    if any(cue in text for cue in ("你是谁", "你叫什么")):
        return (
            f"我是{identity}。我可以接收竞品卡、评论、价格表、"
            "供应商报价和退货数据，完成信息提取、财务测算、风险识别、选品报告与知识问答。"
        )
    if any(cue in text for cue in ("你能做什么", "你会什么")):
        return (
            "我可以做四件事：1）解析选品资料并提取 SKU 信息；2）测算毛利、回本与库存周转；"
            "3）识别毛利、滞销、退货、价格战和供应商风险；4）检索选品 SOP 与类目趋势。"
            "你可以上传资料后点“开始分析”，也可以直接问“毛利红线是多少”。"
        )
    if any(cue in text for cue in ("谢谢", "感谢")):
        return "不客气。需要继续看毛利、风险、竞品对比或待办清单时，直接告诉我即可。"
    if any(cue in text for cue in ("再见", "拜拜")):
        return "好的，后续有新的竞品资料或报价数据，随时拿来继续分析。"
    return (
        f"你好，我是{identity}。你可以上传资料后开始分析，"
        "也可以直接问我选品 SOP、毛利、库存、退货或竞品价格问题。"
    )


# --------------------------------------------------------------- LLM 路由层
ROUTE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "decide_route",
        "description": "判断用户这句话该走哪条执行路径，并给出判断理由。",
        "parameters": {
            "type": "object",
            "properties": {
                "route": {
                    "type": "string",
                    "enum": ["retrieval", "tool", "hybrid", "chitchat"],
                    "description": (
                        "retrieval=问制度/标准/定义/趋势，只要知识库依据；"
                        "tool=要处理资料、算账、识别风险、出报告；"
                        "hybrid=既要业务测算又要知识依据；"
                        "chitchat=寒暄、问你是谁、问你能做什么、与选品无关"
                    ),
                },
                "reason": {
                    "type": "string",
                    "description": "一句话说明为什么走这条路径，不超过 30 字",
                },
                "reply": {
                    "type": "string",
                    "description": (
                        "仅 route=chitchat 时填写：用一到两句自然中文回复，"
                        "并说明你能帮用户做什么；其他路由填空字符串"
                    ),
                },
            },
            "required": ["route", "reason", "reply"],
        },
    },
}

ROUTE_SYSTEM_PROMPT = """你是电商商品运营智能体的「入口路由」，只负责判断这句话该走哪条路。

必须调用 decide_route 工具返回结果，不要直接输出正文。

四条路径：
1. retrieval：问的是制度、标准、定义、SOP、类目趋势、某条规则是多少——只需要知识库依据；
2. tool：要处理资料、算毛利/回本/库存周转、识别风险、出报告或待办——只调业务工具；
3. hybrid：既要业务测算，又要知识库依据（例如「分析这批货并说明退货红线怎么定的」）；
4. chitchat：打招呼、问你是谁、问你能做什么、道谢、告别，或与选品完全无关。

判断原则：
- 用户明确要求「分析 / 测算 / 算一下 / 出报告 / 重跑」→ 至少是 tool，不要判成 retrieval；
- 只问「什么是…」「…标准是多少」「怎么规避」→ retrieval；
- 拿不准时优先选范围更大的 hybrid，不要轻易判成 chitchat；
- 只有确实没有业务诉求时才用 chitchat，且 reply 里不得出现任何财务数字。
"""


def llm_route_ready() -> bool:
    """只有显式配置了真实模型才启用 LLM 路由，否则走规则，保证离线可演示。"""
    return settings.llm_mode == "deepseek" and bool(settings.deepseek_api_key)


def decide_route_with_llm(message: str) -> tuple[RouteDecision, str] | None:
    """调用 LLM 判定路由；未配置、调用失败或模型没调工具时返回 None，由调用方退回规则。"""
    if not llm_route_ready():
        return None
    try:
        client = DeepSeekClient(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            model=settings.model_name,
        )
        reply = client.chat(
            [
                ChatMessage(role="system", content=ROUTE_SYSTEM_PROMPT),
                ChatMessage(role="user", content=f"用户消息：{message}"),
            ],
            [ROUTE_TOOL],
        )
    except Exception:
        return None

    for call in reply.tool_calls:
        if call.name != "decide_route" or call.arguments.get("_parse_error"):
            continue
        route = str(call.arguments.get("route") or "").strip()
        if route not in ROUTE_LABELS:
            return None
        reason = str(call.arguments.get("reason") or "").strip() or "LLM 判定"
        return RouteDecision(route, ROUTE_LABELS[route], reason), str(call.arguments.get("reply") or "").strip()  # type: ignore[arg-type]
    return None


def decide_route(message: str) -> tuple[RouteDecision, str, str]:
    """返回 (路由决策, 闲聊回复, 来源)；来源为 llm 或 rules。"""
    llm_result = decide_route_with_llm(message)
    if llm_result is not None:
        decision, reply = llm_result
        if decision.route != "chitchat":
            reply = ""
        return decision, reply, "llm"
    decision = classify_query(message)
    reply = chitchat_response(message) if decision.route == "chitchat" else ""
    return decision, reply, "rules"


__all__ = [
    "Route",
    "RouteDecision",
    "ROUTE_LABELS",
    "ROUTE_TOOL",
    "chitchat_response",
    "classify_query",
    "decide_route",
    "decide_route_with_llm",
    "llm_route_ready",
]
