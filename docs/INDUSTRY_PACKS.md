# 行业包（Industry Packs）

项目不再是单一服装场景，而是“多行业商品运营 Agent 工作台”。服装、美妆个护、3C 数码、通用消费品四个行业共用同一套工作流，通过行业包切换规则、样例、知识库、评价主题和上新检查项。

## 当前行业包

| ID | 名称 | 重点差异 | 默认商品 |
| --- | --- | --- | --- |
| `apparel` | 服装电商 | 尺码、面料、退货、版型 | 轻薄短款羽绒服 |
| `beauty` | 美妆个护 | 成分、功效、备案、肤质、合规宣称 | 玻尿酸修护精华液 |
| `electronics` | 3C 数码 | 型号、参数、兼容、认证、保修 | 主动降噪蓝牙耳机 |
| `generic` | 通用消费品 | 最小规则包，作为新增行业起点 | 便携保温杯 |

左侧栏“行业包”选择器可以切换。切换时会清空当前选品/上新/市场展示和材料上下文，历史任务和审批记录保留。

## 行业包控制什么

```text
industry_packs/<id>/
├─ pack.json                 # 名称、示例商品、市场模板、评价主题、复盘阈值、负面关键词
├─ scenario.json             # 选品场景：资料、财务假设、报告章节、待办模板
├─ rules/
│  ├─ selection_rules.json   # 毛利/库存/退货/价格战/合规定价阈值与文案
│  └─ listing_rules.json     # 渠道检查清单、内容要求、禁用词
├─ samples/                  # 选品内置样例（可上传替换）
│  ├─ 竞品商品卡.txt
│  ├─ 评论摘录.csv
│  ├─ 价格表.csv
│  ├─ 供应商报价.csv
│  ├─ 退货原因.csv
│  └─ 类目趋势笔记.md
└─ knowledge/                # 行业 RAG（SOP、趋势、竞品情报）
   ├─ selection_sop.md
   ├─ category_trends.jsonl
   └─ competitor_intel.jsonl
```

服装包为了兼容旧路径，引用 `app/scenario.json`、`app/rules/*`、`app/data/samples` 和 `app/data/knowledge`；其他行业使用 `app/industry_packs/<id>/` 下的独立文件。

## 选品链路

- `AgentState.pack_id` 记录本次会话行业包。
- `AgentRunner` 在运行期间设置 `industry.pack_context`，所有 Skill 读取当前包：
  - 场景/财务/待办：`load_scenario()`
  - 风险规则：`selection_rules_path()`
  - 样例目录：`sample_dir()`
  - RAG 知识库：`knowledge_dir()`
  - 提示词标签：`current_pack_labels()`
- 会话 JSON 会保存 `pack_id`，追问继续使用同一行业包。
- 选品报告标题包含行业名，如“美妆个护选品分析报告”。

## 市场对比

- 市场对比使用行业包的 `review_themes` 生成评价主题。
- CSV 模板来自包的 `market_template`。
- 结果保存 `pack_id`，进入统一工作流和审批。

## 商品上新

- Listing Planner 使用行业包的渠道检查项、内容要求和禁用词。
- Content Creator 的兜底文案使用包的规格/合规标签。
- 合规预审使用行业包禁用词和必填字段。
- 结果和统一工作流上下文保存 `pack_id`。

## 上线复盘

- 复盘阈值来自包的 `review`：评分下限、退货率差、销量高低阈值。
- 复盘结果保存来源行业包。

## API

| 接口 | 用途 |
| --- | --- |
| `GET /api/industry/packs` | 行业包列表 |
| `GET /api/scenario?pack_id=beauty` | 行业包选品场景 |
| `GET /api/samples?pack_id=beauty` | 行业包样例列表 |
| `POST /api/upload?pack_id=beauty` | 上传到行业包样例目录 |
| `POST /api/run` | 请求体带 `pack_id` |
| `POST /api/ops/listing/workflow` | 请求体带 `pack_id` |
| `POST /api/workflows/listing/run` | 请求体带 `pack_id` |
| `POST /api/ops/market/compare` | 请求体带 `pack_id` |
| `GET /api/ops/market/template.csv?pack_id=beauty` | 行业包市场 CSV 模板 |

## 新增行业包

复制 `app/industry_packs/generic/`，修改：

1. `pack.json` 的 id、名称、示例商品、标签、评价主题和复盘阈值；
2. `scenario.json` 的定位、待办模板和财务假设；
3. `rules/selection_rules.json` 的风险阈值和待办话术；
4. `rules/listing_rules.json` 的检查项、内容要求、禁用词；
5. `samples/` 的六个选品样例；
6. `knowledge/` 的 SOP、趋势、竞品情报。

不需要改 Agent 主循环、工作流存储、审批、证据或市场对比计算代码。

## 边界

- 所有行业规则仍是演示/合成规则，不等于平台官方规范；可通过规则包与环境变量继续校准。
- 美妆/3C 未覆盖全部法规、认证和平台类目细则。
- 通用包是最小示例，不代表完整行业知识。
- 旧 `/api/chat/stream` 仍保留服装知识与历史测试；当前工作台选品使用 `/api/run` 的行业包链路。
