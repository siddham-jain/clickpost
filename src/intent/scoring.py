"""Layer 3. Turn captured signals into a score a sales leader can argue with.

The model is a weighted rubric, deliberately not a black box:

  points(signal) = weight * recency * confidence * repeat_factor

  weight        set per signal type in config/taxonomy.yaml
  recency       0.5 ** (age_days / half_life_days), 1.0 for state signals
  confidence    set by the source, lower when the evidence is ambiguous
  repeat_factor 1.0 for the first signal of a type, 0.4 for each one after,
                so five similar job posts cannot outrank a competitor takeout

Category totals are then capped, which is what stops any single category from
carrying an account. Because the caps sum to 100, the intent score needs no
normalisation and every point is traceable to one row of evidence.

Intent and fit stay separate on purpose. Intent answers is something happening
right now. Fit answers should ClickPost care when it does. The two are combined
at the end into a priority score, and both are reported so a rep can see which
one is carrying the ranking.
"""

from __future__ import annotations

from .config import Taxonomy
from .models import AccountCapture, AccountScore, CategoryScore, Contribution
from .sources.util import days_since

REPEAT_FACTOR = 0.4
UNDATED_EVENT_PENALTY = 0.6
MIN_RECENCY = 0.05
LOW_EVIDENCE_THRESHOLD = 3


def _recency_multiplier(signal_type: str, observed_at: str | None, taxonomy: Taxonomy) -> float:
    half_life = taxonomy.half_life_of(signal_type)
    if half_life is None:
        # A state observation such as the current returns vendor does not age.
        return 1.0
    age = days_since(observed_at)
    if age is None:
        # An event with no publication date could be old, so it is discounted
        # rather than trusted or dropped.
        return UNDATED_EVENT_PENALTY
    return max(MIN_RECENCY, 0.5 ** (age / half_life))


def score_account(capture: AccountCapture, taxonomy: Taxonomy) -> AccountScore:
    account = capture.account
    contributions: list[Contribution] = []
    seen_per_type: dict[str, int] = {}

    ordered = sorted(
        (s for s in capture.signals if s.signal_type in taxonomy.signals),
        key=lambda s: (
            taxonomy.weight_of(s.signal_type)
            * _recency_multiplier(s.signal_type, s.observed_at, taxonomy)
            * s.confidence
        ),
        reverse=True,
    )

    for signal in ordered:
        signal_type = signal.signal_type
        weight = taxonomy.weight_of(signal_type)
        recency = _recency_multiplier(signal_type, signal.observed_at, taxonomy)
        repeat = 1.0 if seen_per_type.get(signal_type, 0) == 0 else REPEAT_FACTOR
        seen_per_type[signal_type] = seen_per_type.get(signal_type, 0) + 1
        points = weight * recency * signal.confidence * repeat
        contributions.append(
            Contribution(
                signal_type=signal_type,
                category=taxonomy.category_of(signal_type),
                weight=weight,
                recency_multiplier=round(recency, 3),
                confidence=signal.confidence,
                points=round(points, 2),
                summary=signal.summary,
                url=signal.url,
                observed_at=signal.observed_at,
            )
        )

    categories: list[CategoryScore] = []
    intent = 0.0
    for name, spec in taxonomy.categories.items():
        cap = float(spec["cap"])
        raw = sum(c.points for c in contributions if c.category == name)
        capped = min(cap, raw)
        intent += capped
        categories.append(
            CategoryScore(category=name, label=spec["label"], raw=round(raw, 2), capped=round(capped, 2), cap=cap)
        )

    propensity = float(taxonomy.fit["vertical_returns_propensity"].get(account.vertical, 0.5))
    ownership = float(taxonomy.fit["ownership_factor"].get(account.ownership, 1.0))
    fit = propensity * ownership
    floor = float(taxonomy.fit["priority_floor"])
    priority = intent * (floor + (1.0 - floor) * fit)

    tier = "C"
    if priority >= float(taxonomy.tiers["A"]):
        tier = "A"
    elif priority >= float(taxonomy.tiers["B"]):
        tier = "B"

    rationale = _build_rationale(contributions, taxonomy, propensity, ownership, account.vertical)
    caveats = _build_caveats(capture, contributions, propensity, ownership)

    return AccountScore(
        account=account.name,
        intent_score=round(intent, 1),
        fit_score=round(fit * 100, 1),
        priority_score=round(priority, 1),
        tier=tier,
        categories=sorted(categories, key=lambda c: c.capped, reverse=True),
        contributions=sorted(contributions, key=lambda c: c.points, reverse=True),
        rationale=rationale,
        caveats=caveats,
        signal_count=len(capture.signals),
    )


def _build_rationale(
    contributions: list[Contribution],
    taxonomy: Taxonomy,
    propensity: float,
    ownership: float,
    vertical: str,
) -> list[str]:
    lines: list[str] = []
    for contribution in sorted(contributions, key=lambda c: c.points, reverse=True)[:3]:
        lines.append(
            f"{contribution.summary} [{contribution.signal_type}, {contribution.points:.1f} pts]. "
            f"{taxonomy.why(contribution.signal_type)}"
        )
    if not lines:
        lines.append("No signals were captured from any permitted source in this run.")
    lines.append(
        f"ICP fit: {vertical} returns propensity {propensity:.2f} times ownership factor "
        f"{ownership:.2f}. Fit scales the priority score but never the intent score."
    )
    return lines


def _build_caveats(
    capture: AccountCapture,
    contributions: list[Contribution],
    propensity: float,
    ownership: float,
) -> list[str]:
    caveats: list[str] = []
    account = capture.account

    if not account.verified:
        note = account.ownership_note or "ownership not verified from a primary source"
        caveats.append(f"Ownership input is an analyst assumption and needs a check: {note}.")
    if ownership < 0.7:
        caveats.append(
            "Parent company ownership usually means vendor decisions are centralised, "
            "so the named contact may not own the budget."
        )
    if propensity <= 0.3:
        caveats.append(
            "Low return rate vertical. The returns wedge is weak here even when intent looks high, "
            "so lead with tracking and delivery exceptions instead."
        )
    if len(capture.signals) < LOW_EVIDENCE_THRESHOLD:
        caveats.append(
            f"Thin evidence, only {len(capture.signals)} signals captured. Treat the score as low confidence."
        )
    blocked = [c for c in capture.coverage if c.status in {"blocked", "error"}]
    if blocked:
        names = ", ".join(sorted({c.source for c in blocked}))
        caveats.append(f"Sources that could not be read this run: {names}. Coverage is incomplete.")
    ambiguous = [c for c in contributions if c.confidence <= 0.65]
    if ambiguous:
        caveats.append(
            f"{len(ambiguous)} signals came from a single word brand name search and may include "
            "unrelated coverage. Verify before quoting them in outreach."
        )
    return caveats


def score_all(captures: list[AccountCapture], taxonomy: Taxonomy) -> list[AccountScore]:
    scores = [score_account(capture, taxonomy) for capture in captures]
    scores.sort(key=lambda s: s.priority_score, reverse=True)
    return scores
