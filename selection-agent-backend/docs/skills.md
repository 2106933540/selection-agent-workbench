# 工具（Skill）说明

共 6 个自定义 Skill，全部可独立单测（[backend/tests](../backend/tests)）。每个 Skill 用 JSON Schema 声明入参，由 [registry.py](../backend/app/agent/registry.py) 暴露给 LLM 做工具规划；所有 Skill 返回统一的 `SkillResult` 信封。

> 这 6 个 Skill 服务于 `/api/run` 的 ReAct 主循环。聊天链路（`/api/chat/stream`）另有一套轻量工具：`understand_message`（LLM 理解）、`normalize_slots`、`extract_product_profile`、`calculate_finance`、`assess_risk_rules`、`rag_search_policy`、`compose_answer`（LLM 表达），实现见 [chat/nodes.py](../backend/app/chat/nodes.py)。

## 统一契约

```python
class SkillResult(BaseModel):
    ok: bool
    data: dict
    error: str | None
    error_type: str | None  # validation_error / parse_error / dependency_missing / unsupported_file
    warnings: list[str]
    fallback_used: bool
    duration_ms: int
```

- 入参先经 Pydantic 校验，失败返回 `validation_error`；
- `safe_run` 捕获所有异常，绝不向 Agent 循环抛裸异常；
- 失败结果由循环转成 `{ok:false, error, hint}` 回灌模型，下一轮自行修正。

## 1. parse_materials

**职责**：解析六类零散资料，隔离脏数据。三条通道输出同一个 `MaterialDigest`。

| 入参 | 类型 | 说明 |
| --- | --- | --- |
| `source` | enum | `file` / `database` / `inline` |
| `file_name` | string | `source=file` 时必填，`backend/app/data/samples` 下的文件名 |
| `dataset` | enum | `source=database` 时必填，白名单数据集 |
| `material_type` | enum | `auto` 时按文件名 + 表头识别 |

**三条通道的解析方式不同**：

| source | 解析 | 适用 |
| --- | --- | --- |
| `file` | 规则解析（表头 / 字段映射） | 格式规整的 CSV / TXT / MD |
| `database` | 只读库按白名单查询 | 已有结构化数据 |
| `inline` | **LLM 抽取**（function calling + Pydantic 校验） | 混排粘贴正文：竞品卡 + CSV + 群聊噪声 |

**inline 通道的抽取规则**（写在 `INLINE_SYSTEM_PROMPT`，不是靠模型自由发挥）：

- 只抽正文里明确出现的信息，禁止推测、禁止用行业均值补全；
- 数字一律阿拉伯数字，价格成本不带货币符号，百分比换算成实际数值；
- **我方 SKU 判定**：某个 SKU 只要同时出现在供应商报价或退货统计里，就写进 `prices`；只出现在商品卡里的才是竞品，写进 `competitor_cards`。不这样约束的话，模型会因为段落标题写着「竞品商品卡」而拒绝写售价，后面算不了账；
- 评论缺 `review_id` 由系统按顺序补编号，缺评分不编造；
- 群聊寒暄忽略，但提到的口径冲突（如「成本不含税」）写进 `warnings`；
- 缺某类资料时数组留空并写进 `missing`；`confidence` 为 0~1 的数字。

**输出**：`MaterialDigest`，含 `competitor_cards / reviews / prices / quotes / returns / trends`、`missing`、`dirty_rows`、`warnings`、`confidence`。

**支持格式**：CSV / TXT / MD / JSON / JSONL；xlsx / docx / pdf 返回 `dependency_missing`。

**容错**：路径穿越拦截；缺列写入 missing；重复主键 / 空主键 / 非法数字进入 dirty_rows；inline 通道模型超时或返回非法值时降级，不抛裸异常。

## 2. extract_product_info（Skill 1）

**职责**：把资料聚合为 SKU 级选品画像。

**输入**：`materials[]`（为空时自动读取上下文 artifacts）。

**输出**：`products[]` + `price_bands` + `negative_keyword_summary` + `gaps` + `ready_for_finance`。

**提取规则**：
- 售价 = 活动价，缺省取吊牌价；
- 成本 / MOQ / 交期 / 尺码表 / 合规报告来自供应商报价；
- 退货率 = 退货数 / 销量；
- 差评关键词来自 1-3 星评论，命中内置词表（尺码偏小、色差、掉色、起球、钻绒、线头、勾丝、面料薄透等）；
- 竞品价格带按类目聚合竞品卡活动价，计算 min / median / max / count；
- 缺成本、缺尺码表、缺合规报告、缺价格带等显式写入 `gaps`；
- `ready_for_finance = 所有 SKU 都有成本与售价`。

## 3. finance_calc（Skill 3）

**职责**：确定性财务测算。

**公式**：

```
毛利率        = (售价 - 成本) / 售价
单件期望净利  = 售价×(1-退货率) - 成本×(1-退货率) - 平台佣金 - 履约成本 - 退货处理成本
盈亏平衡件数  = 固定上市投入 / 单件净利
库存周转天数  = 起订量 / 月销 × 30
回本周期      = 固定上市投入 / 月利润
```

**默认假设**（可在 `scenario.json` 覆盖）：平台佣金 5%、履约 12 元/单、退货处理 15 元/单、固定投入 3000 元、毛利率红线 30%、目标 45%、净利率目标 15%、库存红线 90 天。

**结论**：
- 毛利率 < 30% 或净利 ≤ 0 → `reject`；
- 毛利率 < 45%、净利率 < 15%、库存 > 90 天、回本 > 2 月 → `trial`；
- 全部达标 → `recommend`；
- 缺成本/售价 → `pending`。

## 4. assess_risk（Skill 2）

**职责**：五类选品风险识别，规则与阈值在 [selection_rules.json](../backend/app/rules/selection_rules.json)。

| 规则 | 风险 | 高 / 中判定 | 默认边界 |
| --- | --- | --- | --- |
| S001 | 毛利空间不足 | 毛利率 < 30% / < 45% | assist |
| S002 | 库存滞销 | 周转 > 90 天 / > 60 天 | assist |
| S003 | 高退货率 | 退货率 ≥ 20% / ≥ 12%，或差评词 ≥ 2 个 | assist |
| S004 | 价格战 | 竞品最低价 < 成本×1.15 / 我方价 > 中位×1.35 | review |
| S005 | 供应商交期/合规 | 交期 > 20 天、缺尺码表、缺合规报告 / 交期 > 12 天 | review |

每条 finding 带 `evidence`、`ref_ids`、`suggestion`、`owner`、`priority`、`due_days`、`todo_title`，可直接转成待办。

## 5. search_knowledge

**职责**：选品知识库的离线 RAG 检索。

- 语料：`selection_sop.md` 按二级标题切块 + `category_trends.jsonl` + `competitor_intel.jsonl`；
- 分词：jieba；排序：rank_bm25；缺失依赖时降级为 bigram + 轻量 BM25；
- 口语化扩展：压货 → 库存/滞销/周转/MOQ，贵 → 毛利/定价，退货多 → 退货率/差评，拖 → 交期/供应商，能不能上 → 选品/试销/毛利/风险；
- 无命中时返回 warning，明确提示"无依据"，不编造。

## 6. build_report

**职责**：一次同源生成结构化报告与待办。

- 报告章节：市场趋势 / 竞品对比 / 财务测算 / 选品结论 / 风险等级 / 风险清单 / 待办清单 / 待补充清单 / 数据缺口；
- 选品结论综合财务结论 + 风险等级：≥2 项高风险直接暂缓，1 项高风险降为试销；
- 待办来源三路：风险 finding、选品结论模板（拍摄 / 试销 / 合规）、数据缺口（核价 / 补尺码表 / 竞品价格跟踪）；
- `escalate_reason` 非空时追加「转人工复核」P0 待办。

## 错误矩阵

| error_type | 触发场景 | Agent 处理 |
| --- | --- | --- |
| `validation_error` | 入参缺字段 / 类型错误 | 回灌错误与 hint，模型改参重试 |
| `parse_error` | 文件不存在 / 路径非法 | 跳过该文件，最终答复说明缺口 |
| `unsupported_file` | 不支持的扩展名 | 跳过，其余资料继续 |
| `dependency_missing` | 缺可选解析依赖 / 上游产物缺失 | 跳过或先补上游 Skill |
| `invalid_arguments` | 工具参数 JSON 无法解析 | 回灌原始参数，模型修正 |
| `transient_error` | 超时 / 连接失败 | `safe_run` 有限重试 |
