"""聊天模式第二阶段：RAG 依据层 + thread 记忆 + 错误回灌重试。

节点：router_node → slot_fill_node → extract_node → finance_node → risk_node
      → rag_policy_node → compose_node

约束：
- 记忆按 thread_id 落盘，只保存 messages 与槽位，不保存模型思维链；
- simulate_error 只影响 extract_node 的工具输出，生产默认关闭；
- 连续两次 Pydantic 校验失败时走 fallback，输出人工复核待办；
- citations 来自本地规则库，经 rag_search_policy 工具检索；
- LLM 负责「理解」（意图 + 槽位抽取 + 闲聊回复）与「表达」（把代码算好的结果写成人话），
  财务与风险数字仍由代码计算，LLM 不得改写数字；
  LLM 未配置或调用失败时自动退回规则实现，演示不中断。
"""

from __future__ import annotations

import json
import math
import queue
import re
import threading
import time
import uuid
from collections.abc import Iterator
from datetime import datetime
from typing import Any

from pydantic import ValidationError

from app.agent.loop import AgentRunner
from app.agent.state import AgentState
from app.chat.knowledge import search_policy
from app.chat.memory import ThreadMemory, ThreadStore
from app.chat.schemas import (
    Citation,
    ExtractedProfile,
    FinanceResult,
    RagHit,
    RiskItem,
    SlotSet,
    ToolCallRecord,
)
from app.chat.state import ChatState
from app.config import settings
from app.llm import ChatMessage, DeepSeekClient, get_llm_client
from app.recalc import apply_param_change, build_instruction, ensure_recomputed, parse_param_change
from app.router import CHITCHAT_PATTERN

ChatEvent = tuple[str, dict[str, Any]]

INTENT_VALUES = ("selection_analysis", "followup_param_change", "provide_material", "chitchat")

INTENT_LABEL = {
    "selection_analysis": "选品分析",
    "followup_param_change": "改参数追问",
    "provide_material": "提供资料",
    "chitchat": "闲聊",
}

SLOT_FIELDS = ("category", "price", "cost", "return_rate")
SLOT_LABEL = {"category": "品类", "price": "售价", "cost": "成本", "return_rate": "退货率"}

ASSUMPTIONS = {
    "platform_fee_rate": 0.05,
    "fulfillment_per_unit": 12.0,
    "return_handling_per_unit": 15.0,
    "fixed_cost": 8000.0,
}

CATEGORY_ALIASES: list[tuple[str, tuple[str, ...]]] = [
    ("针织开衫", ("针织开衫", "开衫")),
    ("连衣裙", ("连衣裙", "碎花裙")),
    ("牛仔裤", ("牛仔裤", "牛仔")),
    ("半身裙", ("半身裙",)),
    ("打底衫", ("打底衫", "打底")),
    ("羽绒服", ("羽绒服", "羽绒")),
    ("T恤", ("t恤", "短袖")),
    ("衬衫", ("衬衫",)),
    ("卫衣", ("卫衣",)),
    ("风衣", ("风衣",)),
]

BAD_KEYWORD_POOL = (
    "起球",
    "掉色",
    "勾丝",
    "色差",
    "尺码偏小",
    "尺码小",
    "钻绒",
    "线头",
    "薄透",
    "面料薄",
    "版型问题",
    "版型不准",
    "开线",
)

MISSING_QUESTIONS = {
    "品类": "这件是什么品类（比如针织开衫 / 连衣裙）？",
    "售价": "打算卖多少钱？",
    "成本": "拿货成本大概多少？",
    "退货率": "这类货退货率大概多少（没有精确值可以给个预估）？",
}

PARAM_CHANGE_PATTERN = re.compile(
    r"(?:如果|要是|假设|假如).{0,10}(?:成本|售价|价格|退货率)"
    r"|(?:成本|售价|价格|退货率).{0,8}(?:降到|降为|改成|改为|调到|调整到|换成)"
)

# LLM 理解层最多读多少字资料正文。原先写死 2000，长资料尾部直接被截断、模型看不到后半段。
UNDERSTAND_RAW_TEXT_LIMIT = 8000


# --------------------------------------------------------------- 口语归一化
def normalize_slots(text: str) -> SlotSet:
    slots = SlotSet()
    if not text:
        return slots

    lowered = text.lower()
    # 品类按「在正文里最早出现的位置」取，而不是按别名表顺序：
    # 别名表第一项是针织开衫，按顺序取会让任何提到开衫的句子都被判成开衫。
    hits: list[tuple[int, str, str]] = []
    for canonical, aliases in CATEGORY_ALIASES:
        for alias in aliases:
            position = lowered.find(alias.lower())
            if position >= 0:
                hits.append((position, canonical, alias))
                break
    if hits:
        _, canonical, alias = min(hits, key=lambda item: item[0])
        slots.category = canonical
        slots.evidence["category"] = alias

    price = re.search(r"(?:卖|售价|定价|价格)\s*(?:是|为|在)?\s*(\d+(?:\.\d+)?)", text)
    if not price:
        price = re.search(r"(\d+(?:\.\d+)?)\s*(?:元|块)\s*(?:上下|左右)", text)
    if price:
        slots.price = float(price.group(1))
        slots.evidence["price"] = price.group(0)

    cost = re.search(
        r"(?:成本|进价|拿货价|采购价)\s*(?:是|为|在)?\s*(?:大约|大概|约)?"
        r"(?:降到|降为|调到|调整到|改成|改为)?\s*(\d+(?:\.\d+)?)",
        text,
    )
    if cost:
        slots.cost = float(cost.group(1))
        slots.evidence["cost"] = cost.group(0)

    rate = re.search(
        r"退货(?:率)?\s*(?:是|为|在)?\s*(?:大约|大概|约|有)?\s*(\d+(?:\.\d+)?)\s*%?",
        text,
    )
    if rate:
        slots.return_rate = float(rate.group(1))
        slots.evidence["return_rate"] = rate.group(0)

    keywords: list[str] = []
    for keyword in BAD_KEYWORD_POOL:
        if keyword in text and not any(keyword in item or item in keyword for item in keywords):
            keywords.append(keyword)
    slots.bad_keywords = keywords

    if slots.price is not None and slots.price <= 0:
        slots.price = None
    if slots.cost is not None and slots.cost <= 0:
        slots.cost = None
    if slots.return_rate is not None and not 0 <= slots.return_rate <= 100:
        slots.return_rate = None
    return slots


SKU_CODE_RE = re.compile(r"\b[A-Z]{1,6}-[A-Z]{2,12}-\d{1,6}\b")
CARD_BLOCK_RE = re.compile(r"商品卡\s*\d+")
PRICE_MENTION_RE = re.compile(r"(?:售价|售卖价|卖)\s*[:：]?\s*\d")


def detect_multi_sku(text: str) -> dict[str, Any]:
    """判断资料正文是不是「多 SKU 资料包」。

    聊天链路是单品槽位模型：品类按别名表顺序取首个命中、售价/成本/退货率取全文第一个数字，
    多 SKU 资料进来会把不同商品的数字拼在一起（实测把连衣裙的成本算到针织开衫头上）。
    因此命中即必须转交 /api/run 的 Agent 主循环，由它逐 SKU 解析与测算。
    """
    text = text or ""
    lowered = text.lower()
    sku_codes = sorted(set(SKU_CODE_RE.findall(text)))
    categories = [
        canonical for canonical, aliases in CATEGORY_ALIASES if any(alias.lower() in lowered for alias in aliases)
    ]
    card_blocks = len(set(CARD_BLOCK_RE.findall(text)))
    price_mentions = len(PRICE_MENTION_RE.findall(text))

    if len(sku_codes) >= 2:
        reason = f"正文出现 {len(sku_codes)} 个 SKU 编号：{'、'.join(sku_codes)}"
    elif card_blocks >= 2:
        reason = f"正文出现 {card_blocks} 张商品卡"
    elif len(categories) >= 2 and price_mentions >= 2:
        reason = f"正文出现 {len(categories)} 个品类（{'、'.join(categories)}）且各自带售价"
    else:
        reason = ""
    return {
        "is_multi_sku": bool(reason),
        "reason": reason,
        "sku_codes": sku_codes,
        "categories": categories,
        "card_blocks": card_blocks,
        "price_mentions": price_mentions,
    }


# ------------------------------------------------------------- 追问建议生成
def build_agent_suggestions(artifacts: dict[str, Any], limit: int = 4) -> list[str]:
    """基于上一轮 Agent 报告生成追问建议。

    每条建议都必须落到具体 SKU、具体数据缺口或具体参数上，
    避免给出「继续分析」「还有别的吗」这种点了等于没点的空话。
    """
    artifacts = artifacts or {}
    report = artifacts.get("report", {}) or {}
    conclusions = report.get("conclusions", []) or []
    products = artifacts.get("extraction", {}).get("products", []) or artifacts.get("products", []) or []
    finance_rows = artifacts.get("finance", {}).get("rows", []) or []
    todos = report.get("todos", []) or []

    items: list[str] = []

    risky = [c for c in conclusions if c.get("risk_level") == "high"] or [
        c for c in conclusions if c.get("verdict") in {"reject", "pending"}
    ]
    if risky and risky[0].get("sku"):
        label = risky[0].get("verdict_label") or "暂缓"
        items.append(f"为什么 {risky[0]['sku']} 被判{label}？")

    # 参数重算建议：挑毛利率最低的 SKU，给一个用户可以直接点的成本目标
    cost_by_sku = {p.get("sku"): p.get("cost") for p in products if p.get("sku")}
    weakest = min(
        (row for row in finance_rows if isinstance(row.get("gross_margin_rate"), (int, float))),
        key=lambda row: row["gross_margin_rate"],
        default=None,
    )
    if weakest and weakest.get("sku"):
        cost = cost_by_sku.get(weakest["sku"]) or weakest.get("cost")
        if isinstance(cost, (int, float)) and cost > 0:
            items.append(f"如果把 {weakest['sku']} 的成本降到 {max(1, round(cost * 0.9))} 呢？")

    gaps = [gap for product in products for gap in (product.get("data_gaps") or [])]
    if gaps:
        items.append(f"补齐「{gaps[0]}」后，结论会变吗？")

    if len(conclusions) >= 2:
        first, second = conclusions[0].get("sku"), conclusions[1].get("sku")
        if first and second:
            items.append(f"{first} 和 {second} 哪个更值得先试销？")

    if todos:
        items.append("这些待办按什么优先级推进？")

    return list(dict.fromkeys(items))[:limit]


def build_slot_suggestions(
    slots: SlotSet,
    finance: FinanceResult | None,
    risks: list[RiskItem],
    limit: int = 4,
) -> list[str]:
    """单品口述链路的追问建议：围绕本轮真实算出来的成本/售价/退货率给参数假设。"""
    items: list[str] = []
    if finance is not None:
        if finance.cost and finance.cost > 0:
            items.append(f"如果成本降到 {max(1, round(finance.cost * 0.9))} 呢")
        if finance.price and finance.price > 0:
            items.append(f"如果售价提到 {round(finance.price * 1.1)} 呢")
        if finance.return_rate and finance.return_rate > 1:
            items.append(f"退货率降到 {round(finance.return_rate / 2, 1)}% 会怎样")
    if any(risk.level == "high" for risk in risks):
        items.append("只看高风险项")
    if not slots.missing():
        items.append("补齐 MOQ 和交期后，结论会变吗？")
    return list(dict.fromkeys(items))[:limit]


def fork_state_for_recalc(previous: AgentState) -> AgentState:
    """按上一轮会话派生一个「重算会话」，旧会话原样保留。

    为什么不直接复用旧 state：AgentRunner 结束时会按 session_id 覆盖落盘，
    原地重算会把上一轮报告冲掉，用户回头想对比「改参数前」的结论就找不回来了。
    这里深拷贝后换新 session_id、记下 parent_session_id，并只清掉要重算的三项产物。
    """
    forked = previous.model_copy(deep=True)
    forked.session_id = f"sess_{uuid.uuid4().hex[:12]}"
    forked.parent_session_id = previous.session_id
    forked.created_at = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    forked.status = "running"
    forked.error = None
    forked.final_answer = ""
    forked.param_change = {}
    # trace 属于「这一轮怎么跑的」，派生会话从空轨迹开始，回放时才是干净的一次重算
    forked.trace = []
    # 保留资料与 SKU 画像，只清掉财务/风险/报告：这三项正是要按新参数重算的，
    # 留着旧值会让模型直接复述上一轮数字。
    for key in ("finance", "findings", "report"):
        forked.artifacts.pop(key, None)
    return forked


def merge_slots(primary: SlotSet, secondary: SlotSet) -> SlotSet:
    merged = primary.model_copy(deep=True)
    if merged.category is None:
        merged.category = secondary.category
    if merged.price is None:
        merged.price = secondary.price
    if merged.cost is None:
        merged.cost = secondary.cost
    if merged.return_rate is None:
        merged.return_rate = secondary.return_rate
    for keyword in secondary.bad_keywords:
        if keyword not in merged.bad_keywords:
            merged.bad_keywords.append(keyword)
    merged.evidence.update({key: value for key, value in secondary.evidence.items() if key not in merged.evidence})
    return merged


def apply_overrides(base: SlotSet, current: SlotSet) -> SlotSet:
    """多轮改参数：当前消息里出现的槽位覆盖 thread 记忆，其余沿用。"""
    merged = base.model_copy(deep=True)
    if current.category is not None:
        merged.category = current.category
    if current.price is not None:
        merged.price = current.price
    if current.cost is not None:
        merged.cost = current.cost
    if current.return_rate is not None:
        merged.return_rate = current.return_rate
    for keyword in current.bad_keywords:
        if keyword not in merged.bad_keywords:
            merged.bad_keywords.append(keyword)
    merged.evidence.update(current.evidence)
    return merged


def detect_intent(message: str, raw_text: str) -> str:
    if PARAM_CHANGE_PATTERN.search(message) and not raw_text.strip():
        return "followup_param_change"
    if raw_text.strip():
        return "provide_material"
    mentions_material = re.search(r"(资料|材料|上传|这批|文件|表格|报价单|评论)", message)
    has_slot = re.search(r"(成本|售价|价格|退货率|卖\s*\d+)", message)
    if mentions_material and not has_slot:
        return "provide_material"
    return "selection_analysis"


# ------------------------------------------------------------- LLM 理解层
UNDERSTAND_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "understand_message",
        "description": "判断用户意图，并从口语中抽取商品参数。只抽取用户明确说出的信息，不得推测。",
        "parameters": {
            "type": "object",
            "properties": {
                "intent": {
                    "type": "string",
                    "enum": list(INTENT_VALUES),
                    "description": (
                        "chitchat=寒暄/闲聊/问你是谁/问你能做什么/与选品无关；"
                        "selection_analysis=想评估某个商品能不能上；"
                        "followup_param_change=在改上一轮的参数（如「成本降到45」）；"
                        "provide_material=粘贴或上传了资料正文"
                    ),
                },
                "category": {
                    "type": "string",
                    "description": "商品品类，照用户原话写（如「毛衣」「羊绒衫」「阔腿裤」），不要改写成你熟悉的类目；未提及填空字符串",
                },
                "price": {"type": "string", "description": "售价数字，如 219；未提及填空字符串"},
                "cost": {"type": "string", "description": "成本数字；未提及填空字符串"},
                "return_rate": {
                    "type": "string",
                    "description": "退货率百分数，5 表示 5%；未提及填空字符串",
                },
                "bad_keywords": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "用户提到的差评关键词，如 起球、掉色；没有就给空数组",
                },
                "reply": {
                    "type": "string",
                    "description": "仅 intent=chitchat 时填写：用一到两句自然中文回复，并顺带说明你能帮用户算选品账；其他意图填空字符串",
                },
            },
            "required": ["intent", "category", "price", "cost", "return_rate", "reply"],
        },
    },
}

UNDERSTAND_SYSTEM_PROMPT = """你是服装电商选品智能体的「理解层」，只负责听懂用户，不负责算账。

必须调用 understand_message 工具返回结果，不要直接输出正文。

规则：
1. 只抽取用户明确说出的信息，没提到的字段填空字符串或空数组，禁止推测、禁止编造数字；
2. 品类照用户原话写，不要归一化成你知道的类目；
3. 中文数字要换算成阿拉伯数字：「两百二」→ 220，「九十五」→ 95，「百分之十二」→ 12；
4. 退货率用百分数：5 表示 5%，不是 0.05；
5. 数字只填用户说的原始值，不要做任何毛利、净利、盈亏平衡计算；
6. 只有 intent=chitchat 时才写 reply，且不得在 reply 里给出任何财务数字。"""


def llm_ready() -> bool:
    """只有显式配置了真实模型才启用理解层，否则一律走规则，保证离线可演示。"""
    return settings.llm_mode == "deepseek" and bool(settings.deepseek_api_key)


def _first_number(value: Any) -> float | None:
    """从模型返回的字符串里取第一个数字；空串、None、非数字一律返回 None。"""
    if value is None:
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    match = re.search(r"-?\d+(?:\.\d+)?", str(value))
    return float(match.group(0)) if match else None


def understand_message(
    message: str, raw_text: str, memory_slots: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    """调用 LLM 做意图识别与槽位抽取。

    返回 (理解结果, 失败原因)；未配置、调用失败或模型没调工具时结果为 None，
    调用方据此退回规则实现。
    """
    if not llm_ready():
        return None, "llm_not_configured"
    try:
        client = DeepSeekClient(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            model=settings.model_name,
        )
        known = [
            f"{SLOT_LABEL[key]}={memory_slots.get(key)}"
            for key in SLOT_FIELDS
            if memory_slots.get(key) not in (None, "", [])
        ]
        memory_hint = f"上一轮已确认：{'、'.join(known)}\n" if known else ""
        user_content = (
            f"{memory_hint}用户消息：{message}\n"
            f"资料正文：{raw_text[:UNDERSTAND_RAW_TEXT_LIMIT] if raw_text.strip() else '（无）'}"
        )
        reply = client.chat(
            [
                ChatMessage(role="system", content=UNDERSTAND_SYSTEM_PROMPT),
                ChatMessage(role="user", content=user_content),
            ],
            [UNDERSTAND_TOOL],
        )
    except Exception as exc:  # 网络/鉴权/超时一律降级，不影响本轮回答
        return None, f"{type(exc).__name__}: {exc}"[:200]

    for call in reply.tool_calls:
        if call.name == "understand_message" and not call.arguments.get("_parse_error"):
            return call.arguments, ""
    return None, "model_no_tool_call"


def apply_llm_slots(base: SlotSet, understanding: dict[str, Any]) -> SlotSet:
    """把 LLM 抽到的槽位覆盖到正则结果上；非法值一律丢弃，保留正则结果。"""
    merged = base.model_copy(deep=True)

    category = str(understanding.get("category") or "").strip()
    if category:
        merged.category = category
        merged.evidence["category"] = "llm"

    for key in ("price", "cost", "return_rate"):
        value = _first_number(understanding.get(key))
        if value is None:
            continue
        if key == "return_rate" and not 0 <= value <= 100:
            continue
        if key != "return_rate" and value <= 0:
            continue
        setattr(merged, key, value)
        merged.evidence[key] = "llm"

    for keyword in understanding.get("bad_keywords") or []:
        clean = str(keyword).strip()
        if clean and clean not in merged.bad_keywords:
            merged.bad_keywords.append(clean)
    return merged


def chitchat_reply(message: str) -> str:
    """LLM 不可用时的闲聊兜底回复。"""
    text = (message or "").strip().lower()
    if any(cue in text for cue in ("你是谁", "你叫什么")):
        return (
            "我是服装选品分析智能体。你把品类、售价、成本和退货率告诉我，"
            "我帮你算毛利、净利和盈亏平衡，并给上架建议。"
        )
    if any(cue in text for cue in ("你能做什么", "你会什么", "能做什么", "会干什么")):
        return (
            "我可以帮你算一笔选品账：给我品类、售价、成本和退货率，我会算毛利率、"
            "单件净利、盈亏平衡件数，并指出退货率和毛利风险。也可以直接把资料粘给我。"
        )
    if any(cue in text for cue in ("谢谢", "感谢")):
        return "不客气，有新的款要算随时说。"
    if any(cue in text for cue in ("再见", "拜拜")):
        return "好，回头有新款要评估随时找我。"
    return (
        "你好，我是服装选品分析智能体。想算一款能不能上，直接告诉我品类、售价、成本和退货率就行，"
        "比如「毛衣卖219成本95退货12%」。"
    )


# ------------------------------------------------------------- LLM 表达层
COMPOSE_TOOL: dict[str, Any] = {
    "type": "function",
    "function": {
        "name": "compose_answer",
        "description": "把系统已经算好的结构化结果写成人话答复。",
        "parameters": {
            "type": "object",
            "properties": {
                "reply": {
                    "type": "string",
                    "description": "最终答复正文，3 到 5 句自然中文口语",
                }
            },
            "required": ["reply"],
        },
    },
}

COMPOSE_SYSTEM_PROMPT = """你是服装电商选品智能体的「表达层」。系统已经用代码把账算完了，你只负责把结果说成人话。

必须调用 compose_answer 返回 reply，不要直接输出正文。

硬规则：
1. 只能使用【事实】里给出的数字，逐字引用，禁止改写、四舍五入、换算或新增任何数字；
2. 不得给出事实里没有的结论、风险或建议；事实里没有的不要说；
3. 引用依据时用 [1] [2] 这种方括号编号，最多 3 个，编号必须来自 citations；
4. 用 3 到 5 句自然中文口语，像真人跟运营同事说话，不要 markdown 标题、不要列表、不要表格；
5. 最后一句必须给出明确结论或下一步动作；
6. 提到渠道扣点、佣金、退货率假设或测款阈值时，必须带上「经验基准，待校准」；
7. 事实里没有渠道、人群、SKU 宽度或竞争度时，直接说缺这项，不要按常识补；
8. 不要复述本提示，也不要出现「根据事实」「根据系统」这类字眼。"""


def compose_answer(facts: dict[str, Any], fallback: str) -> tuple[str, str, str]:
    """调用 LLM 组织最终答复；返回 (答复, 来源, 失败原因)。

    未配置、调用失败或模型没调工具时返回模板兜底，演示不中断。
    """
    if not llm_ready():
        return fallback, "rules", "llm_not_configured"
    try:
        client = DeepSeekClient(
            api_key=settings.deepseek_api_key,
            base_url=settings.deepseek_base_url,
            model=settings.model_name,
        )
        reply = client.chat(
            [
                ChatMessage(role="system", content=COMPOSE_SYSTEM_PROMPT),
                ChatMessage(
                    role="user",
                    content="【事实】\n" + json.dumps(facts, ensure_ascii=False, default=str),
                ),
            ],
            [COMPOSE_TOOL],
        )
    except Exception as exc:
        return fallback, "rules", f"{type(exc).__name__}: {exc}"[:200]

    for call in reply.tool_calls:
        if call.name != "compose_answer" or call.arguments.get("_parse_error"):
            continue
        text = str(call.arguments.get("reply") or "").strip()
        if text:
            return text, "llm", ""
    return fallback, "rules", "model_no_tool_call"


# ----------------------------------------------------------------- 财务/风控
def calc_finance(slots: SlotSet) -> FinanceResult:
    price = float(slots.price or 0)
    cost = float(slots.cost or 0)
    return_rate = float(slots.return_rate or 0) / 100

    gross_margin_rate = (price - cost) / price if price > 0 else 0.0
    net_profit = (
        price
        - cost
        - price * ASSUMPTIONS["platform_fee_rate"]
        - ASSUMPTIONS["fulfillment_per_unit"]
        - return_rate * ASSUMPTIONS["return_handling_per_unit"]
    )
    net_margin_rate = net_profit / price if price > 0 else 0.0
    break_even = math.ceil(ASSUMPTIONS["fixed_cost"] / net_profit) if net_profit > 0 else None
    return FinanceResult(
        price=price,
        cost=cost,
        return_rate=slots.return_rate or 0,
        gross_margin_rate=round(gross_margin_rate, 4),
        net_profit_per_unit=round(net_profit, 2),
        net_margin_rate=round(net_margin_rate, 4),
        break_even_units=break_even,
        assumptions=ASSUMPTIONS,
    )


def build_risks(slots: SlotSet, finance: FinanceResult) -> list[RiskItem]:
    risks: list[RiskItem] = []
    rate = slots.return_rate or 0

    if rate >= 10:
        risks.append(
            RiskItem(
                level="high",
                type="高退货率风险",
                reason=f"退货率 {rate:g}%，超过 10% 高风险线，退货损耗会显著侵蚀利润",
                suggestion="先查退货原因，补齐尺码表、色卡与详情页说明，再考虑放量",
            )
        )
    elif rate >= 8:
        risks.append(
            RiskItem(
                level="medium",
                type="退货率临界",
                reason=f"退货率 {rate:g}%，接近 8% 预警线",
                suggestion="上线后每周跟踪退货率，超过 10% 立即下架复查",
            )
        )

    if finance.gross_margin_rate < 0.30:
        risks.append(
            RiskItem(
                level="high",
                type="毛利空间不足",
                reason=f"毛利率 {finance.gross_margin_rate * 100:.1f}%，低于 30% 红线",
                suggestion="与供应商重新核价，或调整定价，目标毛利率不低于 45%",
            )
        )
    elif finance.gross_margin_rate < 0.45:
        risks.append(
            RiskItem(
                level="medium",
                type="毛利空间偏薄",
                reason=f"毛利率 {finance.gross_margin_rate * 100:.1f}%，低于 45% 目标",
                suggestion="尝试压降成本或提高客单，保证扣费后仍有净利",
            )
        )

    quality_keywords = [item for item in slots.bad_keywords if item in ("起球", "掉色", "勾丝", "钻绒", "开线")]
    if quality_keywords:
        risks.append(
            RiskItem(
                level="high",
                type="品质口碑风险",
                reason=f"评论集中反映{'、'.join(quality_keywords)}，属于退货与差评的直接诱因",
                suggestion="先做抗起球/固色打样并抽检大货，确认工艺加价后再上架",
            )
        )

    if slots.bad_keywords and not quality_keywords:
        risks.append(
            RiskItem(
                level="medium",
                type="评价口碑风险",
                reason=f"评论涉及{'、'.join(slots.bad_keywords)}",
                suggestion="详情页提前说明材质与尺码，降低预期偏差",
            )
        )

    risks.append(
        RiskItem(
            level="low",
            type="资料缺口",
            reason="当前只有口述的品类/售价/成本/退货率，缺 MOQ、交期、竞品价格带与合规检测",
            suggestion="补齐供应商 MOQ、交期、GB18401 检测报告与竞品价格带后再做最终决策",
        )
    )
    return risks


def build_proposal(slots: SlotSet, finance: FinanceResult, risks: list[RiskItem]) -> dict[str, str]:
    high_quality = any(risk.type == "品质口碑风险" for risk in risks)
    rate = slots.return_rate or 0

    if finance.gross_margin_rate < 0.30 or finance.net_profit_per_unit <= 0:
        decision = "暂缓上架：先把毛利结构谈回来"
    elif high_quality:
        decision = "建议小单试销 100 件，先做抗起球/固色打样"
    elif finance.gross_margin_rate >= 0.45 and rate < 8:
        decision = "建议小单试销，跑两周数据再放量"
    else:
        decision = "谨慎试销，先补资料再定量"

    reason = (
        f"毛利率 {finance.gross_margin_rate * 100:.1f}%、"
        f"单件净利 {finance.net_profit_per_unit:.1f} 元、"
        f"退货率 {rate:g}%；主要风险：{'、'.join(risk.type for risk in risks[:3])}"
    )
    channel = "抖音直播小单试销 + 天猫详情页承接搜索流量；不建议拼多多正面比价"
    return {"decision": decision, "reason": reason, "channel": channel}


def build_todos(slots: SlotSet, risks: list[RiskItem]) -> list[dict[str, str]]:
    todos: list[dict[str, str]] = []
    keywords = slots.bad_keywords

    if any(risk.type == "品质口碑风险" for risk in risks):
        if "起球" in keywords:
            todos.append({"task": "安排抗起球打样与大货抽检，确认工艺加价空间", "owner": "质检", "priority": "P0"})
        if "掉色" in keywords:
            todos.append({"task": "做固色工艺测试，目标湿摩色牢度 4 级以上", "owner": "质检", "priority": "P0"})
        if not todos:
            todos.append({"task": "针对差评关键词做品质打样与抽检", "owner": "质检", "priority": "P0"})

    if any(risk.type in ("毛利空间不足", "毛利空间偏薄") for risk in risks):
        target = (slots.price or 0) * 0.55
        todos.append(
            {
                "task": f"与供应商重新核价，目标成本不超过 {target:.0f} 元（毛利率 45%）",
                "owner": "采购",
                "priority": "P0",
            }
        )

    if (slots.return_rate or 0) >= 8:
        todos.append({"task": "复核退货原因，补齐尺码表、色卡与详情页说明", "owner": "商品运营", "priority": "P1"})

    todos.append({"task": "补齐 MOQ、交期、GB18401 检测报告与竞品价格带", "owner": "采购", "priority": "P1"})
    todos.append({"task": "首单 100 件试销，两周复盘退货率与差评关键词", "owner": "商品运营", "priority": "P1"})
    return todos


# ------------------------------------------------------------------- 节点图
class ChatGraph:
    def __init__(self, state: ChatState) -> None:
        self.state = state
        self.slots = SlotSet()
        self.finance: FinanceResult | None = None
        self.risks: list[RiskItem] = []
        self.memory_used = False
        self.param_change = False
        self.carried_slots: list[str] = []
        self.understanding: dict[str, Any] | None = None
        self.understand_source = "rules"
        self.understand_error = ""
        self.extract_failed = False
        self.fallback_reason = ""
        self.agent_session_id = ""
        self._agent_holder: dict[str, Any] = {}
        self.store = ThreadStore()

    # --------------------------------------------------------------- 编排
    def run(self) -> Iterator[ChatEvent]:
        # 多 SKU 资料先进 Agent 主循环：单品槽位模型处理不了，数字会跨商品串台。
        detection = detect_multi_sku(self.state.raw_text)
        if detection["is_multi_sku"]:
            yield from self.handoff_node(detection)
            return

        yield from self.router_node()
        message = self.state.messages[-1]["content"]
        # 已有 Agent 报告时，追问一律解读那份报告。LLM 容易把「为什么判谨慎试销」这类
        # 无参数问句判成 chitchat，回落到单品槽位模型只会答「把参数再发我一次」——
        # 所以这里只用严格规则判定闲聊，不采信 LLM 的宽松分类。
        rule_chitchat = bool(CHITCHAT_PATTERN.fullmatch(message.strip().lower()))
        if self.agent_session_id and not rule_chitchat:
            if self.state.intent == "followup_param_change" or PARAM_CHANGE_PATTERN.search(message):
                yield from self.recalc_node()
            else:
                yield from self.followup_node()
            return
        if self.state.intent == "chitchat":
            # 闲聊不进入槽位与测算流程，直接回复
            yield from self.compose_node()
            return
        yield from self.slot_fill_node()
        if self.state.missing_slots:
            yield from self.compose_node()
            return
        yield from self.extract_node()
        if self.extract_failed:
            yield from self.compose_node()
            return
        yield from self.finance_node()
        yield from self.risk_node()
        yield from self.rag_policy_node()
        yield from self.compose_node()

    # ----------------------------------------------------------- thread 记忆
    def _load_memory(self) -> None:
        memory = self.store.load(self.state.thread_id)
        if memory is None:
            return
        self.state.memory = memory.model_dump()
        self.agent_session_id = memory.agent_session_id
        self.state.log_event(
            "node_enter",
            "router_node",
            f"已读取 thread 记忆：{len(memory.messages)} 条消息 / slots={memory.slots}"
            + (f" / agent_session_id={memory.agent_session_id}" if memory.agent_session_id else ""),
        )

    # ------------------------------------------------- 1'. 多 SKU 资料交接
    def handoff_node(self, detection: dict[str, Any]) -> Iterator[ChatEvent]:
        yield self._status("检测到多 SKU 资料，转交 Agent 主循环", "handoff_node")
        started = time.perf_counter()
        self._load_memory()
        self.state.log_event("node_enter", "handoff_node", detection["reason"])

        yield self._tool_event(
            ToolCallRecord(
                tool_name="detect_multi_sku",
                attempt=1,
                input={"raw_text_len": len(self.state.raw_text)},
                output=detection,
                validation="passed",
                duration_ms=int((time.perf_counter() - started) * 1000),
                retried=False,
            )
        )

        message = self.state.messages[-1]["content"]
        yield from self._run_agent_stream(
            user_message=message,
            raw_text=self.state.raw_text,
            simulate_error=self.state.simulate_error,
        )

        agent = self._agent_holder.get("agent")
        if agent is None:
            error = str(self._agent_holder.get("error") or "Agent 主循环未返回结果")
            answer = f"多 SKU 资料转交 Agent 主循环失败：{error}。请稍后重试，或改用「结果汇总模式」直接分析。"
            self.state.add_message("assistant", answer)
            self.state.finalize("fallback")
            self.state.log_event("fallback", "handoff_node", error)
            self._save_memory(keep_slots=True)
            yield from self._emit_answer(answer)
            yield ("trace", self.state.dev_trace)
            yield ("done", {"status": self.state.final_status, "thread_id": self.state.thread_id})
            return

        self.agent_session_id = agent.session_id
        for card in self._agent_cards(agent):
            yield card

        answer = (agent.final_answer or "").strip() or "Agent 已完成多 SKU 分析，详见上方卡片。"
        self.state.add_message("assistant", answer)
        status = "success" if agent.status == "done" else "partial" if agent.status == "degraded" else "fallback"
        self.state.finalize(status)
        self.state.log_event(
            "final",
            "handoff_node",
            f"Agent 主循环完成：session_id={agent.session_id} status={agent.status}",
        )
        self._save_memory(keep_slots=True)
        self.state.log_snapshot(
            "handoff_node", self.state.snapshot_summary(), int((time.perf_counter() - started) * 1000)
        )
        yield from self._emit_answer(answer)
        yield ("suggestions", {"items": build_agent_suggestions(agent.artifacts or {})})
        yield ("trace", self.state.dev_trace)
        yield (
            "done",
            {
                "status": self.state.final_status,
                "thread_id": self.state.thread_id,
                "session_id": agent.session_id,
            },
        )

    def _run_agent_stream(self, **run_kwargs: Any) -> Iterator[ChatEvent]:
        """后台线程跑 Agent 主循环，把它的 trace 事件实时转成聊天 SSE。

        Agent 自身是同步的，放到线程里跑才能边跑边把工具事件推给前端；
        结果写进 self._agent_holder，由调用方在流结束后取。
        """
        events: queue.Queue[Any] = queue.Queue()
        sentinel = object()
        holder: dict[str, Any] = {}
        self._agent_holder = holder

        def worker() -> None:
            try:
                runner = AgentRunner(get_llm_client())
                holder["agent"] = runner.run(on_event=events.put, **run_kwargs)
            except Exception as exc:  # Agent 异常也要给用户可读收尾
                holder["error"] = f"{exc.__class__.__name__}: {exc}"
            finally:
                events.put(sentinel)

        threading.Thread(target=worker, daemon=True).start()
        while True:
            item = events.get()
            if item is sentinel:
                break
            mapped = self._agent_event(item)
            if mapped is not None:
                yield mapped

    # ------------------------------------------------- 1'''. 改参数重算
    def recalc_node(self) -> Iterator[ChatEvent]:
        """多 SKU 场景下的改参数追问：带着上一轮会话重跑财务/风险/报告。

        只解读旧报告是不够的——用户问「成本降到 45 呢」要的是新数字，
        所以这里把上一轮 AgentState 派生为新会话交回 AgentRunner，让模型在已有产物上重新测算；
        派生而非原地改，是为了不覆盖上一轮落盘文件（改参数前的报告要能回放对比）。
        """
        yield self._status("按新参数重算上一轮报告", "recalc_node")
        started = time.perf_counter()
        message = self.state.messages[-1]["content"]
        self.state.log_event("node_enter", "recalc_node", f"agent_session_id={self.agent_session_id}")

        # 派生新会话而不是原地重算：原地重算会覆盖上一轮落盘文件，改参数前的报告就没了。
        loaded = AgentRunner.load_state(self.agent_session_id)
        if loaded is None:
            self.agent_session_id = ""
            self.state.log_event("fallback", "recalc_node", "Agent 会话不存在，退回单品槽位流程")
            yield from self.slot_fill_node()
            yield from self.compose_node()
            return
        previous = fork_state_for_recalc(loaded)
        self.state.log_event(
            "node_enter",
            "recalc_node",
            f"派生重算会话 {previous.session_id} ← 上一轮 {previous.parent_session_id}",
        )

        # 参数变更在代码里解析并落到 SKU 画像上，模型只负责重跑工具链与撰写答复；
        # 实测模型会反问「需要哪个 SKU 的实测退货率」，重算于是停在反问上。
        products = (previous.artifacts.get("extraction") or {}).get("products") or []
        change = parse_param_change(message, products) if products else None
        updated_products: list[dict[str, Any]] = []
        instruction = message
        if change is not None:
            updated_products, applied = apply_param_change(products, change)
            previous.artifacts.setdefault("extraction", {})["products"] = updated_products
            previous.param_change = change.to_dict(applied)
            instruction = build_instruction(message, change, len(updated_products))
        else:
            instruction = (
                f"{message}\n\n"
                "【这是改参数重算】上一轮的资料与 SKU 画像仍在上下文里，不要重新解析资料。"
                "请按用户给的新参数修改对应 SKU，然后重新调用 finance_calc → assess_risk → build_report，"
                "产出新的结论与待办；若用户没指明是哪个 SKU，就对全部 SKU 应用同一变更并在答复里说明。"
            )

        yield from self._run_agent_stream(
            user_message=instruction,
            raw_text=previous.raw_text,
            file_names=previous.file_names,
            file_types=previous.file_types,
            data_source=previous.data_source,
            db_datasets=previous.db_datasets,
            state=previous,
        )

        agent = self._agent_holder.get("agent")
        if agent is not None and change is not None:
            pending: list[Any] = []
            ensure_recomputed(agent, change, updated_products, on_event=pending.append)
            AgentRunner._persist(agent)
            for event in pending:
                mapped = self._agent_event(event)
                if mapped is not None:
                    yield mapped
        if agent is None:
            error = str(self._agent_holder.get("error") or "Agent 主循环未返回结果")
            answer = f"按新参数重算失败：{error}。可以换个说法再试一次。"
            self.state.add_message("assistant", answer)
            self.state.finalize("fallback")
            self.state.log_event("fallback", "recalc_node", error)
            self._save_memory(keep_slots=True)
            yield from self._emit_answer(answer)
            yield ("trace", self.state.dev_trace)
            yield ("done", {"status": self.state.final_status, "thread_id": self.state.thread_id})
            return

        self.agent_session_id = agent.session_id
        for card in self._agent_cards(agent):
            yield card

        answer = (agent.final_answer or "").strip() or "已按新参数重算，详见上方卡片。"
        self.state.add_message("assistant", answer)
        status = "success" if agent.status == "done" else "partial" if agent.status == "degraded" else "fallback"
        self.state.finalize(status)
        self.state.log_event(
            "final",
            "recalc_node",
            f"改参数重算完成：session_id={agent.session_id} status={agent.status}",
        )
        self._save_memory(keep_slots=True)
        self.state.log_snapshot(
            "recalc_node", self.state.snapshot_summary(), int((time.perf_counter() - started) * 1000)
        )
        yield from self._emit_answer(answer)
        yield ("suggestions", {"items": build_agent_suggestions(agent.artifacts or {})})
        yield ("trace", self.state.dev_trace)
        yield (
            "done",
            {
                "status": self.state.final_status,
                "thread_id": self.state.thread_id,
                "session_id": agent.session_id,
                # 上一轮报告仍在磁盘上，前端可据此回放「改参数前」的结论
                "parent_session_id": agent.parent_session_id,
                "param_change": agent.param_change,
            },
        )

    def _agent_event(self, event: Any) -> ChatEvent | None:
        """Agent trace 事件 → 聊天 SSE 事件。工具事件保留入参/出参，供前端展开查看。"""
        event_type = getattr(event, "type", "")
        if event_type == "tool_start":
            return (
                "tool",
                {
                    "tool_name": event.tool_name,
                    "status": "running",
                    "attempt": 1,
                    "duration_ms": 0,
                    "validation": "passed",
                    "retried": False,
                    "error": None,
                    "input": event.arguments,
                    "output": None,
                    "feedback": None,
                },
            )
        if event_type == "tool_end":
            ok = event.ok is not False
            record = ToolCallRecord(
                tool_name=event.tool_name,
                attempt=1,
                input=event.arguments,
                output={"summary": event.summary},
                validation="passed" if ok else "failed",
                error=event.error,
                duration_ms=int(event.duration_ms or 0),
                retried=False,
            )
            return self._tool_event(record, feedback=event.error if not ok else None)
        # route / llm_call / fallback / final：只更新阶段文案与 dev_trace
        summary = str(getattr(event, "summary", "") or event_type)
        self.state.log_event(event_type or "node_enter", "agent_loop", summary)
        return self._status(summary, "agent_loop")

    def _agent_cards(self, agent: Any) -> list[ChatEvent]:
        """把 Agent 产物转成聊天卡片，字段与聊天模式原有卡片保持一致。"""
        artifacts = agent.artifacts or {}
        products = artifacts.get("extraction", {}).get("products", []) or artifacts.get("products", [])
        finance_rows = artifacts.get("finance", {}).get("rows", [])
        findings = artifacts.get("findings", []) or artifacts.get("report", {}).get("findings", [])
        report = artifacts.get("report", {}) or {}
        conclusions = report.get("conclusions", [])
        todos = report.get("todos", [])
        metrics = report.get("metrics", {})

        cards: list[ChatEvent] = []
        if products:
            cards.append(("card", {"type": "info", "payload": {"rows": [self._agent_info_row(p) for p in products]}}))
        if finance_rows:
            cards.append(
                ("card", {"type": "finance", "payload": {"rows": [self._agent_finance_row(r) for r in finance_rows]}})
            )
        if findings:
            cards.append(("card", {"type": "risk", "payload": {"rows": [self._agent_risk_row(f, i) for i, f in enumerate(findings)]}}))
        if conclusions:
            decision = (
                f"主推 {metrics.get('recommend_count', 0)} 个 / 试销 {metrics.get('trial_count', 0)} 个 / "
                f"暂缓 {metrics.get('reject_count', 0) + metrics.get('pending_count', 0)} 个"
            )
            reason = "；".join(f"{c.get('sku')} {c.get('verdict_label')}：{c.get('reason')}" for c in conclusions)
            cards.append(
                ("card", {"type": "proposal", "payload": {"decision": decision, "reason": reason, "channel": ""}})
            )
        if todos:
            cards.append(
                (
                    "card",
                    {
                        "type": "todo",
                        "payload": {
                            "rows": [
                                {
                                    "task": t.get("title", ""),
                                    "owner": t.get("owner", ""),
                                    "priority": t.get("priority", "P1"),
                                    "due": t.get("due", ""),
                                    "mode": t.get("mode", ""),
                                    "ref_ids": t.get("ref_ids", []),
                                    "source_rule": t.get("source_rule", ""),
                                }
                                for t in todos
                            ]
                        },
                    },
                )
            )
        return cards

    @staticmethod
    def _pct(value: Any) -> str:
        return f"{float(value) * 100:.1f}%" if isinstance(value, (int, float)) else "—"

    @classmethod
    def _agent_info_row(cls, product: dict[str, Any]) -> dict[str, Any]:
        low, high = product.get("competitor_min"), product.get("competitor_max")
        if low is not None and high is not None:
            band = f"{low}–{high}"
        elif product.get("our_price") is not None:
            band = str(product.get("our_price"))
        else:
            band = "—"
        return {
            "sku": product.get("sku", ""),
            "category": product.get("category") or "—",
            "price_band": band,
            "cost": product.get("cost") if product.get("cost") is not None else "—",
            "moq": product.get("moq") if product.get("moq") is not None else "—",
            "lead_time_days": product.get("lead_time_days") if product.get("lead_time_days") is not None else "—",
            "return_rate": cls._pct(product.get("return_rate")),
            "bad_review_keywords": "/".join(product.get("negative_keywords") or []) or "—",
            "missing_or_conflict": "；".join(product.get("data_gaps") or []) or "—",
        }

    @classmethod
    def _agent_finance_row(cls, row: dict[str, Any]) -> dict[str, Any]:
        monthly = (
            f"月利润 ¥{float(row.get('monthly_profit') or 0):.0f} · "
            f"月 ROI {float(row.get('monthly_roi') or 0):.1f} · "
            f"库存周转 {row.get('inventory_days', '—')} 天"
        )
        return {
            "sku": row.get("sku", ""),
            "gross_margin": cls._pct(row.get("gross_margin_rate")),
            "break_even_qty": row.get("breakeven_units") if row.get("breakeven_units") is not None else "—",
            "effective_margin_after_return": cls._pct(row.get("net_margin_rate")),
            "dye_surcharge": monthly,
            "note": row.get("reason") or "",
        }

    @staticmethod
    def _agent_risk_row(finding: dict[str, Any], index: int) -> dict[str, Any]:
        return {
            # 同一规则可能命中多个 SKU，附加序号避免前端按 type 做 key 时重复
            "type": f"{finding.get('rule_name', '风险')} #{index + 1}",
            "level": finding.get("level", "medium"),
            "reason": finding.get("evidence", ""),
            "suggestion": finding.get("suggestion", ""),
            "ref_ids": finding.get("ref_ids", []),
        }

    # ------------------------------------------------------ 1''. 追问解读
    def followup_node(self) -> Iterator[ChatEvent]:
        yield self._status("正在解读上一轮 Agent 报告", "followup_node")
        started = time.perf_counter()
        self.state.log_event("node_enter", "followup_node", f"agent_session_id={self.agent_session_id}")

        agent = AgentRunner.load_state(self.agent_session_id)
        if agent is None:
            # Agent 会话已清理：退回单品流程，至少不让用户卡住
            self.agent_session_id = ""
            self.state.log_event("fallback", "followup_node", "Agent 会话不存在，退回单品槽位流程")
            yield from self.slot_fill_node()
            yield from self.compose_node()
            return

        message = self.state.messages[-1]["content"]
        artifacts = agent.artifacts or {}
        report = artifacts.get("report", {}) or {}
        products = artifacts.get("extraction", {}).get("products", []) or artifacts.get("products", [])
        facts = {
            "用户问题": message,
            "SKU 结论": [
                {
                    "sku": c.get("sku"),
                    "结论": c.get("verdict_label"),
                    "风险等级": c.get("risk_level"),
                    "依据": c.get("reason"),
                    "角色": c.get("role"),
                    "渠道": c.get("channel_label"),
                    "目标人群": c.get("target_audience"),
                    "SKU 宽度": c.get("sku_width"),
                    "竞争度": (
                        f"{c.get('competition_score')}/5（{c.get('competition_level')}）"
                        if c.get("competition_score")
                        else "未知"
                    ),
                }
                for c in report.get("conclusions", [])
            ],
            "财务": [
                {
                    "sku": r.get("sku"),
                    "毛利率": self._pct(r.get("gross_margin_rate")),
                    "净利率": self._pct(r.get("net_margin_rate")),
                    "盈亏平衡件数": r.get("breakeven_units"),
                    "月利润": r.get("monthly_profit"),
                    "库存周转天数": r.get("inventory_days"),
                    "三档测算": [
                        {
                            "档位": s.get("label"),
                            "退货率": self._pct(s.get("return_rate")),
                            "佣金率": self._pct(s.get("commission_rate")),
                            "净利率": self._pct(s.get("net_margin_rate")),
                            "月利润": s.get("monthly_profit"),
                        }
                        for s in (r.get("scenarios") or [])
                    ],
                }
                for r in artifacts.get("finance", {}).get("rows", [])
            ],
            "渠道适配": [
                {
                    "渠道": row.get("label"),
                    "口径": row.get("basis"),
                    "价格带": row.get("price_band"),
                    "退货率假设": self._pct(row.get("return_rate_assumption")),
                    "佣金": self._pct(row.get("commission_rate")),
                    "测款天数": row.get("trial_days"),
                    "动销率达标": self._pct(row.get("sell_through_pass")),
                    "动销率淘汰": self._pct(row.get("sell_through_reject")),
                    "首单区间": row.get("first_order_units"),
                    "价格匹配": row.get("price_fit"),
                }
                for row in (report.get("channel_fit") or [])[:4]
            ],
            "风险": [
                {
                    "等级": f.get("level"),
                    "规则": f.get("rule_name"),
                    "证据": f.get("evidence"),
                    "建议": f.get("suggestion"),
                }
                for f in (artifacts.get("findings") or report.get("findings") or [])[:10]
            ],
            "待办": [
                {
                    "任务": t.get("title"),
                    "责任人": t.get("owner"),
                    "优先级": t.get("priority"),
                    "截止": t.get("due"),
                }
                for t in report.get("todos", [])[:10]
            ],
            "数据缺口": [gap for p in products for gap in (p.get("data_gaps") or [])][:10],
        }
        template = (
            f"基于上一轮 Agent 报告（共 {len(report.get('conclusions', []))} 个 SKU 结论），"
            "数字一律引用报告原文，不确定的请直接说需要补什么资料。"
        )
        answer, record = self._compose(facts, template)
        yield self._tool_event(record)

        self.state.add_message("assistant", answer)
        self.state.finalize("success")
        self.state.log_event("final", "followup_node", f"回复来源={record.output['source']}")
        self._save_memory(keep_slots=True)
        self.state.log_snapshot(
            "followup_node", self.state.snapshot_summary(), int((time.perf_counter() - started) * 1000)
        )
        yield from self._emit_answer(answer)
        yield ("suggestions", {"items": build_agent_suggestions(artifacts)})
        yield ("trace", self.state.dev_trace)
        yield ("done", {"status": self.state.final_status, "thread_id": self.state.thread_id})

    # ----------------------------------------------------------- 事件助手
    @staticmethod
    def _status(stage: str, node: str) -> ChatEvent:
        return ("status", {"stage": stage, "node": node})

    def _tool_event(self, record: ToolCallRecord, feedback: str | None = None) -> ChatEvent:
        self.state.log_tool(record)
        return (
            "tool",
            {
                "tool_name": record.tool_name,
                "status": "failed" if record.validation == "failed" else "success",
                "attempt": record.attempt,
                "duration_ms": record.duration_ms,
                "validation": record.validation,
                "retried": record.retried,
                "error": record.error,
                "input": record.input,
                "output": record.output,
                "feedback": feedback,
            },
        )

    def _close_node(self, node: str, started: float) -> None:
        self.state.log_event("node_exit", node, f"state={self.state.snapshot_summary()}")
        self.state.log_snapshot(node, self.state.snapshot_summary(), int((time.perf_counter() - started) * 1000))

    # --------------------------------------------------------- 1. 意图路由
    def router_node(self) -> Iterator[ChatEvent]:
        yield self._status("正在理解问题", "router_node")
        started = time.perf_counter()
        self.state.log_event("node_enter", "router_node", f"thread_id={self.state.thread_id}")

        memory = self.store.load(self.state.thread_id)
        if memory is not None:
            self._load_memory()

        message = self.state.messages[-1]["content"]
        rule_intent = detect_intent(message, self.state.raw_text)
        if CHITCHAT_PATTERN.fullmatch(message.strip().lower()):
            rule_intent = "chitchat"

        understand_started = time.perf_counter()
        understanding, reason = understand_message(
            message, self.state.raw_text, self.state.memory.get("slots") or {}
        )
        if understanding is not None:
            self.understanding = understanding
            self.understand_source = "llm"
            llm_intent = str(understanding.get("intent") or "").strip()
            intent = llm_intent if llm_intent in INTENT_VALUES else rule_intent
        else:
            self.understand_error = reason
            intent = rule_intent
        self.state.intent = intent

        yield self._tool_event(
            ToolCallRecord(
                tool_name="understand_message",
                attempt=1,
                input={
                    "message": message,
                    "raw_text_len": len(self.state.raw_text),
                    "llm_ready": llm_ready(),
                },
                output={
                    "intent": intent,
                    "rule_intent": rule_intent,
                    "source": self.understand_source,
                    "fallback_reason": self.understand_error,
                    "category": (understanding or {}).get("category"),
                    "price": (understanding or {}).get("price"),
                    "cost": (understanding or {}).get("cost"),
                    "return_rate": (understanding or {}).get("return_rate"),
                },
                validation="passed" if understanding is not None else "partial",
                duration_ms=int((time.perf_counter() - understand_started) * 1000),
                retried=False,
            )
        )
        self._close_node("router_node", started)

    # ------------------------------------------------------- 2. 槽位与追问
    def slot_fill_node(self) -> Iterator[ChatEvent]:
        yield self._status("正在抽取关键信息", "slot_fill_node")
        started = time.perf_counter()
        self.state.log_event("node_enter", "slot_fill_node", "抽取口语槽位")

        message = self.state.messages[-1]["content"]
        current = normalize_slots(message)
        if self.state.raw_text:
            current = merge_slots(current, normalize_slots(self.state.raw_text))
        if self.understanding is not None:
            # LLM 能听懂开放品类与中文数字，覆盖正则结果；非法值在 apply_llm_slots 里丢弃
            current = apply_llm_slots(current, self.understanding)

        slots = current
        memory_slots = self.state.memory.get("slots") or {}
        is_param_change = self.state.intent == "followup_param_change"
        # 本轮缺项或明确改参数时，都把 thread 记忆作为底、本轮槽位做覆盖，
        # 这样分多轮补充（先说品类、再说售价……）才能逐步累积，而不是每轮重问。
        if memory_slots and (is_param_change or current.missing()):
            try:
                remembered = SlotSet.model_validate(memory_slots)
            except ValidationError:
                remembered = None
            if remembered is not None:
                switched = bool(
                    current.category and remembered.category and current.category != remembered.category
                )
                if switched:
                    # 换品：旧品类的售价/成本/退货率不能带到新品类上，宁可重问也不算错账。
                    self.state.log_event(
                        "node_enter",
                        "slot_fill_node",
                        f"品类由 {remembered.category} 变为 {current.category}，视为换品，不沿用 thread 记忆",
                    )
                else:
                    slots = apply_overrides(remembered, current)
                    self.carried_slots = [
                        key
                        for key in SLOT_FIELDS
                        if getattr(current, key) is None and getattr(remembered, key) is not None
                    ]
                    self.param_change = is_param_change
                    self.memory_used = bool(self.carried_slots) or is_param_change

        missing = slots.missing()
        self.state.missing_slots = missing
        self.slots = slots
        self.state.extracted_info = slots.model_dump()

        record = ToolCallRecord(
            tool_name="normalize_slots",
            attempt=1,
            input={
                "message": message,
                "raw_text_len": len(self.state.raw_text),
                "memory_used": self.memory_used,
                "memory_carried": self.carried_slots,
            },
            output={
                "category": slots.category,
                "price": slots.price,
                "cost": slots.cost,
                "return_rate": slots.return_rate,
                "bad_keywords": slots.bad_keywords,
                "missing_slots": missing,
                "memory_carried": self.carried_slots,
            },
            validation="passed" if not missing else "partial",
            duration_ms=int((time.perf_counter() - started) * 1000),
            retried=False,
        )
        yield self._tool_event(record)
        self._close_node("slot_fill_node", started)

    # --------------------------------------------------- 3. 结构化（可重试）
    def extract_node(self) -> Iterator[ChatEvent]:
        yield self._status("正在整理商品信息", "extract_node")
        started = time.perf_counter()
        self.state.log_event("node_enter", "extract_node", "调用 extract_product_profile")

        payload = {
            "sku": "SPOKEN-01",
            "category": self.slots.category,
            "price_band": f"{self.slots.price:g}" if self.slots.price is not None else "",
            "price": self.slots.price,
            "cost": self.slots.cost,
            "return_rate": self.slots.return_rate,
            "bad_keywords": self.slots.bad_keywords,
            "missing_or_conflict": "未提供 MOQ / 交期 / 竞品价格带 / 合规检测",
        }

        for attempt in (1, 2):
            call_started = time.perf_counter()
            inject = self.state.simulate_error and (attempt == 1 or self.state.simulate_fallback)
            raw_output: dict[str, Any] = (
                {"sku": "SPOKEN-01", "category": self.slots.category} if inject else payload
            )
            try:
                profile = ExtractedProfile.model_validate(raw_output)
            except ValidationError as exc:
                detail = self._first_error(exc)
                duration_ms = int((time.perf_counter() - call_started) * 1000)
                error_text = f"Pydantic ValidationError: {detail}"
                reason = f"Pydantic校验失败：{detail}"
                feedback = (
                    f"上一次工具输出未通过 Pydantic 校验：{detail}。"
                    "请严格按 ExtractedProfile schema 补齐 sku / category / price_band / price / "
                    "cost / return_rate 后重新输出，不要省略字段。"
                )
                self.state.retry_count += 1
                yield self._tool_event(
                    ToolCallRecord(
                        tool_name="extract_product_profile",
                        attempt=attempt,
                        input=payload,
                        output=raw_output,
                        validation="failed",
                        error=error_text,
                        duration_ms=duration_ms,
                        retried=True,
                    ),
                    feedback=feedback,
                )
                self.state.log_event("validation_error", "extract_node", error_text)
                yield ("retry", {"attempt": attempt, "reason": reason, "feedback": feedback})
                self.state.log_event("retry", "extract_node", f"attempt={attempt} 回灌错误并重试")
                time.sleep(0.05)
                continue

            duration_ms = int((time.perf_counter() - call_started) * 1000)
            output = profile.model_dump()
            self.extracted = output
            self.state.extracted_info = {**output, "source": "spoken_text"}
            yield self._tool_event(
                ToolCallRecord(
                    tool_name="extract_product_profile",
                    attempt=attempt,
                    input=payload,
                    output=output,
                    validation="passed",
                    duration_ms=duration_ms,
                    retried=attempt > 1,
                )
            )
            self.state.log_event("tool_call", "extract_node", f"attempt={attempt} passed")
            yield ("card", {"type": "info", "payload": {"rows": [self._info_row()]}})
            self._close_node("extract_node", started)
            return

        self.extract_failed = True
        self.fallback_reason = f"extract_node 连续 2 次 Pydantic 校验失败，已转人工复核"
        self.state.log_event("fallback", "extract_node", self.fallback_reason)
        self._close_node("extract_node", started)

    @staticmethod
    def _first_error(exc: ValidationError) -> str:
        errors = exc.errors()
        if not errors:
            return "未知校验错误"
        first = errors[0]
        location = ".".join(str(item) for item in first.get("loc", ())) or "root"
        if first.get("type") == "missing":
            return f"缺少 {location} 字段"
        return f"{location} 字段不合法：{first.get('msg', '')}"

    # ----------------------------------------------------------- 4. 财务测算
    def finance_node(self) -> Iterator[ChatEvent]:
        yield self._status("正在算这笔账", "finance_node")
        started = time.perf_counter()
        self.state.log_event("node_enter", "finance_node", "调用 calculate_finance")

        finance = calc_finance(self.slots)
        self.finance = finance
        self.state.finance = finance.model_dump()

        yield self._tool_event(
            ToolCallRecord(
                tool_name="calculate_finance",
                attempt=1,
                input={
                    "price": finance.price,
                    "cost": finance.cost,
                    "return_rate": finance.return_rate,
                    "assumptions": finance.assumptions,
                },
                output=finance.model_dump(),
                validation="passed",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        )
        yield ("card", {"type": "finance", "payload": {"rows": [self._finance_row(finance)]}})
        self._close_node("finance_node", started)

    # ----------------------------------------------------------- 5. 风险识别
    def risk_node(self) -> Iterator[ChatEvent]:
        yield self._status("正在查选品红线", "risk_node")
        started = time.perf_counter()
        self.state.log_event("node_enter", "risk_node", "调用 assess_risk_rules")

        assert self.finance is not None
        risks = build_risks(self.slots, self.finance)
        self.risks = risks
        self.state.risks = [risk.model_dump() for risk in risks]

        yield self._tool_event(
            ToolCallRecord(
                tool_name="assess_risk_rules",
                attempt=1,
                input={"slots": self.slots.model_dump(), "finance": self.finance.model_dump()},
                output={"risks": self.state.risks, "high": sum(1 for risk in risks if risk.level == "high")},
                validation="passed",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        )
        self._close_node("risk_node", started)

    # ----------------------------------------------------------- 6. RAG 依据
    def rag_policy_node(self) -> Iterator[ChatEvent]:
        yield self._status("正在查规则依据", "rag_policy_node")
        started = time.perf_counter()
        self.state.log_event("node_enter", "rag_policy_node", "调用 rag_search_policy")

        query = self._policy_query()
        hits = search_policy(query, top_k=3)

        yield self._tool_event(
            ToolCallRecord(
                tool_name="rag_search_policy",
                attempt=1,
                input={"query": query, "top_k": 3},
                output={"hits": [hit["doc_id"] for hit in hits], "sources": [hit["source"] for hit in hits]},
                validation="passed",
                duration_ms=int((time.perf_counter() - started) * 1000),
            )
        )

        for index, hit in enumerate(hits, start=1):
            citation = Citation(
                index=index,
                source=hit["source"],
                snippet=hit["snippet"],
                score=hit["score"],
                keywords=hit["keywords"],
            )
            self.state.citations.append(citation.model_dump())
            self.state.log_rag(
                RagHit(
                    query=query,
                    doc_id=hit["doc_id"],
                    source=hit["source"],
                    snippet=hit["snippet"],
                    score=hit["score"],
                )
            )
            self.state.log_event("rag_hit", "rag_policy_node", f"[{index}] {hit['source']} · {hit['title']}")
            yield (
                "citation",
                {
                    "index": index,
                    "source": hit["source"],
                    "snippet": hit["snippet"],
                    "score": hit["score"],
                },
            )

        self._close_node("rag_policy_node", started)

    def _policy_query(self) -> str:
        parts: list[str] = [self.slots.category or ""]
        parts.extend(["退货率", "毛利", "成本"])
        parts.extend(self.slots.bad_keywords)
        parts.extend(risk.type for risk in self.risks)
        return " ".join(part for part in parts if part)

    # ------------------------------------------------------------- 7. 收尾
    def compose_node(self) -> Iterator[ChatEvent]:
        yield self._status("正在组织结论", "compose_node")
        started = time.perf_counter()
        self.state.log_event("node_enter", "compose_node", "组织结论与待办")

        if self.state.intent == "chitchat":
            yield from self._compose_chitchat(started)
            return
        if self.extract_failed:
            yield from self._compose_fallback(started)
            return
        if self.state.missing_slots:
            yield from self._compose_missing(started)
            return
        yield from self._compose_success(started)

    def _chitchat_answer(self) -> str:
        reply = str((self.understanding or {}).get("reply") or "").strip()
        if reply:
            return reply
        return chitchat_reply(self.state.messages[-1]["content"])

    def _compose_chitchat(self, started: float) -> Iterator[ChatEvent]:
        answer = self._chitchat_answer()
        self.state.add_message("assistant", answer)
        self.state.finalize("success")
        self.state.log_event(
            "final", "compose_node", f"final_status=success（闲聊，回复来源={self.understand_source}）"
        )
        # 闲聊不产出槽位，保留上一轮已确认的槽位，避免把记忆清空
        self._save_memory(keep_slots=True)
        self.state.log_snapshot(
            "compose_node", self.state.snapshot_summary(), int((time.perf_counter() - started) * 1000)
        )
        yield from self._emit_answer(answer)
        yield ("trace", self.state.dev_trace)
        yield ("done", {"status": self.state.final_status, "thread_id": self.state.thread_id})

    def _compose_fallback(self, started: float) -> Iterator[ChatEvent]:
        answer = (
            f"{self.fallback_reason}。\n"
            "工具连续两次输出未通过 Pydantic 校验，为避免给出错误结论，本次不输出财务与风险数字，"
            "已生成人工复核待办，请选品运营按口述参数人工核算后再上架。"
        )
        yield (
            "card",
            {
                "type": "todo",
                "payload": {
                    "rows": [
                        {
                            "task": f"人工复核：{self.slots.category or '待定品类'} 的口述参数并补算毛利、盈亏平衡",
                            "owner": "选品运营",
                            "priority": "P0",
                        },
                        {
                            "task": f"修正工具输出 schema 后重跑（{self.fallback_reason}）",
                            "owner": "算法工程",
                            "priority": "P1",
                        },
                    ]
                },
            },
        )
        self.state.add_message("assistant", answer)
        self.state.finalize("fallback")
        self.state.log_event("fallback", "compose_node", self.fallback_reason)
        self.state.log_event("final", "compose_node", "final_status=fallback")
        self._save_memory()
        self.state.log_snapshot("compose_node", self.state.snapshot_summary(), int((time.perf_counter() - started) * 1000))
        yield from self._emit_answer(answer)
        yield ("trace", self.state.dev_trace)
        yield ("done", {"status": self.state.final_status, "thread_id": self.state.thread_id})

    def _compose_missing(self, started: float) -> Iterator[ChatEvent]:
        template = self._missing_answer()
        facts = {
            "已知槽位": {
                SLOT_LABEL[key]: getattr(self.slots, key)
                for key in SLOT_FIELDS
                if getattr(self.slots, key) is not None
            },
            "缺失项": self.state.missing_slots,
            "要问的问题": [MISSING_QUESTIONS[slot] for slot in self.state.missing_slots],
            "沿用上轮的槽位": self.carried_slots,
        }
        answer, record = self._compose(facts, template)
        self.state.add_message("assistant", answer)
        self.state.finalize("partial")
        self.state.log_event("final", "compose_node", f"final_status=partial（缺槽追问，回复来源={record.output['source']}）")
        self._save_memory()
        self.state.log_snapshot("compose_node", self.state.snapshot_summary(), int((time.perf_counter() - started) * 1000))
        yield self._tool_event(record)
        yield ("card", {"type": "info", "payload": {"rows": [self._info_row()]}})
        yield from self._emit_answer(answer)
        yield ("trace", self.state.dev_trace)
        yield ("done", {"status": self.state.final_status, "thread_id": self.state.thread_id})

    def _compose_success(self, started: float) -> Iterator[ChatEvent]:
        assert self.finance is not None
        proposal = build_proposal(self.slots, self.finance, self.risks)
        todos = build_todos(self.slots, self.risks)
        template = self._complete_answer(proposal)
        facts = {
            "品类": self.slots.category,
            "售价": self._plain(self.finance.price),
            "成本": self._plain(self.finance.cost),
            "退货率百分比": self._plain(self.finance.return_rate),
            "毛利率百分比": round(self.finance.gross_margin_rate * 100, 1),
            "单件净利": round(self.finance.net_profit_per_unit, 1),
            "净利率百分比": round(self.finance.net_margin_rate * 100, 1),
            "盈亏平衡件数": self.finance.break_even_units,
            "固定投入": self._plain(ASSUMPTIONS["fixed_cost"]),
            "平台佣金比例": ASSUMPTIONS["platform_fee_rate"],
            "履约成本每件": self._plain(ASSUMPTIONS["fulfillment_per_unit"]),
            "差评关键词": self.slots.bad_keywords,
            "风险": self.state.risks,
            "提案": proposal,
            "citations": [
                {"index": c.get("index"), "source": c.get("source"), "snippet": c.get("snippet")}
                for c in self.state.citations[:3]
            ],
            "本轮是否只改参数": self.param_change,
            "沿用上轮的槽位": self.carried_slots,
        }
        answer, record = self._compose(facts, template)

        risk_rows = [
            {**risk, "evidence": self._evidence_for(f"{risk['type']}{risk['reason']}")}
            for risk in self.state.risks
        ]
        yield self._tool_event(record)
        yield ("card", {"type": "risk", "payload": {"rows": risk_rows}})
        yield (
            "card",
            {
                "type": "proposal",
                "payload": {**proposal, "evidence": self._evidence_for(proposal["decision"] + proposal["reason"])},
            },
        )
        yield ("card", {"type": "todo", "payload": {"rows": todos}})

        self.state.add_message("assistant", answer)
        self.state.finalize("success")
        self.state.log_event("final", "compose_node", f"final_status=success（回复来源={record.output['source']}）")
        self._save_memory()
        self.state.log_snapshot("compose_node", self.state.snapshot_summary(), int((time.perf_counter() - started) * 1000))
        yield from self._emit_answer(answer)
        yield ("suggestions", {"items": build_slot_suggestions(self.slots, self.finance, self.risks)})
        yield ("trace", self.state.dev_trace)
        yield ("done", {"status": self.state.final_status, "thread_id": self.state.thread_id})

    @staticmethod
    def _plain(value: float | None) -> float | int | None:
        """整数值去掉小数尾巴，避免模型把 219 复述成 219.0。"""
        if value is None:
            return None
        number = float(value)
        return int(number) if number.is_integer() else round(number, 2)

    def _compose(self, facts: dict[str, Any], template: str) -> tuple[str, ToolCallRecord]:
        """LLM 组织答复；失败时用模板兜底，并把来源写进工具事件供前端展示。"""
        started = time.perf_counter()
        answer, source, error = compose_answer(facts, template)
        record = ToolCallRecord(
            tool_name="compose_answer",
            attempt=1,
            input={"fact_keys": sorted(facts.keys()), "llm_ready": llm_ready()},
            output={"source": source, "fallback_reason": error, "answer": answer},
            validation="passed" if source == "llm" else "partial",
            duration_ms=int((time.perf_counter() - started) * 1000),
            retried=False,
        )
        return answer, record

    # --------------------------------------------------------- 文本与卡片
    def _emit_answer(self, answer: str) -> Iterator[ChatEvent]:
        for index in range(0, len(answer), 8):
            yield ("token", {"text": answer[index : index + 8]})
            time.sleep(0.015)

    def _info_row(self) -> dict[str, Any]:
        slots = self.slots
        missing = slots.missing()
        return {
            "sku": "SPOKEN-01",
            "category": slots.category or "待补充",
            "price_band": f"{slots.price:g}" if slots.price is not None else "—",
            "cost": slots.cost if slots.cost is not None else "—",
            "moq": "—",
            "lead_time_days": "—",
            "return_rate": f"{slots.return_rate:g}%" if slots.return_rate is not None else "—",
            "bad_review_keywords": "/".join(slots.bad_keywords) if slots.bad_keywords else "—",
            "missing_or_conflict": ("缺少 " + "、".join(missing)) if missing else "未提供 MOQ / 交期 / 竞品价格带",
        }

    def _finance_row(self, finance: FinanceResult) -> dict[str, Any]:
        return {
            "sku": "SPOKEN-01",
            "gross_margin": f"{finance.gross_margin_rate * 100:.1f}%",
            "break_even_qty": finance.break_even_units if finance.break_even_units is not None else "—",
            "effective_margin_after_return": f"{finance.net_margin_rate * 100:.1f}%",
            "dye_surcharge": "未含固色/抗起球工艺加价，按口述成本测算",
            "note": (
                f"售价 {finance.price:g}、成本 {finance.cost:g}、退货率 {finance.return_rate:g}%，"
                f"单件净利 {finance.net_profit_per_unit:.1f} 元"
            ),
        }

    def _evidence_for(self, text: str) -> list[dict[str, Any]]:
        matched = [
            citation
            for citation in self.state.citations
            if any(keyword in text for keyword in citation.get("keywords", []))
        ]
        chosen = (matched or self.state.citations)[:2]
        return [
            {
                "index": citation["index"],
                "source": citation["source"],
                "snippet": citation["snippet"],
                "score": citation["score"],
            }
            for citation in chosen
        ]

    def _tag(self, text: str) -> str:
        for citation in self.state.citations:
            if any(keyword in text for keyword in citation.get("keywords", [])):
                return f"[{citation['index']}]"
        return ""

    def _slot_text(self, key: str) -> str:
        value = getattr(self.slots, key)
        if isinstance(value, (int, float)):
            return f"{SLOT_LABEL[key]} {value:g}"
        return f"{SLOT_LABEL[key]} {value}"

    def _missing_answer(self) -> str:
        questions = "\n".join(
            f"{index + 1}. {MISSING_QUESTIONS[slot]}" for index, slot in enumerate(self.state.missing_slots)
        )
        prefix = ""
        if self.carried_slots:
            known = "、".join(self._slot_text(key) for key in self.carried_slots)
            prefix = f"我沿用了 thread 里已有的 {known}，"
        return (
            f"{prefix}想帮你把这笔账算准，还差 {len(self.state.missing_slots)} 个信息：\n{questions}\n"
            "补齐后我直接给你算毛利、盈亏平衡和上架建议。"
        )

    def _complete_answer(self, proposal: dict[str, str]) -> str:
        assert self.finance is not None
        finance = self.finance
        slots = self.slots
        prefix = ""
        if self.param_change:
            prefix = (
                f"按 thread 里上次的 {slots.category or '同款'} / 售价 {finance.price:g} / "
                f"退货率 {finance.return_rate:g}%，只把成本改成 {finance.cost:g} 重新算：\n"
            )
        elif self.carried_slots:
            known = "、".join(self._slot_text(key) for key in self.carried_slots)
            prefix = f"结合前面几轮补充的 {known}，"
        lines = [
            prefix
            + f"算完了：{slots.category}售价 {finance.price:g}、成本 {finance.cost:g}，"
            f"毛利率 {finance.gross_margin_rate * 100:.1f}%。{self._tag('毛利')}",
            f"扣掉平台佣金 5%、履约 {ASSUMPTIONS['fulfillment_per_unit']:g} 元、退货损耗后，"
            f"单件净利约 {finance.net_profit_per_unit:.1f} 元，净利率 {finance.net_margin_rate * 100:.1f}%。",
        ]
        if finance.break_even_units is not None:
            lines.append(f"按固定投入 {ASSUMPTIONS['fixed_cost']:g} 元算，盈亏平衡约 {finance.break_even_units} 件。")
        if slots.bad_keywords:
            lines.append(
                f"评论集中在{'、'.join(slots.bad_keywords)}，按品质口碑风险处理，先打样再放量。{self._tag('起球')}"
            )
        tags = "".join(f"[{citation['index']}]" for citation in self.state.citations[:3])
        lines.append(f"结论：{proposal['decision']}。依据 {tags}" if tags else f"结论：{proposal['decision']}。")
        return "\n".join(lines)

    def _save_memory(self, keep_slots: bool = False) -> None:
        try:
            history = list(self.state.memory.get("messages", [])) + self.state.messages
            slots = self.state.memory.get("slots") if keep_slots else self.slots.model_dump()
            memory = ThreadMemory(
                thread_id=self.state.thread_id,
                slots=slots or {},
                messages=history[-40:],
                agent_session_id=self.agent_session_id,
            )
            self.store.save(memory)
            self.state.memory = memory.model_dump()
        except Exception as exc:  # 记忆失败不影响本轮结论
            self.state.log_event("error", "memory", f"thread 记忆保存失败：{exc}")
