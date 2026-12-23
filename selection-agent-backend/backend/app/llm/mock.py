"""Mock LLM：无 API Key / 断网时的确定性规划器，保证全流程可离线演示。

它模拟真实 function-calling 模型的决策行为：
- 根据资料完整度自主决定先提取还是先出待补充清单；
- 资料齐全时按 提取 → 财务 → 风险 → 循证 → 报告 的顺序调用；
- 多轮追问时先做 RAG 检索（口语化查询），再基于报告与知识片段回答。
"""

from __future__ import annotations

import uuid
from typing import Any

from app.llm.base import ChatMessage, ToolCall

DEFAULT_FILES = [
    "竞品商品卡.txt",
    "评论摘录.csv",
    "价格表.csv",
    "供应商报价.csv",
    "退货原因.csv",
    "类目趋势笔记.md",
]

RAG_TRIGGERS = [
    "压货",
    "库存",
    "滞销",
    "周转",
    "卖不动",
    "退货",
    "差评",
    "价格战",
    "降价",
    "毛利",
    "利润",
    "赚",
    "成本",
    "交期",
    "供应商",
    "合规",
    "尺码",
    "试销",
    "上架",
    "拍摄",
    "竞品",
    "选品",
    "能不能上",
    "值得",
    "贵",
]


class MockLLMClient:
    label = "mock"

    def chat(
        self,
        messages: list[ChatMessage],
        tools: list[dict[str, Any]],
        context: dict[str, Any] | None = None,
    ) -> ChatMessage:
        ctx = context or {}
        route: str = ctx.get("route") or "hybrid"
        artifacts = ctx.get("artifacts", {})
        data_source: str = ctx.get("data_source") or "file"
        file_names: list[str] = ctx.get("file_names") or []
        file_types: dict[str, str] = ctx.get("file_types") or {}
        if data_source == "file" and not file_names:
            file_names = DEFAULT_FILES
        db_datasets: list[str] = ctx.get("db_datasets") or []
        called = [m.name for m in messages if m.role == "tool"]
        last_user = next((m.content for m in reversed(messages) if m.role == "user"), "")
        last_user_idx = max(
            (i for i, m in enumerate(messages) if m.role == "user"),
            default=0,
        )
        turn_tools = [m for m in messages[last_user_idx:] if m.role == "tool"]

        # 新勾选但尚未解析的资料优先解析：即使上一轮已经出过报告，也不能漏掉新增资料。
        # markers 来自历史 tool 消息，解析成功或失败都会留痕，因此不会重复解析同一份。
        markers = self._parse_markers(messages)
        pending = [name for name in file_names if f"parse:{name}" not in markers]
        pending_db = [dataset for dataset in db_datasets if f"parse:db:{dataset}" not in markers]
        if route != "retrieval":
            if pending:
                return self._tool_call(
                    "parse_materials",
                    {
                        "source": "file",
                        "file_name": pending[0],
                        "material_type": file_types.get(pending[0], "auto"),
                    },
                    marker=f"parse:{pending[0]}",
                )
            if pending_db:
                dataset = pending_db[0]
                return self._tool_call(
                    "parse_materials",
                    {"source": "database", "dataset": dataset},
                    marker=f"parse:db:{dataset}",
                )

        # Retrieval 路由：无论是否已有业务报告，都只查知识库。
        if route == "retrieval":
            if not turn_tools:
                return self._tool_call("search_knowledge", {"query": last_user, "top_k": 4})
            return self._answer_retrieval(last_user, artifacts.get("knowledge_hits", []))

        # 报告已生成：多轮追问也遵守路由约束。
        if artifacts.get("report"):
            turn_tool_names = {m.name for m in turn_tools}
            if route == "tool":
                if not turn_tools:
                    return self._followup_business_tool(last_user, artifacts)
                return self._answer_followup(last_user, artifacts, [])
            if route == "hybrid":
                business_done = any(
                    name in {"finance_calc", "assess_risk", "build_report"}
                    for name in turn_tool_names
                )
                if not business_done:
                    return self._followup_business_tool(last_user, artifacts)
                if "search_knowledge" not in turn_tool_names:
                    return self._tool_call("search_knowledge", {"query": last_user, "top_k": 4})
                return self._answer_followup(
                    last_user, artifacts, artifacts.get("knowledge_hits", [])
                )
            if not turn_tools and self._needs_rag(last_user):
                return self._tool_call("search_knowledge", {"query": last_user, "top_k": 4})
            if not turn_tools:
                return self._answer_followup(last_user, artifacts, [])
            if any(m.name == "search_knowledge" for m in turn_tools):
                return self._answer_followup(last_user, artifacts, artifacts.get("knowledge_hits", []))
            return ChatMessage(role="assistant", content=self._final_summary(artifacts))

        # 1) 逐个解析资料包已在入口处优先处理（新增资料不会被上一轮的报告挡掉）

        # 2) 信息提取（Skill 1）
        if "extract_product_info" not in called:
            return self._tool_call("extract_product_info", {})

        extraction = artifacts.get("extraction", {})
        # 3) 缺成本/售价：先出待补充清单，跳过财务测算（自主规划分支）
        if not extraction.get("ready_for_finance") and "build_report" not in called:
            return self._tool_call("build_report", {"escalate_reason": ""})

        # 4) 财务测算（Skill 3）
        if "finance_calc" not in called:
            return self._tool_call("finance_calc", {})

        # 5) 风险识别（Skill 2）
        if "assess_risk" not in called:
            return self._tool_call("assess_risk", {})

        # 6) Hybrid 路由在 Tool 链之后执行 RAG；Tool 路由跳过检索
        if route == "hybrid" and "search_knowledge" not in called:
            return self._tool_call(
                "search_knowledge",
                {"query": self._build_query(extraction), "top_k": 4},
            )

        # 7) 结构化报告与待办
        if "build_report" not in called:
            return self._tool_call("build_report", {})

        return ChatMessage(role="assistant", content=self._final_summary(artifacts))

    # ------------------------------------------------------------- planning
    def _followup_business_tool(self, question: str, artifacts: dict[str, Any]) -> ChatMessage:
        """多轮请求先刷新与问题相关的业务产物，再由 Tool/Hybrid 路由收尾。"""
        if any(key in question for key in ("待办", "P0", "报告", "结论", "推荐", "主推", "竞品")):
            return self._tool_call("build_report", {})
        if any(key in question for key in ("毛利", "利润", "成本", "财务", "回本", "库存周转")):
            if artifacts.get("extraction"):
                return self._tool_call("finance_calc", {})
        if artifacts.get("extraction"):
            return self._tool_call("assess_risk", {})
        return self._tool_call("build_report", {})

    @staticmethod
    def _parse_markers(messages: list[ChatMessage]) -> set[str]:
        return {
            m.name
            for m in messages
            if m.role == "tool" and m.name and m.name.startswith("parse:")
        }

    @staticmethod
    def _build_query(extraction: dict[str, Any]) -> str:
        reasons: list[str] = []
        keywords: list[str] = []
        for product in extraction.get("products", []):
            reasons.extend(product.get("return_reasons", []))
            keywords.extend(product.get("negative_keywords", []))
        tail = " ".join(dict.fromkeys([*reasons[:4], *keywords[:4]]))
        return f"选品 毛利 库存 滞销 退货率 价格战 供应商 交期 合规 尺码表 试销 {tail}"

    @staticmethod
    def _needs_rag(question: str) -> bool:
        return any(trigger in question for trigger in RAG_TRIGGERS)

    def _tool_call(self, name: str, arguments: dict[str, Any], marker: str | None = None) -> ChatMessage:
        call = ToolCall(call_id=f"call_{uuid.uuid4().hex[:10]}", name=name, arguments=arguments)
        msg = ChatMessage(role="assistant", content="", tool_calls=[call])
        msg.name = marker or name  # marker 仅供 mock 规划记忆，wire 序列化时不带出
        return msg

    # -------------------------------------------------------------- answers
    @staticmethod
    def _answer_retrieval(question: str, hits: list[dict[str, Any]]) -> ChatMessage:
        if not hits:
            return ChatMessage(
                role="assistant",
                content="知识库中未检索到足够依据，暂不能可靠回答。请补充相关 SOP 或趋势资料，或换一种问法。",
            )
        lines = ["根据知识库检索结果："]
        for hit in hits[:3]:
            text = (hit.get("text") or "").replace("\n", " ").strip()
            lines.append(f"- {hit.get('title', '')}：{text[:180]}")
        lines.append("\n【检索依据】")
        lines.extend(
            f"- {hit.get('title', '')}（{hit.get('source', '')}，score {hit.get('score', 0)}）"
            for hit in hits[:3]
        )
        return ChatMessage(role="assistant", content="\n".join(lines))

    def _answer_followup(
        self,
        question: str,
        artifacts: dict[str, Any],
        hits: list[dict[str, Any]],
    ) -> ChatMessage:
        question = question or ""
        report = artifacts.get("report", {})
        findings = report.get("findings", [])
        todos = report.get("todos", [])
        conclusions = report.get("conclusions", [])
        finance_rows = report.get("finance_rows", [])
        comparison = report.get("competitor_comparison", [])

        lines: list[str]
        if "证据" in question:
            lines = ["各风险项的证据链如下："]
            for i, finding in enumerate(findings[:6], 1):
                lines.append(f"{i}. {finding['rule_name']}（{finding['rule_id']}）：{finding['evidence']}")
        elif "P0" in question or "高优" in question or "优先" in question:
            p0 = [todo for todo in todos if todo["priority"] == "P0"]
            lines = [f"共 {len(p0)} 条 P0 高优待办："]
            lines.extend(f"- {todo['title']}（责任人：{todo['owner']}，截止：{todo['due']}）" for todo in p0)
        elif "人工" in question or "复核" in question or "待办" in question:
            review = [todo for todo in todos if todo["mode"] == "review"]
            lines = [f"需要人工复核的待办共 {len(review)} 条："]
            lines.extend(f"- {todo['title']}（{todo['owner']}）" for todo in review)
        elif any(key in question for key in ("压货", "库存", "滞销", "周转", "卖不动")):
            lines = ["库存与滞销判断如下："]
            risky = [row for row in finance_rows if (row.get("inventory_days") or 0) > 60]
            for row in sorted(risky, key=lambda item: item.get("inventory_days") or 0, reverse=True):
                lines.append(
                    f"- {row['sku']}：库存周转约 {row['inventory_days']} 天"
                    f"（起订量/月销推算），结论：{self._verdict_label(row.get('verdict'))}"
                )
            if not risky:
                lines.append("- 当前候选 SKU 库存周转均在 60 天以内，暂无明显压货风险。")
        elif any(key in question for key in ("退货", "差评")):
            matched = [f for f in findings if f["rule_id"] == "S003"]
            lines = ["退货与差评风险如下："]
            if matched:
                lines.extend(f"- {f['evidence']}" for f in matched)
            else:
                lines.append("- 未命中高退货率规则。")
        elif any(key in question for key in ("价格战", "竞品", "降价", "价格带")):
            lines = ["竞品价格带如下："]
            for row in comparison:
                lines.append(
                    f"- {row['sku']}：我方 {row.get('our_price') or '-'} 元，竞品 "
                    f"{row.get('competitor_min') or '-'}–{row.get('competitor_max') or '-'} 元，"
                    f"{row.get('position')}"
                )
        elif any(key in question for key in ("毛利", "利润", "赚", "成本", "贵")):
            if finance_rows:
                lines = ["财务测算如下："]
                for row in sorted(finance_rows, key=lambda item: item.get("gross_margin_rate") or 0, reverse=True):
                    lines.append(
                        f"- {row['sku']}：售价 {row.get('price') or '-'} 元、成本 {row.get('cost') or '-'} 元，"
                        f"毛利率 {self._pct(row.get('gross_margin_rate'))}，"
                        f"单件净利 {row.get('net_margin_per_unit') or '-'} 元，"
                        f"{self._verdict_label(row.get('verdict'))}"
                    )
            else:
                lines = ["当前缺少成本数据，未执行财务测算，请先按待补充清单向供应商核价。"]
        elif any(key in question for key in ("交期", "供应商", "合规", "尺码")):
            matched = [f for f in findings if f["rule_id"] == "S005"]
            lines = ["供应商交期与合规风险如下："]
            if matched:
                lines.extend(f"- {f['evidence']}；建议：{f['suggestion']}" for f in matched)
            else:
                lines.append("- 未命中供应商交期/合规风险。")
        elif any(key in question for key in ("推荐", "主推", "选哪个", "上哪个", "结论")):
            lines = ["选品结论如下："]
            for item in conclusions:
                lines.append(
                    f"- {item['sku']} {item.get('product_name', '')}：{item['verdict_label']}"
                    f"（{item['reason']}）"
                )
        else:
            m = report.get("metrics", {})
            lines = [
                f"本次共评估 {m.get('sku_count', 0)} 个 SKU：建议主推 {m.get('recommend_count', 0)} 个、"
                f"谨慎试销 {m.get('trial_count', 0)} 个、暂缓 {m.get('reject_count', 0)} 个；"
                f"命中风险 {m.get('risk_total', 0)} 条，待办 {m.get('todo_count', 0)} 条。"
            ]
            if conclusions:
                best = conclusions[0]
                lines.append(f"优先看 {best['sku']}：{best['verdict_label']}，{best['reason']}。")
            lines.append("可以继续问我毛利、库存、退货、竞品价格或待办。")

        if hits:
            lines.append("\n【检索依据】")
            for hit in hits[:3]:
                text = (hit.get("text") or "").replace("\n", " ")
                lines.append(f"- {hit.get('title', '')}（{hit.get('source', '')}）：{text[:90]}…")
        return ChatMessage(role="assistant", content="\n".join(lines))

    @staticmethod
    def _final_summary(artifacts: dict[str, Any]) -> str:
        report = artifacts.get("report")
        if not report:
            return "资料处理完成，但未生成有效报告，请检查输入资料或补齐成本/价格数据。"
        m = report.get("metrics", {})
        conclusions = report.get("conclusions", [])
        recommend = [c["sku"] for c in conclusions if c["verdict"] == "recommend"]
        trial = [c["sku"] for c in conclusions if c["verdict"] == "trial"]
        reject = [c["sku"] for c in conclusions if c["verdict"] in {"reject", "pending"}]
        if not conclusions:
            return (
                "选品分析完成：暂未形成有效 SKU 结论，共识别数据缺口 "
                f"{m.get('data_gap_count', 0)} 项，已生成待补充清单与核价待办，请补齐资料后重跑。"
            )
        return (
            f"选品分析完成：共评估 {m.get('sku_count', 0)} 个 SKU，"
            f"建议主推 {('、'.join(recommend)) or '无'}，"
            f"谨慎试销 {('、'.join(trial)) or '无'}，"
            f"暂缓/待补充 {('、'.join(reject)) or '无'}；"
            f"共命中风险 {m.get('risk_total', 0)} 条（高 {m.get('high', 0)}/中 {m.get('medium', 0)}/低 {m.get('low', 0)}），"
            f"生成待办 {m.get('todo_count', 0)} 条，数据缺口 {m.get('data_gap_count', 0)} 项。"
            "详细的市场趋势、竞品对比、财务测算与证据链请查看分析产物。"
        )

    @staticmethod
    def _verdict_label(verdict: str | None) -> str:
        return {
            "recommend": "建议主推",
            "trial": "谨慎试销",
            "reject": "暂缓/放弃",
            "pending": "待补充资料",
        }.get(verdict or "", "待评估")

    @staticmethod
    def _pct(value: float | None) -> str:
        return f"{value:.1%}" if isinstance(value, (int, float)) else "-"
