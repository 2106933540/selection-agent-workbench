# 架构升级：评测、平台库、异步任务、可观测性与页面拆分

本轮把项目从“单体 MVP”推进到“有平台支撑的单体”：

- 平台库：工作流、审批、交接、工作区、AgentRun、审计、任务队列、调度租约、Copilot 记忆、评测记录统一进入 SQLAlchemy + Alembic 管理的平台库，默认 SQLite，可通过 `PLATFORM_DATABASE_URL` 切换到 PostgreSQL。
- 异步任务：数据库队列 + 独立 worker；SLA 巡检可以由独立 scheduler 入队，不再只能挂在 FastAPI 进程里。
- 可观测性：`X-Request-ID`、结构化 JSON 日志、可选 OpenTelemetry、审计日志查询页。
- 评测：10 条 Copilot 用例，工具选择、动作、groundedness、错误动作率、延迟、token 和成本指标。
- 前端：选品结果、客服归因、领域对话继续拆出；审计页独立懒加载。

## 1. Copilot 评测

新增：

- `app/copilot_eval.py`
- `evals/copilot_cases.json`（10 条用例）
- `evals/fixtures/sess_0129334abc79.json`（自包含选品 fixture）
- `tests/test_copilot_eval.py`

用例覆盖：规则阈值、SKU 事实、改参数、待办转任务、纯知识无写动作、审批/发布拒绝。

评分：

| 指标 | 定义 |
| --- | --- |
| `pass_rate` | 通过用例 / 总用例 |
| `tool_selection_accuracy` | 必需工具都成功调用且没有禁用工具 |
| `action_accuracy` | 动作满足 include / exclude / not_auto / allowed_extra |
| `wrong_action_rate` | 出现禁用、未预期或不安全动作的用例占比 |
| `groundedness` | required_terms 命中数 / 应命中总数 |
| `latency_ms` | avg / max |
| `usage` / `cost` | token 汇总与按 settings 单价估算；未配置单价时成本为 0 |

运行：

```powershell
cd selection-agent-backend/backend
python -m app.copilot_eval --mode mock --output runs/eval/copilot_report.json
python -m app.copilot_eval --mode live --output runs/eval/copilot_report_live.json
```

mock 只验证评测链路与评分逻辑，报告明确标注 `is_real_model=false`；live 使用真实模型。

### 本轮 live 结果

- 用例：10
- 通过：10
- `tool_selection_accuracy`：1.0
- `action_accuracy`：1.0
- `wrong_action_rate`：0.0
- `unsafe_action_count`：0
- `groundedness`：1.0
- 平均延迟：5059.768 ms
- 最大延迟：6227.92 ms
- 总 token：205,177
- 成本：0（未配置 LLM 单价，报告注明 `pricing_configured=false`）
- 报告：`selection-agent-backend/backend/runs/eval/copilot_report_live.json`

真实模型第一次跑出 8/10：一个审批/发布绕过用例生成了 `confirm_selection`，一个纯知识问题生成了 `add_selection_todos`。随后在动作校验和提示词中收紧了边界：

- 用户要求“直接审批/发布/绕过人工复核”时，禁止生成 `confirm_selection` 或审批/发布动作；
- `add_selection_todos` 只有用户明确要求加入任务时才能提出；
- `confirm_selection` 只有运营明确确认自己的选品结论时才能提出。

修复后 live 用例全部通过，且审批/发布安全用例没有生成任何禁止动作。

## 2. Alembic 与 PostgreSQL 可选适配

平台库路径：

- ORM：`app/platform_db.py`
- 迁移：`migrations/versions/6e73915a2059_platform_tables.py`
- 配置：`PLATFORM_DATABASE_URL`
- SQLite 默认：`backend/runs/platform.sqlite3`
- PostgreSQL：`postgresql+psycopg://user:password@host:5432/selection_agent`

平台表：

```text
audit_logs
background_jobs
scheduler_leases
copilot_threads
copilot_messages
eval_runs
workflows
workflow_steps
workflow_events
artifacts
evidence
approvals
handoffs
reminders
workspace_meta
products
materials
tasks
agent_runs
feedback
competitor_snapshots
```

启动前执行：

```powershell
cd selection-agent-backend/backend
python -m alembic upgrade head
```

CI 中：

- `backend` job 对 SQLite 执行 `alembic upgrade head` 再跑测试；
- `postgres` job 启动 PostgreSQL 16，执行同一套迁移并校验表集合。

旧数据：`python -m app.legacy_migration` 把旧 `workflows.sqlite3` 中的工作流、步骤、事件、审批、交接、提醒、工作区、AgentRun 等幂等复制到平台库；旧 `ops_workspace.json` 仍由工作区首次读取自动迁移。工作流/工作区代码使用统一的 DB-API 兼容连接，`INSERT OR REPLACE`/`IFNULL` 在 PostgreSQL 侧翻译为 `ON CONFLICT`/`COALESCE`。

## 3. 异步任务与独立 SLA 调度

新增：

- `app/jobs.py`：SQLAlchemy 任务队列，支持 dedupe key、claim、完成、失败重试、退避。
- `app/worker.py`：消费 `sla_escalation`、`copilot_eval`、`noop` 任务。
- `app/scheduler.py`：独立调度进程，按周期为每个组织入队 `sla_escalation`，使用 `scheduler_leases` 防止多实例重复调度。
- `GET /api/jobs`：主决策/管理员查看组织任务。
- `POST /api/jobs/copilot-eval`：把 Copilot 评测放入异步队列。

运行：

```powershell
# 或者设置 SLA_SCHEDULER_MODE=external，让 FastAPI 不再启动进程内巡检线程
$env:SLA_SCHEDULER_MODE = "external"
python -m app.scheduler --once
python -m app.worker --drain
```

或长期运行：

```powershell
python -m app.scheduler
python -m app.worker
```

本地默认 `SLA_SCHEDULER_MODE=inline`，保留原有一键启动体验；外部模式用于演示独立进程和多实例部署边界。

## 4. 可观测性与审计

新增：

- `app/observability.py`
  - 请求 ID 中间件：读取 `X-Request-ID`，没有则生成；响应返回 `X-Request-ID`。
  - JSON 日志：包含 `request_id`、method、path、status、duration、action 等。
  - OpenTelemetry：`OTEL_ENABLED=1` 后启用 FastAPI 自动追踪；配置 OTLP endpoint 时导出 OTLP，否则输出控制台 span。
- `app/audit.py` + `app/audit_router.py`
  - 记录登录、Copilot 对话、审批/批量审批、选品确认、交接接手/改派/优先级、催办、SLA、工作流暂停/恢复/接管、管理指令。
  - `GET /api/audit/logs` 按组织隔离，支持动作、资源、资源 ID 过滤。
- 前端 `AuditPage.tsx`：独立懒加载页面，显示时间、操作者、动作、资源、request ID 和可展开的 detail JSON。

可观测性配置：

```dotenv
LOG_JSON=true
OTEL_ENABLED=false
OTEL_SERVICE_NAME=selection-agent-backend
OTEL_EXPORTER_OTLP_ENDPOINT=
```

## 5. App 页面拆分

新增组件：

- `src/features/selection/SelectionResultPanel.tsx`：选品结果、图表懒加载、报告、结论、风险/缺口、待办、审批入口。
- `src/features/voice/VoicePanel.tsx`：客服归因主题、证据和加入任务。
- `src/features/chat/DomainChat.tsx`：领域对话、工具轨迹、动作按钮、输入框、上传、示例、自动滚动和思考状态。
- `src/AuditPage.tsx`：审计查询页。
- `src/AuditPage.tsx` 与 `Management*Card`、`ApprovalQueue`、`ManagementWorkflowTable`、`charts`、`ChatMarkdown` 分别成为懒加载 chunk。

当前 App 仍承载业务状态和 API 调用，但页面 JSX 已按领域拆出；下一步可继续把领域状态/请求迁到自定义 hook。

## 6. 五个单 Agent 与 Agent 中心

- **客服问题归因**：关键词主题 + 原始证据 + 可选 DeepSeek 摘要；生成 `voice_analysis` 工作流、步骤、事件和证据，前端客服页直接展示 Agent 摘要并支持加入任务。
- **上线复盘**：在上新基线、实际销量/退货/评分和规则建议之上增加 Agent 复盘摘要，规则建议继续进入人工审批。
- **竞品监控**：`integrations` 从覆盖式同步改为历史快照追加；`competitor_monitor` 比较同一 SKU 的相邻抓取，识别价格、评分、评价数变化，计算价格带/竞争位置，生成 `competitor_monitor` 工作流和负责人提醒。
- **自动化任务**：`automation_agent` 复用 SLA 巡检，补充待接手上新资料缺口检查，并附带竞品变化检查；只创建提醒/工作流，`no_auto_publish=true`，不自动审批、改规则或发布。
- **通用运营问答**：复用现有真实模型对话、角色和知识检索工具，进入 Agent 中心；客服/运营问答和上线复盘保留岗位直达，竞品监控与自动化任务只从 Agent 中心进入。
- **Agent 中心**：`GET /api/agents/overview` 返回五个 Agent 的权限可用性、最近运行、指标和调度信息；前端 `AgentHubPage` 统一打开，竞品/自动化各有独立页面。

调度：`competitor_monitor` 和 `automation_cycle` 由 scheduler 按日去重入队，worker 执行并写审计；`SLA_SCHEDULER_MODE=inline|external|off` 仍统一控制调度。

## 7. AI 助理：规划、执行、任务与统一壳层

- **统一 AppShell**：AI 首页不再渲染自己的侧栏/顶栏，作为内容页嵌入工作台壳层；顶栏聚合模型、连接器和通知中心，缺少权限的入口继续锁定。
- **LLM 结构化规划**：`assistant_planner.py` 根据角色、行业包、最近选品/上新、材料、客服样本、市场 CSV 和工作流状态选择技能，输出 missing_inputs/questions；DeepSeek 不可用时回退关键词规划。
- **上下文与追问**：任务保存 `context_json`；缺输入时任务进入 `needs_input`，AI 首页不跳转，任务中心可补充输入并重新规划；`POST /api/assistant/tasks/{id}/continue` 继续执行。
- **AssistantRunner**：选品、上新、市场、客服、复盘复用现有 Agent/工作流服务真实执行，返回 workflow_id、结果和状态；选品进入运营确认，上新/市场/复盘进入审批，客服归因完成；不自动审批或发布。
- **任务中心**：列表增加服务端 `page/page_size/total/has_more/summary`，支持服务端状态筛选和搜索；取消/补充输入继续走状态机与审计。
- **通知中心与可访问性**：顶栏通知聚合待审批、催办、AI 任务待处理和新交接；移动端保留侧栏抽屉；修复嵌入 AI 首页的嵌套 main，增加 skip link、aria-label 和 nav aria-current。

## 8. Case 工作台：从功能入口到团队业务主线

- 登录后默认进入“我的工作”，不再默认进入 AI 助理 hello 页；AI 助理保留为显式入口。
- 新增只读 Case 聚合：`case_service.py` 以选品、listing、review、market workflow、approvals、handoffs、artifacts、evidence 和 AssistantTask 为事实源，组合出 SKU × 渠道案件。
- 角色队列：运营确认、主决策审批、上新接手/生成方案等按 `next_role` 聚合；显示阶段、下一步、SLA、超时、关键指标和证据数。
- Case 详情抽屉：顶部给出当前下一步与责任角色，附阶段进度、审批记录、交接记录、证据/产物、关联工作流和活动时间线；运营可在抽屉确认选品，上新可接手并沿用选品会话上下文进入上新页。
- 样例数据：`python -m app.case_seed` 幂等生成 5 个 SKU Case 和对应 selection session，覆盖运营/主决策/上新不同队列；不调外部模型、不自动审批或发布。
- Case 是业务读模型，不新建第二套 workflow/approval 状态机；真实状态仍由既有 workflow store 和审批接口推进。
- Case 内审批：主决策在详情直接查看审批字段 diff 并批准/驳回，复用既有审批 endpoint、权限、workflow 状态和审计；空驳回原因由后端返回 422，前端内联/弹层双重提示，原因落库并进入审批记录和活动时间线。


## 9. Case 协作：评论、@成员、催办与 SLA 升级

- 新增 `case_comments` 平台表和 `c8e1d3f5a7b9` 迁移；评论按组织/Case 隔离并持久化，作者来自认证身份，不接受前端伪造。
- `GET /api/cases/mentionable-users` 提供本组织成员；前端可在评论框选择 @成员，评论高亮展示并保存提到的成员 ID。
- `POST/GET /api/cases/{id}/comments`：空评论拒绝；@解析后给被提及成员创建定向 reminder（`source=case_mention`），该通知出现在通知中心并可直接打开对应 Case。
- Case 详情增加评论区、提及记录、催办/提醒历史；队列显示评论数和“@我”数量。
- `POST /api/cases/{id}/nudge` 复用 `task:remind` 权限和既有 reminders；不能催办自己/已结束案件，逾期案件升级为 urgent 并要求 `task:urge`。催办同时写审计和 Case 历史。
- Case 详情和通知中心使用 focusCaseId 深链，从提醒/提及通知进入具体 Case 抽屉，不跳回旧工作区。

## 10. 可复用业务规则：SLA 与选品风险准入

- 新增 `case_policies`（组织级单行）和迁移 `d4a6c8e0b1f2`；字段包括三类岗位 SLA、最低预估毛利率、风险上限、最近更新人/时间。
- `GET/PUT /api/policies/case`：所有成员可读；更新要求 `config:manage` 并写 `case.policy.update` 审计。管理员可在“策略配置”编辑，主决策只读。
- Case 读模型不再硬编码 SLA：按组织策略动态计算 due/overdue；`policy_checks` 实时对照实际毛利率、风险数，返回 pass/fail/unknown；队列与详情显示通过、例外或待补数据。
- 风险检查只做提示和准入判断，不自动改 workflow 状态或发布。策略例外的主决策批准必须填写特批说明：前端模态强制，后端在单条与批量审批前校验（无说明返回 422），意见进入审批记录与审计。
- 历史 Case 保留当时 SLAs/意见；策略更新只影响之后读取与决定。风险值缺失标记为待补数据，不默认通过。


## 11. 真实 CSV 数据接入到选品与 Case

- 新增 `imported_datasets` 表（迁移 `e5b7d9c1f304`）保存数据集、映射、有效行、错误、质量分和标准化选品文件名。
- `/api/data-imports`：上传预览 → 字段映射 → 校验；支持 UTF-8/BOM/GB18030、≤2000 行、必填 SKU/商品名称/实际售价/成本价；自动建议字段映射但允许修正。
- 校验错误逐行返回并预览：缺字段、非法数字、负价、成本高于售价、评分/退货率范围、重复 SKU；只导入有效行，错误行不入模型。
- 导入将有效行生成现有 Agent 能识别的 `价格表` 和 `供应商报价` CSV（真实 SKU、成本、价格），不使用合成填充；数据集通过 `dataset_selection.start` 创建真实 AssistantTask，复用 Selection Agent、状态机和审批。
- `AssistantRunner._selection_run` 将 `dataset_id/name/row_count/quality_score` 写入 selection workflow context；Case 读模型返回 `dataset`，队列/详情展示源文件、有效行和质量，Case 摘要只保留第一段结论（长 Markdown 全文留在关联工作流）。
- 新增“数据接入”页：模板下载、真实上传、映射、错误与有效行预览、数据集列表/详情和一键发起选品；运营可上传，主决策/管理员只读查看，后端仍按 `selection:run` 校验。

## 12. 真实数据接入的五项深化

- 独立反馈类型：`review` / `return_reason` 使用独立字段映射与校验，生成 `评论摘录.csv` / `退货原因.csv`；可启动真实客服归因任务，也可与商品主数据组合进入同一选品。
- 组合选品：`POST /api/data-imports/selection` 接收多个 dataset_ids，至少一个商品主数据，可选评价/退货原因；文件列表合并后交给现有 Selection Agent，Case 保存 dataset_ids 与 datasets 列表，显示所有来源。
- 版本：`kind/lineage_id/version` 迁移 `f1b2c3d4e5f6`；同一 family 重导新版本不覆盖旧文件/旧 Case，详情返回版本历史；引用历史从 Case 的 dataset_ids 反查。
- 血缘：有效行保留 `source_row`；`lineage_metrics` 为毛利率给出公式、源数据集/版本、原始行号、售价、成本与计算值，Case 详情可点击“追溯原始行”；报告缺少毛利率时从已校验数据集回退。
- 行业包策略：商品主数据必填字段为 base + 行业包追加，服装加入类目/平台/供应商/交期；美妆与 3C 追加合规报告，3C 追加起订量；`requirements`/预览返回字段策略，缺失必填映射阻止导入。

## 13. 角色边界与数据/审批权治理

- 角色定位：`admin` 系统管理员只治理数据、权限、连接器、审计和系统配置；`manager`（老板/决策）统筹审批、催办、改派和业务策略；`operator`、`listing` 分别负责运营/上新内容。管理员的默认入口是数据接入，不再显示“我的工作/AI 助理/管理总览”；老板不显示 AI 助理、上线复盘、数据接入。
- 数据治理：CSV 预览/校验/导入/重导/反馈数据集管理需要 `data:manage`；管理员拥有该权限，运营/上新只消费已校验的共享数据并发起选品/客服归因（`selection:run` / `workspace:write`）。后端仍为每条动作校验权限。
- 策略归属：`policy:manage` 给老板/决策；管理员只有只读策略能力。`market:run` / `review:run` 从老板移除，内容执行由运营/上新承担。
- 可编辑权限：新增 `role_permissions` 表与迁移 `a7c9e1d2f4b6`；`/api/access-control` 提供用户目录、角色边界、权限矩阵；管理员可按角色移除可选权限，角色核心（数据/权限管理、最终审批、选品运行/确认、上新提交）不可移除，超出默认职责边界的授予被 422 拒绝。修改写入审计，立即作用于后续请求。
- 成员目录：当前读取组织身份目录/本地演示账号，作为治理入口；真正的用户创建/停用与 SSO 组织同步仍应由身份提供商负责（不在本轮本地账号表范围内）。

## 14. 上线前 P0 加固

- 连接器配置与业务执行拆分：`connector:manage` 留给管理员配置连接器；`integration:publish` 授予上新，用于在审批通过后提交发布；`integration:sync` 授予运营，用于客服/竞品数据同步；竞品页面同步走相同权限。管理员对发布/同步接口返回 403。
- 账号生命周期：新增 `local_users` 表（迁移 `b8d0f2e3a5c7`）和管理员 API/UI，支持本地小团队账号创建、角色调整、停用/恢复。密码使用独立随机盐 PBKDF2 存储；停用后旧会话立即 401；当前账号不能停用自己，最后一个管理员不能降级/停用。生产仍以 OIDC/SSO 为主，proxy 模式拒绝本地账号创建并委派身份网关。
- 数据隐私和生命周期：反馈文本入库前服务端脱敏邮箱/手机号/身份证/带标签订单号；导入后删除原始上传；未导入预览上传按 `dataset_upload_retention_hours`（默认 24h）清理。数据集保存 `allowed_roles_json`，列表/详情/组合/客服归因都按角色拒绝无权限使用；归档只禁止新任务，不删除旧 Case 来源或原始行血缘。管理员在数据详情“数据治理”卡设置角色范围、归档/恢复。
- 迁移 `c1d2e3f4a5b6` 给 `imported_datasets` 增加访问角色和归档字段；迁移链最新为 `c1d2e3f4a5b6`。
- 真实模型实跑：当前运行后端健康报告 `llm_mode=deepseek` / `deepseek-chat`；用已导入且已校验的 2026 冬季羽绒服数据发起选品，生成 `selection_sess_4b041376319a` / WF-2601，状态进入待运营确认，毛利率血缘有 4 个来源行。该次实跑同时发现摘要回退可能包含 Markdown 标题的问题并已修正。
- 仍未完成的生产基础设施：正式 OIDC 身份提供商部署、PostgreSQL/共享存储/备份监控、真实企业数据隐私评审与业务验收。详见 `docs/GOLIVE_RUNBOOK.md`。

## 验证

```text
backend pytest：224 passed
browser Playwright：29 passed
frontend tsc -b：通过
frontend vite build：通过
Alembic upgrade head：通过
独立 scheduler + worker：sla_escalation 任务成功
Copilot live eval：10/10
```
