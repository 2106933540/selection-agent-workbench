# 多行业商品运营 Agent 后端

面向电商商品 / 运营 / 采购团队的**多行业选品与上新 Agent Demo**（内置服装、美妆个护、3C 数码、通用行业包）：接收零散的竞品商品卡、评论摘录、价格表、供应商报价、退货原因和类目趋势笔记，自主规划资料解析 → 信息提取 → 财务测算 → 风险识别 → RAG 循证 → 结构化选品报告与待办，并支持统一工作台多轮对话与口语化知识检索。当前仓库还提供 `/api/ops/*` 本机运营工作区 API，以及 Listing Planner → Content Creator → Compliance Reviewer 的上新工作流，供前端材料清单、共享任务、客服归因、运行记录和上新方案使用。

> 业务定位：把复杂的电商选品决策工作流，转化为智能体的**声明式配置**（[scenario.json](backend/app/scenario.json)）+ 可独立测试的 Skill，而不是一段长提示词。

---

## 一、业务场景与需求映射

| 需求 | 落地位置 |
| --- | --- |
| 明确业务场景、高层业务逻辑声明式配置 | [scenario.json](backend/app/scenario.json)：资料类型、技能编排、财务假设、报告章节、待办模板全部可配置 |
| 接收零散资料包 | `parse_materials`：粘贴资料（`source=inline`，LLM 抽取）/ 文件上传与样本勾选（`source=file`，规则解析）/ 数据库（`source=database`），支持竞品商品卡 TXT、评论摘录 CSV、价格表 CSV、供应商报价 CSV、退货原因 CSV、趋势笔记 MD |
| 数据库接入 | `parse_materials(source=database)`：按白名单数据集读取只读库，与文件解析输出同一 `MaterialDigest`；后端已支持，前端暂无入口（走 API 调用） |
| Skill 1 自动解析与信息提取 | `extract_product_info`：SKU、售价、成本、卖点、差评关键词、退货原因、竞品价格带 |
| Skill 2 风险识别 | `assess_risk`：毛利风险、库存滞销、高退货率、价格战、供应商交期/合规 |
| Skill 3 财务测算 | `finance_calc`：毛利率、单件净利、月 ROI、盈亏平衡、回本周期、库存周转 |
| 结构化报告 | 市场趋势 + 竞品价格带/销量/卖点/同款价差 + 财务测算 + 选品结论 + 风险等级 + 证据链 |
| 下载与执行交接 | 「Markdown 报告」页签下载 Markdown / PDF（含执行 trace）；「待办清单」页签按采购 / 质检 / 运营生成交接话术并下载分工 CSV |
| 待办清单 | 联系供应商核价、补尺码表、小单试销、拍摄样衣、做合规检测、跟踪竞品价格 |
| 自主规划调用顺序 | LLM 按资料完整度自行决定：先提取 → 财务/风险；缺成本先出待补充清单。Mock 模式用脚本化规划器兜底 |
| 入口四路由 | [router.py](backend/app/router.py)：知识问答走 Retrieval；业务请求走 Tool；混合请求先 Tool 再 Retrieval；寒暄直接回复。**路由与闲聊回复由 LLM 判定**，规则仅在未配置模型时兜底 |
| 基础容错 | Pydantic 入参校验、JSON 解析失败错误回灌、连续失败转人工复核、步数熔断兜底 |
| 多轮运营对话 + 知识检索 | React 中置对话页 + 左侧历史对话 + 对话内工作台；`search_knowledge` 支持「这个裙子会不会压货」等问法 |
| 上新工作流 | Listing Planner → Content Creator → Compliance Reviewer，生成检查清单、任务草案、内容草案、合规预审；支持同步与 SSE handoff |
| 统一工作流与审批 | 平台库存储 Workflow / Step / Event / Artifact / Evidence / Approval（SQLite/PostgreSQL）；支持审批队列、审批 diff、状态机和步骤回放 |
| 上线复盘 | Review Analyst 对比上新基线与实际销量/退货率/评分，生成复盘发现、规则建议和审批项 |
| 用量统计 | DeepSeek 响应 usage 累计到选品/上新步骤，按可配置费率估算成本；未配置费率时明确显示 |
| 行业包 | 服装/美妆/3C/通用共用同一套 Agent 与工作流；包内配置选品场景、风险规则、样例、知识库、上新检查、评价主题和复盘阈值 |
| 市场对比（方案 C） | 读取两组平台导出 CSV，比较价格/销量/评分/评价数/退货率/评价主题，生成推荐结论与审批工作流；不自动爬取平台 |
| 关系型工作区 | Product / Material / Task / AgentRun / Feedback 使用同一平台库（SQLite/PostgreSQL）；旧 `ops_workspace.json` 首次读取时自动迁移 |
| 全链路用量 | 入口路由、Agent 主循环、聊天理解/表达、运营对话都通过请求级 usage scope 统计 token 与估算成本 |
| 工作流控制 | 支持暂停、恢复、人工接管；审批支持备注和批量通过/拒绝 |
| 外部连接器 | 发布网关、客服 feed、竞品 feed 默认关闭；通过环境变量配置，令牌不返回前端 |
| 角色登录与权限 | 同一后端、HttpOnly Cookie 会话、角色/动作权限；运营/上新/主决策/管理员四类工作台；默认演示账号仅用于本地 |
| 选品到上新交接 | 主决策审批选品后自动生成 handoff 任务；上新岗接手并生成上新工作流；运营不执行上架 |
| 主决策管理 | 全局工作流/报告/审批查看、催办提醒、任务优先级、只读管理 Agent 对话 |
| 测试与评测 | 224 个 pytest（含角色登录、权限、交接、催办、审批、市场、用量、真实 tool-calling、会话记忆、平台库、队列/调度、审计、竞品监控、自动化任务、Agent 总览和 SSE 等）+ 18 条选品评测 + 10 条 Copilot 评测 |

---

## 二、两步启动

**环境**：Python 3.11+、Node 18+。

```bash
# 1) 后端
cd backend
python -m pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

# 2) 前端（另开终端，注意前端是 backend 的兄弟目录）
cd ../../selection-agent-frontend
npm install
npm run dev
```

浏览器打开 **http://127.0.0.1:5179**（Vite 已配置 `/api` 反代到 `127.0.0.1:8000`）。

### 模型配置

后端读 `backend/.env`（`config.py` 已声明 `env_file`，启动即加载，**无需带环境变量**）：

```bash
LLM_MODE=deepseek
DEEPSEEK_API_KEY=sk-xxx
DEEPSEEK_BASE_URL=https://api.deepseek.com
MODEL_NAME=deepseek-chat
```

- 配好后**重启后端**才生效；`/api/health` 返回的 `llm_mode` 可确认当前模式。
- 未配置或删掉 `.env` 时自动退回 `LLM_MODE=mock`；选品 Agent 流水线、聊天编排和单元测试仍可离线运行（路由、规划、闲聊有规则/脚本兜底）。
- **当前前端的领域对话 `/api/ops/agent/chat` 需要真实模型**（`LLM_MODE=deepseek` + Key）；mock 模式下会返回“真实模型未启用”，不会伪造回答。
- 单元测试固定跑 mock（[conftest.py](backend/conftest.py) 在导入配置前钉死 `LLM_MODE`），不会真调 API；要用真实模型跑测试加 `TEST_LLM_MODE=deepseek`。
- ⚠️ **交付前请删除 `backend/.env` 或还原为 `.env.example`**，里面是明文 API Key。

### 数据接入：粘贴 / 文件 / 数据库

后端三条通道都输出统一的 `MaterialDigest`，Agent 与 6 个 Skill 无需感知来源差异：

| 通道 | 触发方式 | 解析方式 |
| --- | --- | --- |
| 粘贴正文 | `/api/run` 传入 `raw_text` | `source=inline`：**LLM 抽取**成结构化记录，能处理竞品卡 + CSV + 群聊噪声混排 |
| 文件资料 | 勾选 `backend/app/data/samples` 中的资料，或上传 `.txt/.md/.csv` | `source=file`：规则解析，脏行隔离到 `dirty_rows` |
| 数据库 | `parse_materials(source=database)` + 白名单数据集 | 只读库查询 |

**粘贴与文件互斥**：同一请求同时传文件和 `raw_text` 时，两条通道会重复统计同一批 SKU；旧前端曾通过置灰输入框提醒，后端 `loop.py` 始终兜底丢弃 `raw_text` 并写进 `source_warnings`。

上传文件会落到 `backend/app/data/samples/`，**同名上传返回 409**，不会覆盖内置样本。

```bash
# 演示库默认在后端启动时自动播种；也可手动重建
cd backend
python -m app.scripts.seed_demo_db

# 接真实只读库：在 backend/.env 配置
DATABASE_URL=sqlite:///E:/data/selection.db
DB_READ_ONLY=true
DB_ROW_LIMIT=5000
```

数据库接入只按白名单数据集读取（价格表、供应商报价、退货、评论、竞品卡、趋势），**不执行任意 SQL**。生产环境可将 `DatabaseSource` 替换为只读副本 / 数据中台视图适配器，表名与字段契约不变。

---

## 三、演示路径（3 分钟）

当前前端是统一对话工作台，运行配置位于 [README.md](../README.md)；它通过 `/api/ops/*` 使用工作区，并通过 `/api/run` 运行选品流水线：

1. **运营工作区**：上传合成 TXT/MD/CSV 生成材料候选，编辑名称/来源/状态，确认清单，选择淘宝或京东后查看准备摘要，并把检查项加入共享任务；
2. **客服样本**：导入 CSV，在预览中映射文本列和可选 ID 列，浏览器端做常见敏感信息脱敏；保存后运行关键词主题归因，查看主题、证据并加入任务；
3. **领域对话**：选择选品分析、商品上新、客服问题归因或通用运营问答，结合当前资料向 `/api/ops/agent/chat` 提问；
4. **运行记录**：每次对话或主题归因完成后写入本机工作区，页面显示最近记录；
5. **选品 Agent 流水线**：`POST /api/run` 与 `POST /api/analyze` 提供完整确定性链路、SSE trace、报告下载和会话回放；当前前端接入 `/api/run`。
6. **上新工作流**：`POST /api/ops/listing/workflow` 串联 Listing Planner、Content Creator、Compliance Reviewer，返回检查清单、任务草案、内容草案、合规预审和步骤 trace；结果保存在 `runs/listing/`，可用 `GET /api/ops/listing/workflows/{id}` 回放。

> 当前前端已通过统一工作台的“结果 / 证据 / 运行”标签接入选品流水线，并接入上新工作流；旧版独立三栏结果/开发者面板未恢复。

## 四、质量门禁（每次提交前跑）

```bash
cd backend
python -m pytest tests -q          # 224 个单元/集成测试（固定 mock 模式，不调真实 API）
python -m tests.eval.run_eval      # 18 条迷你评测集，输出 runs/eval/eval_report.json
python -m app.scripts.export_handoff --run-json runs/<session>.json --out runs/handoff
```

前端：

```bash
cd ../../selection-agent-frontend
npx tsc -b --force   # 类型检查
npm run build        # vite 打包
```

---

## 五、目录结构

```
demo/
├── selection-agent-backend/
│   ├── backend/
│   │   ├── app/
│   │   │   ├── scenario.json     # 声明式业务场景（资料类型 / 技能 / 财务假设 / 待办模板）
│   │   │   ├── router.py         # 入口四路由：Retrieval / Tool / Hybrid / Chitchat（LLM 判定 + 规则兜底）
│   │   │   ├── main.py           # FastAPI：选品流水线、SSE、报告下载
│   │   │   ├── ops.py            # /api/ops/* 本机运营工作区与领域对话
│   │   │   ├── agent/            # 手写 ReAct 循环（state/registry/loop/prompts）
│   │   │   ├── chat/             # 聊天编排：LLM 理解层 + 表达层 + thread 记忆
│   │   │   ├── llm/              # Mock + DeepSeek 双后端，统一协议
│   │   │   ├── datasource/       # 文件 / 只读数据库接入层，统一 MaterialDigest
│   │   │   ├── skills/           # 6 个自定义 Skill（可独立单测）
│   │   │   ├── rules/            # 选品风险规则（阈值 / 等级 / 责任人可调）
│   │   │   ├── data/
│   │   │   │   ├── samples/      # 竞品卡 / 评论 / 价格 / 报价 / 退货 / 趋势 + 脏样本
│   │   │   │   ├── selection_demo.db  # 自动播种的 SQLite 演示库
│   │   │   │   └── knowledge/    # 选品 SOP、类目趋势、竞品情报
│   │   │   ├── scripts/          # 演示库播种、RPA 交接导出
│   │   │   ├── report_export.py  # Markdown / PDF 报告与执行 trace 导出
│   │   │   └── schemas.py        # 全项目数据契约
│   │   ├── tests/                # pytest + 迷你评测集
│   │   ├── runs/                 # 会话 state JSON / 运营工作区（忽略进 Git）
│   │   └── .env                  # 模型配置（交付前删除）
│   └── README.md
├── selection-agent-frontend/         # 前端：React18 + TS + Vite + AntD 统一对话工作台
│   ├── src/
│   │   ├── App.tsx               # 领域对话、历史会话、运营工作区
│   │   ├── main.tsx              # 入口与 AntD 主题
│   │   ├── styles.css
│   │   └── tokens.css
│   └── package.json
├── docs/
│   ├── PORTFOLIO_DEMO.md
│   ├── LOCAL_SECURITY_REVIEW.md
│   └── CLEANUP_ALIGNMENT_REPORT.md
└── README.md
```

> 前端是独立目录 `selection-agent-frontend`，与 `selection-agent-backend` 平级（不是它的子目录），启动时注意路径。

## 六、六个 Skill 一览

| Skill | 职责 | 关键输出 |
| --- | --- | --- |
| `parse_materials` | 解析六类零散资料：粘贴正文（LLM 抽取）/ 文件（规则解析）/ 数据库数据集，隔离脏数据 | 结构化记录、缺失列、脏数据行、来源、置信度 |
| `extract_product_info` | Skill 1 信息提取 | SKU 画像、竞品商品卡、卖点、差评词、退货原因、竞品价格带、数据缺口 |
| `finance_calc` | Skill 3 财务测算 | 毛利率、净利率、单件净利、月 ROI、盈亏平衡、回本周期、库存周转、财务结论 |
| `assess_risk` | Skill 2 风险识别 | 五类风险 finding（等级 / 证据 / 责任人 / 待办标题） |
| `search_knowledge` | RAG 循证检索 | 选品 SOP / 趋势 / 竞品情报片段 + 口语化查询扩展 |
| `build_report` | 报告与待办 | 五段式报告、六类待办、待补充清单、数据缺口 |

---

## 七、LLM 在哪些地方思考

项目里有 7 处模型调用，全部走 `app/llm/` 的统一协议（httpx 直调 OpenAI 兼容接口，**没有引入 langchain / openai sdk**）：

| 位置 | LLM 做什么 | 失败时 |
| --- | --- | --- |
| `agent/loop.py` 主循环 | ReAct 规划：每轮自己决定调哪个 Skill、传什么参数；读工具报错自行改参重试；最后自己写最终答复 | Mock 规划器脚本化兜底 |
| `router.py` 入口路由 | 判定 retrieval / tool / hybrid / chitchat，闲聊回复由模型生成 | 正则规则兜底 |
| `skills/parse_materials.py`（`source=inline`） | 把混排的粘贴正文抽取成 `MaterialDigest`（竞品卡 + CSV + 群聊噪声） | 返回 `dependency_missing`，不阻断 |
| `ops.py` → `agent_chat` | 运营工作区领域对话，只依据用户提供的资料回答 | 明确要求真实模型，未配置时返回错误 |
| `listing.py` → `_llm_content` | 基于选品事实生成上新标题、卖点、属性、主图/详情 brief 与待核验 claims | Mock/未配置/调用失败时使用规则草案 |

**LLM 不碰数字**：财务测算、风险判定、待办生成全部由 `finance_calc` / `assess_risk` / `build_report` 的代码与 `scenario.json` 配置完成，模型只负责「听懂」和「说清」。所以评测可以断言具体数值，面试追问能逐条溯源。

未配置模型（`LLM_MODE=mock`）时，选品 Agent 流水线与聊天编排走 Mock 兜底，上新 Content Creator 使用规则草案；运营工作区领域对话会明确返回模型未启用。

---

## 八、容错与边界

- **Pydantic 校验**：所有 Skill 入参先校验，失败返回 `validation_error` 并回灌模型修正；
- **JSON 解析失败**：DeepSeek 工具参数非法时标记 `invalid_arguments`，由下一轮模型自行修复；
- **连续失败降级**：连续 3 次工具失败 → 生成兜底报告 + 「转人工复核」P0 待办；
- **步数熔断**：超过 18 步仍未收尾 → `degraded` 兜底；
- **AI 边界**：待办 `mode=auto / assist / review`，合规检测、调价等必须人工复核。

---

## 九、文档索引

| 文档 | 给谁看 | 讲什么 |
| --- | --- | --- |
| [docs/design.md](docs/design.md) | 面试官/技术评审 | 业务场景、需求拆解、选型取舍、AI 介入边界 |
| [docs/agent-flow.md](docs/agent-flow.md) | 面试官/开发者 | 运行时循环、state 结构、自主规划顺序、LangGraph 映射 |
| [docs/skills.md](docs/skills.md) | 开发者 | 6 个 Skill 入参/出参、容错矩阵、规则阈值 |
| [docs/extension.md](docs/extension.md) | 业务方 | 对接真实系统、配置化、多 Agent、可观测演进 |
| [docs/user_manual.md](docs/user_manual.md) | 商品/运营（非技术） | 怎么上传资料、怎么看报告、怎么追问 |
| [docs/deployment.md](docs/deployment.md) | 运维/IT | 内网 / NAS 离线部署、无公网模型 |
| [docs/recording-script.md](docs/recording-script.md) | 自己 | 逐分钟演示脚本 |



---

## 十、统一工作流、审批与上线复盘

## 五个单 Agent

- **客服问题归因**：`POST /api/ops/voice/analyze` 保留关键词主题与原始证据，可接 DeepSeek 生成执行摘要；每次分析写入 `voice_analysis` 工作流、步骤、事件和证据。
- **上线复盘**：`POST /api/workflows/review` 生成复盘摘要、发现和规则建议；建议必须走人工审批。
- **竞品监控**：`POST /api/ops/competitor/analyze`、`GET /api/ops/competitor/overview`；`competitor_monitor` 定时 job 保留快照历史，输出价格带、竞争位置、告警和提醒。
- **自动化任务**：`POST /api/ops/automation/run`、`GET /api/ops/automation/overview`；`automation_cycle` 定时检查选品确认、审批待办、上新资料缺口、催办和竞品变化。
- **通用运营问答**：现有通用对话复用角色、行业包和知识检索工具，进入 Agent 中心（运营/上新保留岗位直达）。
- **Agent 中心**：`GET /api/agents/overview` 汇总五个 Agent 的权限可用性、最近运行、指标和调度状态。

当前统一工作流与工作区存储在平台库 `backend/runs/platform.sqlite3`（可由 `PLATFORM_DATABASE_URL` 切换 PostgreSQL）；旧 `workflows.sqlite3` 通过 `python -m app.legacy_migration` 复制。

### 数据表

| 表 | 作用 |
| --- | --- |
| `workflows` | 工作流类型、状态、SKU、渠道、上下文、结果与用量 |
| `workflow_steps` | 每个 Agent 步骤的状态、耗时、摘要、来源与 usage |
| `workflow_events` | 实时 handoff / 步骤事件，用于回放 |
| `artifacts` | 类型化产物（SelectionReport、ListingPlan、ContentDraft、ComplianceReview 等）及版本 |
| `evidence` | 风险证据、材料来源、合规问题等 |
| `approvals` | 待审批项、审批人、审批 diff、备注和决策 |
| `products` / `materials` / `tasks` / `agent_runs` / `feedback` | 经营工作区关系型数据；共享 Product 关联材料、任务和 AgentRun |
| `competitor_snapshots` | 外部竞品 feed 同步的快照 |

### API

| 接口 | 用途 |
| --- | --- |
| `GET /api/workflows` | 工作流列表，可按 type 过滤 |
| `GET /api/workflows/{id}` | 工作流详情、步骤、事件、产物、证据、审批 |
| `GET /api/workflows/approvals?status=pending` | 待审批队列 |
| `POST /api/workflows/approvals/{id}/decision` | 通过/拒绝审批并推进工作流状态 |
| `POST /api/workflows/selection/{session_id}/import` | 把选品会话导入为待审批工作流 |
| `POST /api/workflows/listing/run` | 上新工作流 SSE，实时输出 handoff 事件 |
| `POST /api/workflows/review` | 上线复盘 Agent |
| `POST /api/workflows/{id}/pause` | 暂停工作流 |
| `POST /api/workflows/{id}/resume` | 恢复工作流 |
| `POST /api/workflows/{id}/takeover` | 人工接管 |
| `POST /api/workflows/approvals/batch` | 批量审批 |
| `GET /api/ops/listing/rules?pack_id=beauty` | 行业包规则版本/来源/官方校验状态 |
| `GET /api/industry/packs` | 行业包列表 |
| `GET /api/scenario?pack_id=beauty` | 行业包选品场景 |
| `GET /api/samples?pack_id=beauty` | 行业包样例列表 |
| `POST /api/ops/market/compare` | 两组官方导出 CSV 市场对比 |
| `GET /api/ops/market/template.csv` | 市场对比 CSV 模板 |
| `GET /api/integrations/status` | 外部连接器状态 |
| `POST /api/integrations/publish/{workflow_id}` | 发布门禁与外部网关提交 |
| `POST /api/integrations/customer/sync` | 外部客服样本 feed |
| `POST /api/integrations/competitor/sync` | 外部竞品 feed |
| `GET /api/integrations/competitor` | 竞品快照 |

### 状态与回退原则

- 工作流状态：`running → pending_approval → approved / rejected`。
- 选品审批只确认选品结论，不自动进入发布；上新审批项包含计划、内容和合规预审；复盘审批项包含规则修正建议。
- 审批只改变工作流状态和记录，不会自动发布、不会自动改写规则文件。
- 内容 Creator 优先真实模型；真实调用失败或 Mock 模式返回规则草案，并在 Step 的 `source` 中明确标记。
- 成本按 `LLM_INPUT_PRICE_PER_MILLION` / `LLM_OUTPUT_PRICE_PER_MILLION` 估算；未配置费率时界面显示“未配置费率”，不伪造金额。
- 渠道规则默认不是官方规范；发布接口要求规则包 `source.official=true`，否则返回 `rules_not_verified`。
- 外部连接器默认关闭；`INTEGRATION_TOKEN` 不返回给前端，客户 feed 入库前做邮箱/手机号/证件号/订单号基础模式脱敏。


---

## 十一、市场对比（官方导出 CSV）

入口：`市场对比` 页面。

- `GET /api/ops/market/template.csv` 返回 CSV 模板和示例行。
- 前端读取 UTF-8/GBK CSV，发送 `headers + rows` 到 `POST /api/ops/market/compare`。
- 后端自动识别商品标题、价格、销量/交易指数、评分、评价数、评价内容、店铺、链接、退货率等列。
- `Market Data Normalizer` 做数值归一化、指标计算和评价主题计数；`Market Analyst` 优先真实模型写结论，Mock/失败时使用规则摘要。
- 结果写入统一工作流存储（类型 `market_comparison`），创建审批项，并可在“查看工作流”中回放。
- 详细字段、示例和边界见 [docs/MARKET_CSV_IMPORT.md](../docs/MARKET_CSV_IMPORT.md)。


---

## 十二、多行业包

行业包位于 `backend/app/industry_packs/<id>/`：

- `apparel`：服装，引用现有场景/规则/样例/知识库；
- `beauty`：美妆个护；
- `electronics`：3C 数码；
- `generic`：通用消费品。

行业包控制：

- 选品：场景、财务假设、风险规则、内置样例、RAG 知识库、系统提示词标签；
- 市场对比：评价主题和 CSV 模板；
- 上新：渠道检查清单、内容要求、禁用词、兜底内容标签；
- 复盘：评分/退货率/销量阈值；
- 工作流：`AgentState.pack_id`、审批和工作流上下文保存 `pack_id`。

工作台左上角选择行业包；切换时会清空当前选品/上新/市场展示和材料上下文。旧 `/api/chat/stream` 入口已移除；当前主工作台统一使用 `/api/ops/agent/chat` 与 `/api/run`。

新增行业只需复制 `generic` 包并修改配置/样例/知识库，不改 Agent 主循环和审批存储。详见 [docs/INDUSTRY_PACKS.md](../docs/INDUSTRY_PACKS.md)。


---

## 十三、角色登录、交接与管理

- `POST /api/auth/login` / `POST /api/auth/logout` / `GET /api/auth/me`
- 本地演示账号：`operator/operator123`、`operator2/operator123`、`listing/listing123`、`listing2/listing123`、`manager/manager123`、`admin/admin123`
- `AUTH_DISABLED=1` 仅用于自动化测试；生产环境必须接入 SSO/OIDC 并替换 `AUTH_SECRET`
- 动作权限在后端校验，前端隐藏入口不是安全边界
- 选品审批通过后自动生成 `handoffs` 任务；上新岗接手才可进入 Listing 工作流
- `/api/management/overview`、`/api/management/agent/chat`、`/api/management/reminders`、`/api/management/team`、`/api/management/handoffs/{id}/reassign`、`/api/management/escalate` 供主决策使用
- 具体产品边界见 [PRODUCT_OUTLINE.md](../docs/PRODUCT_OUTLINE.md)


---

## 十四、SLA 自动升级与管理 Agent 动作

- 后台任务按 `ESCALATION_INTERVAL_MINUTES` 巡检每个组织，生成幂等催办；阈值是 `APPROVAL_SLA_HOURS` / `HANDOFF_SLA_HOURS` / `REMINDER_SLA_HOURS`。
- 自动升级只创建提醒，不自动审批、不自动改派、不自动发布。
- 管理 Agent 支持明确指令：
  - `催办待审批` / `催办上新` / `催办 <账号或姓名>`
  - `改派 <交接ID或SKU> 给 <账号>`
  - `提升 <交接ID或SKU> 优先级`
  - `运行升级检查`
- 指令由后端确定性解析并在权限校验后执行；模型正常对话不直接执行高风险操作。

## 十五、生产 SSO/OIDC 与组织隔离

- `AUTH_MODE=proxy`：由 oauth2-proxy / Keycloak / Azure App Proxy 等 OIDC/SSO 网关注入身份；本地登录和演示账号关闭。
- `AUTH_PROXY_SECRET` 必须与网关注入的 `X-Ops-Proxy-Secret` 一致，缺失则失败关闭。
- `X-Auth-Request-User`、`X-Ops-Role`、`X-Ops-Org`、`X-Ops-Team` 由受信任网关注入。
- `ENVIRONMENT=production` 时 `AUTH_DISABLED=1`、演示账号、缺少代理密钥或默认 `AUTH_SECRET` 会阻止启动。
- 工作流、审批、交接、催办和报告按当前组织过滤；跨组织直接访问 ID 也会被拒绝。
- `AUTH_TEAM_JSON` 可提供生产人员目录，用于管理改派。


---

## 十六、上下文 Copilot

- `/api/ops/agent/chat` 接收 `history`、`thread_id`、`context`（角色、行业包、选品结果、材料、任务、交接、上新摘要）。
- **真实 Tool Calling**：模型通过 `tool_calls` 调用 `get_selection_facts`、`search_knowledge`、`propose_ui_action`；后端真实执行前三者中的只读工具，把 Tool 消息回灌模型，再生成最终回答。`propose_ui_action` 只产出按钮动作，不直接执行写操作。
- 当 `context.selection.session_id` 存在时，后端读取该会话的抽取和财务数据，保证追问能引用真实成本/售价/库存。
- 回答输出 Markdown；前端用本地轻量渲染器展示标题、列表、引用和表格，并在回复上方展示工具调用轨迹。
- **服务端会话记忆**：`copilot_memory` 按 user_id + org_id 持久化 thread 和消息；后续请求优先使用服务端历史，而不是只依赖浏览器 localStorage。`GET /api/ops/copilot/threads/{thread_id}` 可恢复对话。
- 动作：`run_selection`、`recalc_selection`、`add_selection_todos`、`confirm_selection`、`open_result`、`open_workspace`、`run_listing`。动作由前端点击（明确的运行指令可自动触发）后复用现有 `/api/run`、工作区任务和选品确认链路；审批、发布仍由人工完成。
- 前端按需加载：工作台 App、管理总览的 SLA / 审批 / 交接卡片、工作流表、图表和 Markdown 分别拆 chunk。
- 相关测试：[test_ops_chat.py](../backend/tests/test_ops_chat.py)；前端回归使用 TypeScript、生产构建和实机截图。

---

## 十七、平台库、异步任务、审计与评测

- 平台库：`app/platform_db.py`（SQLAlchemy）管理工作流/审批/交接/工作区/AgentRun 和 `audit_logs`、`background_jobs`、`scheduler_leases`、`copilot_threads`、`copilot_messages`、`eval_runs`；默认 `runs/platform.sqlite3`，`PLATFORM_DATABASE_URL=postgresql+psycopg://...` 切换 PostgreSQL。
- 迁移：`python -m alembic upgrade head`；CI 的 `postgres` job 使用 PostgreSQL 16 验证同一迁移并执行工作流/审批/工作区 CRUD。
- 队列：`app/jobs.py` 支持 dedupe key、claim、完成、失败重试和退避；`GET /api/jobs` 查看组织任务。
- 独立 SLA：设置 `SLA_SCHEDULER_MODE=external` 后，由 `python -m app.scheduler` 入队，`python -m app.worker` 消费 `sla_escalation` 任务；`scheduler_leases` 防多实例重复调度。
- 可观测性：`X-Request-ID`、JSON 日志、`OTEL_ENABLED=1` 时 OpenTelemetry FastAPI 追踪。
- 审计：登录、Copilot、审批、确认、交接、催办、SLA、工作流控制写入 `audit_logs`；`GET /api/audit/logs` 按组织隔离，前端“审计日志”页独立懒加载。
- 评测：`app/copilot_eval.py` + `evals/copilot_cases.json` + `evals/fixtures/`；`python -m app.copilot_eval --mode mock|live`；`POST /api/jobs/copilot-eval` 可异步触发，`GET /api/jobs/copilot-eval/latest` 读取最新报告。
- 本轮 live 评测 10/10：工具选择 1.0、动作准确率 1.0、错误动作率 0.0、groundedness 1.0、平均延迟约 5.1s；未配置 LLM 单价时成本记 0。
- 工作流、审批、交接、工作区、AgentRun 也已迁入平台库；旧 `workflows.sqlite3` 用 `python -m app.legacy_migration` 幂等复制到平台库。
