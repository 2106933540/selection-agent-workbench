# GitHub 发布清单

## 发布前已完成（代码侧）

- [x] LICENSE（MIT）、SECURITY.md、演示与边界文档
- [x] 无真实 API Key / 私钥 / 本地数据库 / 运行目录被 Git 跟踪
- [x] 后端、PostgreSQL 迁移、前端构建、浏览器回归的 GitHub Actions 工作流
- [x] 224 个后端测试、28 个浏览器回归通过
- [x] Demo 说明：DEMO_GUIDE.md、PORTFOLIO_DEMO.md、截图

## 本机尚未执行的一步（需要 GitHub 仓库）

当前工作目录没有配置 Git remote，也还没有 GitHub 仓库地址，所以不能代你实际创建或推送仓库。

```powershell
cd E:\demo
git remote add origin https://github.com/<你的账号>/<仓库名>.git
git branch -M main
git push -u origin main
```

如果本地只有 `master` 分支，上面 `git branch -M main` 会将其改名为 `main`；CI 同时监听 `master` 和 `main`。

推送后：

1. 在 GitHub 仓库的 Actions 页面确认 `backend`、`postgres`、`frontend`、`browser` 四个 job 全绿。
2. 在仓库 About 填：
   - Description：`AI product operations workbench: RBAC, human approvals, governed CSV datasets and traceable agent decisions`
   - Topics：`ai-agents`, `fastapi`, `react`, `typescript`, `rbac`, `data-governance`, `human-in-the-loop`, `playwright`
3. 用 GitHub 的 release 功能创建 `v0.1.0`，说明这是 portfolio MVP，不是生产 SaaS。
4. 在 README 顶部加 Actions 徽章（把 `<owner>/<repo>` 替换成你的仓库）：

```markdown
![CI](https://github.com/<owner>/<repo>/actions/workflows/ci.yml/badge.svg)
```

## 推荐演示方式

- 面试/showcase 先播 4 分钟脚本：`docs/DEMO_GUIDE.md`
- 本地运行后端 8000 + 前端预览 4180（当前工作机已启动）
- 不从 `.env`、`runs/`、真实公司数据或真实账号开始演示
- 若使用真实模型，提前点名 `LLM_MODE=deepseek` 只证明链路；
  模型效果仍需用真实业务样本和评测报告说明

## 不应推送到 GitHub 的文件

`.env`、`*.sqlite`、`runs/`、日志、上传的原始业务文件、真实模型 API Key。  
仓库的 `.gitignore` 已覆盖这些运行期文件；本次提交前检查也确认没有已跟踪的本地运行库。
