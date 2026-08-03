"""Post purchase technology fingerprinting from the brand's own storefront.

The storefront ships the answer in its own markup. Returns platforms, tracking
widgets and helpdesks all load scripts, mount portals or leave asset URLs behind.
This is public first party evidence, which makes it both reliable and quotable
in outbound.
"""

from __future__ import annotations

from ..config import Settings, Taxonomy
from ..http import Fetcher
from ..models import Account, Signal, SourceStatus
from . import storefront

SOURCE = "tech_stack"

# Verticals where an absent returns platform is a real gap rather than a
# reasonable choice. A beverage brand does not need one.
GREENFIELD_MIN_PROPENSITY = 0.6


def collect(
    account: Account, fetcher: Fetcher, taxonomy: Taxonomy, settings: Settings
) -> tuple[list[Signal], list[SourceStatus]]:
    signals: list[Signal] = []
    statuses: list[SourceStatus] = []

    store = storefront.read(account, fetcher)
    if not store.reachable:
        statuses.append(
            SourceStatus(
                source=SOURCE,
                status="blocked",
                detail=f"storefront not readable: {store.note}",
                url=store.home_url,
            )
        )
        return signals, statuses

    found: dict[str, list[tuple[str, str, str]]] = {}  # class -> [(vendor, pattern, url)]
    for vendor_class, vendors in taxonomy.vendors.items():
        for vendor, patterns in vendors.items():
            for url, markup in store.pages.items():
                lowered = markup.lower()
                hit = next((p for p in patterns if p in lowered), None)
                if hit:
                    found.setdefault(vendor_class, []).append((vendor, hit, url))
                    break

    returns_vendors = found.get("returns", [])
    tracking_vendors = found.get("tracking", [])
    helpdesk_vendors = found.get("helpdesk", [])
    platforms = found.get("platform", [])

    for vendor, pattern, url in returns_vendors:
        signals.append(
            Signal(
                account=account.name,
                signal_type="competitor_returns_platform",
                summary=f"Runs {vendor} for returns",
                evidence=f"Storefront markup references '{pattern}'.",
                source=SOURCE,
                url=url,
                observed_at=None,
                confidence=0.9,
            )
        )

    returns_vendor_roots = {vendor.split()[0].lower() for vendor, _, _ in returns_vendors}
    for vendor, pattern, url in tracking_vendors:
        # AfterShip appearing only as its returns product should not double count.
        if vendor.split()[0].lower() in returns_vendor_roots:
            continue
        signals.append(
            Signal(
                account=account.name,
                signal_type="tracking_vendor",
                summary=f"Runs {vendor} for tracking or delivery protection",
                evidence=f"Storefront markup references '{pattern}'.",
                source=SOURCE,
                url=url,
                observed_at=None,
                confidence=0.85,
            )
        )

    post_purchase = {v for v, _, _ in returns_vendors} | {v for v, _, _ in tracking_vendors}
    if len(post_purchase) >= 2:
        signals.append(
            Signal(
                account=account.name,
                signal_type="stack_sprawl",
                summary=f"{len(post_purchase)} separate post purchase vendors in the stack: "
                + ", ".join(sorted(post_purchase)),
                evidence="Detected together on the same storefront, so returns and tracking are split across tools.",
                source=SOURCE,
                url=store.home_url,
                observed_at=None,
                confidence=0.8,
            )
        )

    propensity = float(taxonomy.fit["vertical_returns_propensity"].get(account.vertical, 0.5))
    if not returns_vendors and propensity >= GREENFIELD_MIN_PROPENSITY:
        signals.append(
            Signal(
                account=account.name,
                signal_type="no_returns_platform",
                summary="No returns platform detected on a high return rate storefront",
                evidence=(
                    f"Checked {len(store.pages)} storefront and policy pages for the known returns "
                    "vendors and found none, which usually means returns run on email and manual credits."
                ),
                source=SOURCE,
                url=store.home_url,
                observed_at=None,
                confidence=0.6,
            )
        )

    border_hits = [m for m in taxonomy.cross_border_markers if m.lower() in store.markup.lower()]
    if len(border_hits) >= 2:
        signals.append(
            Signal(
                account=account.name,
                signal_type="cross_border_selling",
                summary="Storefront is set up to sell outside the United States",
                evidence=f"Localisation markers found in the storefront: {', '.join(border_hits[:4])}.",
                source=SOURCE,
                url=store.home_url,
                observed_at=None,
                confidence=0.75,
            )
        )

    for vendor, pattern, url in helpdesk_vendors[:1]:
        signals.append(
            Signal(
                account=account.name,
                signal_type="helpdesk_platform",
                summary=f"Runs {vendor} as the customer service desk",
                evidence=f"Storefront markup references '{pattern}'. Names the team that owns ticket volume.",
                source=SOURCE,
                url=url,
                observed_at=None,
                confidence=0.85,
            )
        )

    platform_note = ", ".join(sorted({v for v, _, _ in platforms})) or "platform not identified"
    statuses.append(
        SourceStatus(
            source=SOURCE,
            status="ok",
            detail=(
                f"{len(store.pages)} pages read, platform: {platform_note}, "
                f"returns vendors: {len(returns_vendors)}, tracking vendors: {len(tracking_vendors)}"
            ),
            url=store.home_url,
        )
    )
    return signals, statuses
