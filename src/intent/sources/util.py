"""Small helpers shared by the capture sources."""

from __future__ import annotations

import html
import re
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime

_SCRIPT_STYLE = re.compile(r"<(script|style|noscript)[^>]*>.*?</\1>", re.I | re.S)
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def visible_text(markup: str) -> str:
    """Strip markup down to readable text. Good enough for phrase detection."""
    cleaned = _SCRIPT_STYLE.sub(" ", markup)
    cleaned = _TAG.sub(" ", cleaned)
    return _WS.sub(" ", html.unescape(cleaned)).strip()


def squeeze(text: str, limit: int = 240) -> str:
    text = _WS.sub(" ", text or "").strip()
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def snippet_around(text: str, phrase: str, width: int = 180) -> str:
    """Quote the sentence fragment a phrase was found in, for the SDR to cite."""
    lowered = text.lower()
    index = lowered.find(phrase.lower())
    if index < 0:
        return squeeze(text, width)
    start = max(0, index - width // 2)
    end = min(len(text), index + len(phrase) + width // 2)
    prefix = "..." if start > 0 else ""
    suffix = "..." if end < len(text) else ""
    return prefix + squeeze(text[start:end], width * 2) + suffix


def match_rules(text: str, rules: dict[str, list[str]]) -> list[tuple[str, str]]:
    """Return every (rule_name, matched_phrase) pair present in the text."""
    lowered = (text or "").lower()
    hits: list[tuple[str, str]] = []
    for rule, phrases in rules.items():
        for phrase in phrases:
            if phrase.lower() in lowered:
                hits.append((rule, phrase))
                break
    return hits


def first_rule(text: str, rules: dict[str, list[str]]) -> tuple[str, str] | None:
    """First matching rule, used where a single label is wanted such as a job title."""
    lowered = (text or "").lower()
    for rule, phrases in rules.items():
        for phrase in phrases:
            if phrase.lower() in lowered:
                return rule, phrase
    return None


def to_iso_date(value: object) -> str | None:
    """Normalise the several date shapes the public sources return."""
    if value in (None, "", 0):
        return None
    try:
        if isinstance(value, (int, float)):
            seconds = float(value) / 1000.0 if float(value) > 1e11 else float(value)
            return datetime.fromtimestamp(seconds, tz=timezone.utc).date().isoformat()
        text = str(value).strip()
        if not text:
            return None
        if re.match(r"^\d{4}-\d{2}-\d{2}", text):
            return text[:10]
        if "," in text and any(day in text for day in ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")):
            return parsedate_to_datetime(text).astimezone(timezone.utc).date().isoformat()
        return datetime.fromisoformat(text.replace("Z", "+00:00")).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def days_since(iso_date: str | None) -> int | None:
    if not iso_date:
        return None
    try:
        seen = datetime.fromisoformat(iso_date).replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return max(0, (datetime.now(timezone.utc) - seen).days)


def mentions(text: str, terms: list[str]) -> str | None:
    """Return the first search term that appears in the text."""
    lowered = (text or "").lower()
    for term in terms:
        if term.lower() in lowered:
            return term
    return None
