"""Layer 2. Run every source against every account and persist what came back.

Design rules that matter more than the individual sources:

* A source that fails records a coverage row and returns nothing. It never
  raises into the run, because partial coverage with an honest note is more
  useful than a pipeline that stops on the first bot wall.
* Accounts run in parallel, hosts are serialised inside the fetcher, so the
  concurrency never turns into a burst against one site.
"""

from __future__ import annotations

import concurrent.futures
from typing import Callable, Iterable

from .config import Settings, Taxonomy
from .db import Database
from .http import Fetcher
from .models import Account, AccountCapture, Signal, SourceStatus
from .sources import jobs, news, newsroom, policy, techstack

CollectFn = Callable[
    [Account, Fetcher, Taxonomy, Settings], tuple[list[Signal], list[SourceStatus]]
]

SOURCES: list[tuple[str, CollectFn]] = [
    ("tech_stack", techstack.collect),
    ("returns_policy", policy.collect),
    ("job_boards", jobs.collect),
    ("brand_newsroom", newsroom.collect),
    ("gdelt_news", news.collect),
]


def capture_account(
    account: Account, fetcher: Fetcher, taxonomy: Taxonomy, settings: Settings
) -> AccountCapture:
    capture = AccountCapture(account=account)
    for name, collect in SOURCES:
        try:
            signals, statuses = collect(account, fetcher, taxonomy, settings)
        except Exception as exc:  # a broken source must not take the run down
            capture.coverage.append(
                SourceStatus(
                    source=name,
                    status="error",
                    detail=f"{type(exc).__name__}: {exc}",
                )
            )
            continue
        capture.signals.extend(s for s in signals if s.signal_type in taxonomy.signals)
        capture.coverage.extend(statuses)
    return capture


def capture_all(
    accounts: Iterable[Account],
    fetcher: Fetcher,
    taxonomy: Taxonomy,
    settings: Settings,
    db: Database,
    run_id: int,
    on_done: Callable[[AccountCapture], None] | None = None,
) -> list[AccountCapture]:
    accounts = list(accounts)
    captures: list[AccountCapture] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=settings.workers) as pool:
        futures = {
            pool.submit(capture_account, account, fetcher, taxonomy, settings): account
            for account in accounts
        }
        for future in concurrent.futures.as_completed(futures):
            account = futures[future]
            try:
                capture = future.result()
            except Exception as exc:
                capture = AccountCapture(
                    account=account,
                    coverage=[
                        SourceStatus(
                            source="pipeline",
                            status="error",
                            detail=f"{type(exc).__name__}: {exc}",
                        )
                    ],
                )
            db.save_capture(run_id, capture)
            captures.append(capture)
            if on_done:
                on_done(capture)
    captures.sort(key=lambda c: c.account.name)
    return captures
