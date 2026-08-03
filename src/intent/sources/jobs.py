"""Hiring signals from public applicant tracking system job boards.

Job boards are the highest quality free source for this ICP. A brand that has
written a job description for returns, CX or logistics has already decided
internally that the current process does not scale.

Board tokens are either configured in config/accounts.yaml or discovered by
reading the brand's own careers page and following the link it publishes.
"""

from __future__ import annotations

import json
import re
from typing import Any

from ..config import Settings, Taxonomy
from ..http import Fetcher
from ..models import Account, Signal, SourceStatus
from .util import days_since, first_rule, squeeze, to_iso_date

SOURCE = "job_boards"

CAREERS_PATHS = [
    "/pages/careers",
    "/careers",
    "/pages/jobs",
    "/jobs",
    "/pages/join-us",
    "/pages/work-with-us",
    "/pages/about-us",
]

ATS_LINK_PATTERNS = [
    ("greenhouse", re.compile(r"(?:boards|job-boards)\.greenhouse\.io/(?:embed/job_board\?for=)?([A-Za-z0-9_-]+)")),
    ("lever", re.compile(r"jobs\.lever\.co/([A-Za-z0-9_-]+)")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/([A-Za-z0-9_-]+)")),
    ("workable", re.compile(r"apply\.workable\.com/([A-Za-z0-9_-]+)")),
    ("bamboohr", re.compile(r"([A-Za-z0-9-]+)\.bamboohr\.com")),
]

# Boards that need a different reader than the three JSON APIs below.
UNSUPPORTED_PROVIDERS = {"workday", "paylocity", "icims", "smartrecruiters"}

MAX_SIGNALS_PER_TYPE = 4
OPS_VOLUME_THRESHOLD = 3
POSTING_MAX_AGE_DAYS = 240


def _board_url(provider: str, token: str) -> str:
    return {
        "greenhouse": f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=false",
        "lever": f"https://api.lever.co/v0/postings/{token}?mode=json",
        "ashby": f"https://api.ashbyhq.com/posting-api/job-board/{token}",
        "workable": f"https://apply.workable.com/api/v1/widget/accounts/{token}?details=true",
        "bamboohr": f"https://{token}.bamboohr.com/careers/list",
    }.get(provider, "")


def _normalise(provider: str, payload: Any, token: str) -> list[dict[str, str]]:
    """Flatten each board's shape into title, location, url, posted_at."""
    jobs: list[dict[str, str]] = []
    if provider == "greenhouse":
        for job in payload.get("jobs", []):
            jobs.append(
                {
                    "title": job.get("title", ""),
                    "location": (job.get("location") or {}).get("name", ""),
                    "url": job.get("absolute_url", ""),
                    "posted_at": to_iso_date(job.get("updated_at")) or "",
                }
            )
    elif provider == "lever":
        for job in payload if isinstance(payload, list) else []:
            jobs.append(
                {
                    "title": job.get("text", ""),
                    "location": (job.get("categories") or {}).get("location", ""),
                    "url": job.get("hostedUrl", ""),
                    "posted_at": to_iso_date(job.get("createdAt")) or "",
                }
            )
    elif provider == "ashby":
        for job in payload.get("jobs", []):
            jobs.append(
                {
                    "title": job.get("title", ""),
                    "location": job.get("location", ""),
                    "url": job.get("jobUrl", ""),
                    "posted_at": to_iso_date(job.get("publishedAt")) or "",
                }
            )
    elif provider == "workable":
        for job in payload.get("jobs", []):
            jobs.append(
                {
                    "title": job.get("title", ""),
                    "location": ", ".join(
                        filter(None, [job.get("city", ""), job.get("country", "")])
                    ),
                    "url": job.get("url", ""),
                    "posted_at": to_iso_date(job.get("published_on")) or "",
                }
            )
    elif provider == "bamboohr":
        for job in payload.get("result", []):
            location = job.get("location") or {}
            jobs.append(
                {
                    "title": job.get("jobOpeningName", ""),
                    "location": ", ".join(
                        filter(None, [location.get("city", ""), location.get("state", "")])
                    ),
                    "url": f"https://{token}.bamboohr.com/careers/{job.get('id', '')}",
                    "posted_at": to_iso_date(job.get("datePosted")) or "",
                }
            )
    return [j for j in jobs if j["title"]]


def _discover_board(
    account: Account, fetcher: Fetcher, statuses: list[SourceStatus]
) -> tuple[str, str] | None:
    """Read the brand's careers page and pull whichever ATS it links to."""
    for path in CAREERS_PATHS:
        url = f"https://{account.domain}{path}"
        response = fetcher.get(url)
        if not response.ok or len(response.text) < 500:
            continue
        for provider, pattern in ATS_LINK_PATTERNS:
            match = pattern.search(response.text)
            if match:
                statuses.append(
                    SourceStatus(
                        source=SOURCE,
                        status="ok",
                        detail=f"discovered {provider} board {match.group(1)} on {path}",
                        url=url,
                    )
                )
                return provider, match.group(1)
        for provider in UNSUPPORTED_PROVIDERS:
            if provider in response.text.lower():
                statuses.append(
                    SourceStatus(
                        source=SOURCE,
                        status="skipped",
                        detail=f"careers page uses {provider}, which has no free public job feed",
                        url=url,
                    )
                )
                return None
    return None


def collect(
    account: Account, fetcher: Fetcher, taxonomy: Taxonomy, settings: Settings
) -> tuple[list[Signal], list[SourceStatus]]:
    signals: list[Signal] = []
    statuses: list[SourceStatus] = []

    board = None
    if account.ats:
        board = (account.ats.get("provider", ""), account.ats.get("token", ""))
    else:
        board = _discover_board(account, fetcher, statuses)

    if not board or not board[0] or not board[1]:
        if not any(s.status in {"skipped", "ok"} for s in statuses):
            statuses.append(
                SourceStatus(
                    source=SOURCE,
                    status="not_found",
                    detail="no public job board found on the careers page",
                    url=f"https://{account.domain}/pages/careers",
                )
            )
        return signals, statuses

    provider, token = board
    url = _board_url(provider, token)
    if not url:
        statuses.append(
            SourceStatus(source=SOURCE, status="skipped", detail=f"unsupported provider {provider}")
        )
        return signals, statuses

    response = fetcher.get(url)
    if not response.ok:
        statuses.append(
            SourceStatus(
                source=SOURCE,
                status="blocked" if response.blocked else "error",
                detail=f"{provider} board returned {response.status} {response.error}".strip(),
                url=url,
            )
        )
        return signals, statuses

    try:
        payload = json.loads(response.text)
    except json.JSONDecodeError:
        statuses.append(
            SourceStatus(source=SOURCE, status="error", detail="board payload was not JSON", url=url)
        )
        return signals, statuses

    jobs = _normalise(provider, payload, token)
    if not jobs:
        statuses.append(
            SourceStatus(source=SOURCE, status="empty", detail=f"{provider} board has no open roles", url=url)
        )
        return signals, statuses

    per_type: dict[str, int] = {}
    ops_roles = 0
    for job in jobs:
        age = days_since(job["posted_at"])
        if age is not None and age > POSTING_MAX_AGE_DAYS:
            continue
        matched = first_rule(job["title"], taxonomy.job_titles)
        if not matched:
            continue
        signal_type, phrase = matched
        if signal_type in {"role_returns_reverse_logistics", "role_supply_chain_ops", "role_cx_leadership"}:
            ops_roles += 1
        seen = per_type.get(signal_type, 0)
        if seen >= MAX_SIGNALS_PER_TYPE:
            continue
        per_type[signal_type] = seen + 1
        location = job["location"] or "location not stated"
        signals.append(
            Signal(
                account=account.name,
                signal_type=signal_type,
                summary=f"Open role: {squeeze(job['title'], 90)} ({location})",
                evidence=f"Job board keyword match on '{phrase}'. Posted {job['posted_at'] or 'date not published'}.",
                source=SOURCE,
                url=job["url"] or url,
                observed_at=job["posted_at"] or None,
                confidence=1.0,
            )
        )

    if ops_roles >= OPS_VOLUME_THRESHOLD:
        signals.append(
            Signal(
                account=account.name,
                signal_type="ops_hiring_volume",
                summary=f"{ops_roles} operations, logistics or CX roles open at the same time",
                evidence=f"Counted across the public {provider} board for {token}.",
                source=SOURCE,
                url=url,
                observed_at=None,
                confidence=1.0,
            )
        )

    statuses.append(
        SourceStatus(
            source=SOURCE,
            status="ok",
            detail=f"{provider} board, {len(jobs)} open roles, {len(signals)} signals",
            url=url,
        )
    )
    return signals, statuses
