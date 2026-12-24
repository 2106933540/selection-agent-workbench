"""Team collaboration on cases: comments, @mentions and case-scoped reminders."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from app.auth import ROLE_LABELS, team_accounts
from app.platform_db import CaseComment, session_scope
from app.workflows import store


def _org(user: dict[str, Any]) -> str:
    return str((user.get("scope") or {}).get("org") or "demo")


def _public_account(account: dict[str, Any]) -> dict[str, Any]:
    role = str(account.get("role") or "")
    return {
        "id": str(account.get("id") or account.get("username") or ""),
        "name": str(account.get("name") or account.get("username") or ""),
        "username": str(account.get("username") or ""),
        "role": role,
        "role_label": ROLE_LABELS.get(role, role),
    }


def mentionable_users(user: dict[str, Any]) -> list[dict[str, Any]]:
    org = _org(user)
    seen: set[str] = set()
    result: list[dict[str, Any]] = []
    for account in team_accounts():
        if str(account.get("org") or "demo") != org:
            continue
        item = _public_account(account)
        if item["id"] in seen:
            continue
        seen.add(item["id"])
        result.append(item)
    return result


def parse_mentions(body: str, user: dict[str, Any]) -> list[dict[str, Any]]:
    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for account in mentionable_users(user):
        keys = [account["name"], account["username"]]
        if any(key and f"@{key}" in body for key in keys):
            if account["id"] not in seen:
                seen.add(account["id"])
                found.append(account)
    return found


def _comment(row: CaseComment) -> dict[str, Any]:
    try:
        mentions = json.loads(row.mentions_json or "[]")
    except json.JSONDecodeError:
        mentions = []
    created = row.created_at.isoformat() if isinstance(row.created_at, datetime) else str(row.created_at or "")
    return {
        "id": row.id, "case_id": row.case_id,
        "author_id": row.author_id, "author_name": row.author_name, "author_role": row.author_role,
        "body": row.body, "mentions": mentions, "created_at": created,
    }


def list_comments(org: str, case_id: str) -> list[dict[str, Any]]:
    with session_scope() as db:
        rows = (db.query(CaseComment).filter(CaseComment.org_id == org, CaseComment.case_id == case_id)
                .order_by(CaseComment.created_at.asc()).limit(300).all())
        return [_comment(row) for row in rows]


def comments_by_case(org: str) -> dict[str, list[dict[str, Any]]]:
    with session_scope() as db:
        rows = db.query(CaseComment).filter(CaseComment.org_id == org).order_by(CaseComment.created_at.desc()).limit(1000).all()
        result: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            result.setdefault(row.case_id, []).append(_comment(row))
        return result


def create_comment(case_id: str, body: str, user: dict[str, Any]) -> dict[str, Any]:
    from app.audit import record_audit

    text = body.strip()
    if not text:
        raise ValueError("评论不能为空")
    org = _org(user)
    mentions = parse_mentions(text, user)
    comment_id = f"cmt_{uuid4().hex[:16]}"
    with session_scope() as db:
        row = CaseComment(
            id=comment_id, org_id=org, case_id=case_id,
            author_id=str(user.get("id") or user.get("username") or ""),
            author_name=str(user.get("name") or user.get("username") or "成员"),
            author_role=str(user.get("role") or ""), body=text,
            mentions_json=json.dumps(mentions, ensure_ascii=False),
            created_at=datetime.now(timezone.utc),
        )
        db.add(row)
        db.commit()
        db.refresh(row)
        result = _comment(row)
    excerpt = text if len(text) <= 140 else text[:140] + "…"
    for account in mentions:
        if account["id"] == result["author_id"]:
            continue
        store.create_reminder(
            case_id, f"{result['author_name']} 在 Case 评论中提到你：{excerpt}",
            target_role=account["role"], target_user=account["username"], level="info",
            created_by=result["author_name"], source="case_mention",
            dedupe_key=f"case_mention:{comment_id}:{account['id']}",
        )
    record_audit("case.comment.create", user=user, resource_type="case", resource_id=case_id, detail={"comment_id": comment_id, "mentions": [item["id"] for item in mentions]})
    return result
