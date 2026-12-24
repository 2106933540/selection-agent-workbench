# 浏览器级前端回归

使用 Playwright（Python）对真实浏览器运行，当前 29 个回归场景覆盖：

- 登录页的六类演示岗位与主题切换持久化
- 运营岗位进入受限工作台
- 管理总览的 SLA / 审批 / 交接卡片及视图切换
- 审计日志页面与后端审计查询
- Copilot 工具调用轨迹、Markdown 回答和动作按钮
- 服务端 Copilot 会话列表、重命名/删除接口与历史消息恢复
- Agent 中心五个单 Agent 入口
- 竞品监控价格带与变化告警
- 自动化任务运行与不自动发布边界
- 客服归因 LLM 摘要与证据
- 连接器页替代旧“更多”重复入口
- 统一 AppShell 与 AI 首页无重复侧栏
- “我的工作”默认落地、Case 详情抽屉与确认选品动作
- Case 内审批：diff、批准并刷新下一岗位、驳回原因必填并刷新审批记录
- Case 讨论：发表评论、@成员高亮、超时升级催办、通知中心提及直达对应 Case
- 策略配置（管理员）与策略例外批准必须填写特批说明
- 真实 CSV 上传、字段映射、逐行错误预览、只导入有效行、发起选品并进入带数据集来源的 Case
- AI 缺失输入追问与任务中心服务端分页
- 通知中心入口与移动端导航/地标检查
- 生产构建下 App、管理卡片、审计页按需加载

## 本地运行

先启动后端和前端：

```powershell
cd selection-agent-backend/backend
python -m alembic upgrade head
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

cd selection-agent-frontend
npm run dev -- --host 127.0.0.1 --port 5179
```

安装测试依赖并运行：

```powershell
python -m pip install -r e2e/requirements.txt
$env:E2E_BASE_URL = "http://127.0.0.1:5179"
$env:E2E_CHROME = "C:/Program Files/Google/Chrome/Application/chrome.exe"
python -m pytest e2e -q
```

不设置 `E2E_CHROME` 时，Playwright 使用自己安装的 Chromium（CI 使用这种方式）。

## 生产构建验证

```powershell
cd selection-agent-frontend
npm run build
npm run preview -- --host 127.0.0.1 --port 4180

cd ..
$env:E2E_BASE_URL = "http://127.0.0.1:4180"
$env:E2E_ASSERT_CHUNKS = "1"
python -m pytest e2e -q
```

`E2E_ASSERT_CHUNKS=1` 会额外断言登录前不加载 `App-*.js`，登录后管理总览加载 `App-*`、三张管理卡片，进入审计页后加载 `AuditPage-*`。

## CI

`.github/workflows/ci.yml` 的 `browser` job 会构建前端、启动预览和后端，安装 Playwright Chromium，然后运行这一组测试。

> 浏览器测试依赖平台库：后端启动时开发环境会自动建表；生产/CI 请先执行 `python -m alembic upgrade head`。
- 管理员登录默认数据治理入口，可查看角色权限矩阵；老板不再出现 AI 助理/上线复盘/数据接入，管理业务策略

- 管理员多选审计日志、确认批量删除并刷新列表；老板只读
