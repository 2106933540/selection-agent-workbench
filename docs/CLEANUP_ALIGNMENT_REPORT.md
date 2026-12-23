# 前后端功能对齐与无用代码清理报告

> 清理范围：`selection-agent-demo/src` 与 `selection-agent-backend/backend/app` 下的源码、测试及前端配置。
> 不包含 `node_modules`、`dist`、`__pycache__`、`.pytest_cache`、`runs`、本地 `.env`、`.trash` 等依赖、构建产物和运行数据。
> 本次清理先生成清单，再执行安全删除；所有删除项仍保留在 Git 暂存区（索引）中，可在工作区根目录用 `git restore -- <路径>` 恢复。

## 1. 当前入口与运行链路

- 前端唯一入口：`index.html` → `src/main.tsx` → `src/App.tsx`（`main.tsx` 只引入 `tokens.css`、`styles.css`）。
- 未使用路由库，页面通过 `App.tsx` 的 `view` 状态在 `home / selection / listing / voice / general` 间切换。
- 后端入口：`app/main.py`，注册 `app.chat.router`（`/api/chat/stream`）与 `app.ops.router`（`/api/ops/*`），其余 `/api/run`、`/api/samples` 等仍在 `main.py` 中。
- 当前 `App.tsx` 实际只调用 `/api/ops/*`；原选品工作台栈（`api.ts`、`types.ts`、`snapshot.ts`、`ChatPanel.tsx`、`ResultPanel.tsx`、`DevDrawer.tsx`、`Resizer.tsx`）没有从入口导入。

## 2. 前端功能—调用接口—后端实现对应关系

| 前端功能/位置 | 调用接口 | 后端实现 | 状态 |
| --- | --- | --- | --- |
| 应用启动、读取共享工作区（`App.tsx` `useEffect`） | `GET /api/ops/workspace` | `app/ops.py::get_workspace` | 已对齐 |
| 领域对话（选品/上新/客服/通用） | `POST /api/ops/agent/chat` | `app/ops.py::agent_chat` | 已接线；后端缺少 `Path` 导入，传 `file_names` 时会 `NameError` |
| 领域对话中的向量/文本上下文（listing/voice） | 同上 `raw_text` | `AgentChatRequest.raw_text`，上限 20000 字符 | 前端局部上限 60000，存在 422 风险 |
| 材料清单保存（`PUT /api/ops/materials`） | `PUT /api/ops/materials` | `app/ops.py::put_materials` | 前端调用代码存在但当前无 UI 入口（`onUpload`/`updateMaterial` 未接线） |
| 客服样本保存（`PUT /api/ops/feedback`） | `PUT /api/ops/feedback` | `app/ops.py::put_feedback` | 前端 CSV 导入无文件输入绑定，当前不可达 |
| 共享任务保存/完成（`PUT /api/ops/tasks`） | `PUT /api/ops/tasks` | `app/ops.py::put_tasks` | 前端调用代码存在，任务列表组件未渲染 |
| Agent 运行记录（`POST /api/ops/runs`） | `POST /api/ops/runs` | `app/ops.py::create_run` | 事件监听与记录代码存在，当前无可见运行记录区域 |
| 客服主题归因（`voiceResult`） | 未调用 | `POST /api/ops/voice/analyze`（`analyze_voice`） | 前端无调用；属候选废弃接口，暂保留 |
| 旧选品分析工作台（`api.ts` 等） | `/api/run`、`/api/sessions`、`/api/samples`、`/api/upload`、`/api/datasets` | `main.py` 对应端点 | 入口已不再引用；后端端点仍被测试与文档依赖 |
| 旧聊天链路（无前端入口） | `/api/chat/stream` | `app/chat/router.py` | 仅测试使用；保留 |
| 旧报告下载（无当前入口） | `/api/sessions/{id}/report.md`、`.pdf` | `main.py` | 仅旧组件/测试引用；保留 |

## 3. 识别出的对齐问题与风险

1. **旧选品前端栈已无人引用**：`index → main → App` 不导入 `api.ts / types.ts / snapshot.ts / ChatPanel / ResultPanel / DevDrawer / Resizer`；当前选品入口改走通用 `/api/ops/agent/chat`。
2. **旧选品后端仍完整保留**：`/api/run`、`/api/chat/stream` 及 Agent/Skills 被测试覆盖，按“测试依赖不删除”保留。当前没有可达前端消费者，文档仍描述旧工作台，属于文档与 UI 漂移。
3. **客服归因后端无前端调用**：`POST /api/ops/voice/analyze` 仅存在于 `app/ops.py`，前端 `voiceResult` 只有 setter，没有请求或渲染。
4. **材料/样本/任务 UI 未接线（第二轮已修复）**：`App.tsx` 中 `inputRef`、`feedbackFileRef` 未绑定到 `<input type="file">`；“添加资料”按钮点击空 ref。CSV 导入、文件上传、材料编辑、任务列表均不可达。第二轮已绑定并渲染工作区。
5. **后端调用缺陷（第二轮已修复）**：`app/ops.py::agent_chat` 使用 `Path` 但未导入；请求带 `file_names` 时会返回 500。已补齐导入并加回归测试。
6. **长度契约不一致（第二轮已修复）**：前端 listing 上下文截断到 60000，后端 `AgentChatRequest.raw_text` 限制 20000。前端已统一截断到 20000。
7. **命名显示与实际记录不一致（非阻断）**：UI 显示“商品上新推荐”，运行记录使用“商品上新”；当前 `recordRun` 已使用后端允许的值。
8. **测试基线问题（第二轮已修复）**：`backend/app/data/samples` 只有 `.trash`，缺少 `商品分析.txt` 等合成样本，导致 `test_api`、`test_recalc` 收集失败及多个用例失败；第二轮已从旧目录 Git 索引恢复合成样本。

## 4. 待删除清单

### 4.1 可安全删除

| 文件 | 判定依据 | 引用检查结果 | 影响范围 |
| --- | --- | --- | --- |
| `selection-agent-demo/src/ChatPanel.tsx` | 旧选品工作台组件，入口 App 不再导入；当前对话由 `App.tsx` 内置渲染 | 除同一旧栈 `ResultPanel/App` 外无引用；无动态 import、无配置文件引用、无测试引用 | 仅旧选品工作台 UI；当前可见页面不加载 |
| `selection-agent-demo/src/ResultPanel.tsx` | 旧选品结果面板 | 仅被旧 `App` 引用（已不存在）；无新入口 | 仅旧选品结果页 |
| `selection-agent-demo/src/DevDrawer.tsx` | 旧开发者抽屉 | 仅旧 `App` 引用 | 仅旧开发者面板 |
| `selection-agent-demo/src/Resizer.tsx` | 旧三栏拖拽条 | 仅旧 `App` 引用 | 仅旧布局 |
| `selection-agent-demo/src/api.ts` | 旧 `/api/run` 等接口封装 | 仅被旧组件引用；当前 App 使用内联 `fetch('/api/ops/*')` | 旧前端请求层 |
| `selection-agent-demo/src/snapshot.ts` | 旧 artifacts→Snapshot 映射/导出工具 | 仅被旧组件引用 | 旧结果展示 |
| `selection-agent-demo/src/types.ts` | 旧选品数据契约 | 仅被旧组件/`api.ts` 引用 | 旧结果展示 |
| `src/App.tsx` 中未使用的 `Card`、`Segmented` 导入 | TypeScript `noUnusedLocals` 明确报告未使用 | 无任何 JSX/逻辑引用 | 无（仅去掉无用导入） |

### 4.2 需人工确认（本次不删除）

| 文件/代码 | 保留原因 |
| --- | --- |
| `src/` 下其余旧选品样式（`styles.css` 中 `.layout`、`.chat`、`.panel`、`.dev-*`、`.ops-existing`、`.chat-only-layout` 等） | 第一轮因全局 CSS 需视觉回归而保留；第三轮已清除，见第 7 节 |
| `App.tsx` 中 `Material`、`TaskList`、`importFeedbackCsv`、`updateMaterial`、`runListingAnalysis`、`completeTask`、`onUpload`、CSV 模态框、`runs/tasks/confirmed/analysis/voiceResult` 等 | 第一轮时无可见入口，但与 README 宣称的材料/任务/客服导入/运行记录功能对应；第二轮已接入工作区，见第 6 节 |
| `selection-agent-backend/backend/app/ops.py::analyze_voice` 与 `POST /api/ops/voice/analyze` | 第一轮时无前端调用、无测试覆盖；第二轮已接入前端并补充 `tests/test_ops.py` |
| `main.py` 中 `/api/health`、`/api/scenario`、`/api/search`、`/api/analyze`、`/api/chat/stream` 等无当前前端调用的端点 | 测试、兼容别名或文档引用仍存在，不能按“无引用”删除 |
| `main.py` 未使用的 `AgentState` 导入、`ops.py` 缺失的 `Path` 导入 | 第二轮已修复（移除未使用导入、补齐 `Path`） |
| `selection-agent-demo/mockup/` 静态原型与截图 | 第三轮已整体删除（34 个文件），见第 7 节 |
| `package.json` 中 `react-markdown`、`remark-gfm`、`puppeteer-core` | 第三轮已从依赖声明和 lockfile 移除，见第 7 节 |
| `after-sales-agent/` 旧目录（工作区已无文件）与 `Sidebar.tsx`、`mock.ts`（工作区已无文件） | 清理前已处于工作区删除/索引暂存状态，本报告不重复处理；可继续由 Git 索引恢复 |

## 5. 第一轮：删除执行与复核

### 5.1 已执行

- 从 `selection-agent-demo/src` 删除 7 个旧选品工作台模块：`ChatPanel.tsx`、`ResultPanel.tsx`、`DevDrawer.tsx`、`Resizer.tsx`、`api.ts`、`snapshot.ts`、`types.ts`。
- 从 `selection-agent-demo/src/App.tsx` 删除未使用的 `Card`、`Segmented` 导入。
- 未修改后端源码、接口、数据模型或配置；未触碰依赖、构建产物、本地数据。

### 5.2 引用复核

- 对 `selection-agent-demo` 源码/配置再次搜索旧模块的静态导入与动态 `import()`：无匹配。
- 删除后入口链仍为 `index.html → src/main.tsx → src/App.tsx`，`App.tsx` 只引用 React、Ant Design 与自身代码；当前 `/api/ops/*` 调用链未变化。
- 7 个被删文件均仍存在于 Git 索引，`git cat-file -e :selection-agent-demo/src/<文件>` 检查全部成功；可执行：

```powershell
cd E:\demo
git restore -- selection-agent-demo/src/ChatPanel.tsx selection-agent-demo/src/ResultPanel.tsx selection-agent-demo/src/DevDrawer.tsx selection-agent-demo/src/Resizer.tsx selection-agent-demo/src/api.ts selection-agent-demo/src/snapshot.ts selection-agent-demo/src/types.ts
```

- 第一轮保留的旧 CSS、材料/任务/客服导入 UI、`voice/analyze` 端点在第二轮/第三轮已处理，见第 6、7 节。

### 5.3 验证结果

| 检查 | 清理前 | 清理后 | 说明 |
| --- | --- | --- | --- |
| 前端 TypeScript：`node node_modules/typescript/bin/tsc -b --force` | 通过 | 通过 | `tsconfig.app.json` 编译通过 |
| 前端构建：`node node_modules/vite/bin/vite.js build` | 通过 | 通过 | 产物哈希与体积未变（旧模块本就未进入打包入口）；仅有既有的 chunk > 500 kB 提示 |
| TypeScript 未引用声明检查：`tsc -p tsconfig.app.json --noEmit --noUnusedLocals` | 20 项 | 17 项 | 减少的 3 项来自旧模块；剩余 17 项均在当前 `App.tsx`，已列入 4.2 节需人工确认项 |
| 后端语法：`python -m compileall -q app` | 通过 | 通过 | 后端未修改 |
| 后端测试：`python -m pytest -q` | 收集阶段失败（缺少 `商品分析.txt` 等样本） | 同样失败 | 属既有数据/夹具问题，非本次清理引入；清理前忽略 `test_api.py`、`test_recalc.py` 的运行结果为 60 passed / 36 failed / 4 errors |

### 5.4 第一轮遗留项的处理结果

1. 旧选品后端 `/api/run`、`/api/chat/stream` 及选品 Skills 当前已由新工作台接入选品结果页；旧独立三栏面板未恢复。
2. `POST /api/ops/voice/analyze` 已在第二轮的客服样本面板接入，并新增接口测试。
3. `app/ops.py` 的 `Path` 导入已补齐；`raw_text` 前后端上限已统一为 20000 字符。
4. `App.tsx` 中材料、任务、客服导入、运行记录和主题归因已接入可见工作区；文件输入框已绑定；旧 CSS 已在第三轮清除。
5. README、后端 README、演示脚本、安全检查和用户手册已按当前前端与接口同步。

## 6. 第二轮：遗留问题修复

| 问题 | 处理 |
| --- | --- |
| 文件导入按钮点击空 ref | 绑定 `inputRef` / `feedbackFileRef` 隐藏文件输入；材料、CSV 导入、确认清单、分析材料、任务完成和运行记录均可在页面操作 |
| 材料/任务/客服/运行记录组件未渲染 | 接入 `Card`、`Material`、`TaskList`、`Segmented`，页面展示材料清单、共享任务、客服样本、主题证据和运行记录 |
| 客服归因接口无前端调用 | 面板调用 `POST /api/ops/voice/analyze`，展示主题频次与证据，并支持把主题加入任务 |
| `raw_text` 长度不一致 | 前端统一在请求前截断到 20000；输入框 `maxLength=4000` 对齐后端 `message` 上限 |
| `ops.py` 缺少 `Path` 导入 | 新增 `from pathlib import Path`，带 `file_names` 的对话请求从 500 变为正常读取/404 |
| 后端测试夹具缺失 | 从旧目录 Git 索引恢复 9 个合成样本，并从回收目录恢复 `商品分析.txt` |
| Mock 模式与测试不一致 | 拆分 `get_real_llm_client`（领域对话强制真实模型）与 `get_llm_client`（选品流水线/测试可 Mock）；`ops.agent_chat` 使用前者 |
| 后端未使用导入 | 移除 `main.py` 的 `AgentState` 导入 |
| 旧选品待办事件无来源 | 移除无事件源的 `ops-agent-run` 监听与选品待办弹窗；选品/上新/客服对话统一通过 `recordRun` 写入运行记录 |
| 文档与前端不一致 | 更新根 README、项目后端 README、`docs/PORTFOLIO_DEMO.md`、`docs/LOCAL_SECURITY_REVIEW.md`、`user_manual.md`、`recording-script.md`、`deployment.md`、`design.md` |
| 后端回归覆盖 | 新增 `tests/test_ops.py`，覆盖工作区读写、客服归因筛选、文件上下文与缺失文件 404 |

第二轮验证：

- 前端 `tsc -b --force`：通过。
- 前端 `tsc -p tsconfig.app.json --noEmit --noUnusedLocals`：0 项未引用声明。
- 前端 `vite build`：通过。
- 5179 页面无头 Chrome 冒烟截图：工作区正常渲染，材料/任务/客服/运行记录均可见；工具栏已增加换行处理。
- 5179 + 临时后端真实浏览器端到端：上传材料 → 确认清单 → 分析材料 → 加入任务 → 导入客服 CSV → 脱敏导入 → 分析主题全部成功；网络记录显示 `GET /api/ops/workspace`、`PUT /api/ops/materials`、`POST /api/ops/runs`、`PUT /api/ops/tasks`、`PUT /api/ops/feedback`、`POST /api/ops/voice/analyze` 均返回 200；测试后已恢复原工作区数据并停止临时后端。
- 后端 `python -m compileall -q app`：通过。
- 后端 `python -m pytest -q`：123 passed。
- 新增 `python -m pytest tests/test_ops.py -q`：3 passed。

仍保留的边界：选品 Agent 流水线已通过统一工作台的结果/证据/运行标签接入；旧独立三栏结果面板未恢复。

## 7. 第三轮：旧选品外围资源清理

| 内容 | 处理 |
| --- | --- |
| `selection-agent-demo/src/styles.css` 中的旧选品/旧运营面板样式 | 按当前 `App.tsx` 的 className 与状态类提取使用集合，清除 `.layout`、`.chat`、`.panel`、`.dev-*`、`.resizer`、`.ops-existing`、`.chat-only-layout`、旧结果/管理面板等规则；保留当前工作台样式与响应式规则 |
| `selection-agent-demo/mockup/` | 删除整个目录（34 个文件：6 个原型 HTML、原型样式、截图与 verify 截图），无源码、配置或测试引用 |
| `package.json` / `package-lock.json` | 移除 `react-markdown`、`remark-gfm`、`puppeteer-core`，并同步 lockfile |
| 构建与视觉复核 | 前端 CSS 产物由 42.73 kB 降至 11.24 kB；清理前后 5179 页面无头 Chrome 截图字节一致（布局未回归）；构建与类型检查通过 |
| 后端 | 本轮未改业务代码；`python -m pytest -q` 仍为 123 passed |

删除的 mockup 文件仍保留在 Git 索引中，可用 `git restore -- selection-agent-demo/mockup` 恢复。

