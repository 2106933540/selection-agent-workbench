"""本地规则知识库（第二阶段 RAG 依据层）。

四类文档：女装选品红线、面料合规词库、质检规则、渠道规则。
检索为纯本地关键词打分，无外部依赖，返回 source / snippet / score。
"""

from __future__ import annotations

from typing import Any

POLICY_DOCS: list[dict[str, Any]] = [
    {
        "doc_id": "policy_return_001",
        "source": "女装选品红线",
        "title": "退货率红线",
        "snippet": "退货率 > 8% 属于高风险，需要人工复核；> 10% 建议暂缓上新；连续两月 > 12% 应下架复查。",
        "keywords": ["退货率", "退货", "售后", "尺码"],
    },
    {
        "doc_id": "policy_price_001",
        "source": "女装选品红线",
        "title": "毛利率红线",
        "snippet": "毛利率低于 45% 判定为毛利偏薄，低于 30% 不建议上新；定价高于竞品中位价 20% 进入价格战风险区。",
        "keywords": ["毛利", "成本", "定价", "价格战", "售价"],
    },
    {
        "doc_id": "policy_fabric_001",
        "source": "面料合规词库",
        "title": "雪纺与聚酯纤维",
        "snippet": "商品卡标注“雪纺”但洗标为聚酯纤维，属于面料描述不一致，存在虚假宣传与打假风险，应统一为“聚酯纤维仿雪纺”。",
        "keywords": ["面料", "雪纺", "聚酯纤维", "成分", "合规"],
    },
    {
        "doc_id": "policy_fabric_002",
        "source": "面料合规词库",
        "title": "起球与掉色",
        "snippet": "针织类起球、牛仔类掉色是差评与退货的主要诱因；上架前需做抗起球与固色测试，湿摩色牢度需 4 级以上。",
        "keywords": ["起球", "掉色", "勾丝", "针织", "牛仔", "品质口碑风险"],
    },
    {
        "doc_id": "policy_qc_001",
        "source": "质检规则",
        "title": "GB18401 与标签",
        "snippet": "服装上架前必须提供 GB18401 检测报告与纤维含量标签，缺失的 SKU 不进入选品池，平台抽检可能直接屏蔽。",
        "keywords": ["检测", "GB18401", "标签", "质检", "合规"],
    },
    {
        "doc_id": "policy_qc_002",
        "source": "质检规则",
        "title": "尺码与色差",
        "snippet": "“尺码偏小”“色差”类差评需在详情页补充身高体重尺码表与实拍色卡，减少预期偏差。",
        "keywords": ["尺码", "色差", "详情页", "差评", "评价口碑风险"],
    },
    {
        "doc_id": "policy_channel_001",
        "source": "渠道规则",
        "title": "抖音小单试销",
        "snippet": "抖音直播适合小单试销，首单建议 100 件以内，两周复盘退货率与差评关键词，再决定是否放量。",
        "keywords": ["抖音", "直播", "试销", "渠道"],
    },
    {
        "doc_id": "policy_channel_002",
        "source": "渠道规则",
        "title": "拼多多价格战",
        "snippet": "拼多多同款比价激烈，毛利率低于 45% 不建议进入，避免以价换量后亏损。",
        "keywords": ["拼多多", "价格战", "渠道", "毛利"],
    },
]


def search_policy(query: str, top_k: int = 3) -> list[dict[str, Any]]:
    """按关键词命中数给规则文档打分，返回 source / snippet / score。"""
    scored: list[dict[str, Any]] = []
    for doc in POLICY_DOCS:
        hits = [keyword for keyword in doc["keywords"] if keyword in query]
        if hits:
            score = round(min(0.98, 0.58 + 0.11 * len(hits)), 2)
        else:
            score = 0.35
        scored.append(
            {
                "doc_id": doc["doc_id"],
                "source": doc["source"],
                "title": doc["title"],
                "snippet": doc["snippet"],
                "score": score,
                "keywords": doc["keywords"],
                "hits": len(hits),
            }
        )

    scored.sort(key=lambda item: (-item["score"], item["doc_id"]))
    selected = [item for item in scored if item["hits"] > 0][:top_k]
    if len(selected) < top_k:
        for item in scored:
            if item["hits"] > 0:
                continue
            selected.append(item)
            if len(selected) >= top_k:
                break
    return [{key: value for key, value in item.items() if key != "hits"} for item in selected[:top_k]]
