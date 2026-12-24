# 数据接入五项深化 QA 记录

- 日期：2026-12-24
- 代码基线：`2343f15 feat: deepen dataset onboarding with kinds versions lineage and pack rules`
- 环境：本机后端、SQLite 演示库、Playwright + Chrome（预览 4180）
- 数据：`docs/samples/winter_products_upload.csv` 与测试内合成 CSV（不包含真实平台导出）

## 结果

| 范围 | 结果 |
|---|---:|
| 后端全量 pytest | 224 passed |
| 浏览器全量回归 | 29 passed |
| 数据集专项测试 `tests/test_datasets.py` | 10 passed |
| Alembic head | `f1b2c3d4e5f6` |
| TypeScript / Vite build | 通过 |

## 实际覆盖的场景

1. **服装行业包**：缺少类目/平台/供应商/交期时不允许导入；补齐字段后 4 行有效、1 行错误被隔离（质量 80%）。
2. **美妆行业包**：仅缺合规报告时得到 `missing_required`，补合规报告后通过。
3. **3C 行业包**：缺合规报告与起订量时均被列为必填缺失；补齐后通过。
4. **通用包**：不追加行业必填字段。
5. **独立评价/退货类型**：评价字段映射、有效行导入、生成 `评论摘录.csv`，真实调用客服归因任务；退货原因生成聚合的 `退货原因.csv`。
6. **多数据集组合**：商品主数据 + 商品评价 +（测试中的）退货原因进入同一个 selection session，Case 的 `dataset_ids`、`datasets`、文件集合均包含所有来源。
7. **版本重导不可变性**：v1 启动 Case 后重导 v2；v1 文件字节未变、旧 Case `dataset_ids` 仍指向 v1，v1 引用历史仍包含旧 Case，v2 不包含旧 Case。
8. **数据血缘**：毛利率来源显示原始行号、售价、成本与计算毛利率；从真实样例 `winter_products_upload.csv` 的 WF-2601 可追溯 4 个来源行。
9. **网页链路**：真实浏览器完成 CSV 选择、字段映射、错误预览、有效行导入、组合选品弹层、进入 Case 并显示数据集来源。
10. **既有能力**：审批、策略、评论/@成员、催办、任务中心、AI 助理回归继续通过。

## 已知边界（非本次测试失败）

- 血缘当前覆盖毛利率 / 售价 / 成本；风险总数等报告文本结论还没逐条映射到单一原始行。
- 选择组合要求至少一个商品主数据；评价/退货原因作为补充资料，不能单独构成选品 Case（可单独发起客服归因）。
- UI 自动化重点覆盖上传 → 组合选品 → Case 来源；版本重导、反馈归因、血缘的细节主要由后端 API 测试和页面截图验证。
- 没有使用真实企业数据或真实平台导出，只用合成 CSV；真实外部数据仍需业务方做口径验收。

## 复跑命令

```powershell
cd selection-agent-backend/backend
python -m pytest -q

cd E:\demo
$env:E2E_BASE_URL="http://127.0.0.1:4180"
python -m pytest e2e -q
```
