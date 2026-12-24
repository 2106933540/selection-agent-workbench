# 运营选品与上新管理多 Agent 项目增补方案

> 基于当前仓库已成型的选品 Agent 流水线、运营工作区 API、统一对话前端和测试体系，面向 GitHub 作品集与“Agent 应用开发岗位”设计。
> 目标不是堆更多 Agent，而是补齐 **工作流编排、证据契约、人工审批、可观测与评测** 四个 Agent 应用开发的核心工程面。
>
> **v2 范围更新**：主导航保留「选品分析」「商品上新」两个功能点；竞品分析属于选品模块内部能力，内容生成与合规审核属于上新模块内部能力。项目已升级为多行业商品运营工作台，内置服装/美妆个护/3C 数码/通用四个行业包；上线复盘、市场对比（方案 C：平台导出 CSV 一键对比）已作为扩展导航接入，审批队列也独立展示；客服归因、上线复盘、竞品监控、自动化任务和通用运营问答已接入单 Agent 中心；真实外联仍在路线图。界面结构参考 Harness/DeepSeek 的侧栏 + 主工作区组织方式，详见 [AGENT_WORKBENCH_UI_SCOPE.md](AGENT_WORKBENCH_UI_SCOPE.md)。
>
> **实现进展**：多行业包（服装/美妆/3C/通用）、工作台、选品、上新、审批、复盘、市场对比（平台导出 CSV）、统一 Workflow / Step / Event / Artifact / Evidence / Approval 平台库存储、审批 diff/备注/批量审批、工作流暂停/恢复/人工接管、全链路 token/成本/延迟统计、关系型 Product/Material/Task/AgentRun/Feedback 和外部连接器门禁均已接入。当前差异主要是：官方渠道规则包需由平台/类目资料人工核验后通过 `LISTING_RULES_PATH` 替换；真实发布和客服/竞品外联需要配置平台/网关凭证，默认保持关闭。

## 0. 一句话定位

**把一批来源零散、格式脏乱的商品资料，转成“可解释的选品结论 → 可执行的上新计划 → 可审核的素材草案 → 有据可查的人工确认与任务”，并把整个多 Agent 协作过程做成可回放、可评测、可审计的工作流。**

---

## 1. 项目定位

### 1.1 解决的核心业务问题

运营/选品人员目前面临四个断点：

1. **资料断点**：竞品卡、评论、价格表、供应商报价、退货原因、趋势笔记分散且口径冲突，人工汇总容易漏项。
2. **决策断点**：毛利、库存、退货、价格战、供应商合规等判断依赖不同角色，结论缺少可复核依据。
3. **上新断点**：选品结论无法自动变成渠道检查清单、上新计划、任务分工和素材 brief。
4. **复盘断点**：上线后的真实销量/退货/差评无法反哺选品假设和渠道规则。

项目用“一个工作台 + 多角色 Agent + 确定性规则引擎 + 人工审批节点”把断点连起来；核心目标是缩短一次候选商品从调研到上新准备的时间，并让每个结论都能回到资料原文、规则或人工决定。

### 1.2 目标用户

| 用户 | 核心诉求 |
| --- | --- |
| 运营人员 | 快速汇总资料、生成上新清单和跟进任务，减少跨表搬运 |
| 选品/采购人员 | 比较 SKU、验证毛利与库存假设，确认为什么主推/试销/暂缓 |
| 上新管理/内容人员 | 按渠道规则检查资料完整度，得到标题、卖点、主图/详情 brief |
| 审核/主管 | 抽查证据、处理冲突、审批高风险内容，保留决策记录 |
| 开发者/面试官 | 看到可运行的多 Agent 编排、工具调用、状态流、评测与工程边界 |

### 1.3 典型工作流

| 阶段 | 用户动作 | 主要 Agent/服务 | 关键输出 | 人工节点 |
| --- | --- | --- | --- | --- |
| 选品调研 | 上传资料、指定类目/渠道/目标 | Coordinator、Selection Analyst | SKU 提取、财务、风险、知识依据、结论与缺口 | 确认资料清单 |
| 竞品分析 | 补充竞品卡/评价/价格 | Selection Analyst（MVP）→ 独立 Competitor Analyst（增强） | 价格带、卖点差、差评主题、竞争位置 | 补充缺失竞品 |
| 上新计划 | 选择目标 SKU 与渠道 | Listing Planner | 渠道检查清单、缺项、上新排期、任务草案 | 确认上新计划 |
| 素材生成 | 选择目标 SKU/渠道/风格 | Content Creator | 标题候选、5 条卖点、属性建议、主图/详情 brief | 确认事实与风格 |
| 审核发布 | 审核内容与合规项 | Compliance Reviewer + 规则引擎 | 违规/证据不足/风险等级、修改建议 | 必须人工审批；不自动发布 |
| 数据复盘（第二阶段） | 导入上线后销量/退货/评价 | Review Analyst | 计划 vs 实际、假设偏差、规则修正建议 | 审批规则/参数变更 |

### 1.4 作品集应体现的 Agent 应用开发能力

| 岗位关注点 | 仓库中应可见的证据 |
| --- | --- |
| Agent 编排 | 明确的任务图/状态机、Agent 角色、handoff、暂停与恢复 |
| Tool use | 每个 Agent 的工具白名单、结构化入参、失败回灌与重试 |
| 上下文与记忆 | 共享工作流状态、SKU/商品级事实、会话记忆三者分层 |
| RAG 与证据 | 检索结果以 evidence_id 挂到结论和素材 claim 上 |
| 结构化输出 | Pydantic/JSON Schema 校验，校验失败可回灌模型 |
| 人工在环 | 通用审批队列、审批 diff、拒绝/修改/重试、审计日志 |
| 评测 | 业务指标 + Agent 指标 + 单 Agent 与多 Agent 基线对比 |
| 可观测性 | trace、工具入参出参、token/成本、延迟、模型/提示版本 |
| 工程化 | FastAPI、持久化状态、Docker Compose、测试、种子数据、无密钥启动 |
| 安全与边界 | 工具权限、后端脱敏、外部写操作默认禁止、人工审批门 |

### 1.5 最强演示场景

一次完整演示建议固定为：

> 上传 6 份合成资料（含脏数据与缺成本样本）→ 选品 Agent 产出候选结论 → 用户选择 1 个 SKU 与淘宝/京东渠道 → Listing Agent 生成资料缺口与上新计划 → Content Agent 基于已通过审批的事实生成文案/主图 brief → Compliance Agent 拦截无依据声称 → 用户审批 → 生成发布前任务 → 在 trace 中回放每一步工具、证据、审批与成本。

这个场景同时覆盖“选品”“上新”“内容”“审核”和“多 Agent 协作”，比仅展示一次问答更能匹配 Agent 应用开发岗位。

---

## 2. 现有基础评估

### 2.1 当前已经具备的基础

- 选品 Agent：手写 ReAct 循环、6 个确定性 Skill（资料解析、信息提取、财务、风险、知识检索、报告）、SSE trace、会话持久化与重放。
- 路由与聊天：Retrieval/Tool/Hybrid/Chitchat 四路由，聊天编排与 thread 记忆，改参数重算。
- 运营工作区：材料、任务、客服样本、运行记录 API；统一对话前端已有工作区面板。
- 工程基础：FastAPI、Pydantic、SQLite、Mock/DeepSeek 双客户端、报告 MD/PDF、219 个后端测试。
- 前端基础：React/Vite/AntD、历史会话、材料/任务/客服/运行记录、浏览器端 CSV 脱敏。

### 2.2 最值得补齐的短板

| 短板 | 当前状态 | 对岗位匹配度/作品完整度的影响 | 优先级 |
| --- | --- | --- | --- |
| 尚不是真正的多 Agent 协作（部分补齐） | 选品是单个 ReAct Agent；上新已有 Listing / Content / Compliance 三段工作流；仍缺统一任务图、跨 Agent 状态机与实时 handoff | **高**：岗位核心考察多 Agent 编排、任务拆解与协作边界 | P0 |
| 缺少统一工作流状态与人工审批模型（已补齐） | 已接入平台库 Workflow/Step/Event/Artifact/Evidence/Approval、审批队列、审批 diff 和状态机；暂停恢复仍可继续强化 | **高**：已证明 HITL 与流程工程能力 | P1 |
| 产物与证据契约不足（部分补齐） | 已接入 Artifact / Evidence 表和类型化工作流产物；更细粒度引用编号、跨 Agent claim 校验仍待强化 | **高**：证据链条是差异化 | P1 |
| 上新内容生成与合规审核缺位（已补齐） | 已接入 Listing Planner / Content Creator / Compliance Reviewer；渠道与合规规则仍为演示配置，需按官方规则校准 | **高**：已覆盖“上新管理”演示闭环，后续校准规则与审批 | P1 |
| 评测已补齐基础链路，仍需基线与持续回归 | 已有 10 条 Copilot 工具调用 live/mock 用例（工具选择、动作安全、groundedness、延迟、token）；但还缺跨模型/提示版本的基线对比和定时回归 | **中**：当前可证明行为边界与评分链路，下一步补模型/提示版本对比 | P1 |
| 可观测性未产品化（部分补齐） | 已有请求级 token、步骤延迟、估算成本和工作流事件；prompt/model 版本与失败率看板仍可增强 | **中**：已有基础量化能力 | P2 |
| 前端没有展示选品流水线结果（已补齐） | 已接入结果/证据/运行、审批队列、工作流回放、暂停/恢复/人工接管与批量审批 | 继续强化流程监控与成本归因 | P2 |
| 数据模型偏演示（已升级） | 已使用统一平台库存储 Product/Material/Task/AgentRun/Feedback 及 Workflow/Step/Event/Artifact/Evidence/Approval；旧 JSON 自动迁移 | **低**：继续补充多租户/权限与外部审计 | P2 |
| 工具权限与安全边界偏弱 | 尚无按 Agent 的工具白名单、后端 PII 处理、外部写操作禁止策略 | **中高**：生产 Agent 应用的基本要求 | P1 |
| 异步/批处理与幂等不足 | 请求内同步执行，缺少后台任务、取消、限流、幂等键 | **中**：批量选品/上新时暴露工程短板 | P2 |

### 2.3 评估结论

当前项目已经具备**可运行的业务分析和较强测试基础**，不需要从零重写。最有效的增补路线是：

1. 先把现有选品流水线包成 **Selection Analyst Agent**，并接入统一工作流；
2. 增加 **Listing Planner、Content Creator、Compliance Reviewer** 三个真正有不同工具/上下文/审批边界的角色；
3. 补 **evidence/artifact/approval/run** 四类数据契约；
4. 最后用 eval 和 trace 把“多 Agent 比单 Agent 好在哪里”量化出来。

不要先做“无限自治”的 Agent 社交；优先做**可解释、可暂停、可审批、可回归**的协作。

---

## 3. 多 Agent 协作设计

### 3.1 设计原则

1. **确定性优先，模型只做判断**：财务、风险阈值、渠道规则、合规词典、任务模板由代码/规则生成；模型负责理解、归纳、表达和需要语义判断的检查。
2. **Agent 数量受控**：只在“上下文不同、工具权限不同、审批边界不同”的地方拆 Agent；否则保持单 Agent 或规则服务。
3. **通过编排器交换结构化产物**，不让 Agent 之间自由聊天。
4. **每个结论必须有 evidence_id 或明确标记为 assumption/open_question**。
5. **任何外部写操作/发布动作必须人工审批**；MVP 只生成任务、草稿和导出文件。
6. **失败可回灌、可重试、可熔断**；长流程要能暂停和恢复。

### 3.2 Agent 角色与职责边界

| 角色 | 类型 | 职责 | 主要工具/输入 | 输出 | 不能做什么 |
| --- | --- | --- | --- | --- | --- |
| Coordinator | 工作流编排器（规则 + 少量 LLM 路由） | 选择 playbook、创建任务图、调度 Agent、处理审批点与冲突 | 用户意图、资料清单、渠道、当前状态 | WorkflowInstance、Step 状态、handoff | 不直接编造业务数字；不绕过审批 |
| Selection Analyst | Agent | 选品调研：解析→提取→财务→风险→检索→结论 | `/api/run` 等既有 Skill、资料、规则 | SelectionReport + evidence + gaps | 不生成上架文案，不改变规则阈值 |
| Competitor Analyst | Agent（增强；MVP 中由 Selection Analyst 覆盖） | 竞品价格带、卖点差异、差评主题、竞争位置 | 竞品卡/评论/价格数据、检索 | CompetitorReport、差异矩阵 | 不计算我方财务结论，不替代选品判断 |
| Listing Planner | Agent | 将选品结论转为渠道上新清单、缺项、排期、任务草案 | 已获批选品报告、渠道规则包、材料状态 | ListingPlan、checklist、task drafts | 不直接发布，不修改已审批事实 |
| Content Creator | Agent | 标题、卖点、属性建议、主图/详情 brief | 已审批事实、品牌限制、渠道规范 | ContentDraft + claim 列表 | 不得引入未授权事实/无依据宣称 |
| Compliance Reviewer | Agent + 规则引擎 | 检查违规词、类目/渠道要求、证据充分性、风险等级 | ContentDraft、渠道规则、evidence | ReviewResult、blocking issues、修正建议 | 不能自行批准发布；高风险必须转人工 |
| Market Analyst | Agent（方案 C 已接入） | 对两组平台导出 CSV 做归一化、价格/销量/评分/评价数/退货率/评价主题对比 | 两组官方导出 CSV、类目/平台 | MarketComparisonReport、recommendation、limitations | 不自动爬取平台，不把导入样本说成全量市场 |
| Review Analyst | Agent（已接入） | 上线后销量/退货/评价对比计划假设，提出规则修正建议 | 实际数据、原计划/假设、报告 | Actuals vs Plan、学习建议 | 不自动改规则/阈值 |

**建议不要把以下环节做成 Agent：**

- 资料解析/脏行隔离（规则优先，LLM 仅作 inline 抽取）
- 财务计算、风险阈值、渠道规则、合规词典
- 证据去重、冲突排序、任务持久化、权限校验
- 通用知识检索（作为服务，不作为独立 Agent 角色）

### 3.3 协作流程（画布）

```text
用户请求/上传
   │
   ▼
Coordinator
   ├─ 确认资料与目标（人工：资料清单确认）
   ├─ 并行：Selection Analyst ──┐
   │        Competitor Analyst ─┼─► 合并/冲突事务
   │        Evidence/Retrieval ─┘
   ├─ 选品结论确认（人工可选，但跨 SKU 决策建议必选）
   ├─ Listing Planner
   ├─ Content Creator
   ├─ Compliance Reviewer
   ├─ 审批队列（人工：计划/素材/发布前检查）
   └─ 生成任务/导出（人工触发，不自动发布）
            │
            └─ 上线后 Review Analyst（增强）─► 规则修正建议（人工审批）
```

### 3.4 任务拆解方式

- **Playbook 级**：MVP 固定 2 个模板（`selection_research`、`new_listing_prep`），由规则或 LLM 路由选择；`post_launch_review` 放到第二阶段。
- **Step 级**：每个 playbook 由 DAG 定义，节点有输入/输出 schema、依赖、审批策略和超时。
- **任务级**：Agent 可以在自己的步骤内产出 checklist/task drafts，但必须经过 schema 校验与人工确认后写入共享任务。
- **禁止**：模型自由创建任意子 Agent/无限递归规划。允许的分解范围是预定义 playbook + 参数补齐 + 可选的增强步骤。

### 3.5 上下文传递机制

建议采用**共享黑板 + 类型化 handoff**，而不是把完整聊天记录丢给下一个 Agent：

```text
WorkflowState
├─ context: channel / launch_date / target_skus / brand_constraints
├─ evidence: EvidenceRegistry（id / source / snippet / timestamp / confidence）
├─ artifacts: SelectionReport / ListingPlan / ContentDraft / ReviewResult
├─ decisions: human approvals/rejections + diff
├─ assumptions/open_questions/conflicts
└─ run: steps / tool_calls / retries / tokens / cost / prompt_version
```

- 每个 Agent 只拿到其步骤需要的 artifact 切片 + evidence，避免上下文膨胀和职责漂移。
- 会话记忆（thread）与商品/SKU 事实、组织知识库分层存储；不把历史聊天当事实库。
- Agent 输出使用 Pydantic/JSON Schema；校验失败回灌错误并重试（复用现有机制）。
- 每个 artifact 有版本号；审批针对具体版本，修改后需重新审批。

### 3.6 冲突处理

定义事实优先级（从高到低）：

1. 人工已确认/审批的事实；
2. 结构化规则/渠道规则包（版本明确）；
3. 当前上传的原始资料（按时间、来源、字段完整性排序）；
4. 知识库/RAG 资料；
5. 模型推断（只能作为 assumption，不得当事实引用）。

处理策略：

- **数值冲突**：并列展示来源和数值，不取平均、不静默选一个；影响财务/风险时标记 blocking conflict，进入人工确认。
- **结论冲突**：财务/风险规则的确定性结果优先于模型意见；模型可以解释差异，不能覆盖规则。
- **内容冲突**：Compliance Reviewer 发现无证据宣称 → blocking，要求修改或补证据。
- **渠道规则冲突**：使用规则包版本和生效时间决定优先级，报告里显示版本号。
- **无法决断**：生成 `open_question` + 审批任务，不阻塞其它可独立完成步骤。

### 3.7 人工审核节点与审批策略

| 节点 | 默认策略 | 说明 |
| --- | --- | --- |
| G1 资料清单确认 | 必须人工 | 防止脏资料/敏感资料直接进入模型和后续流程 |
| G2 选品结论确认 | 跨 SKU 决策、高风险时强制；单 SKU 可配置为 assist | 模型可以建议，人决定是否进入上新 |
| G3 上新计划确认 | 必须人工 | 渠道、排期、缺项和责任人需要业务确认 |
| G4 素材/合规审批 | 必须人工 | 合规 Reviewer 只能拦截和给建议 |
| G5 发布/外部写入 | 必须人工 | MVP 不提供自动发布；只生成任务/导出 |
| G6 规则/参数更新 | 必须人工 | Review Analyst 只提建议，不自动改规则文件 |

审批记录包括：谁、何时、审批的 artifact 版本、修改 diff、拒绝原因、后续动作。审批人和 Agent 运行记录使用同一个 workflow_id 关联。

### 3.8 失败处理

- 工具/模型输出校验失败：结构化错误回灌，有限次数重试（复用现有）。
- 单个 Agent 失败：标记步骤失败，保留已完成 artifacts；重试或人工接管，不重跑整个工作流。
- 连续失败/超时：fallback 产出“待人工复核”的最小报告并生成任务。
- 幂等：workflow_id + step_id + artifact 版本作为幂等键，避免重试造成重复任务。
- 取消/暂停：用户可停止工作流；恢复时从最后一个成功步骤继续。

### 3.9 实现路线建议

当前是手写状态机/ReAct 循环，建议继续用**显式 DAG + 类型化 State**作为主线，而不是一开始引入重型自治框架：

- 后端新增 `app/workflows/`：`state.py`、`graph.py`、`agents/*`、`contracts.py`、`approvals.py`。
- 若需要 LangGraph 等框架，只作为编排适配层，不让框架替代业务规则和证据契约。
- Agent 之间通过 Orchestrator 的持久化 state 交互，SSE 只负责输出事件，不承担状态存储。

---

## 4. 功能增补清单

### 4.1 MVP 必须做

**MVP 范围边界**：主导航只有「选品分析」「商品上新」两个功能点；M4 Listing Planner、M5 Content Creator、M6 Compliance Reviewer 都属于“上新”内部的 Agent/步骤，不单独占主导航；竞品分析作为选品模块内部能力，独立 Competitor Analyst 留到增强阶段。

| 模块 | 输入 | 输出 | 关键数据流 | 依赖 | 验收要点 |
| --- | --- | --- | --- | --- | --- |
| M1 工作流编排器 | 用户目标、资料、渠道、SKU | WorkflowInstance、Step 状态、事件流 | API → Coordinator → DAG step → artifact store → SSE/UI | 现有 FastAPI、SSE、Pydantic、SQLite | 可暂停/恢复；失败步骤可重试；不重复创建任务 |
| M2 证据与产物契约 | 资料解析结果、Agent 声明 | EvidenceRegistry、带 evidence_id 的 artifact | 解析 → 证据入库 → Agent 引用 → 审核 | `parse_materials`、SQLite/文件资料 | 每个结论可回查原文；无证据声明显式标记 |
| M3 Selection Analyst | 资料、规则、渠道、目标 | SelectionReport（SKU/财务/风险/结论/缺口） | 既有 Skill 链 → 类型化报告 → 工作流 | 现有 AgentRunner/6 Skill | 与当前确定性结果一致；不改变业务数字 |
| M4 Listing Planner | 已确认选品结论、渠道规则、材料状态 | 渠道检查清单、缺项、排期、任务草案 | Artifact → 规则包 → checklist → task drafts | 渠道规则、运营工作区任务 API | 缺项/冲突可见；确认前不写任务 |
| M5 Content Creator | 已审批事实、品牌限制、渠道 | 标题、卖点、属性建议、主图/详情 brief、claim 列表 | 已审批 artifact → LLM 结构化生成 → claim 审核 | LLM 客户端、schema 校验 | 不引入无依据事实；可一键回到证据 |
| M6 Compliance Reviewer | ContentDraft、渠道规则、evidence | 违规/风险/证据不足、blocking 标记、修改建议 | 规则引擎 + LLM 语义检查 → review | 规则包、evidence | 高风险阻止进入任务/发布；审核可解释 |
| M7 审批队列与审计 | 待审批 artifact、diff | 通过/拒绝/修改、审批人、时间、版本 | Review UI → approval store → workflow 继续/回退 | 工作流状态、RBAC | 每次审批可追溯；修改后重新审批 |
| M8 Run 可观测与评测 | 运行事件、golden cases | trace 详情、token/cost/latency、指标报表 | RunStore → trace UI；eval runner → report | 现有 trace、测试、评测集 | 固定评测集可回归；单 Agent vs 多 Agent 有对比 |
| M9 选品结果工作台 | 选品 artifact | 结构化 SKU 表、证据、风险、缺口展示 | artifact → React 结果面板 | 当前前端 | 最强确定性能力在页面可见（建议恢复/重建简化版） |

**MVP 交付物**：一条可运行的“资料 → 选品 → 上新计划 → 内容 → 合规审核 → 人工审批 → 任务”端到端流程；顶层只有选品/上新两个入口，内部至少有 Selection、Listing、Content、Compliance 四类角色；统一状态/证据/审批/run 数据；30 条左右 golden cases；Docker Compose 一键启动。

### 4.2 增强体验

| 模块 | 输入 | 输出 | 数据流/依赖 | 价值 |
| --- | --- | --- | --- | --- |
| Competitor Analyst | 竞品卡、评论、价格 | 价格带、卖点差、差评主题、竞争矩阵 | 复用提取/检索；独立 artifact | 强化竞品分析叙事，减少 Selection Agent 职责膨胀 |
| 多渠道路由包 | 淘宝/京东/抖音规则配置 | 版本化检查表、渠道差异摘要 | 规则文件 + 版本字段 + UI | 体现配置化，不把平台规则写死 |
| 异步批量工作流 | 批量 SKU/文件 | 队列、进度、取消、重试、结果汇总 | Redis/后台 worker 或任务表 | 展示生产化异步工程能力 |
| Review Analyst | 上线后销量/退货/评价、原假设 | 计划 vs 实际、偏差原因、规则建议 | 数据导入 → 对比 → 审批 | 补齐数据复盘闭环 |
| Prompt/Model Registry | 提示词、模型、规则版本 | 可回放运行、A/B 对比 | run 记录 + 版本表 | 让面试可量化“改了什么、效果如何” |
| 知识新鲜度与检索评测 | 知识文档、测试问题 | 检索命中率、引用覆盖、过期提示 | BM25/可选向量检索 + eval | 提升 RAG 工程可信度 |

### 4.3 差异化亮点

1. **Evidence-first 多 Agent**：每个 Agent 结论/文案都挂 evidence_id 或 assumption，冲突不平均、人工不绕过；Compliance 可直接拦截无依据 claim。
2. **多 Agent vs 单 Agent 基线对比**：用同一批 golden cases 比较单 Agent、多 Agent、不同模型/提示的结果、成本、延迟和审批通过率，给出量化结论。这是作品集里最容易被面试官追问、也最能体现工程判断的内容。
3. **可回放协作图**：前端按 workflow 显示 Agent handoff、工具调用、证据、审批和成本；可以暂停在任一节点查看上下文，而不是只看最终回复。
4. **人工审批驱动的“上新发布”边界**：系统只生成草稿/任务/导出，外部发布永远人工确认；同时展示审批 diff 和回滚。
5. **决策记忆与规则建议闭环**：上线后数据由 Review Analyst 对比原假设，但规则变更只生成 proposal，人工审批后才更新，避免“Agent 自动改业务规则”。

### 4.4 推荐实施顺序

1. **先做 M1/M2/M7/M8**：工作流状态、证据契约、审批、trace/eval 是所有后续 Agent 的地基。
2. **把现有选品流水线包装成 M3**，并补 M9 的结果展示；先证明“旧能力可被编排”，不重写 Skill。
3. **做 M4 Listing Planner + M6 Compliance**，形成上新闭环。
4. **再做 M5 Content Creator**，用 claim 列表把生成和审核解耦。
5. **最后做 Competitor、Review Analyst、多渠道路由包**等增强项，并用 baseline/eval 证明多 Agent 的增益。

---

## 5. 建议的数据模型与 API 骨架

### 5.1 数据模型

- `workflow`: id、type、status、created_by、created_at、current_step、context_json。
- `workflow_step`: id、workflow_id、agent、status、input_artifact_ids、output_artifact_ids、attempt、duration_ms。
- `artifact`: id、workflow_id、type、version、payload_json、created_by、evidence_ids。
- `evidence`: id、source_type、source_id、snippet、location、captured_at、confidence。
- `approval`: id、artifact_id、version、status、approver、decision_at、diff_json、comment。
- `run`: id、workflow_id、model、prompt_version、tokens、cost、latency、fallback、error。
- `task`: id、workflow_id、title、owner、priority、due、status、source_ids。
- `channel_rule_version`: channel、version、effective_from、rules_json。

### 5.2 API 草案

- `POST /api/workflows`：创建并运行工作流（返回 workflow_id）。
- `GET /api/workflows/{id}`：状态、步骤、产物、证据、审批。
- `GET /api/workflows/{id}/events`：SSE 实时事件流。
- `POST /api/workflows/{id}/approvals`：提交人工批准/拒绝/修改。
- `POST /api/workflows/{id}/resume`：失败/暂停后恢复。
- `GET /api/runs/{id}`：trace、token、成本、重试详情。
- `GET /api/evals/latest`：评测结果与回归对比。

保留 `/api/run`、`/api/ops/*` 等当前工作台接口，通过适配器接入工作流；旧 `/api/chat/stream` 已移除。

---

## 6. 评测方案

### 6.1 评测集

在现有 `backend/tests/eval` 基础上扩展为 30–50 条 golden cases：

- 选品 10–15 条：正常、缺成本、脏数据、多 SKU、冲突口径、渠道不匹配。
- 上新 10 条：资料不全、缺失类目、素材要求不同、渠道差异。
- 内容/合规 10 条：无依据宣称、违规词、夸大描述、敏感表达、不可验证数据。
- 复盘 5–10 条：实际销量/退货偏离假设、规则建议合理但未自动生效。

### 6.2 指标

| 层级 | 指标 |
| --- | --- |
| 结构 | JSON 校验通过率、必填字段完整率、步骤状态正确率 |
| 工具 | 工具选择准确率、参数正确率、重试/回灌成功率 |
| 证据 | evidence 覆盖率、无依据 claim 率、来源可回查率 |
| 业务 | 选品结论与确定性规则一致率、上新清单完整率、合规拦截召回率 |
| 人工 | 首次审批通过率、平均返工次数、人工修改幅度 |
| 成本 | 每 workflow token/成本、P95 延迟、fallback 率 |
| 对比 | 单 Agent vs 多 Agent 的质量/成本/延迟差异 |

### 6.3 回归门禁

- 确定性测试（现有 pytest）必须保持通过；
- golden case 的结构、工具、证据指标不能回退；
- 真实模型评测按需/夜间运行，Mock 用于 CI；
- 每次 prompt/模型/规则变更记录版本，并生成对比报告。

---

## 7. GitHub 作品集交付标准

- [ ] `docker compose up` 可启动前端、后端、存储，默认 mock 可演示部分能力（领域对话需真实模型并明确提示）。
- [ ] README 含：业务问题、架构图、Agent 角色图、一条完整 workflow 截图、评测结果、已知边界。
- [ ] 至少 3 个 Agent 角色 + 1 个协调器，且每个 Agent 有工具白名单和明确输入/输出 schema。
- [ ] 一份可点击演示的 golden workflow（合成数据、无密钥）。
- [ ] 证据/审批/失败/重试/trace 在 UI 可查。
- [ ] 单 Agent vs 多 Agent 的量化对比。
- [ ] 安全边界：不自动发布、不自动改规则、不保存真实敏感数据。
- [ ] 单元测试 + Agent 评测 + CI 命令。

---

## 8. 风险与边界

- **不要为了“多 Agent”而多 Agent**：如果两个角色共享同一上下文和工具，合并更合适；面试重点是分工理由和评测结果。
- **不要用 LLM 生成财务数字、风险阈值、渠道规则**：保留确定性代码和可审计的规则包。
- **不要让 Agent 直接互相调用**：通过状态机和结构化 artifact，避免无限循环、上下文污染和不可回放。
- **不要把平台发布纳入 MVP**：真实平台 API、账号授权、合规责任超出作品集边界。
- **不要让真实业务数据进入公开仓库**：合成样本、本机数据目录、`.env` 忽略规则继续保持。

---

## 结论

当前仓库已经有了“选品 Agent + 运营工作区 + 测试”的可靠基础；下一阶段最有价值的不是新增更多聊天功能，而是把现有能力工程化为 **可编排、可证据化、可审批、可评测** 的多 Agent 工作流。建议优先完成：

1. 工作流状态/证据/审批/run 基础设施；
2. 现有选品流水线 Agent 化并接入结果/证据/运行展示（已完成）；
3. Listing Planner + Compliance Reviewer 组成上新闭环；
4. Content Creator 与 claim 校验；
5. 用 eval 和单/多 Agent 对比形成作品集的核心差异化。
