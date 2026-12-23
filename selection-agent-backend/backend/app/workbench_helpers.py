"""当前工作台保留的 Agent 报告辅助函数。

旧 /api/chat/stream 聊天图已移除；建议生成与参数重算分叉仍由 /api/run 使用。
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
import uuid

from app.agent.state import AgentState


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


