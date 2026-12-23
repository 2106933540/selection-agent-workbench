# 外部连接器与规则校验

当前仓库提供的是**可配置的外部连接器与发布门禁**，不是已经接入淘宝/京东官方账号的生产系统。

## 默认状态

- `PUBLISH_WEBHOOK_URL` 未配置：只生成本机发布包，返回 `manual_required`。
- `CUSTOMER_FEED_URL` 未配置：客服 feed 同步返回 `disabled`，仍可使用前端 CSV 导入。
- `COMPETITOR_FEED_URL` 未配置：竞品 feed 同步返回 `disabled`。
- 渠道规则包默认 `source.official=false`：即使审批全部通过，发布接口也会返回 `rules_not_verified`。

真实平台发布、真实客服数据与竞品监控需要：

1. 由业务方提供的平台/网关凭证或数据源地址；
2. 经人工核验、带来源和生效时间的渠道规则包；
3. 对真实消费者数据的隐私评估和访问控制。

这些属于外部接入条件，代码不会伪造官方规则或凭证。

## 环境变量

```dotenv
PUBLISH_WEBHOOK_URL=
CUSTOMER_FEED_URL=
COMPETITOR_FEED_URL=
INTEGRATION_TOKEN=
INTEGRATION_TIMEOUT_SECONDS=10
LISTING_RULES_PATH=
```

`INTEGRATION_TOKEN` 只用于本机主动调用外部 feed/网关的 Bearer token，不会返回给前端，也不会写入工作流结果。

## 发布门禁

`POST /api/integrations/publish/{workflow_id}` 依次检查：

1. 工作流存在且类型为 `listing`；
2. 工作流状态为 `approved`，即全部审批通过；
3. 合规预审不是 `blocked`；
4. 结果中的 `rules_meta.official` 为真；
5. 配置了 `PUBLISH_WEBHOOK_URL` 才提交外部网关。

未配置发布网关时，返回待人工提交的发布包；未满足规则校验时返回 `rules_not_verified`。所有判断都不改变工作流审批状态。

## 官方规则包

默认规则文件：

```text
selection-agent-backend/backend/app/rules/listing_rules.json
```

可以通过 `LISTING_RULES_PATH` 指向一个经人工核验的 JSON。建议包含：

```json
{
  "version": "2026-xx-xx",
  "source": {
    "type": "official_verified",
    "name": "人工核验后的渠道规则包",
    "official": true,
    "verified_at": "2026-xx-xx",
    "urls": ["官方规则或内部知识库地址"]
  },
  "disclaimer": "来源、生效时间和适用范围",
  "channels": {}
}
```

规则内容仍需按具体平台、类目、时效和业务口径维护。

## 客服数据 feed

`POST /api/integrations/customer/sync` 从 `CUSTOMER_FEED_URL` 读取 JSON：

```json
{
  "items": [
    {
      "id": "feedback-1",
      "kind": "商品评价",
      "text": "尺码偏小"
    }
  ]
}
```

入库前会尝试替换邮箱、手机号、证件号和带标签订单号；不能替代生产级脱敏。同步记录会追加到关系型 `feedback` 表，并生成一条 `agent_runs` 记录。

## 竞品 feed

`POST /api/integrations/competitor/sync` 从 `COMPETITOR_FEED_URL` 读取：

```json
{
  "items": [
    {
      "sku": "C-1",
      "name": "竞品 A",
      "price": 299,
      "rating": 4.6,
      "reviews_count": 1200,
      "source": "外部源"
    }
  ]
}
```

快照保存到 `competitor_snapshots`，可通过 `GET /api/integrations/competitor` 查看。当前只做快照同步，不自动生成选品结论或自动修改规则。
