"""ReAct 主循环：规划 → 调用 → 校验 → 再规划，带熔断与连续失败降级。

运行时机制：
1. 每轮把消息历史和工具 schema 交给 LLM，模型自主决定下一步；
2. 工具结果经 SkillResult 统一信封校验，失败时带修复提示回灌下一轮；
3. 连续 MAX_CONSECUTIVE_FAILURES 次工具失败 → 转人工复核；
4. MAX_AGENT_STEPS 硬熔断，超限后用已有产物走模板兜底，状态标记 degraded；
5. 每个动作写 TraceEvent，通过 on_event 实时推给 SSE，并随 state 落盘可回放。
"""

from __future__ import annotations

import json
import uuid
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from app import industry
from app.agent.prompts import build_system_prompt
from app.agent.registry import SkillRegistry
from app.agent.state import AgentState, TraceEvent
from app.config import RUNS_DIR, settings
from app.datasource.files import resolve_selection
from app.llm.base import ChatMessage, ToolCall
from app.router import chitchat_response, decide_route
from app.schemas import SkillResult
from app.usage import merge_usage
from app.usage_tracker import usage_scope

EventCallback = Callable[[TraceEvent], None]


def _find_all(text: str, needle: str) -> list[int]:
    indexes: list[int] = []
    start = text.find(needle)
    while start != -1:
        indexes.append(start)
        start = text.find(needle, start + len(needle))
    return indexes


def _material_key(source: str, name: str) -> str:
    """资料去重键：来源 + 名称，文件 / 数据库 / 粘贴三条通道各不串号。"""
    return f"{source}:{name}"


def _digest_key(data: dict[str, Any]) -> str:
    """MaterialDigest → 去重键。同一份资料被重复解析时覆盖，而不是在 materials 里追加。"""
    source = str(data.get("source") or "file")
    if source == "database":
        # 数据库摘要的 file_id 形如 db_price_list，还原成数据集名才能和调用参数对齐
        return _material_key("database", str(data.get("file_id") or "").removeprefix("db_"))
    if source == "inline":
        return _material_key("inline", "")
    return _material_key("file", str(data.get("file_name") or data.get("file_id") or ""))


def _call_key(arguments: dict[str, Any]) -> str | None:
    """parse_materials 调用参数 → 去重键，用来记录「这份资料已经试过」。"""
    source = str(arguments.get("source") or "file")
    if source == "database":
        dataset = str(arguments.get("dataset") or "")
        return _material_key("database", dataset) if dataset else None
    if source == "inline":
        return _material_key("inline", "")
    name = str(arguments.get("file_name") or "")
    return _material_key("file", name) if name else None


class AgentRunner:
    def __init__(self, llm_client: Any, registry: SkillRegistry | None = None) -> None:
        self.llm = llm_client
        self.registry = registry or SkillRegistry()

    # ------------------------------------------------------------------ main
    def run(
        self,
        user_message: str,
        file_names: list[str] | None = None,
        file_types: dict[str, str] | None = None,
        data_source: str = "file",
        db_datasets: list[str] | None = None,
        raw_text: str = "",
        simulate_error: bool = False,
        state: AgentState | None = None,
        on_event: EventCallback | None = None,
        pack_id: str | None = None,
    ) -> AgentState:
        state = state or AgentState()
        state.pack_id = industry.resolve_pack_id(pack_id or state.pack_id)
        # 统计本次运行内所有模型调用，并让 Skill/规则读取当前行业包。
        with industry.pack_context(state.pack_id), usage_scope() as usage:
            result = self._run_impl(
                user_message,
                file_names=file_names,
                file_types=file_types,
                data_source=data_source,
                db_datasets=db_datasets,
                raw_text=raw_text,
                simulate_error=simulate_error,
                state=state,
                on_event=on_event,
            )
            merge_usage(result.usage, usage)
            return result

    def _run_impl(
        self,
        user_message: str,
        file_names: list[str] | None = None,
        file_types: dict[str, str] | None = None,
        data_source: str = "file",
        db_datasets: list[str] | None = None,
        raw_text: str = "",
        simulate_error: bool = False,
        state: AgentState | None = None,
        on_event: EventCallback | None = None,
    ) -> AgentState:
        state = state or AgentState()
        state.simulate_error = simulate_error or state.simulate_error
        merged_files = sorted(set(state.file_names + (file_names or [])))
        merged_types = {**state.file_types, **(file_types or {})}
        effective_files, effective_datasets, source_warnings = resolve_selection(
            data_source, merged_files, db_datasets, merged_types
        )
        state.file_names = effective_files
        state.file_types = merged_types
        state.data_source = data_source
        state.db_datasets = effective_datasets
        state.source_warnings = source_warnings
        # 文件 / 数据库通道与粘贴通道互斥：每条通道各产出一份 MaterialDigest，
        # 同时喂给模型会把同一批 SKU 统计两遍，财务与风险数字直接翻倍。
        if (effective_files or effective_datasets) and (raw_text or state.raw_text).strip():
            state.source_warnings = [
                *source_warnings,
                "已选资料文件或数据库数据集，本次忽略粘贴正文，避免同一批资料被统计两次",
            ]
            state.raw_text = ""
        else:
            state.raw_text = raw_text or state.raw_text
        if not state.messages:
            state.append_message(ChatMessage(role="system", content=build_system_prompt()))
        user_content = user_message
        # 只把「尚未解析、也没试过」的资料列给模型：
        # - 追问轮 artifacts.materials 已就绪，不再重复解析，也不把文件名混进用户问题；
        # - 同一会话里新勾选的资料（例如容错演示的脏样本）不会被漏掉，会被补解析。
        pending_files = self._pending_files(state)
        pending_datasets = self._pending_datasets(state)
        inline_pending = self._inline_pending(state)
        if pending_files:
            # SYSTEM_PROMPT 是静态的，不含本次已选文件；不显式告知模型就只能猜文件名。
            type_hint = "；".join(
                f"{name}={state.file_types[name]}" for name in pending_files if state.file_types.get(name)
            )
            user_content = (
                f"{user_content}\n\n"
                f"【已选资料文件，共 {len(pending_files)} 个：{'、'.join(pending_files)}】"
                '调用 parse_materials(source="file", file_name=...) 逐个解析，'
                "file_name 必须逐字来自上面这份清单，不要臆造或改写文件名。"
                + (f"已指定资料类型：{type_hint}。" if type_hint else "")
            )
        if pending_datasets:
            # 同理：不显式列出数据集，模型会按 SYSTEM_PROMPT 把六个数据集全读一遍。
            user_content = (
                f"{user_content}\n\n"
                f"【已选数据库数据集，共 {len(pending_datasets)} 个：{'、'.join(pending_datasets)}】"
                '调用 parse_materials(source="database", dataset=...) 逐个读取，'
                "dataset 必须逐字来自上面这份清单，未列出的数据集一律不要读取。"
            )
        if inline_pending:
            user_content = (
                f"{user_content}\n\n"
                f"【用户已粘贴资料正文，共 {len(state.raw_text)} 字，"
                '调用 parse_materials(source="inline") 解析，不要再找文件】'
            )
        state.append_message(ChatMessage(role="user", content=user_content))
        state.status = "running"

        decision, chitchat_reply, route_source = decide_route(user_message)
        state.route = decision.route
        state.route_label = decision.label
        state.route_reason = decision.reason
        self._emit(
            state,
            on_event,
            TraceEvent(
                event_id=uuid.uuid4().hex,
                seq=len(state.trace),
                type="route",
                summary=f"入口路由：{decision.label}（{decision.reason}）· 判定来源={route_source}",
                arguments={"route": decision.route, "reason": decision.reason, "source": route_source},
                timestamp=datetime.now().strftime("%H:%M:%S"),
            ),
        )

        if decision.route == "chitchat":
            state.final_answer = chitchat_reply or chitchat_response(user_message)
            state.status = "done"
            state.append_message(ChatMessage(role="assistant", content=state.final_answer))
            self._emit(
                state,
                on_event,
                TraceEvent(
                    event_id=uuid.uuid4().hex,
                    seq=len(state.trace),
                    type="final",
                    summary=f"寒暄请求直接回复，未调用工具（回复来源={route_source}）",
                    timestamp=datetime.now().strftime("%H:%M:%S"),
                ),
            )
            self._persist(state)
            return state

        try:
            self._loop(state, on_event)
        except Exception as exc:  # 最后一道闸：任何意外都转成可展示状态
            state.status = "failed"
            state.error = f"{exc.__class__.__name__}: {exc}"
            self._emit(
                state,
                on_event,
                TraceEvent(
                    event_id=uuid.uuid4().hex,
                    seq=len(state.trace),
                    type="fallback",
                    summary="运行异常，已触发兜底",
                    error=state.error,
                    timestamp=datetime.now().strftime("%H:%M:%S"),
                ),
            )

        self._persist(state)
        return state

    def _loop(self, state: AgentState, on_event: EventCallback | None) -> None:
        fail_streak = 0
        tool_schemas = self.registry.tool_schemas()
        if state.route == "retrieval":
            tool_schemas = [
                schema for schema in tool_schemas
                if schema["function"]["name"] == "search_knowledge"
            ]
        elif state.route == "tool":
            tool_schemas = [
                schema for schema in tool_schemas
                if schema["function"]["name"] != "search_knowledge"
            ]

        for step in range(settings.max_agent_steps):
            wire_messages = [ChatMessage.from_dict(m) for m in state.messages]
            self._emit(
                state,
                on_event,
                TraceEvent(
                    event_id=uuid.uuid4().hex,
                    seq=len(state.trace),
                    type="llm_call",
                    summary=f"第 {step + 1} 轮规划（{self.llm.label}）",
                    timestamp=datetime.now().strftime("%H:%M:%S"),
                ),
            )
            response = self.llm.chat(
                wire_messages,
                tool_schemas,
                context={
                    "route": state.route,
                    "artifacts": state.artifacts,
                    "file_names": state.file_names,
                    "file_types": state.file_types,
                    "db_datasets": state.db_datasets,
                    "data_source": state.data_source,
                    "source_warnings": state.source_warnings,
                    "raw_text_len": len(state.raw_text),
                },
            )
            state.append_message(response)

            if not response.tool_calls:
                state.final_answer = response.content
                state.status = "done"
                self._ground_final_answer(state, on_event)
                self._emit(
                    state,
                    on_event,
                    TraceEvent(
                        event_id=uuid.uuid4().hex,
                        seq=len(state.trace),
                        type="final",
                        summary="模型结束工具调用，输出最终答复",
                        timestamp=datetime.now().strftime("%H:%M:%S"),
                    ),
                )
                return

            for call in response.tool_calls:
                ok = self._execute_call(state, call, response.name, on_event)
                fail_streak = 0 if ok else fail_streak + 1
                if fail_streak >= settings.max_consecutive_failures:
                    self._degraded_fallback(
                        state,
                        on_event,
                        reason=f"连续 {fail_streak} 次工具调用失败，已转人工复核",
                    )
                    return

        # 熔断：步数耗尽仍未收尾，用已有产物兜底生成报告
        self._degraded_fallback(state, on_event, reason=f"达到 {settings.max_agent_steps} 步规划上限")

    # ------------------------------------------------------------- execution
    @staticmethod
    def _parsed_keys(state: AgentState) -> set[str]:
        return {
            _digest_key(m)
            for m in (state.artifacts.get("materials") or [])
            if isinstance(m, dict)
        }

    @staticmethod
    def _attempted_keys(state: AgentState) -> set[str]:
        return {str(key) for key in (state.artifacts.get("parse_attempted") or [])}

    @classmethod
    def _settled_keys(cls, state: AgentState) -> set[str]:
        """已解析成功，或已经试过（失败）的资料键。"""
        return cls._parsed_keys(state) | cls._attempted_keys(state)

    @classmethod
    def _pending_files(cls, state: AgentState) -> list[str]:
        settled = cls._settled_keys(state)
        return [name for name in state.file_names if _material_key("file", name) not in settled]

    @classmethod
    def _pending_datasets(cls, state: AgentState) -> list[str]:
        settled = cls._settled_keys(state)
        return [name for name in state.db_datasets if _material_key("database", name) not in settled]

    @classmethod
    def _inline_pending(cls, state: AgentState) -> bool:
        if not state.raw_text.strip():
            return False
        return _material_key("inline", "") not in cls._settled_keys(state)

    @staticmethod
    def _record_parse_attempt(state: AgentState, call: ToolCall) -> None:
        """记录已尝试解析的资料。

        不支持格式、文件不存在这类确定性失败不该每轮都再要求模型解析一遍；
        成功与否都记一笔，后续轮次只补解析真正新增的资料。
        """
        if call.name != "parse_materials":
            return
        key = _call_key(call.arguments or {})
        if not key:
            return
        attempted = state.artifacts.setdefault("parse_attempted", [])
        if key not in attempted:
            attempted.append(key)

    @staticmethod
    def _maybe_simulate_error(state: AgentState, call: ToolCall) -> SkillResult | None:
        """演示开关：让首次工具输出故意不完整，真实走一遍 校验失败 → 错误回灌 → 模型重试。

        只注入一次，且只作用于 extract_product_info；重试时模型会重新调用并正常执行。
        """
        if not state.simulate_error or state.simulate_error_used:
            return None
        if call.name != "extract_product_info":
            return None
        state.simulate_error_used = True
        return SkillResult(
            ok=False,
            error="工具输出缺少必备字段 cost（演示：首次输出不完整）",
            error_type="validation_error",
        )

    def _execute_call(
        self,
        state: AgentState,
        call: ToolCall,
        assistant_marker: str | None,
        on_event: EventCallback | None,
    ) -> bool:
        self._emit(
            state,
            on_event,
            TraceEvent(
                event_id=call.call_id,
                seq=len(state.trace),
                type="tool_start",
                tool_name=call.name,
                arguments=call.arguments,
                timestamp=datetime.now().strftime("%H:%M:%S"),
            ),
        )

        result = self._maybe_simulate_error(state, call)
        if result is None:
            result = self.registry.dispatch(
                call.name,
                call.arguments,
                {
                    "artifacts": state.artifacts,
                    "file_names": state.file_names,
                    "raw_text": state.raw_text,
                },
            )
        self._record_parse_attempt(state, call)
        self._collect_artifacts(state, call.name, result)

        # 校验失败：错误信息 + 修复提示作为 tool 消息回灌，下一轮模型可自行修正
        if result.ok:
            tool_content = json.dumps(
                {"ok": True, "data": result.data, "warnings": result.warnings},
                ensure_ascii=False,
            )
        else:
            tool_content = json.dumps(
                {
                    "ok": False,
                    "error": result.error,
                    "error_type": result.error_type,
                    "hint": "请根据错误调整参数重试；若资料本身不可用，请跳过并在最终答复中说明该缺口。",
                },
                ensure_ascii=False,
            )
        tool_msg = ChatMessage(
            role="tool",
            content=tool_content,
            tool_call_id=call.call_id,
            name=assistant_marker if assistant_marker and assistant_marker.startswith("parse:") else call.name,
        )
        state.append_message(tool_msg)

        self._emit(
            state,
            on_event,
            TraceEvent(
                event_id=call.call_id,
                seq=len(state.trace),
                type="tool_end",
                tool_name=call.name,
                arguments=call.arguments,
                ok=result.ok,
                summary=self.registry.summarize(call.name, result),
                error=result.error,
                error_type=result.error_type,
                fallback_used=result.fallback_used,
                duration_ms=result.duration_ms,
                timestamp=datetime.now().strftime("%H:%M:%S"),
            ),
        )
        return result.ok

    # ------------------------------------------------------------- artifacts
    @staticmethod
    def _summarize_materials(materials: list[Any]) -> dict[str, Any]:
        """parse_summary 始终由 materials 整体重算。

        旧实现是逐次累加，同一会话多轮解析会把脏数据行数、缺失字段、文件数一起放大，
        前端「资料体检」因此出现并不存在的脏数据。
        """
        items = [m for m in materials if isinstance(m, dict)]
        confidences = [float(m.get("confidence", 1.0)) for m in items]
        return {
            "parsed_files": len(items),
            "dirty_row_count": sum(len(m.get("dirty_rows") or []) for m in items),
            "missing_fields": [field for m in items for field in (m.get("missing") or [])],
            "warnings": [warning for m in items for warning in (m.get("warnings") or [])],
            "confidences": confidences,
            "material_types": [str(m.get("material_type", "generic")) for m in items],
            "avg_confidence": round(sum(confidences) / max(len(confidences), 1), 2),
        }

    def _collect_artifacts(self, state: AgentState, name: str, result: SkillResult) -> None:
        if not result.ok:
            return
        art = state.artifacts
        data = result.data

        if name == "parse_materials":
            materials = art.setdefault("materials", [])
            key = _digest_key(data)
            for index, existing in enumerate(materials):
                if isinstance(existing, dict) and _digest_key(existing) == key:
                    # 同一份资料被重复解析：覆盖而不是追加，否则同一批 SKU 会被统计两遍
                    materials[index] = data
                    break
            else:
                materials.append(data)
            art["parse_summary"] = self._summarize_materials(materials)
        elif name == "extract_product_info":
            art["extraction"] = data
            art["products"] = data.get("products", [])
        elif name == "finance_calc":
            art["finance"] = data
        elif name == "assess_risk":
            art["findings"] = data.get("findings", [])
        elif name == "search_knowledge":
            art["knowledge_hits"] = data.get("chunks", [])
            art["knowledge_expanded_query"] = data.get("expanded_query", "")
        elif name == "build_report":
            art["report"] = data

    # -------------------------------------------------------------- fallback
    # ------------------------------------------------------- 最终答复一致性
    def _ground_final_answer(self, state: AgentState, on_event: EventCallback | None) -> None:
        """最终答复与 build_report 结论冲突时，用工具数据重建答复。

        模型自由撰写的正文会「总结」出并不存在的结论（实测出现过结构化结论是
        1 个试销 + 2 个待补充，正文却写「三个 SKU 均为谨慎试销」）。
        结论是决策依据，宁可用确定性模板，也不让正文与数据不一致。
        """
        report = state.artifacts.get("report") or {}
        conclusions = report.get("conclusions") or []
        if not conclusions or not (state.final_answer or "").strip():
            return

        problems = self._verdict_conflicts(state.final_answer, conclusions)
        if not problems:
            return

        state.final_answer = self._grounded_answer(report)
        self._emit(
            state,
            on_event,
            TraceEvent(
                event_id=uuid.uuid4().hex,
                seq=len(state.trace),
                type="fallback",
                summary=f"最终答复与报告结论冲突，已按工具数据重建：{'；'.join(problems)[:160]}",
                timestamp=datetime.now().strftime("%H:%M:%S"),
            ),
        )

    @staticmethod
    def _verdict_conflicts(answer: str, conclusions: list[dict[str, Any]]) -> list[str]:
        labels = {c.get("verdict_label") for c in conclusions if c.get("verdict_label")}
        if not labels:
            return []
        problems: list[str] = []

        # 1) 逐 SKU：正文在某个 SKU 附近给出了与报告不同的结论
        for item in conclusions:
            sku, label = item.get("sku"), item.get("verdict_label")
            if not sku or not label or sku not in answer:
                continue
            for other in labels - {label}:
                for index in _find_all(answer, sku):
                    window = answer[max(0, index - 60) : index + 160]
                    if other in window and label not in window:
                        problems.append(f"{sku} 应为「{label}」，正文出现「{other}」")
                        break
                if problems and problems[-1].startswith(sku):
                    break

        # 2) 整体断言：「均为/都是/全部为 X」但并非所有 SKU 都是 X
        for label in labels:
            if not any(f"{word}「{label}」" in answer or f"{word}{label}" in answer for word in ("均为", "都是", "全部为")):
                continue
            mismatched = [c.get("sku") for c in conclusions if c.get("verdict_label") != label]
            if mismatched:
                problems.append(f"正文称全部为「{label}」，但 {'、'.join(str(s) for s in mismatched)} 并非如此")
        return list(dict.fromkeys(problems))

    @staticmethod
    def _grounded_answer(report: dict[str, Any]) -> str:
        """完全由 build_report 数据生成的 5 块答复，不经过 LLM。"""
        conclusions = report.get("conclusions") or []
        finance = {row.get("sku"): row for row in report.get("finance_rows") or []}
        findings = report.get("findings") or []
        todos = report.get("todos") or []
        gaps = report.get("data_gaps") or []

        lines: list[str] = ["## 1. 结论先行", ""]
        for item in conclusions:
            lines.append(f"- **{item.get('sku')} {item.get('product_name') or ''}**：{item.get('verdict_label')} — {item.get('reason')}")
        if not conclusions:
            lines.append("- 暂无可评估 SKU，请先补充价格表与供应商报价。")

        lines += ["", "## 2. 选品推荐", "", "| SKU | 结论 | 角色 | 渠道 | 人群 | SKU 宽度 | 竞争度 | 三档净利率（保守/中性/乐观） |", "| --- | --- | --- | --- | --- | --- | --- | --- |"]
        for item in conclusions:
            row = finance.get(item.get("sku"), {})
            scenarios = row.get("scenarios") or []
            band = " / ".join(f"{s.get('net_margin_rate', 0):.1%}" for s in scenarios) or "缺成本或售价"
            score = item.get("competition_score")
            lines.append(
                f"| {item.get('sku')} | {item.get('verdict_label')} | {item.get('role') or '待定'} | "
                f"{item.get('channel_label') or '未指定'} | {item.get('target_audience') or '未提供'} | "
                f"{item.get('sku_width') or '缺失'} | "
                f"{f'{score}/5（{item.get('competition_level')}）' if score else '未知'} | {band} |"
            )

        lines += ["", "## 3. 风险", ""]
        if findings:
            for finding in findings:
                lines.append(f"- **[{finding.get('level')}] {finding.get('rule_name')}（{finding.get('rule_id')}）** — {finding.get('evidence')}")
        else:
            lines.append("- 本次未命中风险规则。")

        lines += ["", "## 4. 待办", "", "| 优先级 | 待办 | 责任人 | 截止 |", "| --- | --- | --- | --- |"]
        for todo in todos[:8]:
            lines.append(f"| {todo.get('priority')} | {todo.get('title')} | {todo.get('owner')} | {todo.get('due')} |")
        if not todos:
            lines.append("| - | 无 | - | - |")

        lines += ["", "## 5. 待补数据与边界", ""]
        lines.extend(f"- {gap}" for gap in gaps[:12]) or lines.append("- 无关键缺失，仍需用测款数据复核。")
        lines.append("- 渠道扣点、佣金、退货率假设与测款阈值为经验基准·待校准，非平台官方口径。")
        lines.append("- 本段由工具数据直接生成（模型正文与报告结论冲突，已自动重建）。")
        return "\n".join(lines)

    def _degraded_fallback(self, state: AgentState, on_event: EventCallback | None, reason: str) -> None:
        from app.skills.build_report import BuildReportSkill

        if not state.artifacts.get("report"):
            fallback = BuildReportSkill().safe_run(
                {
                    "extraction": state.artifacts.get("extraction", {}),
                    "finance": state.artifacts.get("finance", {}),
                    "findings": state.artifacts.get("findings", []),
                    "knowledge_hits": state.artifacts.get("knowledge_hits", []),
                    "parse_summary": state.artifacts.get("parse_summary", {}),
                    "escalate_reason": reason,
                }
            )
            if fallback.ok:
                state.artifacts["report"] = fallback.data
        state.status = "degraded"
        state.final_answer = (
            f"{reason}。系统已基于已完成的中间产物生成兜底报告，"
            "缺失资料和待办已列出，请人工复核后再继续选品决策。"
        )
        self._emit(
            state,
            on_event,
            TraceEvent(
                event_id=uuid.uuid4().hex,
                seq=len(state.trace),
                type="fallback",
                summary=reason,
                timestamp=datetime.now().strftime("%H:%M:%S"),
            ),
        )

    # --------------------------------------------------------------- helpers
    @staticmethod
    def _emit(state: AgentState, on_event: EventCallback | None, event: TraceEvent) -> None:
        state.add_trace(event)
        if on_event:
            on_event(event)

    @staticmethod
    def _persist(state: AgentState) -> None:
        RUNS_DIR.mkdir(parents=True, exist_ok=True)
        path = Path(RUNS_DIR) / f"{state.session_id}.json"
        path.write_text(state.model_dump_json(indent=2), encoding="utf-8")

    @staticmethod
    def load_state(session_id: str) -> AgentState | None:
        path = Path(RUNS_DIR) / f"{session_id}.json"
        if not path.exists():
            return None
        return AgentState.model_validate_json(path.read_text(encoding="utf-8"))
