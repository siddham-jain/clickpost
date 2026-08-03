"""Growth, leadership and press signals from the GDELT open news API.

Source choice is a compliance decision, not just a convenience one. Google News
RSS was the obvious first pick and was dropped: news.google.com/robots.txt
disallows everything except a short allow list that does not include /rss/. GDELT
publishes an open documented API for exactly this kind of automated querying, so
it is the compliant way to get the same trigger events.

GDELT asks for no more than one request every five seconds. That pace is set in
config/settings rather than worked around, which is why this source is the slow
part of a full run.
"""

from __future__ import annotations

import json
from urllib.parse import quote_plus

from ..config import Settings, Taxonomy
from ..http import Fetcher
from ..models import Account, Signal, SourceStatus
from .util import days_since, match_rules, mentions, squeeze, to_iso_date

SOURCE = "gdelt_news"

QUERY_TERMS = (
    "funding OR raises OR expansion OR launches OR appoints OR hires OR "
    "returns OR shipping OR delivery OR logistics OR warehouse OR fulfillment"
)

MAX_PER_SIGNAL_TYPE = 3
AMBIGUOUS_NAME_CONFIDENCE = 0.6
CLEAR_NAME_CONFIDENCE = 0.9


def _api_url(term: str, window_months: int, max_records: int = 60) -> str:
    query = f'"{term}" ({QUERY_TERMS}) sourcelang:english'
    return (
        "https://api.gdeltproject.org/api/v2/doc/doc?query="
        + quote_plus(query)
        + f"&mode=ArtList&maxrecords={max_records}&format=json&timespan={window_months}months"
    )


def _parse_articles(payload: str) -> list[dict[str, str]]:
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return []
    articles = []
    for article in data.get("articles", []):
        title = (article.get("title") or "").strip()
        if not title:
            continue
        articles.append(
            {
                "title": title,
                "url": article.get("url", ""),
                "published": to_iso_date_gdelt(article.get("seendate", "")),
                "publisher": article.get("domain", ""),
            }
        )
    return articles


def to_iso_date_gdelt(value: str) -> str:
    """GDELT stamps articles as 20250115T120000Z."""
    if len(value) >= 8 and value[:8].isdigit():
        return f"{value[0:4]}-{value[4:6]}-{value[6:8]}"
    return to_iso_date(value) or ""


def collect(
    account: Account, fetcher: Fetcher, taxonomy: Taxonomy, settings: Settings
) -> tuple[list[Signal], list[SourceStatus]]:
    signals: list[Signal] = []
    statuses: list[SourceStatus] = []

    primary_term = account.search_terms[0]
    ambiguous = len(primary_term.split()) == 1
    confidence = AMBIGUOUS_NAME_CONFIDENCE if ambiguous else CLEAR_NAME_CONFIDENCE

    window_months = max(1, settings.news_window_days // 30)
    url = _api_url(primary_term, window_months)
    response = fetcher.get(url)

    if not response.ok or response.text.lstrip().startswith("Please limit"):
        statuses.append(
            SourceStatus(
                source=SOURCE,
                status="blocked" if response.blocked or "Please limit" in response.text else "error",
                detail=f"news api returned {response.status} {response.error or 'rate limit notice'}".strip(),
                url=url,
            )
        )
        return signals, statuses

    articles = _parse_articles(response.text)
    if not articles:
        statuses.append(
            SourceStatus(source=SOURCE, status="empty", detail="no articles in the window", url=url)
        )
        return signals, statuses

    per_type: dict[str, int] = {}
    name_matched = 0
    for article in articles:
        if not mentions(article["title"], account.search_terms):
            continue
        name_matched += 1
        age = days_since(article["published"])
        if age is not None and age > settings.news_window_days:
            continue
        for signal_type, phrase in match_rules(article["title"], taxonomy.news_rules):
            if signal_type not in taxonomy.signals:
                continue
            if per_type.get(signal_type, 0) >= MAX_PER_SIGNAL_TYPE:
                continue
            per_type[signal_type] = per_type.get(signal_type, 0) + 1
            signals.append(
                Signal(
                    account=account.name,
                    signal_type=signal_type,
                    summary=squeeze(article["title"], 150),
                    evidence=(
                        f"{article['publisher'] or 'news'}, matched on '{phrase}'"
                        + (
                            ". Single word brand name, so this may collide with unrelated coverage"
                            if ambiguous
                            else ""
                        )
                    ),
                    source=SOURCE,
                    url=article["url"],
                    observed_at=article["published"] or None,
                    confidence=confidence,
                )
            )

    statuses.append(
        SourceStatus(
            source=SOURCE,
            status="ok" if signals else "empty",
            detail=f"{len(articles)} articles, {name_matched} name matched, {len(signals)} signals",
            url=url,
        )
    )
    return signals, statuses
