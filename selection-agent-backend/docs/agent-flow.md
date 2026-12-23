# Agent 运行流程

当前对外 Agent 链路：

| 链路 | 端点 | 用途 | 编排方式 |
| --- | --- | --- | --- |
| 主链路 | `/api/run` | 资料包 → 选品报告 + 待办 | `agent/loop.py` 手写 ReAct 循环，LLM 自主规划 |
| 工作台对话 | `/api/ops/agent/chat` | 运营问答与工作区上下文 | `ops.py` 统一对话入口 |

旧聊天图和 `/api/chat/stream` 已移除；仅保留 `workbench_helpers.py` 中的建议生成和参数重算分叉函数，供当前 `/api/run` 使用。

## 1. ReAct 主循环（/api/run）

实现位置：[backend/app/agent/loop.py](../backend/app/agent/loop.py)

```
入口：decide_route() ──LLM 判定──► retrieval / tool / hybrid / chitchat
                                      │（chitchat 直接用 LLM 生成的回复结束）
for step in range(MAX_AGENT_STEPS):
    1. 拼 messages + 工具 schema，调用 LLM
    2. 若返回 tool_calls → 逐个执行 Skill
    3. 工具结果经 SkillResult 校验，失败时带 hint 回灌
    4. 若连续失败 ≥ 3 → 生成兜底报告 + 转人工复核
    5. 若没有 tool_calls → 输出最终答复，status=done
步数耗尽 → status=degraded + 兜底报告
```

每条 trace 事件（`route / llm_call / tool_start / tool_end / fallback / final`）实时通过 SSE 推给前端，并随 state 落盘到 `runs/<session_id>.json` 可回放。

**首轮会额外注入已选文件清单**：`SYSTEM_PROMPT` 是静态的，不含本次勾选了哪些文件；不显式告知模型就只能猜文件名。追问轮不注入（`artifacts.materials` 已就绪，再解析一遍既浪费轮次，文件名混进用户消息还会污染追问意图）。

## 2. 旧聊天链路已移除

原 `/api/chat/stream` 固定节点图已删除，避免与新工作台对话双轨并存。当前 `/api/ops/agent/chat` 负责统一运营对话，`/api/run` 负责选品分析；仅保留建议生成和参数重算辅助函数。

## 3. state 结构

```json
{
  "session_id": "sess_xxx",
  "status": "running | done | degraded | failed",
  "route": "retrieval | tool | hybrid | chitchat",
  "file_names": ["价格表.csv", "..."],
  "raw_text": "用户粘贴的资料正文（与 file_names 互斥）",
  "messages": [{"role": "system|user|assistant|tool", "..."}],
  "trace": [{"type": "tool_start", "tool_name": "finance_calc", "..."}],
  "artifacts": {
    "materials": [],
    "parse_summary": {},
    "extraction": {"products": [], "price_bands": {}, "gaps": []},
    "finance": {"rows": [], "summary": {}},
    "findings": [],
    "knowledge_hits": [],
    "report": {}
  },
  "final_answer": ""
}
```

## 4. 自主规划顺序

顺序**由 LLM 自己决定**，不是硬编码流程。下表是它通常会走出的形状（Mock 规划器也按这张表脚本化）：

| 条件 | 下一步 |
| --- | --- |
| 还有资料未解析 | `parse_materials` |
| 未提取 SKU 画像 | `extract_product_info` |
| 缺成本/售价 | 直接 `build_report`，输出待补充清单 + 核价待办 |
| 资料齐全 | `finance_calc` → `assess_risk` → `search_knowledge` → `build_report` |
| 报告已生成且用户追问 | 口语化问题先 `search_knowledge`，再基于报告 + 知识片段回答 |
| 报告已生成且问 P0/待办 | 不调工具，直接基于报告回答 |

## 5. 时序图

```
用户                 Agent Loop                Skills                 SSE/前端
 │  上传资料+问题        │                        │                       │
 ├─────────────────────►│ route（LLM 判定）       │                       ├──► route 事件
 │                      ├───────────────────────►│ parse_materials ×N    │
 │                      │◄───────────────────────┤ 结构化记录/脏数据      │
 │                      ├───────────────────────►│ extract_product_info  │
 │                      │◄───────────────────────┤ SKU画像/价格带/gaps    │
 │                      ├───────────────────────►│ finance_calc          │
 │                      │◄───────────────────────┤ 毛利/净利/周转         │
 │                      ├───────────────────────►│ assess_risk           │
 │                      │◄───────────────────────┤ findings + 待办        │
 │                      ├───────────────────────►│ search_knowledge      │
 │                      │◄───────────────────────┤ SOP/趋势/竞品片段      │
 │                      ├───────────────────────►│ build_report          │
 │                      │◄───────────────────────┤ report + todos        │
 │◄─────────────────────┤ final_answer（LLM 写）  │                       ├──► trace/done
```

## 6. 容错链路

```
Skill 入参 ──Pydantic──► validation_error ──回灌 hint──► 模型重试
工具参数 JSON 解析失败 ──invalid_arguments──► 回灌 ──► 模型修正
连续 3 次工具失败 ──► degraded + 兜底报告 + 转人工复核 P0 待办
18 步熔断 ──► degraded + 用已有 artifacts 生成报告
LLM 超时 / 返回非法值 / 没调工具 ──► 各调用点各自的规则兜底，不中断演示
```

## 7. 手写组件 ↔ LangGraph 映射

| 手写组件 | LangGraph 概念 |
| --- | --- |
| `AgentRunner._loop` | `StateGraph` 主循环 |
| `AgentState` | `TypedDict` / checkpoint state |
| `registry.dispatch` | ToolNode |
| `if response.tool_calls` | 条件边 `should_continue` |
| `_degraded_fallback` | fallback 节点 / interrupt |
| `runs/*.json` | checkpointer（SQLite / Postgres） |

保留手写实现的原因：代码量小、依赖少、每个条件边都可单测，面试时能清楚讲出"为什么不是框架调包"。
