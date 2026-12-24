"""外部连接器：发布提交、客服数据同步与竞品外部源同步。

默认全部关闭。配置对应 URL 后，本机通过通用 HTTP 网关调用；不保存凭证到工作流结果。
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

import httpx

from app import workspace_store
from app.config import settings
from app.workflows import store

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_ID_CARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_ORDER = re.compile(r"(?:订单|order)[:：\s]*([A-Za-z0-9-]{6,})", re.I)


def redact_text(text: str) -> str:
    text = _EMAIL.sub("[邮箱]", text)
    text = _PHONE.sub("[手机号]", text)
    text = _ID_CARD.sub("[证件号]", text)
    return _ORDER.sub("订单:[订单号]", text)


def get_status() -> dict[str, Any]:
    return {
        "publish": {
            "configured": bool(settings.publish_webhook_url),
            "mode": "webhook" if settings.publish_webhook_url else "manual_package",
            "description": "将已审批发布包提交到外部发布网关；未配置时只生成本机发布包。",
        },
        "customer_feedback": {
            "configured": bool(settings.customer_feed_url),
            "mode": "feed" if settings.customer_feed_url else "disabled",
            "description": "从外部客服数据 feed 同步并做基础模式脱敏；未配置时保持本机 CSV 导入。",
        },
        "competitor": {
            "configured": bool(settings.competitor_feed_url),
            "mode": "feed" if settings.competitor_feed_url else "disabled",
            "description": "从外部竞品 feed 同步价格/评分/评价数快照。",
        },
    }


def _headers() -> dict[str, str]:
    headers = {"Accept": "application/json"}
    if settings.integration_token:
        headers["Authorization"] = f"Bearer {settings.integration_token}"
    return headers


def _http_json(method: str, url: str, payload: dict[str, Any] | None = None) -> Any:
    with httpx.Client(timeout=settings.integration_timeout_seconds) as client:
        if method == "GET":
            response = client.get(url, headers=_headers())
        else:
            response = client.post(url, headers={**_headers(), "Content-Type": "application/json"}, json=payload or {})
        response.raise_for_status()
        if not response.content:
            return {}
        return response.json()


def _items(payload: Any) -> list[dict[str, Any]]:
    if isinstance(payload, list):
        return [item for item in payload if isinstance(item, dict)]
    if isinstance(payload, dict):
        for key in ("items", "data", "results"):
            value = payload.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
    return []


def publish_listing(workflow_id: str, operator: str = "human", note: str = "") -> dict[str, Any]:
    workflow = store.get_workflow(workflow_id)
    if not workflow:
        raise KeyError(workflow_id)
    if workflow.get("type") != "listing":
        raise ValueError("只有上新工作流可以提交发布")
    if workflow.get("status") != "approved":
        raise ValueError("工作流尚未完成全部审批，不能提交发布")
    result = workflow.get("result") or {}
    compliance = result.get("compliance") or {}
    if compliance.get("status") == "blocked":
        raise ValueError("合规预审存在阻断项，不能提交发布")
    rules_meta = result.get("rules_meta") or {}
    if not rules_meta.get("official"):
        # 演示规则可以通过审批，但不允许把演示规则直接当官方规则发布。
        return {
            "status": "rules_not_verified",
            "external_publish": False,
            "reason": "当前渠道规则包未标记为官方核验规则；请配置 LISTING_RULES_PATH 后再发布。",
            "workflow_id": workflow_id,
            "package": _publish_package(workflow),
        }
    package = _publish_package(workflow)
    payload = {
        "workflow_id": workflow_id,
        "sku": result.get("sku"),
        "channel": result.get("channel"),
        "operator": operator,
        "note": note,
        "package": package,
    }
    if not settings.publish_webhook_url:
        return {
            "status": "manual_required",
            "external_publish": False,
            "reason": "未配置 PUBLISH_WEBHOOK_URL，已生成待人工提交的发布包。",
            "workflow_id": workflow_id,
            "package": package,
        }
    response = _http_json("POST", settings.publish_webhook_url, payload)
    store.add_event(
        workflow_id,
        "publish_submitted",
        "human",
        {"operator": operator, "note": note, "external_response": response},
    )
    return {
        "status": "submitted",
        "external_publish": True,
        "workflow_id": workflow_id,
        "response": response,
    }


def _publish_package(workflow: dict[str, Any]) -> dict[str, Any]:
    result = workflow.get("result") or {}
    plan = result.get("plan") or {}
    return {
        "sku": result.get("sku"),
        "product_name": result.get("product_name"),
        "channel": result.get("channel"),
        "title": (result.get("content") or {}).get("title"),
        "selling_points": (result.get("content") or {}).get("selling_points") or [],
        "attributes": (result.get("content") or {}).get("attributes") or {},
        "image_brief": (result.get("content") or {}).get("image_brief"),
        "detail_outline": (result.get("content") or {}).get("detail_outline") or [],
        "claims": (result.get("content") or {}).get("claims") or [],
        "checklist": plan.get("checklist") or [],
        "gaps": plan.get("gaps") or [],
        "compliance": result.get("compliance") or {},
        "rules_version": result.get("rules_version"),
        "rules_meta": result.get("rules_meta") or {},
    }


def sync_customer_feedback() -> dict[str, Any]:
    if not settings.customer_feed_url:
        return {"status": "disabled", "reason": "未配置客服数据 feed（CUSTOMER_FEED_URL）"}
    payload = _http_json("GET", settings.customer_feed_url)
    items = []
    for index, item in enumerate(_items(payload)):
        text = redact_text(str(item.get("text") or "").strip())
        if not text:
            continue
        kind = str(item.get("kind") or "商品评价")
        if kind not in {"商品评价", "退货原因", "咨询记录"}:
            kind = "商品评价"
        items.append({
            "id": str(item.get("id") or f"feedback_sync_{index}_{uuid4().hex[:6]}"),
            "kind": kind,
            "text": text,
        })
    result = workspace_store.append_feedback(items)
    run = {
        "id": uuid4().hex[:12],
        "agent": "客服问题归因",
        "status": "完成",
        "summary": f"外部同步 {len(items)} 条客服样本（已做基础模式脱敏）",
        "product_id": workspace_store.DEFAULT_PRODUCT_ID,
        "source_ids": [],
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    workspace_store.insert_run(run)
    return {"status": "ok", "count": result["count"], "run": run}


def sync_competitor_snapshots() -> dict[str, Any]:
    if not settings.competitor_feed_url:
        return {"status": "disabled", "reason": "未配置竞品 feed（COMPETITOR_FEED_URL）"}
    payload = _http_json("GET", settings.competitor_feed_url)
    snapshots = []
    for index, item in enumerate(_items(payload)):
        captured_at = str(item.get("captured_at") or datetime.now(timezone.utc).isoformat())
        base_id = str(item.get("id") or f"competitor_{index}_{uuid4().hex[:6]}")
        snapshots.append({
            # 同一 feed id 的多次抓取必须形成不同历史快照
            "id": f"{base_id}@{captured_at}",
            "sku": str(item.get("sku") or ""),
            "name": str(item.get("name") or ""),
            "price": item.get("price"),
            "rating": item.get("rating"),
            "reviews_count": item.get("reviews_count"),
            "source": str(item.get("source") or "external"),
            "captured_at": captured_at,
        })
    result = workspace_store.append_competitor_snapshots(snapshots)
    return {"status": "ok", "count": result["count"], "items": result["items"]}
