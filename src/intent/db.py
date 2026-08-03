"""SQLite persistence for the whole pipeline.

Everything the pipeline touches lives in one file, data/intent.db:

  http_cache   raw responses, so a rerun costs nothing and stays reproducible
  runs         one row per pipeline execution
  accounts     the working set
  signals      captured evidence, one row per observation
  coverage     what each source managed to do per account, failures included
  scores       scoring output with the full audit trail as JSON
  outbound     generated sequences

The exported files under output/ are deliverables. The database is the source of
truth, so any run can be reopened, diffed or re queried later with plain SQL.
"""

from __future__ import annotations

import gzip
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable

from .models import (
    Account,
    AccountCapture,
    AccountScore,
    OutboundSequence,
    Signal,
    SourceStatus,
    utc_now,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS http_cache (
    url_hash   TEXT PRIMARY KEY,
    url        TEXT NOT NULL,
    status     INTEGER NOT NULL,
    fetched_at TEXT NOT NULL,
    body       BLOB,
    error      TEXT
);

CREATE TABLE IF NOT EXISTS runs (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at  TEXT NOT NULL,
    finished_at TEXT,
    note        TEXT
);

CREATE TABLE IF NOT EXISTS accounts (
    name           TEXT PRIMARY KEY,
    domain         TEXT NOT NULL,
    vertical       TEXT NOT NULL,
    ownership      TEXT NOT NULL,
    ownership_note TEXT,
    verified       INTEGER NOT NULL DEFAULT 0,
    ats            TEXT,
    aliases        TEXT
);

CREATE TABLE IF NOT EXISTS signals (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id      INTEGER NOT NULL REFERENCES runs(id),
    account     TEXT NOT NULL,
    signal_type TEXT NOT NULL,
    summary     TEXT NOT NULL,
    evidence    TEXT,
    source      TEXT NOT NULL,
    url         TEXT,
    observed_at TEXT,
    confidence  REAL NOT NULL DEFAULT 1.0,
    UNIQUE (run_id, account, signal_type, url, summary)
);
CREATE INDEX IF NOT EXISTS idx_signals_run_account ON signals (run_id, account);

CREATE TABLE IF NOT EXISTS coverage (
    id      INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id  INTEGER NOT NULL REFERENCES runs(id),
    account TEXT NOT NULL,
    source  TEXT NOT NULL,
    status  TEXT NOT NULL,
    detail  TEXT,
    url     TEXT
);
CREATE INDEX IF NOT EXISTS idx_coverage_run ON coverage (run_id);

CREATE TABLE IF NOT EXISTS scores (
    run_id         INTEGER NOT NULL REFERENCES runs(id),
    account        TEXT NOT NULL,
    intent_score   REAL NOT NULL,
    fit_score      REAL NOT NULL,
    priority_score REAL NOT NULL,
    tier           TEXT NOT NULL,
    signal_count   INTEGER NOT NULL,
    categories     TEXT NOT NULL,
    contributions  TEXT NOT NULL,
    rationale      TEXT NOT NULL,
    caveats        TEXT NOT NULL,
    PRIMARY KEY (run_id, account)
);

CREATE TABLE IF NOT EXISTS outbound (
    run_id          INTEGER NOT NULL REFERENCES runs(id),
    account         TEXT NOT NULL,
    persona         TEXT NOT NULL,
    anchor_signal   TEXT NOT NULL,
    anchor_evidence TEXT,
    anchor_url      TEXT,
    linkedin        TEXT NOT NULL,
    email_subject   TEXT NOT NULL,
    email_body      TEXT NOT NULL,
    generator       TEXT NOT NULL,
    PRIMARY KEY (run_id, account)
);
"""


class Database:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(self.path, timeout=30, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA synchronous=NORMAL")
        self.conn.executescript(SCHEMA)
        self.conn.commit()
        # Capture runs accounts in parallel and they all share this connection,
        # so every statement goes through one lock.
        self._lock = threading.Lock()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # HTTP cache ---------------------------------------------------------

    def cache_get(self, url_hash: str) -> dict[str, Any] | None:
        with self._lock:
            row = self.conn.execute(
                "SELECT url, status, fetched_at, body, error FROM http_cache WHERE url_hash = ?",
                (url_hash,),
            ).fetchone()
        if row is None:
            return None
        body = gzip.decompress(row["body"]).decode("utf-8", "ignore") if row["body"] else ""
        return {
            "url": row["url"],
            "status": row["status"],
            "fetched_at": row["fetched_at"],
            "text": body,
            "error": row["error"] or "",
        }

    def cache_put(self, url_hash: str, url: str, status: int, text: str, error: str = "") -> None:
        blob = gzip.compress(text.encode("utf-8", "ignore")) if text else None
        with self._lock, self.conn:
            self.conn.execute(
                "INSERT OR REPLACE INTO http_cache (url_hash, url, status, fetched_at, body, error)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                (url_hash, url, status, utc_now().isoformat(), blob, error or None),
            )

    def cache_stats(self) -> dict[str, Any]:
        row = self.conn.execute(
            "SELECT COUNT(*) AS n, COALESCE(SUM(LENGTH(body)), 0) AS bytes FROM http_cache"
        ).fetchone()
        return {"entries": row["n"], "compressed_bytes": row["bytes"]}

    # Runs ---------------------------------------------------------------

    def start_run(self, note: str = "") -> int:
        with self._lock, self.conn:
            cur = self.conn.execute(
                "INSERT INTO runs (started_at, note) VALUES (?, ?)",
                (utc_now().isoformat(), note),
            )
        return int(cur.lastrowid)

    def finish_run(self, run_id: int) -> None:
        with self._lock, self.conn:
            self.conn.execute(
                "UPDATE runs SET finished_at = ? WHERE id = ?",
                (utc_now().isoformat(), run_id),
            )

    def latest_run(self, require_signals: bool = True) -> int | None:
        query = "SELECT id FROM runs ORDER BY id DESC LIMIT 1"
        if require_signals:
            query = (
                "SELECT r.id FROM runs r JOIN signals s ON s.run_id = r.id "
                "GROUP BY r.id ORDER BY r.id DESC LIMIT 1"
            )
        row = self.conn.execute(query).fetchone()
        return int(row["id"]) if row else None

    def run_started_at(self, run_id: int) -> str:
        row = self.conn.execute("SELECT started_at FROM runs WHERE id = ?", (run_id,)).fetchone()
        return row["started_at"] if row else ""

    # Accounts -----------------------------------------------------------

    def upsert_accounts(self, accounts: Iterable[Account]) -> None:
        with self._lock, self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO accounts"
                " (name, domain, vertical, ownership, ownership_note, verified, ats, aliases)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        a.name,
                        a.domain,
                        a.vertical,
                        a.ownership,
                        a.ownership_note,
                        int(a.verified),
                        json.dumps(a.ats) if a.ats else None,
                        json.dumps(a.aliases),
                    )
                    for a in accounts
                ],
            )

    def load_account(self, name: str) -> Account | None:
        row = self.conn.execute("SELECT * FROM accounts WHERE name = ?", (name,)).fetchone()
        if row is None:
            return None
        return Account(
            name=row["name"],
            domain=row["domain"],
            vertical=row["vertical"],
            ownership=row["ownership"],
            ownership_note=row["ownership_note"] or "",
            verified=bool(row["verified"]),
            ats=json.loads(row["ats"]) if row["ats"] else None,
            aliases=json.loads(row["aliases"]) if row["aliases"] else [],
        )

    # Capture ------------------------------------------------------------

    def save_capture(self, run_id: int, capture: AccountCapture) -> None:
        with self._lock, self.conn:
            self.conn.executemany(
                "INSERT OR IGNORE INTO signals"
                " (run_id, account, signal_type, summary, evidence, source, url, observed_at, confidence)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        run_id,
                        s.account,
                        s.signal_type,
                        s.summary,
                        s.evidence,
                        s.source,
                        s.url,
                        s.observed_at,
                        s.confidence,
                    )
                    for s in capture.signals
                ],
            )
            self.conn.executemany(
                "INSERT INTO coverage (run_id, account, source, status, detail, url)"
                " VALUES (?, ?, ?, ?, ?, ?)",
                [
                    (run_id, capture.account.name, c.source, c.status, c.detail, c.url)
                    for c in capture.coverage
                ],
            )

    def load_captures(self, run_id: int) -> list[AccountCapture]:
        signals: dict[str, list[Signal]] = {}
        for row in self.conn.execute(
            "SELECT * FROM signals WHERE run_id = ? ORDER BY account, signal_type", (run_id,)
        ):
            signals.setdefault(row["account"], []).append(
                Signal(
                    account=row["account"],
                    signal_type=row["signal_type"],
                    summary=row["summary"],
                    evidence=row["evidence"] or "",
                    source=row["source"],
                    url=row["url"] or "",
                    observed_at=row["observed_at"],
                    confidence=row["confidence"],
                )
            )
        coverage: dict[str, list[SourceStatus]] = {}
        for row in self.conn.execute("SELECT * FROM coverage WHERE run_id = ?", (run_id,)):
            coverage.setdefault(row["account"], []).append(
                SourceStatus(
                    source=row["source"],
                    status=row["status"],
                    detail=row["detail"] or "",
                    url=row["url"] or "",
                )
            )
        names = sorted(set(signals) | set(coverage))
        captures = []
        for name in names:
            account = self.load_account(name)
            if account is None:
                continue
            captures.append(
                AccountCapture(
                    account=account,
                    signals=signals.get(name, []),
                    coverage=coverage.get(name, []),
                )
            )
        return captures

    # Scores -------------------------------------------------------------

    def save_scores(self, run_id: int, scores: Iterable[AccountScore]) -> None:
        with self._lock, self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO scores"
                " (run_id, account, intent_score, fit_score, priority_score, tier,"
                "  signal_count, categories, contributions, rationale, caveats)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        run_id,
                        s.account,
                        s.intent_score,
                        s.fit_score,
                        s.priority_score,
                        s.tier,
                        s.signal_count,
                        json.dumps([c.to_dict() for c in s.categories]),
                        json.dumps([c.to_dict() for c in s.contributions]),
                        json.dumps(s.rationale),
                        json.dumps(s.caveats),
                    )
                    for s in scores
                ],
            )

    def load_scores(self, run_id: int) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM scores WHERE run_id = ? ORDER BY priority_score DESC", (run_id,)
        ).fetchall()
        out = []
        for row in rows:
            out.append(
                {
                    "account": row["account"],
                    "intent_score": row["intent_score"],
                    "fit_score": row["fit_score"],
                    "priority_score": row["priority_score"],
                    "tier": row["tier"],
                    "signal_count": row["signal_count"],
                    "categories": json.loads(row["categories"]),
                    "contributions": json.loads(row["contributions"]),
                    "rationale": json.loads(row["rationale"]),
                    "caveats": json.loads(row["caveats"]),
                }
            )
        return out

    # Outbound -----------------------------------------------------------

    def save_outbound(self, run_id: int, sequences: Iterable[OutboundSequence]) -> None:
        with self._lock, self.conn:
            self.conn.executemany(
                "INSERT OR REPLACE INTO outbound"
                " (run_id, account, persona, anchor_signal, anchor_evidence, anchor_url,"
                "  linkedin, email_subject, email_body, generator)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                [
                    (
                        run_id,
                        s.account,
                        s.persona,
                        s.anchor_signal,
                        s.anchor_evidence,
                        s.anchor_url,
                        s.linkedin_message,
                        s.email_subject,
                        s.email_body,
                        s.generator,
                    )
                    for s in sequences
                ],
            )

    def load_outbound(self, run_id: int) -> list[OutboundSequence]:
        rows = self.conn.execute("SELECT * FROM outbound WHERE run_id = ?", (run_id,)).fetchall()
        return [
            OutboundSequence(
                account=r["account"],
                persona=r["persona"],
                anchor_signal=r["anchor_signal"],
                anchor_evidence=r["anchor_evidence"] or "",
                anchor_url=r["anchor_url"] or "",
                linkedin_message=r["linkedin"],
                email_subject=r["email_subject"],
                email_body=r["email_body"],
                generator=r["generator"],
            )
            for r in rows
        ]
