"""Polite, cached HTTP access.

Three things matter here beyond just fetching bytes:

1. Every response is cached in SQLite, so a rerun is free and the exact bytes a
   score was derived from can be reopened later.
2. robots.txt is checked before any request to a host, and a disallow is recorded
   as a coverage status rather than quietly worked around.
3. One request per host at a time with a delay between them, and a user agent
   that says what this is and how to contact the operator.
"""

from __future__ import annotations

import hashlib
import threading
import time
import urllib.robotparser
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from http.cookiejar import DefaultCookiePolicy
from urllib.parse import urlparse

import requests

from .db import Database

TRANSIENT_STATUSES = (429, 500, 502, 503, 504)
RETRY_BACKOFF_SECONDS = (5.0, 12.0, 20.0)
# After this many consecutive transient failures a host is left alone for the rest
# of the run. Without it a rate limited API burns minutes of backoff per account.
CIRCUIT_THRESHOLD = 3


@dataclass
class Response:
    url: str
    status: int
    text: str
    from_cache: bool = False
    error: str = ""

    @property
    def ok(self) -> bool:
        return self.status == 200 and not self.error

    @property
    def blocked(self) -> bool:
        """A refusal aimed at automated clients rather than a missing page."""
        return self.status in (401, 403, 429) or self.error in {
            "robots_disallow",
            "host_circuit_open",
        }


class Fetcher:
    def __init__(
        self,
        db: Database,
        user_agent: str,
        ttl_hours: int = 72,
        timeout: int = 25,
        host_delay: float = 1.0,
        host_delays: dict[str, float] | None = None,
        respect_robots: bool = True,
        # Some job board APIs return the full job description for every role, so
        # the cap has to clear a whole JSON document or parsing fails.
        max_body_chars: int = 2_000_000,
    ) -> None:
        self.db = db
        self.user_agent = user_agent
        self.ttl = timedelta(hours=ttl_hours)
        self.timeout = timeout
        self.host_delay = host_delay
        self.host_delays = host_delays or {}
        self.respect_robots = respect_robots
        self.max_body_chars = max_body_chars
        self._session = requests.Session()
        # Storefront edges hand out a session cookie on the first request and then
        # rate limit any client that keeps presenting it without running their
        # javascript. This crawler is stateless and has no use for cookies, so it
        # refuses all of them and every request is treated on its own merits.
        self._session.cookies.set_policy(DefaultCookiePolicy(allowed_domains=[]))
        self._session.headers.update(
            {
                "User-Agent": user_agent,
                "Accept": "text/html,application/xhtml+xml,application/xml,application/json;q=0.9,*/*;q=0.8",
                "Accept-Language": "en-US,en;q=0.9",
            }
        )
        self._lock = threading.Lock()
        self._host_locks: dict[str, threading.Lock] = {}
        self._last_hit: dict[str, float] = {}
        self._robots: dict[str, urllib.robotparser.RobotFileParser | None] = {}
        self._consecutive_failures: dict[str, int] = {}

    # Internals ----------------------------------------------------------

    def _host_lock(self, host: str) -> threading.Lock:
        with self._lock:
            return self._host_locks.setdefault(host, threading.Lock())

    def _wait_turn(self, host: str) -> None:
        delay = self.host_delays.get(host, self.host_delay)
        last = self._last_hit.get(host, 0.0)
        gap = time.monotonic() - last
        if gap < delay:
            time.sleep(delay - gap)
        self._last_hit[host] = time.monotonic()

    def _robots_allows(self, url: str) -> bool:
        if not self.respect_robots:
            return True
        parts = urlparse(url)
        host = parts.netloc
        with self._lock:
            known = host in self._robots
        if not known:
            parser: urllib.robotparser.RobotFileParser | None = None
            try:
                robots_url = f"{parts.scheme}://{host}/robots.txt"
                # The robots fetch counts against the host's rate limit like any
                # other request. Shopify edges return local_rate_limited when
                # robots.txt and the page arrive back to back.
                self._wait_turn(host)
                resp = self._session.get(robots_url, timeout=self.timeout)
                if resp.status_code == 200 and resp.text.strip():
                    parser = urllib.robotparser.RobotFileParser()
                    parser.parse(resp.text.splitlines())
            except requests.RequestException:
                parser = None
            with self._lock:
                self._robots[host] = parser
        parser = self._robots.get(host)
        if parser is None:
            # No usable robots.txt means no stated restriction.
            return True
        return parser.can_fetch(self.user_agent, url)

    @staticmethod
    def _key(url: str) -> str:
        return hashlib.sha256(url.encode("utf-8")).hexdigest()

    def _fresh(self, entry: dict) -> bool:
        try:
            fetched = datetime.fromisoformat(entry["fetched_at"])
        except (ValueError, KeyError):
            return False
        if fetched.tzinfo is None:
            fetched = fetched.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - fetched < self.ttl

    # Public API ---------------------------------------------------------

    def get(self, url: str, refresh: bool = False, retries: int = 2) -> Response:
        key = self._key(url)
        cached = self.db.cache_get(key)
        if cached and not refresh and self._fresh(cached):
            return Response(
                url=cached["url"],
                status=cached["status"],
                text=cached["text"],
                from_cache=True,
                error=cached["error"],
            )

        if not self._robots_allows(url):
            self.db.cache_put(key, url, 0, "", "robots_disallow")
            return Response(url=url, status=0, text="", error="robots_disallow")

        host = urlparse(url).netloc
        if self._consecutive_failures.get(host, 0) >= CIRCUIT_THRESHOLD:
            return Response(url=url, status=0, text="", error="host_circuit_open")

        last_error = ""
        status = 0
        text = ""
        with self._host_lock(host):
            for attempt in range(retries + 1):
                self._wait_turn(host)
                try:
                    resp = self._session.get(url, timeout=self.timeout, allow_redirects=True)
                    status = resp.status_code
                    text = resp.text[: self.max_body_chars]
                    if status in TRANSIENT_STATUSES and attempt < retries:
                        # Storefronts throttle aggressively and stay throttled for
                        # a few seconds, so back off properly rather than retrying
                        # straight into another refusal.
                        time.sleep(RETRY_BACKOFF_SECONDS[attempt])
                        continue
                    last_error = "" if status == 200 else f"http_{status}"
                    break
                except requests.RequestException as exc:
                    last_error = type(exc).__name__
                    if attempt < retries:
                        time.sleep(RETRY_BACKOFF_SECONDS[attempt])

        if status in TRANSIENT_STATUSES or (status == 0 and last_error):
            self._consecutive_failures[host] = self._consecutive_failures.get(host, 0) + 1
        else:
            self._consecutive_failures[host] = 0
            # Transient failures are never cached. Caching a 429 would poison the
            # run for the whole TTL, whereas a 404 is a real and stable answer.
            self.db.cache_put(key, url, status, text, last_error)
        return Response(url=url, status=status, text=text, error=last_error)
