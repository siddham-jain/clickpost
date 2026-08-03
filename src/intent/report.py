"""Export the run to files a sales team can actually open.

The database holds everything. These exports are the deliverables: a ranked CSV
for the CRM, a JSON dump with the full audit trail, a readable scoreboard and
one markdown file per outbound sequence.
"""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Iterable

from .config import Taxonomy
from .models import AccountCapture, AccountScore, OutboundSequence, utc_now


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", name.lower()).strip("_")


def write_scores(
    scores: list[AccountScore], captures: dict[str, AccountCapture], output_dir: Path
) -> dict[str, Path]:
    output_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, Path] = {}

    json_path = output_dir / "scored_accounts.json"
    json_path.write_text(
        json.dumps(
            {
                "generated_at": utc_now().isoformat(),
                "accounts": [score.to_dict() for score in scores],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    written["json"] = json_path

    csv_path = output_dir / "scored_accounts.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(
            [
                "rank",
                "account",
                "tier",
                "priority_score",
                "intent_score",
                "fit_score",
                "signals",
                "top_signal",
                "top_signal_points",
                "why",
                "caveats",
            ]
        )
        for rank, score in enumerate(scores, start=1):
            top = score.contributions[0] if score.contributions else None
            writer.writerow(
                [
                    rank,
                    score.account,
                    score.tier,
                    f"{score.priority_score:.1f}",
                    f"{score.intent_score:.1f}",
                    f"{score.fit_score:.1f}",
                    score.signal_count,
                    top.signal_type if top else "",
                    f"{top.points:.1f}" if top else "",
                    score.rationale[0] if score.rationale else "",
                    " | ".join(score.caveats),
                ]
            )
    written["csv"] = csv_path

    md_path = output_dir / "scoreboard.md"
    md_path.write_text(_scoreboard_markdown(scores, captures), encoding="utf-8")
    written["markdown"] = md_path
    return written


def _scoreboard_markdown(scores: list[AccountScore], captures: dict[str, AccountCapture]) -> str:
    lines = [
        "# Scored account list",
        "",
        f"Generated {utc_now().strftime('%Y-%m-%d %H:%M UTC')}. "
        "Priority equals intent scaled by ICP fit. Every point traces to one row of evidence.",
        "",
        "| Rank | Account | Tier | Priority | Intent | Fit | Signals | Strongest signal |",
        "| ---: | :--- | :---: | ---: | ---: | ---: | ---: | :--- |",
    ]
    for rank, score in enumerate(scores, start=1):
        top = score.contributions[0].signal_type if score.contributions else "none"
        lines.append(
            f"| {rank} | {score.account} | {score.tier} | {score.priority_score:.1f} | "
            f"{score.intent_score:.1f} | {score.fit_score:.1f} | {score.signal_count} | {top} |"
        )

    lines += ["", "## Why each account scored what it did", ""]
    for rank, score in enumerate(scores, start=1):
        lines.append(f"### {rank}. {score.account} ({score.tier}, priority {score.priority_score:.1f})")
        lines.append("")
        totals = ", ".join(
            f"{c.label} {c.capped:.1f} of {c.cap:.0f}" for c in score.categories if c.capped > 0
        )
        lines.append("Category totals: " + (totals or "nothing scored"))
        lines.append("")
        for line in score.rationale:
            lines.append(f"* {line}")
        if score.contributions:
            lines.append("")
            lines.append("| Signal | Points | Weight | Recency | Confidence | Evidence |")
            lines.append("| :--- | ---: | ---: | ---: | ---: | :--- |")
            for contribution in score.contributions[:8]:
                evidence = contribution.summary.replace("|", "/")
                url = contribution.url
                cell = f"[{evidence}]({url})" if url else evidence
                lines.append(
                    f"| {contribution.signal_type} | {contribution.points:.1f} | "
                    f"{contribution.weight:.0f} | {contribution.recency_multiplier:.2f} | "
                    f"{contribution.confidence:.2f} | {cell} |"
                )
        if score.caveats:
            lines.append("")
            lines.append("Caveats:")
            for caveat in score.caveats:
                lines.append(f"* {caveat}")
        capture = captures.get(score.account)
        if capture:
            lines.append("")
            lines.append("Source coverage: " + _coverage_line(capture))
        lines.append("")
    return "\n".join(lines)


def _coverage_line(capture: AccountCapture) -> str:
    parts = []
    for status in capture.coverage:
        parts.append(f"{status.source}={status.status}")
    return ", ".join(sorted(set(parts))) or "no sources ran"


def write_coverage(
    captures: Iterable[AccountCapture], taxonomy: Taxonomy, output_dir: Path
) -> Path:
    captures = list(captures)
    output_dir.mkdir(parents=True, exist_ok=True)
    path = output_dir / "coverage_report.md"

    by_source: dict[str, dict[str, int]] = {}
    for capture in captures:
        for status in capture.coverage:
            bucket = by_source.setdefault(status.source, {})
            bucket[status.status] = bucket.get(status.status, 0) + 1

    lines = [
        "# Capture coverage",
        "",
        f"Generated {utc_now().strftime('%Y-%m-%d %H:%M UTC')} across {len(captures)} accounts.",
        "",
        "## What each source managed",
        "",
        "| Source | ok | empty | not_found | blocked | error | skipped |",
        "| :--- | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for source in sorted(by_source):
        counts = by_source[source]
        lines.append(
            f"| {source} | {counts.get('ok', 0)} | {counts.get('empty', 0)} | "
            f"{counts.get('not_found', 0)} | {counts.get('blocked', 0)} | "
            f"{counts.get('error', 0)} | {counts.get('skipped', 0)} |"
        )

    not_collected = taxonomy.not_collected()
    if not_collected:
        lines += [
            "",
            "## Signal types defined but not collected",
            "",
            "These stay in the taxonomy because they are real buying signals. They are not in the "
            "score because no free and permitted source could supply them in this run.",
            "",
        ]
        for name, reason in not_collected.items():
            lines.append(f"* **{name}**: {reason}")

    lines += ["", "## Per account detail", ""]
    for capture in sorted(captures, key=lambda c: c.account.name):
        lines.append(f"### {capture.account.name}")
        lines.append("")
        for status in capture.coverage:
            detail = f" {status.detail}" if status.detail else ""
            lines.append(f"* `{status.source}` **{status.status}**{detail}")
        lines.append("")

    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def write_outbound(sequences: list[OutboundSequence], output_dir: Path) -> list[Path]:
    outbound_dir = output_dir / "outbound"
    outbound_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []

    for sequence in sequences:
        path = outbound_dir / f"{_slug(sequence.account)}.md"
        body = [
            f"# {sequence.account}",
            "",
            f"**Persona targeted:** {sequence.persona}  ",
            f"**Anchor signal:** `{sequence.anchor_signal}`  ",
            f"**Evidence:** {sequence.anchor_evidence}  ",
            f"**Source:** {sequence.anchor_url or 'not recorded'}  ",
            f"**Generated by:** {sequence.generator}",
            "",
            "## 1. LinkedIn message",
            "",
            sequence.linkedin_message,
            "",
            "## 2. Follow up email",
            "",
            f"**Subject:** {sequence.email_subject}",
            "",
            sequence.email_body,
            "",
        ]
        path.write_text("\n".join(body), encoding="utf-8")
        written.append(path)

    combined = output_dir / "outbound_sequences.json"
    combined.write_text(
        json.dumps(
            {
                "generated_at": utc_now().isoformat(),
                "sequences": [s.to_dict() for s in sequences],
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    written.append(combined)
    return written
