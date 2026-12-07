"""Data minimisation for anything sent to the LLM."""
from __future__ import annotations

import re

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE = re.compile(r"(?<!\w)(?:\+?\d[\d\s().-]{7,}\d)(?!\w)")
_LONGNUM = re.compile(r"\b\d{9,}\b")             # account / ID numbers
_SECRETLIKE = re.compile(r"\b(?:sk|pk|api|key|token)[-_][A-Za-z0-9_\-]{12,}\b", re.I)


def redact(text: str | None, limit: int = 1500) -> str:
    if not text:
        return ""
    t = _SECRETLIKE.sub("[redacted-secret]", text)
    t = _EMAIL.sub("[email]", t)
    t = _LONGNUM.sub("[number]", t)
    t = _PHONE.sub("[phone]", t)
    return t if len(t) <= limit else t[:limit] + "…"
