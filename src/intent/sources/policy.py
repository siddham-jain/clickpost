"""Returns policy posture, read from the brand's own published policy page.

This source exists because it produces the most quotable evidence in the whole
pipeline. A restocking fee or a fourteen day window is a decision the brand made
about the cost of returns, in its own words, on a public page. That is a far
better opening line than a funding headline.
"""

from __future__ import annotations

from ..config import Settings, Taxonomy
from ..http import Fetcher
from ..models import Account, Signal, SourceStatus
from . import storefront
from .util import mentions, snippet_around, visible_text

SOURCE = "returns_policy"

POLICY_HINTS = ("return", "refund", "exchange")
MIN_POLICY_WORDS = 120
MIN_HINT_COUNT = 3


def _best_policy_page(store: storefront.Storefront) -> tuple[str, str] | None:
    """Pick whichever fetched page reads most like an actual returns policy."""
    best: tuple[int, str, str] | None = None
    for url, markup in store.pages.items():
        if url == store.home_url:
            continue
        text = visible_text(markup)
        if len(text.split()) < MIN_POLICY_WORDS:
            continue
        score = sum(text.lower().count(hint) for hint in POLICY_HINTS)
        if score < MIN_HINT_COUNT:
            continue
        if best is None or score > best[0]:
            best = (score, url, text)
    return (best[1], best[2]) if best else None


def collect(
    account: Account, fetcher: Fetcher, taxonomy: Taxonomy, settings: Settings
) -> tuple[list[Signal], list[SourceStatus]]:
    signals: list[Signal] = []
    statuses: list[SourceStatus] = []

    store = storefront.read(account, fetcher)
    page = _best_policy_page(store) if store.reachable else None
    if page is None:
        statuses.append(
            SourceStatus(
                source=SOURCE,
                status="not_found" if store.reachable else "blocked",
                detail=(
                    "storefront linked no readable returns policy page"
                    if store.reachable
                    else f"storefront not readable: {store.note}"
                ),
                url=store.home_url,
            )
        )
        return signals, statuses

    url, text = page
    for signal_type, phrases in taxonomy.policy_rules.items():
        matched = mentions(text, phrases)
        if not matched:
            continue
        signals.append(
            Signal(
                account=account.name,
                signal_type=signal_type,
                summary=(
                    f"Returns policy states '{matched}'"
                    if signal_type == "policy_friction"
                    else f"Returns policy offers '{matched}'"
                ),
                evidence=snippet_around(text, matched),
                source=SOURCE,
                url=url,
                observed_at=None,
                confidence=0.9,
            )
        )

    statuses.append(
        SourceStatus(
            source=SOURCE,
            status="ok" if signals else "empty",
            detail=f"policy page read, {len(signals)} policy signals",
            url=url,
        )
    )
    return signals, statuses
