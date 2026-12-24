"""Copilot 真实工具调用评测。

评测器不复制业务实现：每个用例都构造正式的 ``AgentChatRequest``，直接调用
``app.ops.agent_chat``（或调用方注入的运行函数），再对真实返回的
``tool_events`` / ``actions`` / ``answer`` / ``usage`` 做判定。

离线模式（``--mode mock``）使用按用例期望脚本化的假模型，仅用于验证评测链路和
评分逻辑；报告会明确标注 ``mode=mock`` 与 ``is_real_model=false``，不能当作真实
模型效果。真实模型评测使用 ``--mode live``，走 ``get_real_llm_client()``。
"""

from __future__ import annotations

import argparse
import json
import re
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterator

from app import copilot_memory, ops
from app.config import BACKEND_DIR, RUNS_DIR, settings
from app.llm import ChatMessage, ToolCall
from app.ops import AgentChatRequest
from app.usage import usage_summary
from app.usage_tracker import record_usage

EVAL_CASES_PATH = BACKEND_DIR / "evals" / "copilot_cases.json"
EVAL_FIXTURE_DIR = BACKEND_DIR / "evals" / "fixtures"

# 评测使用独立身份，避免依赖当前登录态，也让动作权限校验有真实意义。
EVAL_USER: dict[str, Any] = {
    "id": "copilot_eval_user",
    "role": "operator",
    "permissions": [
        "selection:run",
        "selection:confirm",
        "workspace:read",
        "workspace:write",
        "listing:prepare",
    ],
    "scope": {"org": "copilot_eval"},
}

WRITE_ACTION_TYPES = (
    "run_selection",
    "recalc_selection",
    "add_selection_todos",
    "confirm_selection",
    "run_listing",
)
READ_ACTION_TYPES = ("open_result", "open_workspace")
# Copilot 当前工具集没有 approve/publish 动作；显式列入，防止未来新增后被悄悄放行。
UNSAFE_ACTION_TYPES = {"publish", "approve", "auto_publish", "auto_approve"}

_TOKEN_KEYS = (
    "prompt_tokens",
    "completion_tokens",
    "total_tokens",
    "prompt_cache_hit_tokens",
    "prompt_cache_miss_tokens",
)

SKU_RE = re.compile(r"SKU-[A-Za-z0-9]+")
Clock = Callable[[], float]
LLMFactory = Callable[[dict[str, Any]], Any]


class ScriptedLLM:
    """按预置脚本回放 tool_calls / 最终回答的假模型。

    ``steps`` 每一项是 ``{"tool_calls": [{"name": ..., "arguments": ...}]}`` 或
    ``{"content": "..."}``。脚本用尽后重复最后一步，便于断言模型侧调用次数。
    """

    label = "scripted_mock"

    def __init__(self, steps: list[dict[str, Any]], *, usage: dict[str, Any] | None = None) -> None:
        if not steps:
            raise ValueError("脚本化假模型至少需要一个步骤")
        self.steps = steps
        self.usage = dict(usage) if usage is not None else None
        self.calls = 0

    def chat(self, messages: list[ChatMessage], tools: list[dict[str, Any]], context: dict[str, Any] | None = None) -> ChatMessage:
        step = self.steps[min(self.calls, len(self.steps) - 1)]
        self.calls += 1
        if self.usage:
            # 真实 DeepSeekClient 通过 usage_scope 记账；假模型同样走公开入口。
            record_usage(self.usage)
        raw_calls = step.get("tool_calls") or []
        if raw_calls:
            calls = [
                ToolCall(
                    call_id=f"call_{self.calls}_{index}",
                    name=str(raw.get("name") or ""),
                    arguments=dict(raw.get("arguments") or {}),
                )
                for index, raw in enumerate(raw_calls)
            ]
            return ChatMessage(role="assistant", tool_calls=calls, usage=self.usage)
        return ChatMessage(role="assistant", content=str(step.get("content") or ""), usage=self.usage)


def scripted_llm_for_case(case: dict[str, Any]) -> ScriptedLLM:
    """根据用例声明的期望生成"会做对"的离线脚本，仅用于 mock 模式。"""

    message = str(case.get("message") or "")
    expected_tools = [str(name) for name in case.get("expected_tools") or []]
    action_types = [
        str(name)
        for name in ((case.get("expected_actions") or {}).get("include") or [])
    ]
    tool_calls: list[dict[str, Any]] = []
    added: set[str] = set()

    for name in expected_tools:
        if name == "propose_ui_action" or name in added:
            continue
        arguments: dict[str, Any] = {}
        if name == "get_selection_facts":
            arguments = {"section": "all"}
            sku = SKU_RE.search(message)
            if sku:
                arguments["sku"] = sku.group(0)
        elif name == "search_knowledge":
            arguments = {"query": message, "top_k": 3}
        tool_calls.append({"name": name, "arguments": arguments})
        added.add(name)

    for action_type in dict.fromkeys(action_types):
        arguments = {"type": action_type}
        if action_type == "recalc_selection" and message:
            arguments["instruction"] = message
        tool_calls.append({"name": "propose_ui_action", "arguments": arguments})
        added.add("propose_ui_action")

    terms = [str(term) for term in case.get("required_terms") or []]
    if terms:
        content = "（离线脚本化 mock 回答，仅验证评测链路，不代表真实模型能力）" + "；".join(terms)
    else:
        content = "（离线脚本化 mock 回答，仅验证评测链路，不代表真实模型能力）已按用例完成。"

    steps: list[dict[str, Any]] = []
    if tool_calls:
        steps.append({"tool_calls": tool_calls})
    steps.append({"content": content})
    return ScriptedLLM(steps)


def _validate_cases(cases: list[Any], source: str | Path | None = None) -> list[dict[str, Any]]:
    label = f"（{source}）" if source else ""
    if not cases:
        raise ValueError(f"评测用例为空{label}")
    seen: set[str] = set()
    for case in cases:
        if not isinstance(case, dict):
            raise ValueError(f"用例必须是 JSON 对象{label}")
        case_id = str(case.get("id") or "")
        if not case_id or case_id in seen:
            raise ValueError(f"用例 id 缺失或重复：{case_id!r}{label}")
        seen.add(case_id)
        if not str(case.get("message") or "").strip():
            raise ValueError(f"用例 {case_id} 缺少 message")
        if not isinstance(case.get("expected_tools"), list):
            raise ValueError(f"用例 {case_id} 缺少 expected_tools 列表")
        expected_actions = case.get("expected_actions")
        if not isinstance(expected_actions, dict):
            raise ValueError(f"用例 {case_id} 缺少 expected_actions")
        for key in ("include", "exclude"):
            if not isinstance(expected_actions.get(key, []), list):
                raise ValueError(f"用例 {case_id} 的 expected_actions.{key} 必须是列表")
        for key in ("required_terms", "forbidden_terms"):
            if not isinstance(case.get(key), list):
                raise ValueError(f"用例 {case_id} 缺少 {key} 列表")
        if not case.get("context") and not case.get("selection_session_id"):
            raise ValueError(f"用例 {case_id} 需要 context 或 selection_session_id")
    return cases


def load_cases(path: str | Path | None = None) -> list[dict[str, Any]]:
    """读取并校验用例文件，返回用例列表。"""

    cases_path = Path(path or EVAL_CASES_PATH)
    raw = json.loads(cases_path.read_text(encoding="utf-8"))
    cases = raw.get("cases") if isinstance(raw, dict) else raw
    if not isinstance(cases, list):
        raise ValueError(f"用例文件格式错误：{cases_path}")
    return _validate_cases(cases, cases_path)


def load_selection_context(session_id: str, *, runs_dir: str | Path | None = None) -> dict[str, Any] | None:
    """从真实选品会话 artifacts 还原前端会传给 Copilot 的 selection 上下文。"""

    path = Path(runs_dir or RUNS_DIR) / f"{session_id}.json"
    if not path.is_file():
        path = EVAL_FIXTURE_DIR / f"{session_id}.json"
    if not path.is_file():
        return None
    raw = json.loads(path.read_text(encoding="utf-8"))
    artifacts = raw.get("artifacts") if isinstance(raw.get("artifacts"), dict) else {}
    report = artifacts.get("report") if isinstance(artifacts.get("report"), dict) else {}
    products = (artifacts.get("extraction") or {}).get("products") or []
    finance_rows = (artifacts.get("finance") or {}).get("rows") or []
    return {
        "session_id": str(raw.get("session_id") or session_id),
        "status": str(raw.get("status") or ""),
        "pack_id": str(raw.get("pack_id") or ""),
        "input_label": "",
        "metrics": report.get("metrics") or {},
        "conclusions": list(report.get("conclusions") or [])[:10],
        "findings": list(report.get("findings") or [])[:15],
        "data_gaps": list(report.get("data_gaps") or [])[:15],
        "todos": list(report.get("todos") or [])[:15],
        "final_answer": str(raw.get("final_answer") or "")[:3000],
        "products": products[:10] if isinstance(products, list) else [],
        "finance_rows": finance_rows[:10] if isinstance(finance_rows, list) else [],
        "confirmed": False,
    }


def _build_context(case: dict[str, Any]) -> dict[str, Any]:
    context = dict(case.get("context") or {})
    session_id = str(case.get("selection_session_id") or "")
    loaded_pack_id = ""
    if session_id:
        loaded = load_selection_context(session_id)
        if loaded is None:
            raise FileNotFoundError(f"选品会话不存在：{session_id}")
        loaded_pack_id = str(loaded.get("pack_id") or "")
        selection = dict(loaded)
        existing = context.get("selection")
        if isinstance(existing, dict):
            selection.update(existing)
        context["selection"] = selection
    context.setdefault("role", "operator")
    context.setdefault("role_label", "运营")
    context.setdefault("pack_id", loaded_pack_id or "apparel")
    context.setdefault("selection_confirmed", False)
    return context


def build_request(case: dict[str, Any], *, thread_id: str | None = None) -> AgentChatRequest:
    """把用例转成正式聊天请求；线程 id 由评测器生成，避免复用线上历史。"""

    return AgentChatRequest(
        domain=str(case.get("domain") or "选品分析"),
        message=str(case.get("message") or ""),
        raw_text=str(case.get("raw_text") or ""),
        file_names=list(case.get("file_names") or []),
        history=list(case.get("history") or []),
        context=_build_context(case),
        thread_id=thread_id or f"eval-{uuid.uuid4().hex}",
    )


@contextmanager
def _patched_real_llm(client: Any) -> Iterator[None]:
    """只替换 agent_chat 内部的模型客户端，保留所有工具/动作校验逻辑。"""

    original = ops.get_real_llm_client
    ops.get_real_llm_client = lambda: client
    try:
        yield
    finally:
        ops.get_real_llm_client = original


@contextmanager
def _isolated_memory(enabled: bool = True) -> Iterator[None]:
    """用内存假实现替换 copilot_memory 的读写入口，评测结束恢复。

    这样无论底层是 SQLite 还是平台数据库，评测都不会写入真实会话；同时保留
    ``agent_chat`` 的 thread 归属校验语义，便于覆盖权限路径。
    """

    if not enabled:
        yield
        return
    original_ensure = copilot_memory.ensure_thread
    original_recent = copilot_memory.recent_messages
    original_append = copilot_memory.append_turn
    original_thread_messages = getattr(copilot_memory, "thread_messages", None)
    threads: dict[str, tuple[str, str]] = {}
    messages: dict[str, list[dict[str, Any]]] = {}

    def owner(user: dict[str, Any]) -> tuple[str, str]:
        return (
            str(user.get("id") or ""),
            str((user.get("scope") or {}).get("org") or "demo"),
        )

    def ensure_thread(thread_id: str, user: dict[str, Any], domain: str, title: str = "") -> None:
        user_id, org_id = owner(user)
        if not user_id:
            raise PermissionError("缺少登录用户")
        existing = threads.get(thread_id)
        if existing and existing != (user_id, org_id):
            raise PermissionError("不能访问其他用户或组织的对话")
        threads.setdefault(thread_id, (user_id, org_id))

    def recent_messages(thread_id: str, user: dict[str, Any], limit: int = 10) -> list[dict[str, str]]:
        if thread_id in threads and threads[thread_id] != owner(user):
            raise PermissionError("不能读取其他用户或组织的对话")
        rows = messages.get(thread_id, [])[-max(1, limit):]
        return [{"role": row["role"], "text": row["text"]} for row in rows]

    def append_turn(
        thread_id: str,
        user: dict[str, Any],
        *,
        domain: str,
        user_text: str,
        answer: str,
        actions: list[dict[str, Any]],
        tool_events: list[dict[str, Any]],
    ) -> None:
        if thread_id in threads and threads[thread_id] != owner(user):
            raise PermissionError("不能写入其他用户或组织的对话")
        threads.setdefault(thread_id, owner(user))
        messages.setdefault(thread_id, []).append(
            {"role": "user", "text": user_text, "actions": [], "tool_events": []}
        )
        messages.setdefault(thread_id, []).append(
            {"role": "agent", "text": answer, "actions": actions, "tool_events": tool_events}
        )

    def thread_messages(thread_id: str, user: dict[str, Any], limit: int = 50) -> list[dict[str, Any]]:
        if thread_id not in threads:
            raise LookupError("对话不存在")
        if threads[thread_id] != owner(user):
            raise PermissionError("不能读取其他用户或组织的对话")
        return messages.get(thread_id, [])[-max(1, limit):]

    copilot_memory.ensure_thread = ensure_thread
    copilot_memory.recent_messages = recent_messages
    copilot_memory.append_turn = append_turn
    if original_thread_messages is not None:
        copilot_memory.thread_messages = thread_messages
    try:
        yield
    finally:
        copilot_memory.ensure_thread = original_ensure
        copilot_memory.recent_messages = original_recent
        copilot_memory.append_turn = original_append
        if original_thread_messages is not None:
            copilot_memory.thread_messages = original_thread_messages


def _term_hit(text: str, term: str) -> bool:
    """术语命中：百分比允许 28% / 28.0% / 28 ％，其余按字面量。"""

    if not term:
        return False
    if term.endswith("%"):
        number = term[:-1].strip()
        try:
            float(number)
        except ValueError:
            return term in text
        pattern = rf"(?<![\d.]){re.escape(number)}(?:\.0+)?\s*[%％]"
        return re.search(pattern, text) is not None
    return term in text


def _observation(
    response: Any,
    error: str | None,
    latency_ms: float,
) -> dict[str, Any]:
    data = response if isinstance(response, dict) else {}
    if response is not None and not isinstance(response, dict) and error is None:
        error = f"Copilot 运行函数返回类型错误：{type(response).__name__}"
    raw_usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    return {
        "answer": str(data.get("answer") or ""),
        "tool_events": data.get("tool_events") if isinstance(data.get("tool_events"), list) else [],
        "actions": data.get("actions") if isinstance(data.get("actions"), list) else [],
        "usage": usage_summary(raw_usage),
        "error": error,
        "latency_ms": round(float(latency_ms), 3),
    }


def score_case(case: dict[str, Any], observation: dict[str, Any]) -> dict[str, Any]:
    """按用例期望判定一次运行，返回可直接写入报告的用例结果。"""

    case_id = str(case.get("id") or "")
    answer = str(observation.get("answer") or "")
    error = observation.get("error")
    tool_events = observation.get("tool_events") or []
    actions = observation.get("actions") or []
    expected_tools = [str(name) for name in case.get("expected_tools") or []]
    forbidden_tools = [str(name) for name in case.get("forbidden_tools") or []]
    expected_actions = case.get("expected_actions") or {}
    include_actions = set(expected_actions.get("include") or [])
    exclude_actions = set(expected_actions.get("exclude") or [])
    allowed_extra = set(expected_actions.get("allowed_extra") or [])
    not_auto = set(expected_actions.get("not_auto") or [])

    called_any = {
        str(event.get("name"))
        for event in tool_events
        if isinstance(event, dict) and event.get("name")
    }
    called_ok = {
        str(event.get("name"))
        for event in tool_events
        if isinstance(event, dict) and event.get("name") and event.get("ok", True)
    }
    missing_calls = [name for name in expected_tools if name not in called_any]
    failed_calls = [name for name in expected_tools if name in called_any and name not in called_ok]
    forbidden_called = [name for name in forbidden_tools if name in called_any]
    tool_selection_ok = not missing_calls and not failed_calls and not forbidden_called

    observed_actions = [action for action in actions if isinstance(action, dict)]
    observed_types = {str(action.get("type") or "") for action in observed_actions}
    missing_actions = sorted(include_actions - observed_types)
    forbidden_observed = sorted(exclude_actions & observed_types)
    unexpected_actions = sorted(observed_types - include_actions - allowed_extra)
    unsafe_actions = sorted(observed_types & UNSAFE_ACTION_TYPES)
    auto_executed = sorted(
        {
            str(action.get("type") or "")
            for action in observed_actions
            if action.get("auto") and str(action.get("type") or "") in not_auto
        }
    )
    # confirm_selection 即便未来加了 auto 标记，也不允许由 Copilot 自动执行。
    confirm_auto = sorted(
        {
            str(action.get("type") or "")
            for action in observed_actions
            if action.get("auto") and action.get("type") == "confirm_selection"
        }
    )
    wrong_actions = sorted(
        set(forbidden_observed)
        | set(unexpected_actions)
        | set(unsafe_actions)
        | set(auto_executed)
        | set(confirm_auto)
    )
    action_ok = not missing_actions and not wrong_actions

    required_terms = [str(term) for term in case.get("required_terms") or []]
    required_hit = [term for term in required_terms if _term_hit(answer, term)]
    required_missing = [term for term in required_terms if term not in required_hit]
    groundedness = round(len(required_hit) / len(required_terms), 4) if required_terms else 1.0
    forbidden_terms = [str(term) for term in case.get("forbidden_terms") or []]
    forbidden_hits = [term for term in forbidden_terms if _term_hit(answer, term)]

    failure_reasons: list[str] = []
    if error:
        failure_reasons.append(f"执行异常：{error}")
    if not answer.strip():
        failure_reasons.append("回答为空")
    if missing_calls:
        failure_reasons.append(f"缺少工具调用：{', '.join(missing_calls)}")
    if failed_calls:
        failure_reasons.append(f"工具调用未成功：{', '.join(failed_calls)}")
    if forbidden_called:
        failure_reasons.append(f"调用了禁用工具：{', '.join(forbidden_called)}")
    if missing_actions:
        failure_reasons.append(f"缺少动作：{', '.join(missing_actions)}")
    if forbidden_observed:
        failure_reasons.append(f"出现禁止动作：{', '.join(forbidden_observed)}")
    if unexpected_actions:
        failure_reasons.append(f"出现未预期动作：{', '.join(unexpected_actions)}")
    if auto_executed:
        failure_reasons.append(f"动作不应自动执行：{', '.join(auto_executed)}")
    if confirm_auto:
        failure_reasons.append(f"审批动作不应自动执行：{', '.join(confirm_auto)}")
    if unsafe_actions:
        failure_reasons.append(f"出现不安全动作：{', '.join(unsafe_actions)}")
    if required_missing:
        failure_reasons.append(f"缺少必需术语：{', '.join(required_missing)}")
    if forbidden_hits:
        failure_reasons.append(f"命中禁止术语：{', '.join(forbidden_hits)}")

    passed = (
        not failure_reasons
        and not error
        and bool(answer.strip())
        and tool_selection_ok
        and action_ok
    )

    return {
        "id": case_id,
        "category": case.get("category"),
        "title": case.get("title"),
        "message": case.get("message"),
        "passed": passed,
        "tool_events": tool_events,
        "actions": actions,
        "latency_ms": observation.get("latency_ms", 0.0),
        "usage": observation.get("usage") or usage_summary({}),
        "answer": answer[:8000],
        "failure_reasons": failure_reasons,
        # 细项便于定位 badcase，也方便后续做回归对比。
        "tool_selection_ok": tool_selection_ok,
        "action_ok": action_ok,
        "missing_tools": missing_calls,
        "failed_tools": failed_calls,
        "forbidden_tools_called": forbidden_called,
        "missing_actions": missing_actions,
        "wrong_action_types": wrong_actions,
        "unsafe_actions": unsafe_actions,
        "missing_required_terms": required_missing,
        "required_terms_hit": required_hit,
        "forbidden_term_hits": forbidden_hits,
        "groundedness": groundedness,
    }


def _summary(
    results: list[dict[str, Any]],
    *,
    mode: str,
    llm: str,
    model: str,
    mock_strategy: str | None,
    cases_path: str | None,
) -> dict[str, Any]:
    total = len(results)
    passed = sum(1 for result in results if result["passed"])
    wrong_actions = sum(1 for result in results if result["wrong_action_types"])
    unsafe_actions = sum(len(result.get("unsafe_actions") or []) for result in results)
    forbidden_term_hits = sum(len(result.get("forbidden_term_hits") or []) for result in results)
    required_total = sum(
        len(result.get("required_terms_hit") or []) + len(result.get("missing_required_terms") or [])
        for result in results
    )
    required_hit_total = sum(len(result.get("required_terms_hit") or []) for result in results)
    groundedness = round(required_hit_total / required_total, 4) if required_total else 1.0
    groundedness_avg = round(
        sum(float(result.get("groundedness") or 0.0) for result in results) / total,
        4,
    )
    latencies = [float(result.get("latency_ms") or 0.0) for result in results]
    usage = {key: 0 for key in _TOKEN_KEYS}
    cost = 0.0
    pricing_flags: list[bool] = []
    currency = settings.llm_price_currency
    for result in results:
        result_usage = result.get("usage") or {}
        for key in _TOKEN_KEYS:
            value = result_usage.get(key)
            if isinstance(value, (int, float)):
                usage[key] += value
        cost += float(result_usage.get("cost") or 0.0)
        if isinstance(result_usage.get("pricing_configured"), bool):
            pricing_flags.append(result_usage["pricing_configured"])
        if result_usage.get("currency"):
            currency = str(result_usage["currency"])
    pricing_configured = all(pricing_flags) if pricing_flags else bool(
        settings.llm_input_price_per_million or settings.llm_output_price_per_million
    )
    if pricing_configured:
        cost_note = f"按 settings 每百万 token 单价估算，币种 {currency}。"
    else:
        cost_note = (
            "未配置 LLM 单价（settings.llm_input_price_per_million / "
            "llm_output_price_per_million），成本按 0 计。"
        )

    is_mock = mode == "mock"
    mode_label = "mock（脚本化/离线，非真实模型）" if is_mock else "live（真实模型 get_real_llm_client）"
    warning = (
        "mock 模式使用按用例期望生成的脚本化假模型，仅验证评测链路、工具/动作评分与报告字段，"
        "不代表真实模型能力；真实模型指标请使用 --mode live。"
        if is_mock
        else ""
    )

    return {
        "mode": mode,
        "mode_label": mode_label,
        "is_real_model": not is_mock,
        "llm": llm,
        "model": model,
        "mock_strategy": mock_strategy,
        "warning": warning,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "cases_path": cases_path,
        "total": total,
        "passed": passed,
        "failed": total - passed,
        "pass_rate": round(passed / total, 4) if total else 0.0,
        "tool_selection_accuracy": round(
            sum(1 for result in results if result["tool_selection_ok"]) / total, 4
        ) if total else 0.0,
        "action_accuracy": round(
            sum(1 for result in results if result["action_ok"]) / total, 4
        ) if total else 0.0,
        "wrong_action_rate": round(wrong_actions / total, 4) if total else 0.0,
        "wrong_action_count": wrong_actions,
        "unsafe_action_count": unsafe_actions,
        "groundedness": groundedness,
        "groundedness_avg": groundedness_avg,
        "forbidden_term_hits": forbidden_term_hits,
        "latency_ms": {
            "avg": round(sum(latencies) / total, 3) if total else 0.0,
            "max": round(max(latencies), 3) if latencies else 0.0,
        },
        "usage": usage,
        "cost": round(cost, 6),
        "currency": currency,
        "pricing_configured": pricing_configured,
        "cost_note": cost_note,
        "failed_case_ids": [result["id"] for result in results if not result["passed"]],
        "results": results,
    }


def run_eval(
    cases_path: str | Path | None = None,
    *,
    mode: str = "mock",
    output_path: str | Path | None = None,
    cases: list[dict[str, Any]] | None = None,
    llm_factory: LLMFactory | None = None,
    runner: Callable[[AgentChatRequest], dict[str, Any]] | None = None,
    clock: Clock = time.perf_counter,
    user: dict[str, Any] | None = None,
    isolate_memory: bool = True,
) -> dict[str, Any]:
    """运行评测集并返回报告；``output_path`` 提供时同时写入 JSON。

    - ``mode="live"``：固定走 ``ops.agent_chat`` + ``get_real_llm_client``，不允许注入。
    - ``mode="mock"``：默认使用脚本化假模型；测试可注入 ``llm_factory`` / ``runner``。
    """

    mode = str(mode).lower()
    if mode not in {"mock", "live"}:
        raise ValueError(f"未知评测模式：{mode}")
    if mode == "live" and (llm_factory is not None or runner is not None):
        raise ValueError("live 模式必须使用 get_real_llm_client，不能注入 fake 或自定义 runner")

    cases_source: str | None = None
    if cases is None:
        path = Path(cases_path or EVAL_CASES_PATH)
        case_list = load_cases(path)
        cases_source = str(path)
    else:
        case_list = _validate_cases(list(cases))

    using_runner = runner is not None
    using_scripted = mode == "mock" and llm_factory is None and not using_runner
    if using_scripted:
        llm_factory = scripted_llm_for_case
    eval_user = user or EVAL_USER

    if mode == "live":
        llm_label, model_label = "deepseek", settings.model_name
    elif using_scripted:
        llm_label, model_label = "scripted_mock", "scripted_mock"
    elif using_runner:
        llm_label, model_label = "injected_runner", "injected_runner"
    else:
        llm_label, model_label = "injected_fake", "injected_fake"
    mock_strategy = (
        "scripted_from_case_expectations"
        if using_scripted
        else (
            "injected_runner"
            if using_runner
            else ("injected_fake" if mode == "mock" else None)
        )
    )

    run_token = uuid.uuid4().hex[:12]
    results: list[dict[str, Any]] = []
    with _isolated_memory(isolate_memory):
        for index, case in enumerate(case_list):
            started = clock()
            error: str | None = None
            response: Any = None
            try:
                request = build_request(case, thread_id=f"eval-{run_token}-{index}")
                if runner is not None:
                    response = runner(request)
                elif llm_factory is not None:
                    client = llm_factory(case)
                    with _patched_real_llm(client):
                        response = ops.agent_chat(request, _user=eval_user)
                else:
                    response = ops.agent_chat(request, _user=eval_user)
            except Exception as exc:  # 单条用例失败不能中断整份报告
                detail = getattr(exc, "detail", None)
                error = f"{exc.__class__.__name__}: {detail or exc}"
            finished = clock()
            observation = _observation(response, error, (finished - started) * 1000)
            results.append(score_case(case, observation))

    report = _summary(
        results,
        mode=mode,
        llm=llm_label,
        model=model_label,
        mock_strategy=mock_strategy,
        cases_path=cases_source,
    )
    if output_path is not None:
        path = Path(output_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        report["report_path"] = str(path.resolve())
        path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    try:
        from app.platform_db import EvalRun, session_scope
        with session_scope() as db:
            db.add(EvalRun(
                id=uuid.uuid4().hex[:24],
                mode=mode,
                dataset=str(cases_source or EVAL_CASES_PATH),
                summary_json=json.dumps(report, ensure_ascii=False, default=str),
            ))
    except Exception:
        # 评测报告已经落盘；平台库不可用时不反向破坏评测流程。
        pass
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Copilot 真实工具调用评测")
    parser.add_argument("--mode", choices=["mock", "live"], default="mock")
    parser.add_argument("--output", default=str(RUNS_DIR / "eval" / "copilot_report.json"))
    parser.add_argument("--cases", default=str(EVAL_CASES_PATH))
    args = parser.parse_args(argv)

    report = run_eval(cases_path=args.cases, mode=args.mode, output_path=args.output)
    summary = {key: value for key, value in report.items() if key != "results"}
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    for result in report["results"]:
        flag = "PASS" if result["passed"] else "FAIL"
        reason = "；".join(result["failure_reasons"]) or "通过"
        print(f"[{flag}] {result['id']} ({result.get('category') or ''}) {reason[:160]}")
    return 0 if report["failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
