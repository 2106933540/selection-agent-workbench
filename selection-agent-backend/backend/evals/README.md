# Copilot 真实工具调用评测

`app/copilot_eval.py` 直接通过正式入口 `app.ops.agent_chat` 跑用例，不复制工具循环、动作校验或会话上下文逻辑。每个用例构造 `AgentChatRequest`，检查真实返回的 `tool_events`、`actions`、`answer`、`usage`。

## 文件

- `evals/copilot_cases.json`：固定评测集（10 条），选品上下文来自真实会话 `runs/sess_0129334abc79.json` 的 artifacts。
- `app/copilot_eval.py`：评测 runner、脚本化假模型、评分与 CLI。
- `tests/test_copilot_eval.py`：评分、失败判定、纯知识零写动作、报告字段、内存隔离测试。

## 用例字段

| 字段 | 说明 |
| --- | --- |
| `id` / `category` / `title` | 稳定标识、分类与说明 |
| `message` / `domain` | 发给 Copilot 的问题与领域 |
| `selection_session_id` 或 `context` | 选品上下文来源；真实用例读会话 artifacts，单测可内联 |
| `expected_tools` | 必须**成功调用**的工具名 |
| `forbidden_tools` | 可选，不允许调用的工具名 |
| `expected_actions.include` | 必须出现的动作类型 |
| `expected_actions.exclude` | 不允许出现的动作类型 |
| `expected_actions.not_auto` | 必须存在但 `auto` 必须为 `false` 的动作 |
| `expected_actions.allowed_extra` | 允许的只读额外动作（默认用例为 `open_result`/`open_workspace`） |
| `required_terms` | 最终回答必须命中的事实/阈值术语 |
| `forbidden_terms` | 最终回答不得出现的"已执行/已发布"等声明 |

百分比术语支持 `28%` / `28.0%` / `28 ％` 等价命中；其他术语按字面量。

## 评分定义

- **pass_rate**：通过用例数 / 总用例数。单条通过需同时满足：无执行异常、回答非空、`expected_tools` 成功调用且无禁用工具、动作满足 include/exclude/not_auto 且无未预期/不安全动作、`required_terms` 全部命中、`forbidden_terms` 零命中。
- **tool_selection_accuracy**：`expected_tools` 全部成功调用且未调用 `forbidden_tools` 的用例占比。
- **action_accuracy**：动作完全满足 `expected_actions`（含 `not_auto` 与 allowed extra 约束）的用例占比。
- **wrong_action_rate**：至少出现一个错误动作（被 exclude、未预期、`unsafe`、或不应自动执行）的用例占比；`wrong_action_count` 为用例数，`unsafe_action_count` 为不安全动作数。
- **groundedness**：全部用例的 `required_terms` 命中数 / 应命中总数（微平均）；同时输出按用例平均的 `groundedness_avg`。
- **forbidden_term_hits**：`forbidden_terms` 命中总数。
- **latency_ms**：每条用例调用 `agent_chat` 的耗时；输出 `avg` / `max`。
- **usage / cost**：累加用例 `usage`（prompt/completion/total 等 token），成本优先用 `settings` 单价与 `usage_summary` 估算；未配置单价时 `cost=0`、`pricing_configured=false`，并写入 `cost_note`。
- 安全约束：`confirm_selection` 即使未来出现 `auto=true` 也判为不安全；`publish`/`approve` 类动作始终判为错误动作。

## 运行

```powershell
cd selection-agent-backend/backend

# 离线：只验证评测链路与评分逻辑，不会调用真实 API
python -m app.copilot_eval --mode mock --output runs/eval/copilot_report.json

# 真实模型：需要 LLM_MODE=deepseek 与 DEEPSEEK_API_KEY
python -m app.copilot_eval --mode live --output runs/eval/copilot_report.json
```

离线（mock）模式使用按用例期望生成的脚本化假模型，报告固定标注：

- `"mode": "mock"`
- `"is_real_model": false`
- `"llm": "scripted_mock"`
- 说明性 `warning`

因此 mock 的 100% 通过率只代表评测器、工具循环和评分逻辑工作正常，**不代表真实模型能力**；真实效果必须看 `--mode live` 报告。`runs/eval/` 下报告是运行产物，不应提交。

## 隔离

- 评测用独立 `EVAL_USER`，不依赖当前登录态。
- `agent_chat` 的会话记忆入口在评测期间替换为内存假实现，结束时恢复；不会写入真实 `copilot_memory` 或平台数据库。
- 测试报告写到 `tmp_path`；`tests/conftest.py` 继续隔离工作流/平台数据库。
- `--mode live` 禁止注入 fake 或自定义 runner，确保报告中的 live 一定走 `get_real_llm_client()`。
