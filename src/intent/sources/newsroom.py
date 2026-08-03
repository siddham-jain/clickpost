"""First party announcements from the brand's own blog or press feed.

This is the fallback for the news category. Shopify and most modern storefronts
publish an Atom feed of their blog, which is machine readable by design, dated,
and explicitly crawlable under the storefront robots.txt.

The evidence is weaker than independent press because a brand blog is marketing,
so signals from here carry a lower confidence. What it is good at is launches,
category expansion and the occasional leadership announcement, which are exactly
the growth triggers that matter for this ICP.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..config import Settings, Taxonomy
from ..http import Fetcher
from ..models import Account, Signal, SourceStatus
from . import storefront
from .util import days_since, match_rules, squeeze, to_iso_date, visible_text

SOURCE = "brand_newsroom"

ATOM = "{http://www.w3.org/2005/Atom}"
MAX_FEEDS_TRIED = 3
MAX_PER_SIGNAL_TYPE = 2
CONFIDENCE = 0.75


def _parse_feed(xml_text: str) -> list[dict[str, str]]:
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []

    entries: list[dict[str, str]] = []
    for entry in root.iter(f"{ATOM}entry"):
        title = (entry.findtext(f"{ATOM}title") or "").strip()
        link = ""
        for candidate in entry.iter(f"{ATOM}link"):
            link = candidate.attrib.get("href", "")
            if link:
                break
        body = entry.findtext(f"{ATOM}summary") or entry.findtext(f"{ATOM}content") or ""
        entries.append(
            {
                "title": title,
                "url": link,
                "published": to_iso_date(entry.findtext(f"{ATOM}updated")) or "",
                "body": visible_text(body)[:600],
            }
        )
    # Plain RSS feeds, for the storefronts that are not on Shopify.
    for item in root.iter("item"):
        title = (item.findtext("title") or "").strip()
        entries.append(
            {
                "title": title,
                "url": (item.findtext("link") or "").strip(),
                "published": to_iso_date(item.findtext("pubDate")) or "",
                "body": visible_text(item.findtext("description") or "")[:600],
            }
        )
    return [e for e in entries if e["title"]]


def collect(
    account: Account, fetcher: Fetcher, taxonomy: Taxonomy, settings: Settings
) -> tuple[list[Signal], list[SourceStatus]]:
    signals: list[Signal] = []
    statuses: list[SourceStatus] = []

    store = storefront.read(account, fetcher)
    entries: list[dict[str, str]] = []
    feed_url = ""
    for url in store.feed_urls[:MAX_FEEDS_TRIED]:
        response = fetcher.get(url)
        if not response.ok:
            continue
        parsed = _parse_feed(response.text)
        if parsed:
            entries, feed_url = parsed, url
            break

    if not entries:
        statuses.append(
            SourceStatus(
                source=SOURCE,
                status="not_found",
                detail="no readable blog or press feed advertised by the storefront",
                url=store.feed_urls[0] if store.feed_urls else store.home_url,
            )
        )
        return signals, statuses

    per_type: dict[str, int] = {}
    for entry in entries:
        age = days_since(entry["published"])
        if age is not None and age > settings.news_window_days:
            continue
        haystack = f"{entry['title']} {entry['body']}"
        for signal_type, phrase in match_rules(haystack, taxonomy.news_rules):
            if signal_type not in taxonomy.signals:
                continue
            if per_type.get(signal_type, 0) >= MAX_PER_SIGNAL_TYPE:
                continue
            per_type[signal_type] = per_type.get(signal_type, 0) + 1
            signals.append(
                Signal(
                    account=account.name,
                    signal_type=signal_type,
                    summary=squeeze(entry["title"], 150),
                    evidence=f"Brand published this itself, matched on '{phrase}'.",
                    source=SOURCE,
                    url=entry["url"] or feed_url,
                    observed_at=entry["published"] or None,
                    confidence=CONFIDENCE,
                )
            )

    statuses.append(
        SourceStatus(
            source=SOURCE,
            status="ok" if signals else "empty",
            detail=f"{len(entries)} entries in feed, {len(signals)} signals",
            url=feed_url,
        )
    )
    return signals, statuses
