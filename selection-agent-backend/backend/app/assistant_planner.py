"""LLM structured intent planning for the AI assistant.

The planner selects a permission-aware skill and asks for missing context. The
existing keyword scorer remains the deterministic fallback so the assistant
still works when the model is unavailable.
"""

from __future__ import annotations

import json
import re
from typing import Any

from app.config import settings
from app.llm import ChatMessage, get_real_llm_client

RUNNABLE_SKILLS = {"selection", "listing", "market", "voice", "review"}


def _selection(context: dict[str, Any]) -> dict[str, Any]:
    value = context.get("selection")
    return value if isinstance(value, dict) else {}


def _selection_report(context: dict[str, Any]) -> dict[str, Any]:
    report = context.get("selection_report")
    if isinstance(report, dict) and report:
        return report
    selection = _selection(context)
    report = selection.get("report")
    return report if isinstance(report, dict) else {}


def _first_sku(context: dict[str, Any]) -> str:
    value = context.get("listing_sku") or context.get("selected_sku")
    if value:
        return str(value)
    listing = context.get("listing") if isinstance(context.get("listing"), dict) else {}
    if listing.get("sku"):
        return str(listing.get("sku"))
    report = _selection_report(context)
    conclusions = report.get("conclusions") if isinstance(report.get("conclusions"), list) else []
    return str(conclusions[0].get("sku") or "") if conclusions and isinstance(conclusions[0], dict) else ""


def _channel(context: dict[str, Any]) -> str:
    value = context.get("channel") or context.get("listing_channel")
    if value:
        return str(value)
    listing = context.get("listing") if isinstance(context.get("listing"), dict) else {}
    return str(listing.get("channel") or "")


def _market_segments(context: dict[str, Any]) -> list[Any]:
    value = context.get("market_segments")
    if isinstance(value, list):
        return value
    market = context.get("market") if isinstance(context.get("market"), dict) else {}
    segments = market.get("segments")
    return segments if isinstance(segments, list) else []


def _feedback(context: dict[str, Any]) -> list[Any]:
    value = context.get("feedback")
    return value if isinstance(value, list) else []


def _review(context: dict[str, Any]) -> dict[str, Any]:
    value = context.get("review")
    return value if isinstance(value, dict) else {}


def context_summary(context: dict[str, Any], user: dict[str, Any]) -> dict[str, Any]:
    selection = _selection(context)
    report = _selection_report(context)
    listing = context.get("listing") if isinstance(context.get("listing"), dict) else {}
    market = _market_segments(context)
    review = _review(context)
    return {
        "role": user.get("role"),
        "role_label": user.get("role_label"),
        "industry_pack": context.get("industry_pack"),
        "selection": {
            "available": bool(report or selection.get("session_id")),
            "session_id": selection.get("session_id"),
            "confirmed": bool(selection.get("confirmed") or context.get("selection_confirmed")),
            "sku_count": (report.get("metrics") or {}).get("sku_count") if isinstance(report.get("metrics"), dict) else None,
            "selected_sku": _first_sku(context),
        },
        "listing": {
            "available": bool(listing.get("workflow_id") or listing.get("result") or context.get("listing_workflow_id")),
            "workflow_id": listing.get("workflow_id") or context.get("listing_workflow_id"),
            "sku": listing.get("sku") or _first_sku(context),
            "channel": listing.get("channel") or _channel(context),
        },
        "materials_count": len(context.get("materials") or []) if isinstance(context.get("materials"), list) else 0,
        "feedback_count": len(_feedback(context)),
        "market_segment_count": len(market),
        "review": {"available": bool(review.get("workflow_id")), "actuals_present": bool(review.get("actual_units_sold") is not None or review.get("actuals"))},
        "uploaded_text_chars": len(str(context.get("selection_raw_text") or "")),
    }


def missing_inputs(skill_id: str, context: dict[str, Any]) -> list[str]:
    missing: list[str] = []
    if skill_id == "listing":
        if not _selection_report(context) and not context.get("selection_workflow_id"):
            missing.append("已确认的选品结论/报告")
        if not _first_sku(context):
            missing.append("目标 SKU")
        if not _channel(context):
            missing.append("上新渠道")
    elif skill_id == "market":
        if len(_market_segments(context)) < 2:
            missing.append("两组平台导出的商品 CSV")
    elif skill_id == "voice":
        if not _feedback(context):
            missing.append("客服样本（评价/退货原因/咨询记录）")
    elif skill_id == "review":
        review = _review(context)
        if not review.get("workflow_id") and not context.get("listing_workflow_id"):
            missing.append("已生成的上新方案")
        if review.get("actual_units_sold") is None and review.get("actuals") is None:
            missing.append("实际销量、退货率和评分")
    return missing


def _fallback_questions(missing: list[str]) -> list[str]:
    return [f"请补充：{item}" for item in missing]


def _extract_json(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?", "", cleaned, flags=re.I).strip()
    cleaned = re.sub(r"```$", "", cleaned).strip()
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start >= 0 and end > start:
        cleaned = cleaned[start:end + 1]
    parsed = json.loads(cleaned)
    return parsed if isinstance(parsed, dict) else {}


def plan_goal(
    text: str,
    requested_skill: str | None,
    user: dict[str, Any],
    context: dict[str, Any],
    skills: list[dict[str, Any]],
    fallback: dict[str, Any],
) -> dict[str, Any]:
    skill_ids = {skill["id"] for skill in skills}
    fallback_skill = fallback.get("skill_id") if fallback.get("skill_id") in skill_ids else "general"
    fallback_missing = missing_inputs(fallback_skill, context)
    if requested_skill and requested_skill in skill_ids:
        return {
            "skill_id": requested_skill,
            "confidence": 1.0,
            "matched_keywords": [requested_skill],
            "planner": "explicit",
            "missing_inputs": missing_inputs(requested_skill, context),
            "questions": _fallback_questions(missing_inputs(requested_skill, context)),
            "message": fallback.get("message") or "",
        }
    if settings.llm_mode != "deepseek" or not settings.deepseek_api_key.strip():
        return {
            "skill_id": fallback_skill,
            "confidence": float(fallback.get("confidence") or 0.35),
            "matched_keywords": list(fallback.get("matched_keywords") or []),
            "planner": "keyword",
            "missing_inputs": fallback_missing,
            "questions": _fallback_questions(fallback_missing),
            "message": fallback.get("message") or "",
        }
    skill_payload = [
        {
            "id": skill["id"],
            "label": skill["label"],
            "description": skill["description"],
            "required_inputs": skill["required_inputs"],
            "examples": skill["examples"],
        }
        for skill in skills
    ]
    prompt = (
        "你是电商运营 AI 助理的技能路由与槽位抽取器。请只选择一个技能，"
        "根据当前上下文判断是否缺少必要输入，并用中文给出简洁、可执行的消息。\n"
        f"当前角色：{user.get('role_label') or user.get('role')}\n"
        f"当前上下文：{json.dumps(context_summary(context, user), ensure_ascii=False)}\n"
        f"可用技能：{json.dumps(skill_payload, ensure_ascii=False)}\n"
        f"用户目标：{text}\n\n"
        "只输出 JSON，不要 Markdown 代码块：\n"
        '{"skill_id":"技能id","confidence":0.0,"message":"理解到的任务和下一步",'
        '"missing_inputs":["缺少的具体输入"],"questions":["要追问用户的问题"]}\n'
        "规则：选品/上新/市场/客服/复盘必须遵守人工确认与审批边界；"
        "不能编造上下文里没有的文件、数字或审批结果；"
        "如果用户问通用运营问题且没有匹配技能，选择 general；"
        "如果缺少输入，missing_inputs 与 questions 必须给出，不要假装已经完成。"
    )
    try:
        content = get_real_llm_client().chat([
            ChatMessage("system", "你是严谨的电商运营 AI 助理规划器。只输出 JSON。"),
            ChatMessage("user", prompt),
        ], []).content.strip()
        parsed = _extract_json(content)
        skill_id = str(parsed.get("skill_id") or "")
        if skill_id not in skill_ids:
            raise ValueError("planner returned unknown skill")
        missing = missing_inputs(skill_id, context)
        llm_missing = parsed.get("missing_inputs") if isinstance(parsed.get("missing_inputs"), list) else []
        for item in llm_missing:
            if isinstance(item, str) and item.strip() and item.strip() not in missing:
                missing.append(item.strip())
        questions = parsed.get("questions") if isinstance(parsed.get("questions"), list) else []
        questions = [str(item).strip() for item in questions if str(item).strip()]
        if not questions:
            questions = _fallback_questions(missing)
        message = str(parsed.get("message") or fallback.get("message") or "").strip()
        if missing and not message:
            message = "还需要补充以下信息后才能继续：" + "；".join(missing)
        return {
            "skill_id": skill_id,
            "confidence": max(0.0, min(1.0, float(parsed.get("confidence") or fallback.get("confidence") or 0.5))),
            "matched_keywords": list(fallback.get("matched_keywords") or []),
            "planner": "llm",
            "missing_inputs": missing,
            "questions": questions,
            "message": message,
        }
    except Exception:
        return {
            "skill_id": fallback_skill,
            "confidence": float(fallback.get("confidence") or 0.35),
            "matched_keywords": list(fallback.get("matched_keywords") or []),
            "planner": "keyword",
            "missing_inputs": fallback_missing,
            "questions": _fallback_questions(fallback_missing),
            "message": fallback.get("message") or "",
        }
