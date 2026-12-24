"""Server-side redaction for customer voice text before persistence or model use."""

from __future__ import annotations

import re

_EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![A-Za-z0-9.-])")
_PHONE = re.compile(r"(?<!\d)(?:\+?86[- ]?)?1[3-9]\d{9}(?!\d)")
_ID_CARD = re.compile(r"(?<!\d)\d{17}[\dXx](?!\d)")
_ORDER = re.compile(r"(订单|运单|物流)(号|编号)?\s*[:：#]?\s*[A-Za-z0-9_-]{6,40}")


def redact_pii(text: str) -> str:
    value = str(text or "")
    value = _EMAIL.sub("[邮箱已脱敏]", value)
    value = _PHONE.sub("[手机号已脱敏]", value)
    value = _ID_CARD.sub("[证件号已脱敏]", value)
    value = _ORDER.sub(lambda match: f"{match.group(1)}{match.group(2) or ''}[已脱敏]", value)
    return value
