"""Command line entry point.

    intent run           capture, score, activate and export in one go
    intent capture       layer 2 only
    intent score         layer 3 only, reads the latest capture from SQLite
    intent activate      layer 4 only
    intent coverage      what each source managed on the last run
    intent query         run raw SQL against the database
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from pathlib import Path

from . import report
from .activation import build_client, generate_sequence
from .capture import capture_all
from .config import DEFAULT_CONFIG_DIR, DEFAULT_DB_PATH, DEFAULT_OUTPUT_DIR, Settings, Taxonomy, load_accounts
from .db import Database
from .http import Fetcher
from .models import AccountCapture
from .scoring import score_all

DEFAULT_TOP_N = 5


def _settings_from_args(args: argparse.Namespace) -> Settings:
    settings = Settings(
        config_dir=Path(args.config_dir),
        db_path=Path(args.db),
        output_dir=Path(args.output),
    )
    if getattr(args, "workers", None):
        settings.workers = args.workers
    return settings


def _fetcher(db: Database, settings: Settings, refresh: bool = False) -> Fetcher:
    return Fetcher(
        db=db,
        user_agent=settings.user_agent,
        ttl_hours=0 if refresh else settings.cache_ttl_hours,
        timeout=settings.request_timeout,
        host_delay=settings.host_delay_seconds,
        host_delays=settings.host_delays,
    )


def _load_context(args: argparse.Namespace) -> tuple[Settings, Taxonomy]:
    settings = _settings_from_args(args)
    taxonomy = Taxonomy.load(settings.taxonomy_path)
    return settings, taxonomy


def cmd_capture(args: argparse.Namespace) -> int:
    settings, taxonomy = _load_context(args)
    accounts = load_accounts(settings.accounts_path)
    if args.only:
        wanted = {name.lower() for name in args.only}
        accounts = [a for a in accounts if a.name.lower() in wanted]
    if args.limit:
        accounts = accounts[: args.limit]
    if not accounts:
        print("No accounts matched.", file=sys.stderr)
        return 1

    with Database(settings.db_path) as db:
        db.upsert_accounts(accounts)
        run_id = db.start_run(note=f"capture {len(accounts)} accounts")
        fetcher = _fetcher(db, settings, refresh=args.refresh)
        print(f"Capturing {len(accounts)} accounts into run {run_id}. This hits live sources.")

        done = 0

        def progress(capture: AccountCapture) -> None:
            nonlocal done
            done += 1
            blocked = sum(1 for c in capture.coverage if c.status in {"blocked", "error"})
            flag = f", {blocked} source issues" if blocked else ""
            print(
                f"  [{done}/{len(accounts)}] {capture.account.name}: "
                f"{len(capture.signals)} signals{flag}"
            )

        captures = capture_all(accounts, fetcher, taxonomy, settings, db, run_id, progress)
        db.finish_run(run_id)

        total = sum(len(c.signals) for c in captures)
        print(f"Captured {total} signals across {len(captures)} accounts. Run id {run_id}.")
        path = report.write_coverage(captures, taxonomy, settings.output_dir)
        print(f"Coverage report: {path}")
        print(f"HTTP cache: {db.cache_stats()}")
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    settings, taxonomy = _load_context(args)
    with Database(settings.db_path) as db:
        run_id = args.run_id or db.latest_run()
        if run_id is None:
            print("No capture run found. Run `intent capture` first.", file=sys.stderr)
            return 1
        captures = db.load_captures(run_id)
        if not captures:
            print(f"Run {run_id} has no signals.", file=sys.stderr)
            return 1

        scores = score_all(captures, taxonomy)
        db.save_scores(run_id, scores)
        written = report.write_scores(
            scores, {c.account.name: c for c in captures}, settings.output_dir
        )
        print(f"Scored {len(scores)} accounts from run {run_id}.")
        for rank, score in enumerate(scores[:10], start=1):
            print(
                f"  {rank:>2}. {score.account:<20} priority {score.priority_score:>5.1f}  "
                f"intent {score.intent_score:>5.1f}  fit {score.fit_score:>5.1f}  tier {score.tier}"
            )
        for label, path in written.items():
            print(f"{label}: {path}")
    return 0


def cmd_activate(args: argparse.Namespace) -> int:
    settings, taxonomy = _load_context(args)
    with Database(settings.db_path) as db:
        run_id = args.run_id or db.latest_run()
        if run_id is None:
            print("No run found. Run `intent capture` first.", file=sys.stderr)
            return 1
        captures = {c.account.name: c for c in db.load_captures(run_id)}
        if not captures:
            print(f"Run {run_id} has no signals.", file=sys.stderr)
            return 1
        # Scoring is cheap and pure, so it is recomputed here rather than trusted
        # from a possibly stale scores table.
        scores = score_all(list(captures.values()), taxonomy)
        db.save_scores(run_id, scores)

        client = build_client(settings.llm)
        if client is None:
            print(
                "OPENROUTER_API_KEY is not set, so outbound falls back to the deterministic "
                "templates. Set the key to use the model."
            )
        else:
            print(f"Generating outbound with {settings.llm.model} through OpenRouter.")

        top = scores[: args.top]
        sequences = []
        for score in top:
            capture = captures[score.account]
            sequence = generate_sequence(score, capture, settings.llm, client)
            sequences.append(sequence)
            print(f"  {score.account}: persona {sequence.persona}, anchor {sequence.anchor_signal}, via {sequence.generator}")

        db.save_outbound(run_id, sequences)
        paths = report.write_outbound(sequences, settings.output_dir)
        print(f"Wrote {len(paths)} outbound files under {settings.output_dir / 'outbound'}.")
    return 0


def cmd_coverage(args: argparse.Namespace) -> int:
    settings, taxonomy = _load_context(args)
    with Database(settings.db_path) as db:
        run_id = args.run_id or db.latest_run()
        if run_id is None:
            print("No run found.", file=sys.stderr)
            return 1
        captures = db.load_captures(run_id)
        path = report.write_coverage(captures, taxonomy, settings.output_dir)
        print(f"Coverage for run {run_id}: {path}")
        for capture in captures:
            issues = [c for c in capture.coverage if c.status in {"blocked", "error", "not_found"}]
            if issues:
                print(f"  {capture.account.name}: " + "; ".join(f"{i.source} {i.status}" for i in issues))
    return 0


def cmd_query(args: argparse.Namespace) -> int:
    settings = _settings_from_args(args)
    with Database(settings.db_path) as db:
        try:
            rows = db.conn.execute(args.sql).fetchall()
        except sqlite3.Error as exc:
            print(f"SQL error: {exc}", file=sys.stderr)
            return 1
        for row in rows:
            print(" | ".join(str(value) for value in tuple(row)))
        print(f"({len(rows)} rows)")
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    for step in (cmd_capture, cmd_score, cmd_activate):
        code = step(args)
        if code != 0:
            return code
        print("")
    settings = _settings_from_args(args)
    print(f"Done. Deliverables are in {settings.output_dir}.")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="intent",
        description="Intent capture and outbound activation for the ClickPost ICP.",
    )
    parser.add_argument("--db", default=str(DEFAULT_DB_PATH), help="SQLite database path")
    parser.add_argument("--config-dir", default=str(DEFAULT_CONFIG_DIR), help="config directory")
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT_DIR), help="output directory")

    subparsers = parser.add_subparsers(dest="command", required=True)

    def add_capture_args(sub: argparse.ArgumentParser) -> None:
        sub.add_argument("--limit", type=int, default=0, help="only the first N accounts")
        sub.add_argument("--only", nargs="*", default=[], help="only these account names")
        sub.add_argument("--refresh", action="store_true", help="ignore the HTTP cache")
        sub.add_argument("--workers", type=int, default=0, help="parallel accounts")

    capture = subparsers.add_parser("capture", help="layer 2, pull signals from public sources")
    add_capture_args(capture)
    capture.set_defaults(func=cmd_capture)

    score = subparsers.add_parser("score", help="layer 3, score and rank the captured signals")
    score.add_argument("--run-id", type=int, default=0)
    score.set_defaults(func=cmd_score)

    activate = subparsers.add_parser("activate", help="layer 4, generate outbound for the top accounts")
    activate.add_argument("--run-id", type=int, default=0)
    activate.add_argument("--top", type=int, default=DEFAULT_TOP_N)
    activate.set_defaults(func=cmd_activate)

    coverage = subparsers.add_parser("coverage", help="what each source managed on a run")
    coverage.add_argument("--run-id", type=int, default=0)
    coverage.set_defaults(func=cmd_coverage)

    query = subparsers.add_parser("query", help="run SQL against the run database")
    query.add_argument("sql")
    query.set_defaults(func=cmd_query)

    run = subparsers.add_parser("run", help="capture, score and activate end to end")
    add_capture_args(run)
    run.add_argument("--top", type=int, default=DEFAULT_TOP_N)
    run.add_argument("--run-id", type=int, default=0)
    run.set_defaults(func=cmd_run)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
