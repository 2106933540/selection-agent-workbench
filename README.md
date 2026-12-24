# 商品运营 Agent 工作台

![backend tests](https://img.shields.io/badge/backend%20tests-224%20passed-brightgreen) ![browser regressions](https://img.shields.io/badge/browser%20regressions-29%20passed-brightgreen)

**[4 分钟演示脚本](docs/DEMO_GUIDE.md)** · [能力边界](docs/LIMITATIONS.md) · [GitHub 发布清单](docs/GITHUB_RELEASE.md) · [生产运行手册](docs/GOLIVE_RUNBOOK.md)

一个面向电商商品运营的多行业本机优先 Agent 作品集项目，内置服装、美妆个护、3C 数码和通用四个行业包。前端以同一个后端、按岗位区分的工作台组织运营、上新、主决策和管理员工作；后端提供选品 Agent 流水线、Listing Planner / Content Creator / Compliance Reviewer 上新工作流、统一工作流/审批/证据存储、本机运营工作区 API 与只读数据源。

> 当前是作品集 MVP：领域对话需要真实模型配置；工作区、工作流、审批、证据、审计、任务队列、调度租约、Copilot 会话记忆和评测记录已统一到 SQLAlchemy + Alembic 管理的平台库（默认 SQLite，可切 PostgreSQL）。旧 `ops_workspace.json` 仍会自动迁移，旧 `workflows.sqlite3` 用 `python -m app.legacy_migration` 幂等复制。外部发布/客服/竞品连接器默认关闭，规则包默认标记为未官方校验；演示页面、合成样例和规则示例不代表淘宝/京东当前完整平台规范。

## 界面预览

![账号登录与身份选择](docs/screenshots/login.png)

![团队协作工作台：我的工作 / Case 队列](docs/screenshots/case-workbench.png)

![Case 详情：主决策查看审批差异、批准或驳回](docs/screenshots/case-approval.png)

![驳回审批：必须填写原因，意见进入审批记录](docs/screenshots/case-rejection.png)

![真实 CSV 接入：字段映射、校验摘要与逐行错误预览](docs/screenshots/data-onboarding.png)

![已导入数据集与一键发起选品](docs/screenshots/data-datasets.png)

![真实数据集驱动的 Case：数据来源、有效行与质量](docs/screenshots/case-dataset.png)

![指标血缘：毛利率可追溯到导入数据的原始行](docs/screenshots/data-lineage.png)

![Case 策略检查：毛利率与风险基线](docs/screenshots/case-policy.png)

![策略配置：组织级 SLA 与风险准入](docs/screenshots/policy-settings.png)

![Case 讨论：评论、@成员和可追溯的催办/提及记录](docs/screenshots/case-discussion.png)

![主管催办与 SLA 超时升级](docs/screenshots/case-nudge.png)

![被 @ 成员在通知中心收到提及并直达 Case](docs/screenshots/case-mention-notification.png)

![AI 助理首页与最近任务](docs/screenshots/assistant-home-tasks.png)

![AI 任务中心与运营任务](docs/screenshots/task-center.png)

![AI 助理设置](docs/screenshots/assistant-settings.png)

![AI 技能选择](docs/screenshots/assistant-skills.png)

![浅色工作台](docs/screenshots/workbench-light.png)

![浅色选品页](docs/screenshots/selection-light.png)

![主决策审批](docs/screenshots/approvals-light.png)

![审计日志](docs/screenshots/audit-light.png)

## 当前能演示什么

- **账号登录与身份选择**：登录页包含账号、密码和身份下拉框；身份必须与账号岗位一致，例如运营账号不能以“上新专员”身份登录，后端会拒绝并写入审计。登录后进入“我的工作”的对应角色队列；刷新保留会话，退出登录回到登录页。演示账号可在登录页“查看本地演示账号”中一键填充。
- **我的工作 / Case 工作台（默认）**：以 SKU × 渠道为业务主线，把选品、运营确认、主决策审批、上新接手、上新审批和复盘聚合成 Case。队列按角色、超时、处理状态和最近活动排序，展示当前阶段、下一步、负责人、SLA、关键指标、证据数和待审批数；详情抽屉展示审批、交接、证据、关联工作流、活动时间线，并提供确认选品、接手交接、进入审批/上新等下一步操作。主决策可在 Case 详情直接查看审批字段差异并批准/驳回；驳回必须填写原因，决定与意见进入审批记录、活动和审计。`python -m app.case_seed` 可幂等生成跨角色样例 Case。
- **审计日志批量删除**：审计页支持多选、确认弹窗、批量删除所选日志（上限 500）；只有系统管理员拥有 `audit:delete`，老板/决策只读。删除仅限当前组织，删除动作本身留下一条 `audit.logs.batch_delete` 审计记录，被删 ID 不存在或跨组织不会误删。
- **上线前 P0 加固**：发布/同步权限从连接器管理中拆出（上新 `integration:publish`，运营 `integration:sync`）；反馈 CSV 入库前服务端脱敏、原始上传导入后删除、预览上传 24 小时过期；数据集可按角色限定使用范围并归档/恢复，归档阻止新选品但保留旧 Case 来源；管理员可创建/改角色/停用/恢复本地账号，停用后会话立即失效；老板/决策继续独占业务策略。真实 DeepSeek 在已验证数据集上实跑成功。
- **角色与数据权限治理**：管理员默认进入数据治理，上传/映射/校验/重导数据集并管理角色权限矩阵，不运行选品、市场或审批；老板/决策只做业务审批、统筹催办和业务策略（SLA/毛利/风险阈值），不再运行市场或复盘；运营/上新保留各自内容入口，运营选择管理员治理后的数据发起选品。新增组织级 `role_permissions` 表（迁移 `a7c9e1d2f4b6`）、`/api/access-control` 和“用户与权限”页，角色核心权限不可移除，越界授予返回 422。
- **数据接入深化**：支持独立商品评价/退货原因数据集、一键客服归因；上传时可按行业包升级必填字段（如服装要求供应商/交期，美妆/3C 要求合规报告等）；同一名称重导生成新版本并保留历史，旧 Case 引用不被覆盖，详情可看版本/引用历史；组合选品支持商品主数据 + 评价/退货原因合并进入同一 Case；毛利率等指标可点击“追溯原始行”，显示数据集版本、源文件行号、售价/成本和计算值。
- **真实 CSV 数据接入**：管理员/运营可在“数据接入”上传 UTF-8 或 GB18030 CSV（≤2000 行），先看原始表头，再把 SKU、商品名称、实际售价、成本价及可选字段映射到系统字段；校验标出缺字段、非法数字、成本高于售价、重复 SKU 和缺失值并做逐行错误预览，只有有效行可导入。导入会生成 `imported_datasets` 记录与标准价格表/供应商报价，点击“发起选品”真正运行现有 Selection Agent 并写入 workflow/Case；Case 显示数据集名称、源文件、有效行和质量。
- **可复用业务规则 / 特批**：管理员在“策略配置”设置组织级运营确认、主决策审批、上新准备 SLA，以及选品最低预估毛利率与风险上限；Case 实时显示策略通过、例外或待补数据。策略例外的主决策批准必须填写特批说明，前后端都强制并写入审批记录/审计；规则不会自动审批、发布或修改历史决定。
- **Case 协作**：Case 详情支持持久化评论、成员选择与 @高亮；被 @ 成员在通知中心收到提醒并可直接打开对应 Case；主决策可催办下一责任岗位，超时案件自动升级为 urgent，催办/提及记录保留在 Case 内。评论、催办和审批决定均写入审计。
- **AI 任务中心**：AI 任务和运营任务统一进入“任务中心”；支持按待处理/进行中/已结束筛选、搜索、服务端分页、查看任务详情、补充输入、关联流程和取消。AI 任务状态由真实流程事件推进：待运营确认、待主决策审批、待上新接手、已完成，前端不能直接跳过人工步骤标记完成；状态变更写入审计。
- **AI 助理**：浅色、统一的自然语言任务入口；内置技能注册表、模型显示、上传、技能搜索和意图路由。选品/上新/市场/客服/复盘由 AssistantRunner 在后台真正执行；LLM 结构化规划会注入当前上下文，缺输入时先追问；执行结果和 workflow_id 回写任务，权限不足的技能明确锁定，审批与发布前继续人工确认。设置入口改为浅色抽屉（身份、行业包、模型、权限、工作台入口和退出），AI 首页与工作台都能打开，不再跳转到旧“更多”页。工作台与 AI 助理使用同一浅色主题、同一品牌图标和同一套语义色，不再保留深色壳层。
- **角色化多工作台**：同一个后端、同一套工作流和报告数据；运营、上新、主决策、管理员登录后进入同一 Case 工作台的不同角色队列，也能显式打开 AI 助理和各角色导航，后端按动作权限校验。导航使用统一的线性 SVG 图标，顶部只保留行业包、岗位和系统状态三组信息。
- **选品到上新交接**：运营确认选品、主决策审批通过后，系统自动生成上新交接任务；上新专员从工作台接手，运营不执行上架。
- **主决策管理总览**：管理页拆为“总览 / 审批 / 交接 / 工作流”四个视图；总览只保留核心指标、SLA、管理 Agent、催办和 Top 5 待办。在授权范围内查看全局进度、待审批、交接任务和报告，可发起催办、提升优先级、把上新任务改派给具体负责人；管理 Agent 对话可执行“催办上新/催办待审批/改派/运行升级检查”，不会自动审批或发布。审批、交接、工作流视图支持关键词搜索，工作流支持状态筛选；移动端工作流表格自动切换为卡片列表。
- **服务端会话列表**：历史会话从 `/api/ops/copilot/threads` 加载，打开时读取服务端消息；重命名、删除同步服务端，localStorage 只做缓存。
- **上下文 Copilot（真实 Tool Calling）**：模型可调用 `get_selection_facts`、`search_knowledge`、`propose_ui_action`；工具结果会回灌模型后再生成最终回答，前端展示工具调用轨迹。对话读取当前角色、行业包、选品报告、材料、任务和交接，支持多轮追问与**服务端会话记忆**；回答引用 SKU/指标/风险/证据；动作只生成待点击按钮，不会自动审批或发布。请求期间显示思考状态，回答可复制，失败回答可重试，输入框随内容增高并自动滚动到新消息。
- **前端工程化**：登录后按需加载工作台 App；管理总览的 SLA / 审批 / 交接卡片与图表、Markdown、工作流表分别懒加载；Vite 不再把整个 Ant Design 固定进单一 vendor chunk，公共部分共享、页面私有组件随页面加载。
- **统一平台库**：SQLAlchemy 平台库管理工作流、审批、交接、工作区、AgentRun、审计、队列、调度租约、Copilot 记忆和评测；Alembic 迁移覆盖全部表，`PLATFORM_DATABASE_URL` 可切 PostgreSQL，旧 SQLite 有幂等迁移脚本；CI PostgreSQL job 真实执行迁移、工作流/工作区、竞品监控和自动化任务 CRUD。
- **五个单 Agent**：客服问题归因、上线复盘、竞品监控、自动化任务、通用运营问答统一进入 Agent 中心；客服/运营问答和上线复盘保留岗位直达，竞品监控与自动化任务从 Agent 中心进入。客服/复盘生成 LLM 摘要与工作流产物；竞品监控保留快照历史、价格带与变化提醒；自动化任务定时检查选品/审批/资料/竞品，只生成提醒和工作流，不自动审批、改规则或发布。
- **异步任务与独立 SLA 调度**：数据库队列支持 dedupe、重试和退避；`python -m app.scheduler` 独立入队，`python -m app.worker` 消费 `sla_escalation` / `copilot_eval` 任务，调度租约避免多实例重复调度。
- **审计与可观测性**：请求 ID 中间件、JSON 结构化日志、可选 OpenTelemetry；登录、Copilot、审批、确认、交接、催办、SLA 和人工接管写审计日志，主决策/管理员可打开审计日志页查询。
- **Copilot 评测**：10 条工具调用用例，报告工具选择准确率、动作准确率、错误动作率、groundedness、延迟、token 和成本；`--mode live` 使用真实模型，`--mode mock` 只验证评测链路。
- **页面拆分**：选品结果、客服归因、领域对话拆为独立组件；审计页、管理卡片、工作流表、图表、Markdown 分别懒加载。
- **统一 AppShell / 通知中心**：AI 首页与工作台现在使用同一套 AppShell 和左侧导航；顶栏新增通知中心，聚合待审批、催办、AI 任务待处理和新交接；移动端支持侧栏抽屉，补充 main 地标、跳过导航链接、按钮 aria-label 和 nav aria-current。
- **统一浅色视觉**：全站只保留一套浅色 AI 助理主题；登录页、AI 首页、设置抽屉、选品/上新/管理/审批/审计等页面共用浅蓝品牌色、白色浮层、蓝灰边框和同一套 Ant Design 浅色 token。旧六套深色主题、深色壳层和主题切换入口已删除。
- **结果总结图表**：选品结果包含 SKU 指标、结论/毛利率/风险分布图表、数据表、风险、数据缺口和待办。环图显示数量与占比，毛利率按 SKU 降序，风险按等级着色，悬停可查看原始值。
- **SLA 自动升级**：后台每 15 分钟巡检，超时未审批、未分配/未接手交接和未处理催办会生成幂等提醒；只提醒，不自动审批或发布。
- **生产认证与组织隔离**：支持本地演示账号或 oauth2-proxy/Keycloak 等 OIDC/SSO 网关；请求按组织隔离工作流、审批、交接、催办、报告和运营工作区数据。
- **多行业包**：服装、美妆个护、3C 数码、通用消费品共用同一套工作流；行业包控制选品场景/风险规则/样例/知识库、上新检查项/内容要求/禁用词、市场评价主题、复盘阈值。切换行业包会清空当前展示结果，历史任务和审批保留。
- **任务式运营流程**：运营选品页按“准备资料 → 运行分析 → 确认结论 → 主决策审批交接”展示任务进度，只保留对话/结果两个必要标签；结构化结论、风险、缺口、待办和 trace 在结果页。使用前“当前商品”保持为空，不把行业包示例商品冒充当前商品；只有真实选品/上新结果才关联商品信息。
- **市场对比（方案 C）**：从生意参谋/京东商智导出两个关键词或款式的商品 CSV，分别上传后一键比较价格、销量/交易指数、评分、评价数、退货率和评价主题；生成结论、数据缺口与审批工作流。不自动抓取平台页面。
- **商品上新**：在选品结论基础上选择目标 SKU 与淘宝/京东，运行 Listing Planner → Content Creator → Compliance Reviewer 工作流，生成渠道检查清单、缺口、排期、任务草案、标题/卖点/主图 brief 和合规预审；所有任务需人工确认后加入。
- **客服问题归因**：导入 CSV 并预览表头/样例行，映射文本列和可选 ID 列；空记录和重复 ID+文本会去重，常见敏感信息先在浏览器端脱敏；保存后可调用本机关键词归因查看主题和证据，并把主题加入任务。
- **人工审批**：选品结论、上新计划、内容和合规预审、上线复盘规则建议进入统一审批队列；支持审批 diff、单条备注、逐项勾选、全选当前筛选结果、通过/拒绝所选；工作流支持暂停、恢复和人工接管。
- **上线复盘**：选择已生成的上新方案，输入实际销量、退货率和评分，对比选品基线，输出复盘发现和规则修正建议；建议进入审批队列，不自动改规则。
- **用量与协作**：选品/上新/聊天/运营对话都记录 token；步骤记录延迟，成本按本机费率估算；上新通过 SSE 实时输出 Agent handoff，工作流步骤/事件/审批/产物可回放。
- **外部连接器**：发布网关、客服数据 feed、竞品 feed 默认关闭；配置后由本机主动调用。发布必须同时满足全部审批、合规非阻断、规则包已标记官方校验，否则只生成本机发布包或返回门禁原因。
- **规则来源**：渠道规则带版本、来源、官方校验标记；可通过 `LISTING_RULES_PATH` 替换为经人工核验的规则包。
- **任务中心 / 运营任务**：AI 任务、材料、待办、最近运行和已保存结果集中展示；旧的独立“运行记录”页面已下线。
- **Agent 运行记录**：选品/上新/客服对话完成或客服主题归因完成后写入本机运行历史，工作区显示最近记录。
- **共享引用**：材料、任务和运行记录默认关联演示商品/SKU-A；工作区返回统一的材料来源索引。
- **选品 Agent 流水线**：资料解析、产品信息提取、财务测算、风险识别、知识检索、报告/待办生成和 SSE 会话回放通过 `/api/run` 提供；旧聊天 SSE 入口已移除，统一使用工作台对话和 `/api/run`。

## 架构

```text
React / TypeScript 多岗位运营工作台
  ├─ 首页、领域对话、本地历史会话
  ├─ 材料清单、共享任务、客服样本、运行记录
  └─ 浏览器端 CSV 映射与脱敏、localStorage 回退
          │ /api/ops/*（工作区/对话/上新工作流）+ /api/run（选品流水线）
          ▼
FastAPI 本机运营工作区 API
  ├─ 关系型工作区：Product / Material / Task / AgentRun / Feedback
  ├─ 统一 Workflow / Step / Event / Artifact / Evidence / Approval（平台库，可切 PostgreSQL）
  ├─ 上新多 Agent 工作流（同步 + SSE handoff + 暂停/接管控制）
  ├─ 外部连接器：发布网关 / 客服 feed / 竞品 feed（默认关闭）
  ├─ 选品 Agent 流水线（/api/run）
  ├─ 资料解析、财务测算、风险规则、报告
  ├─ SQLite 合成演示库（只读数据源）
  ├─ 平台库（SQLAlchemy + Alembic）：工作流 / 审批 / 交接 / 工作区 / AgentRun / 审计 / 队列 / Copilot 记忆 / 评测
  ├─ 独立 scheduler + worker（异步 SLA / Copilot 评测）
  ├─ 可观测性：request id / JSON 日志 / OTel / 审计查询
  ├─ 评测：Copilot 10 条用例 + 既有 18 条选品回归
  └─ DeepSeek / Mock 模型配置
```

当前前端按登录岗位显示不同工作台：运营负责选品与转交，上新负责接手和上新准备，主决策负责审批、全局查看和催办，管理员负责连接器与配置。所有岗位共享同一工作流、报告和审计数据。

## 本机运行

### 角色登录

默认启用本地演示账号；生产环境必须替换为 SSO/OIDC。

本地模式的入口规则：直接打开根路径 `http://127.0.0.1:4180/` 先显示账号登录页；登录成功后进入 `/app` 工作区。同一标签页刷新可以恢复登录；新标签页、重新打开浏览器或点退出会回到登录页。生产 SSO 模式仍由身份网关自动登录。

| 岗位 | 账号 | 密码 | 工作台 |
| --- | --- | --- | --- |
| 运营 | `operator` | `operator123` | 运营工作台 |
| 运营（第二人） | `operator2` | `operator123` | 运营工作台，用于改派验证 |
| 上新专员 | `listing` | `listing123` | 上新工作台 |
| 上新专员（第二人） | `listing2` | `listing123` | 上新工作台，用于改派验证 |
| 老板 / 决策 | `manager` | `manager123` | 我的工作 / 审批 / 业务策略 |
| 管理员 | `admin` | `admin123` | 数据接入 / 用户与权限 / 审计 / 系统配置 |

登录后前端通过 HttpOnly Cookie 访问同一后端。`AUTH_DISABLED=1` 只用于自动化测试；不要在生产环境开启。部署时务必替换 `AUTH_SECRET`。

### 生产 SSO 与组织

生产环境不要使用演示账号。配置 `ENVIRONMENT=production`、`AUTH_MODE=proxy`、至少 32 字符的 `AUTH_SECRET`、`AUTH_PROXY_SECRET`，并在 oauth2-proxy / Keycloak / Azure App Proxy 等 OIDC 网关注入 `X-Auth-Request-User`、`X-Ops-Role`、`X-Ops-Org`、`X-Ops-Proxy-Secret` 请求头。后端会拒绝缺少共享密钥的身份、关闭演示账号，并只允许访问当前组织数据。人员目录可通过 `AUTH_TEAM_JSON` 提供。

```dotenv
ENVIRONMENT=production
AUTH_MODE=proxy
AUTH_SECRET=replace-with-32-char-random-secret
AUTH_PROXY_SECRET=replace-with-gateway-shared-secret
AUTH_DEMO_ENABLED=false
AUTH_TEAM_JSON=[{"id":"u_listing_a","username":"listing_a","name":"上新-A","role":"listing","org":"acme","team":"ops"}]
```

### 后端

需要 Python 3.11+。在 PowerShell 运行：

```powershell
cd selection-agent-backend/backend
python -m pip install -r requirements.txt
Copy-Item .env.example .env    # macOS/Linux 使用 cp .env.example .env
python -m alembic upgrade head
python -m app.case_seed          # 新库首次加入演示 Case（幂等）
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

领域对话接口 `/api/ops/agent/chat` 需要真实模型，请在本机 `.env` 配置：

```dotenv
LLM_MODE=deepseek
DEEPSEEK_API_KEY=sk-...
DEEPSEEK_BASE_URL=https://api.deepseek.com
MODEL_NAME=deepseek-chat
```

未配置 `LLM_MODE=deepseek` 时，选品 Agent、上新的 Listing/Compliance 与单元测试可离线运行；Content Creator 会退回规则草案；领域对话会明确返回模型未启用，不会伪装成真实回答。可选配置 `LLM_INPUT_PRICE_PER_MILLION` / `LLM_OUTPUT_PRICE_PER_MILLION` 用于成本估算，未配置时显示“未配置费率”。前端 Vite 将 `/api` 代理到 `127.0.0.1:8000`。

### 前端

需要 Node.js。项目依赖已经安装时，在 PowerShell 运行：

```powershell
cd selection-agent-frontend
npm install
npm run dev
```

打开 Vite 输出的本地地址（默认 `http://127.0.0.1:5179`），前端通过 `/api` 代理到本机 8000。

### 构建与测试

```powershell
cd selection-agent-frontend
npm run build

cd ../selection-agent-backend/backend
python -m compileall -q app
python -m pytest -q
```

后端测试固定使用 Mock 模式；当前共 224 个后端测试，另有 29 个浏览器回归用例。Copilot 评测另有 10 条用例（`--mode mock` 验证链路，`--mode live` 用真实模型）。合成样本在 `selection-agent-backend/backend/app/data/samples`，缺失样本会导致选品流水线测试失败。

平台库迁移和独立进程命令：

```powershell
python -m alembic upgrade head
# 可选：$env:SLA_SCHEDULER_MODE = "external"
python -m app.scheduler --once
python -m app.worker --drain
python -m app.copilot_eval --mode mock --output runs/eval/copilot_report.json
python -m app.copilot_eval --mode live --output runs/eval/copilot_report_live.json
python -m app.legacy_migration --source runs/workflows.sqlite3
```

更多设计见 [架构升级说明](docs/ARCHITECTURE_UPGRADE.md)。

## 主要接口

| 接口 | 用途 |
| --- | --- |
| `POST /api/auth/login` | 角色账号登录 |
| `GET /api/auth/me` | 当前登录用户和权限 |
| `GET /api/management/overview` | 主决策全局总览 |
| `POST /api/management/agent/chat` | 管理 Agent 对话，可执行催办/改派/升级检查 |
| `GET /api/audit/logs` | 审计日志查询（主决策/管理员，按组织隔离） |
| `GET /api/jobs` | 后台任务队列查询 |
| `POST /api/jobs/copilot-eval` | 异步触发 Copilot 评测 |
| `GET /api/jobs/copilot-eval/latest` | 最新 Copilot 评测报告 |
| `POST /api/management/reminders` | 发起提醒/催办 |
| `GET /api/management/team` | 按岗位查看可改派负责人 |
| `POST /api/management/handoffs/{id}/reassign` | 主决策改派交接任务 |
| `GET /api/workflows/handoffs` | 选品审批后的上新交接任务 |
| `POST /api/workflows/handoffs/{id}/accept` | 上新岗接手任务 |
| `GET /api/ops/workspace` | 读取本机材料、任务、客服样本、运行记录和来源索引 |
| `POST /api/ops/agent/chat` | 领域对话，可带 `raw_text` 与最多 10 个本机样本文件名 |
| `PUT /api/ops/materials` | 保存材料清单 |
| `PUT /api/ops/tasks` | 保存共享任务 |
| `POST /api/ops/runs` | 追加 Agent 运行记录 |
| `PUT /api/ops/feedback` | 保存客服样本 |
| `POST /api/ops/voice/analyze` | 按本机关键词规则做客服主题归因 |
| `POST /api/run` | 选品 Agent 流水线（SSE） |
| `POST /api/ops/market/compare` | 两组官方导出 CSV 的市场对比 |
| `GET /api/ops/market/template.csv` | 市场对比 CSV 模板 |
| `POST /api/ops/listing/workflow` | Listing Planner → Content Creator → Compliance Reviewer 上新工作流 |
| `POST /api/workflows/listing/run` | 上新工作流 SSE，实时输出 Agent handoff |
| `GET /api/ops/listing/workflows/{workflow_id}` | 回放已保存的上新工作流 |
| `GET /api/workflows` | 工作流列表（可按类型过滤） |
| `GET /api/workflows/{workflow_id}` | 工作流步骤/事件/产物/证据/审批回放 |
| `GET /api/workflows/approvals` | 审批队列 |
| `POST /api/workflows/approvals/{approval_id}/decision` | 通过/拒绝审批并更新工作流状态 |
| `POST /api/workflows/selection/{session_id}/import` | 把选品结果导入统一工作流与审批 |
| `POST /api/workflows/review` | 上线复盘 Agent |
| `POST /api/workflows/{workflow_id}/pause` | 暂停工作流 |
| `POST /api/workflows/{workflow_id}/resume` | 恢复工作流 |
| `POST /api/workflows/{workflow_id}/takeover` | 人工接管 |
| `POST /api/workflows/approvals/batch` | 批量通过/拒绝审批 |
| `GET /api/ops/listing/rules` | 渠道规则来源与校验元数据 |
| `GET /api/integrations/status` | 外部连接器配置状态 |
| `POST /api/integrations/publish/{workflow_id}` | 发布包生成/发布网关提交 |
| `POST /api/integrations/customer/sync` | 同步外部客服数据 feed |
| `POST /api/integrations/competitor/sync` | 同步外部竞品 feed |
| `GET /api/integrations/competitor` | 竞品快照 |
| `GET /api/industry/packs` | 行业包列表 |
| `GET /api/health` | 健康检查与当前模型/SQLite 状态 |

## 演示顺序

1. 登录 `operator`，进入运营工作台；在左侧选择行业包（服装/美妆/3C/通用）。
2. 在运营工作台开始选品分析；上传资料或直接用样例，查看结果总结中的结论、图表、数据表、风险和数据缺口。
3. 运营确认选品结论后退出；登录 `manager`，在管理总览查看全局进度、待审批和报告，审批选品结论。
4. 主决策审批通过后系统自动生成上新 handoff；登录 `listing`，在上新工作台接手任务并生成上新方案，提交上新审批。
5. 登录 `manager` 审批上新；管理员管理连接器配置；审批通过后由上新岗位执行发布，运营只同步各自业务数据，运营不执行上架。
6. 上线后进入上线复盘，选择上新方案并输入实际销量/退货率/评分，查看复盘发现与规则建议。
7. 在“连接器”查看发布网关、客服 feed 和竞品 feed 状态；发布、客服 feed 和竞品 feed 均需配置环境变量后才会真正外联。
8. 当前限制：真实平台发布需要官方规则包和平台/网关凭证；客服 feed 默认关闭且只做基础模式脱敏。

演示脚本见 [docs/DEMO_GUIDE.md](docs/DEMO_GUIDE.md)，能力边界见 [docs/LIMITATIONS.md](docs/LIMITATIONS.md)。总体大纲见 [docs/PRODUCT_OUTLINE.md](docs/PRODUCT_OUTLINE.md)，完整讲解稿见 [docs/PORTFOLIO_DEMO.md](docs/PORTFOLIO_DEMO.md)，视觉系统见 [docs/UI_DESIGN_SYSTEM.md](docs/UI_DESIGN_SYSTEM.md)，行业包开发说明见 [docs/INDUSTRY_PACKS.md](docs/INDUSTRY_PACKS.md)，市场 CSV 导入说明见 [docs/MARKET_CSV_IMPORT.md](docs/MARKET_CSV_IMPORT.md)，外部连接器与规则校验说明见 [docs/INTEGRATIONS.md](docs/INTEGRATIONS.md)，公开展示安全检查见 [docs/LOCAL_SECURITY_REVIEW.md](docs/LOCAL_SECURITY_REVIEW.md)。

## 数据与隐私

- `selection-agent-backend/backend/.env` 只保存在本机；不要提交模型 API Key。
- 平台库、旧 `runs/workflows.sqlite3`、运行记录、上传资料和真实业务数据不应纳入版本控制或公开演示。
- 当前客服归因页使用合成数据；不要替换成真实评价/咨询文本后用于公开录屏。
- 反馈数据集入库前在服务端脱敏手机号、邮箱、证件号和带标签的订单号；原始上传在导入后删除，未导入的预览上传默认保留 24 小时。管理员可设置数据集可用角色、归档数据集；归档不影响旧 Case 的来源。基础模式脱敏不能替代完整隐私评估，姓名/地址等仍需上传前人工移除或由业务方先处理。
- 外部连接器令牌只通过 `INTEGRATION_TOKEN` 传入，不返回给前端、不写入工作流结果。
- 外部客服 feed 在服务端做邮箱/手机号/证件号/订单号基础模式脱敏，仍不能替代生产级隐私评估。

## 路线

### 当前作品集 MVP

- [x] 统一领域对话与本地历史会话
- [x] 上新材料清单、确认流程与渠道准备摘要
- [x] 客服样本导入、脱敏、主题归因与证据
- [x] 用户确认后本地任务列表
- [x] 材料/任务/客服样本/运行记录工作区 API
- [x] 选品 Agent 流水线与 SSE API
- [x] 将选品 Agent 确定性流水线接入当前前端结果/证据/运行标签
- [x] Listing Planner → Content Creator → Compliance Reviewer 上新工作流与人工确认入口
- [x] 统一 Workflow / Artifact / Evidence / Approval 存储
- [x] 审批队列与审批 diff
- [x] 实时 handoff、步骤回放与 token/成本/延迟统计
- [x] 真实模型 Content Creator 验证
- [x] 上线复盘 Agent
- [x] 把共享商品、AgentRun、Task、材料、客服样本迁移到关系型契约
- [x] 全链路 token 统计、审批备注与批量审批、工作流暂停/恢复/人工接管
- [x] 规则来源元数据、发布门禁、客服/竞品外部 feed 连接器（默认关闭）
- [x] 角色登录、多岗位工作台、选品确认与自动交接
- [x] 主决策管理总览、催办、改派、SLA 自动升级和管理 Agent 动作
- [x] 生产 SSO 网关接入、组织隔离和生产启动保护
- [x] 选品结果图表、任务式运营流程和移动端适配
- [x] 客服问题归因 Agent：LLM 摘要、证据引用、工作流产物与任务
- [x] 上线复盘 Agent：摘要、审批边界与工作流
- [x] 竞品监控 Agent：快照历史、价格带、变化提醒与定时检查
- [x] 自动化任务 Agent：选品/审批/上新资料检查与提醒
- [x] Agent 中心与五个单 Agent 导航接入

### 后续补充

- [x] 淘宝/京东可配置检查项（当前为演示规则）
- 按平台最新官方规则核验来源、生效时间和类目差异。
- 评价、退货原因、咨询记录的本地导入、字段映射、去重和脱敏。
- Agent 统一输出 schema、来源追踪、失败恢复和审计记录。
- 固定云模型授权设置和可撤销机制。
- 本机备份、恢复和删除工具；更多文件格式及批量处理。

## 技术栈

- 前端：React 18、TypeScript、Vite、Ant Design；AI 助理页、技能路由和浅色样式独立成文件；角色导航、页面配置、审批队列、管理审批/交接卡片与工作流视图已从 `App.tsx` 拆出；审批页、工作流视图、图表与 Markdown 渲染按需加载，React / Ant Design 独立分包，并增加全局错误边界
- 后端：Python、FastAPI、Pydantic、SQLAlchemy、Alembic、SQLite/PostgreSQL、pytest；可选 OpenTelemetry
- Agent：自定义 Agent loop 与独立 Skill；规则和确定性计算负责业务数字，可选模型用于规划/语言处理

## 目录

```text
selection-agent-backend/  选品 Agent 后端、运营工作区 API 与测试
selection-agent-frontend/     React 多岗位运营工作台
docs/                     产品大纲、演示脚本、设计系统与安全检查
```

## License

[MIT](LICENSE) © 2026 Selection Agent Workbench Contributors.
