"""竞品监控单 Agent：比较竞品快照历史，生成价格带、变化提醒和工作流产物。

只产出经营情报和提醒，不自动改价、不自动发布、不自动修改规则。
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from statistics import median
from typing import Any
from uuid import uuid4

from app import integrations, workspace_store
from app.workflows import store


def _as_float(value: Any) -> float | None:
    try:
        return float(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _key(item: dict[str, Any]) -> str:
    sku = str(item.get("sku") or "").strip()
    name = str(item.get("name") or "").strip()
    return sku or name or str(item.get("source") or "unknown")


def _latest_groups(snapshots: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in snapshots:
        groups.setdefault(_key(item), []).append(item)
    for items in groups.values():
        items.sort(key=lambda item: str(item.get("captured_at") or ""), reverse=True)
    return groups


def analyze_snapshots(snapshots: list[dict[str, Any]], *, own_price: float | None = None, own_sku: str = "") -> dict[str, Any]:
    groups = _latest_groups(snapshots)
    latest_items = [items[0] for items in groups.values()]
    prices = [price for price in (_as_float(item.get("price")) for item in latest_items) if price is not None]
    band = {
        "low": min(prices) if prices else None,
        "median": round(float(median(prices)), 2) if prices else None,
        "high": max(prices) if prices else None,
        "sample_count": len(prices),
    }
    position = "unknown"
    if own_price is not None and band["low"] is not None and band["median"] is not None and band["high"] is not None:
        if own_price < band["low"]:
            position = "below_band"
        elif own_price > band["high"]:
            position = "above_band"
        elif own_price <= band["median"]:
            position = "below_median"
        else:
            position = "above_median"

    alerts: list[dict[str, Any]] = []
    for key, items in groups.items():
        latest = items[0]
        previous = items[1] if len(items) > 1 else None
        if previous is None:
            continue
        current_price, previous_price = _as_float(latest.get("price")), _as_float(previous.get("price"))
        current_rating, previous_rating = _as_float(latest.get("rating")), _as_float(previous.get("rating"))
        current_reviews, previous_reviews = latest.get("reviews_count"), previous.get("reviews_count")
        if current_price is not None and previous_price and previous_price > 0:
            delta = (current_price - previous_price) / previous_price
            if delta <= -0.05:
                alerts.append({
                    "key": key, "sku": latest.get("sku") or key, "name": latest.get("name") or "",
                    "type": "price_drop", "severity": "high" if delta <= -0.1 else "warning",
                    "message": f"竞品价格下降 {abs(delta) * 100:.1f}%（{previous_price:g} → {current_price:g}）",
                    "previous": previous_price, "latest": current_price, "delta": round(delta, 4),
                })
            elif delta >= 0.05:
                alerts.append({
                    "key": key, "sku": latest.get("sku") or key, "name": latest.get("name") or "",
                    "type": "price_rise", "severity": "info",
                    "message": f"竞品价格上升 {delta * 100:.1f}%（{previous_price:g} → {current_price:g}）",
                    "previous": previous_price, "latest": current_price, "delta": round(delta, 4),
                })
        if current_rating is not None and previous_rating is not None and previous_rating - current_rating >= 0.2:
            alerts.append({
                "key": key, "sku": latest.get("sku") or key, "name": latest.get("name") or "",
                "type": "rating_drop", "severity": "warning",
                "message": f"竞品评分下降 {previous_rating:g} → {current_rating:g}",
                "previous": previous_rating, "latest": current_rating, "delta": round(current_rating - previous_rating, 2),
            })
        if isinstance(current_reviews, (int, float)) and isinstance(previous_reviews, (int, float)) and previous_reviews >= 0:
            base = max(20, previous_reviews * 0.2)
            if current_reviews - previous_reviews >= base:
                alerts.append({
                    "key": key, "sku": latest.get("sku") or key, "name": latest.get("name") or "",
                    "type": "review_growth", "severity": "warning",
                    "message": f"竞品评价数增长 {previous_reviews:g} → {current_reviews:g}，需核实是否流量或活动变化",
                    "previous": previous_reviews, "latest": current_reviews, "delta": round(current_reviews - previous_reviews, 1),
                })

    high = sum(1 for alert in alerts if alert["severity"] == "high")
    severity = "high" if high else ("warning" if alerts else "info")
    if alerts:
        summary = f"发现 {len(alerts)} 条竞品变化，其中 {high} 条高优先级；价格带 {band['low']}–{band['high']}。"
    else:
        summary = f"本次未发现超过阈值的变化；当前价格带 {band['low']}–{band['high']}，共 {len(latest_items)} 个竞品快照。"
    recommendations = []
    if any(alert["type"] == "price_drop" for alert in alerts):
        recommendations.append("先核对竞品是否参加活动/临时降价，再评估是否跟价；不要直接破坏自身毛利。")
    if any(alert["type"] == "rating_drop" for alert in alerts):
        recommendations.append("检查竞品差评关键词和自身评价；评分下滑可能带来短期流量窗口。")
    if any(alert["type"] == "review_growth" for alert in alerts):
        recommendations.append("核实竞品评价增长来源，必要时调整内容和投放节奏。")
    if own_price is not None:
        recommendations.append(f"当前自有商品（{own_sku or '未指定'}）位于价格带 {position}。")
    if not recommendations:
        recommendations.append("继续按日观察价格带和竞品评价变化；触发阈值时再生成行动。")
    return {
        "agent": "competitor_monitor",
        "checked_at": datetime.now(timezone.utc).isoformat(),
        "snapshot_count": len(latest_items),
        "history_count": len(snapshots),
        "price_band": band,
        "own_price": own_price,
        "own_sku": own_sku,
        "position": position,
        "alerts": alerts,
        "severity": severity,
        "summary": summary,
        "recommendations": recommendations,
        "latest_snapshots": latest_items[:50],
    }


def run_monitor(*, sync: bool = True, own_price: float | None = None, own_sku: str = "", persist: bool = True) -> dict[str, Any]:
    sync_result: dict[str, Any] | None = None
    if sync:
        try:
            sync_result = integrations.sync_competitor_snapshots()
        except Exception as exc:
            sync_result = {"status": "error", "reason": str(exc)}
    snapshots = workspace_store.list_competitor_snapshots(limit=500)
    analysis = analyze_snapshots(snapshots, own_price=own_price, own_sku=own_sku)
    analysis["sync"] = sync_result
    if not snapshots:
        analysis["status"] = "empty"
        return analysis
    if not persist:
        analysis["status"] = "ok"
        return analysis
    workflow_id = f"competitor_{uuid4().hex[:10]}"
    store.create_workflow(
        workflow_id,
        "competitor_monitor",
        "竞品监控 · 价格带与变化",
        status="completed",
        sku=own_sku,
        context={"own_price": own_price, "own_sku": own_sku},
        result=analysis,
    )
    store.add_step(workflow_id, "CompetitorMonitor", "done", summary=analysis["summary"])
    store.add_event(workflow_id, "competitor_checked", "CompetitorMonitor", {
        "alerts": len(analysis["alerts"]), "severity": analysis["severity"],
    })
    store.add_artifact(workflow_id, "competitor_report", analysis, created_by="competitor_monitor")
    for alert in analysis["alerts"][:10]:
        store.create_reminder(
            workflow_id,
            f"竞品监控：{alert['message']}",
            target_role="manager",
            level="urgent" if alert["severity"] == "high" else "attention",
            created_by="competitor_monitor",
            due_at=(datetime.now(timezone.utc) + timedelta(hours=24)).isoformat(),
            source="auto_competitor",
            dedupe_key=f"competitor:{alert['key']}:{alert['type']}:{alert['latest']}",
        )
    analysis["status"] = "ok"
    analysis["workflow_id"] = workflow_id
    return analysis
