"""Core data structures shared by capture, scoring and activation."""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import date, datetime, timezone
from typing import Any


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def today() -> date:
    return utc_now().date()


@dataclass
class Account:
    name: str
    domain: str
    vertical: str
    ownership: str = "independent"
    ownership_note: str = ""
    verified: bool = False
    ats: dict[str, str] | None = None
    aliases: list[str] = field(default_factory=list)

    @property
    def search_terms(self) -> list[str]:
        terms = [self.name] + list(self.aliases)
        seen, out = set(), []
        for term in terms:
            key = term.lower()
            if key not in seen:
                seen.add(key)
                out.append(term)
        return out

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Account":
        known = {f for f in cls.__dataclass_fields__}
        return cls(**{k: v for k, v in raw.items() if k in known})


@dataclass
class Signal:
    """One observation about one account, always tied back to a source URL."""

    account: str
    signal_type: str
    summary: str
    evidence: str
    source: str
    url: str
    observed_at: str | None = None
    confidence: float = 1.0

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "Signal":
        return cls(**raw)


@dataclass
class SourceStatus:
    """What a source managed to do for an account, including honest failures."""

    source: str
    status: str  # ok, empty, blocked, not_found, error, skipped
    detail: str = ""
    url: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AccountCapture:
    account: Account
    signals: list[Signal] = field(default_factory=list)
    coverage: list[SourceStatus] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "account": asdict(self.account),
            "signals": [s.to_dict() for s in self.signals],
            "coverage": [c.to_dict() for c in self.coverage],
        }

    @classmethod
    def from_dict(cls, raw: dict[str, Any]) -> "AccountCapture":
        return cls(
            account=Account.from_dict(raw["account"]),
            signals=[Signal.from_dict(s) for s in raw.get("signals", [])],
            coverage=[SourceStatus(**c) for c in raw.get("coverage", [])],
        )


@dataclass
class Contribution:
    """A single signal's audited effect on the score."""

    signal_type: str
    category: str
    weight: float
    recency_multiplier: float
    confidence: float
    points: float
    summary: str
    url: str
    observed_at: str | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class CategoryScore:
    category: str
    label: str
    raw: float
    capped: float
    cap: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class AccountScore:
    account: str
    intent_score: float
    fit_score: float
    priority_score: float
    tier: str
    categories: list[CategoryScore]
    contributions: list[Contribution]
    rationale: list[str]
    caveats: list[str]
    signal_count: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "account": self.account,
            "intent_score": round(self.intent_score, 1),
            "fit_score": round(self.fit_score, 1),
            "priority_score": round(self.priority_score, 1),
            "tier": self.tier,
            "signal_count": self.signal_count,
            "categories": [c.to_dict() for c in self.categories],
            "contributions": [c.to_dict() for c in self.contributions],
            "rationale": self.rationale,
            "caveats": self.caveats,
        }


@dataclass
class OutboundSequence:
    account: str
    persona: str
    anchor_signal: str
    anchor_evidence: str
    anchor_url: str
    linkedin_message: str
    email_subject: str
    email_body: str
    generator: str  # llm or template

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
