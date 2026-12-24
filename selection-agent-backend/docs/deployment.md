# 内网 / NAS 部署

## 1. 环境要求

- Python 3.11+（无需 GPU、无需公网）
- Node 18+（仅构建前端；构建产物为静态文件）
- 默认 `LLM_MODE=mock`；选品 Agent 流水线和测试可完全离线运行
- 当前前端领域对话 `/api/ops/agent/chat` 需要 `LLM_MODE=deepseek` 且能访问 DeepSeek API（或内网 OpenAI 兼容网关）

## 2. 后端

```bash
cd backend
python -m pip install -r requirements.txt
copy .env.example .env        # Windows
# 不填 DEEPSEEK_API_KEY 时 LLM_MODE=mock；选品流水线可离线运行，领域对话需改为 deepseek
python -m uvicorn app.main:app --host 0.0.0.0 --port 8000
```

> ⚠️ 源码包里若带了已填好 Key 的 `.env`，**部署前请删除或还原为 `.env.example`**，否则等于把 API Key 一起交付，还会持续产生费用。

### 环境变量

| 变量 | 默认 | 说明 |
| --- | --- | --- |
| `LLM_MODE` | `mock` | `mock` / `deepseek` |
| `DEEPSEEK_API_KEY` | 空 | DeepSeek Key |
| `DEEPSEEK_BASE_URL` | `https://api.deepseek.com` | 可替换内网网关 |
| `MODEL_NAME` | `deepseek-chat` | 模型名 |
| `REFERENCE_NOW` | `2026-12-14 18:00:00` | 演示时钟，保证可复现 |
| `MAX_AGENT_STEPS` | `18` | 规划步数熔断 |
| `MAX_CONSECUTIVE_FAILURES` | `3` | 连续失败转人工阈值 |
| `DATABASE_URL` | `sqlite:///.../data/selection_demo.db` | 只读数据库连接串 |
| `DB_READ_ONLY` | `true` | SQLite 以只读 URI 打开 |
| `DB_ROW_LIMIT` | `5000` | 单数据集单次读取上限 |
| `UPLOAD_MAX_MB` | `10` | 上传文件大小上限 |

### 数据库接入

默认使用内置 SQLite 演示库，后端启动时自动播种，也可手动重建：

```bash
python -m app.scripts.seed_demo_db
```

接生产只读库时，把 `DATABASE_URL` 指向只读副本或数据中台视图。Agent 只按白名单数据集读取，不执行任意 SQL：

| 数据集 | 表/视图 | 关键字段 |
| --- | --- | --- |
| `price_list` | `product_price` | sku / product_name / list_price / promo_price |
| `supplier_quote` | `supplier_quote` | sku / cost_price / moq / lead_time_days / compliance_report |
| `return_reason` | `return_reason` | sku / sales_count / return_count / main_reasons |
| `review` | `review_snippet` | review_id / sku / rating / content |
| `competitor_card` | `competitor_card` | competitor_sku / category / price / selling_points |
| `trend_note` | `trend_note` | title / category / text / tags |

当前内置适配器为 SQLite；MySQL / PostgreSQL 可复用同一数据契约，替换 `app/datasource/database.py` 的连接与查询实现即可。

## 3. 前端

前端是独立目录 `selection-agent-frontend`，与 `selection-agent-backend` 平级：

```bash
cd ../../selection-agent-frontend
npm install
npm run build      # 产出 dist/
```

用 Nginx / IIS 托管 `dist/`，并把 `/api` 反代到 `127.0.0.1:8000`。示例 Nginx：

```nginx
server {
    listen 80;
    server_name selection.internal;

    root /opt/selection-agent/dist;
    index index.html;

    location / {
        try_files $uri $uri/ /index.html;
    }

    location /api/ {
        proxy_pass http://127.0.0.1:8000;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_buffering off;          # SSE 必须关闭缓冲
        proxy_read_timeout 300s;
    }
}
```

> SSE 关键点：`proxy_buffering off`，否则轨迹事件会被攒着一次性返回。

## 4. 文件与数据目录

| 目录 | 用途 | 建议 |
| --- | --- | --- |
| `backend/app/data/samples` | 待分析资料包与上传文件 | 挂 NAS 共享目录。**注意上传文件也落在这里**，同名上传返回 409，不会覆盖内置样本；生产建议只读 + 上传目录分离 |
| `backend/app/data/selection_demo.db` | 内置 SQLite 演示库 | 仅演示使用，生产改连只读副本 |
| `backend/app/data/knowledge` | 选品 SOP / 趋势 / 竞品情报 | 版本化，定期更新 |
| `backend/runs` | 会话 state、上新品工作流 JSON、评测报告、交接 CSV | 定期归档，避免无限增长 |
| `backend/runs/workflows.sqlite3` | 统一 Workflow / Steps / Events / Artifacts / Evidence / Approvals，以及 Product / Material / Task / AgentRun / Feedback 和竞品快照 | 运行数据，不提交 Git；需备份 |
| `backend/runs/eval/eval_report.json` | 最近一次评测结果 | CI 产物 |

## 5. 定时任务

- 每日：`python -m tests.eval.run_eval` 做回归；
- 每日：`python -m app.scripts.export_handoff --run-json ... --out runs/handoff` 把待办拆给采购/运营；
- Windows 计划任务或 cron 均可，脚本无 GUI 依赖。

## 6. 安全

- 上传接口限制扩展名、大小并去掉路径成分，防路径穿越；同名文件返回 409，不覆盖已有资料；
- 数据库连接默认只读，且只允许白名单数据集，不开放任意 SQL；
- **`.env` 里的 API Key 是明文**，交付源码前必须删除或还原为 `.env.example`；纳入版本管理前先加 `.gitignore`；
- 生产环境将 CORS 从 `*` 收敛到内网域名；
- 成本、供应商报价字段按角色鉴权；
- 报告导出加水印，调价 / 合规必须人工复核。

## 7. 常见问题

**页面能开但一直"分析中"**
检查反向代理是否关闭缓冲、后端 8000 是否可达。

**上传 xlsx 提示依赖缺失**
当前只内置 CSV/TXT/MD 解析；安装 pandas/openpyxl 并实现解析器后可支持。

**Mock 和 DeepSeek 结论不一致**
财务与风险是确定性计算，应一致；差异通常在选品结论的措辞。以 `artifacts.report` 为准。

**改了 `.env` 但没生效**
`.env` 只在后端**启动那一刻**读入内存，改完必须重启后端；`/api/health` 的 `llm_mode` 可确认当前模式。

**跑 pytest 时在真调 API**
不会。`conftest.py` 在导入配置前把 `LLM_MODE` 钉成 `mock`；要用真实模型跑测试显式加 `TEST_LLM_MODE=deepseek`。

