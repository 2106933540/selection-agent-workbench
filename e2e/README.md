# 浏览器级前端回归

使用 Playwright（Python）对真实浏览器运行，覆盖：

- 登录页的六类演示岗位与主题切换持久化
- 运营岗位进入受限工作台
- 管理总览的 SLA / 审批 / 交接卡片及视图切换
- 生产构建下 App 与三张管理卡片按需加载

## 本地运行

先启动后端和前端：

```powershell
cd selection-agent-backend/backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000

cd selection-agent-demo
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
cd selection-agent-demo
npm run build
npm run preview -- --host 127.0.0.1 --port 4180

cd ..
$env:E2E_BASE_URL = "http://127.0.0.1:4180"
$env:E2E_ASSERT_CHUNKS = "1"
python -m pytest e2e -q
```

`E2E_ASSERT_CHUNKS=1` 会额外断言登录前不加载 `App-*.js`，登录后管理总览加载 `App-*`、`ManagementSlaCard-*`、`ManagementApprovalCard-*` 和 `ManagementHandoffCard-*`。

## CI

`.github/workflows/ci.yml` 的 `browser` job 会构建前端、启动预览和后端，安装 Playwright Chromium，然后运行这一组测试。
