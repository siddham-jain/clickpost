"""Shared storefront reader.

Three sources need pages from the same storefront, so they all go through this
module. It fetches the home page once, then follows the links the brand itself
publishes rather than guessing a long list of paths. That keeps requests per host
low, which matters because storefronts start returning 429 quickly, and it works
across brands that use different URL conventions.

Every fetch is cached in SQLite, so calling this from more than one source costs
one round trip in total.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlparse

from ..http import Fetcher
from ..models import Account

HREF = re.compile(r"""href=["']([^"']+)["']""", re.I)
FEED_LINK = re.compile(
    r"""<link[^>]+type=["']application/(?:atom|rss)\+xml["'][^>]*>""", re.I
)

POLICY_KEYWORDS = ("return", "refund", "exchange")
SHIPPING_KEYWORDS = ("shipping", "delivery", "track")

# Used only when the storefront publishes no policy links of its own.
FALLBACK_POLICY_PATHS = ["/policies/refund-policy", "/pages/returns", "/pages/return-policy"]
FALLBACK_FEED_PATHS = ["/blogs/news.atom", "/blogs/journal.atom", "/blogs/press.atom"]

MAX_POLICY_PAGES = 3


@dataclass
class Storefront:
    account: Account
    home_url: str
    pages: dict[str, str] = field(default_factory=dict)
    feed_urls: list[str] = field(default_factory=list)
    reachable: bool = False
    note: str = ""

    @property
    def markup(self) -> str:
        """Everything fetched, joined, for whole storefront pattern matching."""
        return "\n".join(self.pages.values())


def _same_host(url: str, domain: str) -> bool:
    host = urlparse(url).netloc.lower()
    root = domain.lower().removeprefix("www.")
    return host.endswith(root)


def _candidate_links(markup: str, base: str, domain: str, keywords: tuple[str, ...]) -> list[str]:
    found: list[str] = []
    for href in HREF.findall(markup):
        lowered = href.lower()
        if not any(keyword in lowered for keyword in keywords):
            continue
        if lowered.startswith(("mailto:", "tel:", "javascript:", "#")):
            continue
        absolute = urljoin(base, href).split("#")[0].rstrip("/")
        if not _same_host(absolute, domain):
            continue
        if absolute not in found:
            found.append(absolute)
    return found


def _discover_feeds(markup: str, base: str) -> list[str]:
    feeds: list[str] = []
    for tag in FEED_LINK.findall(markup):
        href = HREF.search(tag)
        if href:
            feeds.append(urljoin(base, href.group(1)))
    return feeds


def read(account: Account, fetcher: Fetcher) -> Storefront:
    """Fetch the storefront and whichever policy pages it links to."""
    home_url = f"https://{account.domain}/"
    store = Storefront(account=account, home_url=home_url)

    response = fetcher.get(home_url)
    if not response.ok or len(response.text) < 400:
        store.note = (
            f"home page returned {response.status} {response.error}".strip()
            if not response.ok
            else "home page was too small to read"
        )
        return store

    store.reachable = True
    store.pages[home_url] = response.text

    policy_links = _candidate_links(response.text, home_url, account.domain, POLICY_KEYWORDS)
    if not policy_links:
        policy_links = [f"https://{account.domain}{path}" for path in FALLBACK_POLICY_PATHS]

    shipping_links = _candidate_links(response.text, home_url, account.domain, SHIPPING_KEYWORDS)

    for url in (policy_links + shipping_links)[:MAX_POLICY_PAGES]:
        page = fetcher.get(url)
        if page.ok and len(page.text) > 400:
            store.pages[url] = page.text

    store.feed_urls = _discover_feeds(response.text, home_url) or [
        f"https://{account.domain}{path}" for path in FALLBACK_FEED_PATHS
    ]
    return store
