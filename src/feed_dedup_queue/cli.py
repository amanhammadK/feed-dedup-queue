"""Command-line interface for feed-dedup-queue."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from feed_dedup_queue import __version__
from feed_dedup_queue.dedup import find_duplicate_clusters, find_near_duplicates
from feed_dedup_queue.exporter import export_plan
from feed_dedup_queue.loader import QueueLoadError, load_queue, parse_iso_datetime
from feed_dedup_queue.models import ValidationReport
from feed_dedup_queue.platforms import PLATFORMS
from feed_dedup_queue.scheduler import schedule_queue
from feed_dedup_queue.validator import sanitize_queue_urls, validate_queue


def _format_validation_text(report: ValidationReport) -> str:
    lines: list[str] = [
        f"Checked {report.items_checked} queue item(s): "
        f"{report.error_count} error(s), {report.warning_count} warning(s)."
    ]
    if report.issues:
        lines.append("")
        for issue in report.issues:
            tag = issue.severity.value.upper()
            plat = f" [{issue.platform}]" if issue.platform else ""
            lines.append(f"{tag:<7} {issue.item_id}{plat} ({issue.rule}): {issue.message}")
    return "\n".join(lines) + "\n"


def _cmd_validate(args: argparse.Namespace) -> int:
    items = load_queue(args.path)
    report = validate_queue(
        items,
        check_duplicates=not args.no_dedup,
        dup_threshold=args.dup_threshold,
        dup_error_threshold=args.dup_error_threshold,
        shingle_size=args.shingle_size,
        remove_stopwords=args.remove_stopwords,
    )
    if args.format == "json":
        sys.stdout.write(json.dumps(report.to_dict(), indent=2, ensure_ascii=False) + "\n")
    else:
        sys.stdout.write(_format_validation_text(report))

    return 0 if report.passed(strict=args.strict) else 1


def _cmd_dedup(args: argparse.Namespace) -> int:
    items = load_queue(args.path)
    matches = find_near_duplicates(
        items,
        threshold=args.threshold,
        shingle_size=args.shingle_size,
        remove_stopwords=args.remove_stopwords,
    )
    clusters = find_duplicate_clusters(matches)

    if args.format == "json":
        payload = {
            "items_scanned": len(items),
            "threshold": args.threshold,
            "shingle_size": args.shingle_size,
            "matches": [m.to_dict() for m in matches],
            "clusters": [list(c) for c in clusters],
        }
        sys.stdout.write(json.dumps(payload, indent=2, ensure_ascii=False) + "\n")
    else:
        lines = [
            f"Scanned {len(items)} item(s) "
            f"(shingle_size={args.shingle_size}, threshold={args.threshold:.2f}): "
            f"{len(matches)} near-duplicate pair(s)."
        ]
        if matches:
            lines.append("")
            for m in matches:
                tags = f" | shared tags: {', '.join(m.shared_tags)}" if m.shared_tags else ""
                lines.append(
                    f"  {m.jaccard:.2f}  {m.item_a} <-> {m.item_b} "
                    f"({m.shared_shingles}/{m.union_shingles} shingles{tags})"
                )
        if clusters:
            lines.append("")
            lines.append("Clusters:")
            for idx, cluster in enumerate(clusters, start=1):
                lines.append(f"  {idx}. {', '.join(cluster)}")
        sys.stdout.write("\n".join(lines) + "\n")

    if args.fail_on_match and matches:
        return 1
    return 0


def _cmd_schedule(args: argparse.Namespace) -> int:
    items = load_queue(args.path)
    start_dt = parse_iso_datetime(args.start, source="--start") if args.start else None
    window = (args.window_start, args.window_end)

    plan = schedule_queue(
        items,
        start=start_dt,
        tz_name=args.tz,
        weekdays_only=args.weekdays_only,
        window_hours=window,
        min_gap_override=args.min_gap,
        topic_gap_hours=args.topic_gap,
        cross_platform_gap_minutes=args.cross_gap,
        include_drafts=args.include_drafts,
    )
    rendered = export_plan(plan, args.format)

    if args.output:
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        # Preserve CRLF line endings when writing RFC 5545 ICS files.
        out_path.write_bytes(rendered.encode("utf-8"))
        sys.stderr.write(f"Wrote {len(plan.slots)} slot(s) ({args.format}) to {out_path}\n")
    else:
        sys.stdout.write(rendered)

    return 0


def _cmd_sanitize_urls(args: argparse.Namespace) -> int:
    items = load_queue(args.path)
    findings = sanitize_queue_urls(items)

    if args.format == "json":
        sys.stdout.write(json.dumps(findings, indent=2, ensure_ascii=False) + "\n")
    else:
        if not findings:
            sys.stdout.write(f"Checked {len(items)} item(s): no tracking parameters found.\n")
        else:
            lines = [f"Found {len(findings)} URL(s) with tracking parameters:"]
            for entry in findings:
                params = ", ".join(entry["removed_params"])  # type: ignore[arg-type]
                lines.append(f"  {entry['item_id']}: removed [{params}]")
                lines.append(f"    before: {entry['original_url']}")
                lines.append(f"    after:  {entry['cleaned_url']}")
            sys.stdout.write("\n".join(lines) + "\n")

    if args.check and findings:
        return 1
    return 0


def _cmd_platforms(args: argparse.Namespace) -> int:
    specs = [PLATFORMS[name] for name in sorted(PLATFORMS)]
    if args.format == "json":
        sys.stdout.write(
            json.dumps([s.to_dict() for s in specs], indent=2, ensure_ascii=False) + "\n"
        )
        return 0

    lines = [
        "PLATFORM     GRAPHEMES   BYTES    URL_LEN  MIN_GAP_H  MAX/DAY  DEFAULT_HOURS",
        "-----------  ----------  -------  -------  ---------  -------  -------------",
    ]
    for s in specs:
        g_str = str(s.max_graphemes) if s.max_graphemes is not None else "-"
        b_str = str(s.max_bytes) if s.max_bytes is not None else "-"
        u_str = str(s.url_counted_length) if s.url_counted_length is not None else "raw"
        h_str = ",".join(f"{h:02d}:00" for h in s.default_hours)
        lines.append(
            f"{s.name:<11}  {g_str:>10}  {b_str:>7}  {u_str:>7}  "
            f"{s.min_gap_hours:>9.1f}  {s.max_per_day:>7}  {h_str}"
        )
    sys.stdout.write("\n".join(lines) + "\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Build the top-level argparse parser for feed-dedup-queue."""
    parser = argparse.ArgumentParser(
        prog="feed-dedup-queue",
        description=(
            "Deterministic publishing queue validator, near-duplicate detector, "
            "and anti-burst cadence scheduler."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )

    subparsers = parser.add_subparsers(dest="command", required=True)

    # validate
    p_val = subparsers.add_parser(
        "validate",
        help="Validate per-platform limits, URL hygiene, alt-text, and near-duplicates",
    )
    p_val.add_argument("path", help="Path to a queue JSON file, Markdown file, or directory")
    p_val.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text)",
    )
    p_val.add_argument(
        "--dup-threshold",
        type=float,
        default=0.35,
        help="Jaccard similarity warning threshold for near-duplicates (default: 0.35)",
    )
    p_val.add_argument(
        "--dup-error-threshold",
        type=float,
        default=0.70,
        help="Jaccard similarity error threshold for near-duplicates (default: 0.70)",
    )
    p_val.add_argument(
        "--shingle-size",
        type=int,
        default=3,
        help="Word shingle size k for duplicate detection (default: 3)",
    )
    p_val.add_argument(
        "--remove-stopwords",
        action="store_true",
        help="Strip common English stopwords before building shingles",
    )
    p_val.add_argument(
        "--no-dedup",
        action="store_true",
        help="Skip near-duplicate checks during validation",
    )
    p_val.add_argument(
        "--strict",
        action="store_true",
        help="Treat warnings as failures (exit code 1)",
    )
    p_val.set_defaults(handler=_cmd_validate)

    # dedup
    p_dedup = subparsers.add_parser(
        "dedup",
        help="Detect near-duplicate posts via word shingle Jaccard similarity",
    )
    p_dedup.add_argument("path", help="Path to a queue JSON file, Markdown file, or directory")
    p_dedup.add_argument(
        "--threshold",
        type=float,
        default=0.35,
        help="Minimum Jaccard similarity to report (default: 0.35)",
    )
    p_dedup.add_argument(
        "--shingle-size",
        type=int,
        default=3,
        help="Word shingle size k (default: 3)",
    )
    p_dedup.add_argument(
        "--remove-stopwords",
        action="store_true",
        help="Strip common English stopwords before building shingles",
    )
    p_dedup.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text)",
    )
    p_dedup.add_argument(
        "--fail-on-match",
        action="store_true",
        help="Exit with code 1 if any near-duplicate pair is found",
    )
    p_dedup.set_defaults(handler=_cmd_dedup)

    # schedule
    p_sched = subparsers.add_parser(
        "schedule",
        help="Build an anti-burst publishing calendar and export as Markdown, JSON, or ICS",
    )
    p_sched.add_argument("path", help="Path to a queue JSON file, Markdown file, or directory")
    p_sched.add_argument(
        "--start",
        default=None,
        help="ISO-8601 window start timestamp (default: next top-of-hour in --tz)",
    )
    p_sched.add_argument(
        "--tz",
        default="UTC",
        help="Target IANA timezone or fixed offset like '+05:00' (default: UTC)",
    )
    p_sched.add_argument(
        "--weekdays-only",
        action="store_true",
        help="Schedule unpinned slots on Monday-Friday only",
    )
    p_sched.add_argument(
        "--window-start",
        type=int,
        default=8,
        help="Earliest local posting hour 0-23 (default: 8)",
    )
    p_sched.add_argument(
        "--window-end",
        type=int,
        default=20,
        help="Latest local posting hour 0-23 (default: 20)",
    )
    p_sched.add_argument(
        "--min-gap",
        type=float,
        default=None,
        help="Override per-platform minimum gap in hours",
    )
    p_sched.add_argument(
        "--topic-gap",
        type=float,
        default=24.0,
        help="Minimum hours between posts sharing a tag on the same platform (default: 24.0)",
    )
    p_sched.add_argument(
        "--cross-gap",
        type=int,
        default=30,
        help="Minimum minutes between posts across different platforms (default: 30)",
    )
    p_sched.add_argument(
        "--include-drafts",
        action="store_true",
        help="Include items with status 'draft' in the schedule",
    )
    p_sched.add_argument(
        "--format",
        choices=("markdown", "json", "ics"),
        default="markdown",
        help="Calendar export format (default: markdown)",
    )
    p_sched.add_argument(
        "--output",
        "-o",
        default=None,
        help="Write exported calendar to file instead of stdout",
    )
    p_sched.set_defaults(handler=_cmd_schedule)

    # sanitize-urls
    p_san = subparsers.add_parser(
        "sanitize-urls",
        help="Report URLs containing tracking parameters and their cleaned equivalents",
    )
    p_san.add_argument("path", help="Path to a queue JSON file, Markdown file, or directory")
    p_san.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text)",
    )
    p_san.add_argument(
        "--check",
        action="store_true",
        help="Exit with code 1 if any URL contains tracking parameters",
    )
    p_san.set_defaults(handler=_cmd_sanitize_urls)

    # platforms
    p_plat = subparsers.add_parser(
        "platforms",
        help="Display supported platform character/byte limits and default cadence rules",
    )
    p_plat.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="Output format (default: text)",
    )
    p_plat.set_defaults(handler=_cmd_platforms)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Entry point for the feed-dedup-queue CLI."""
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        return int(args.handler(args))
    except (QueueLoadError, ValueError, RuntimeError) as exc:
        sys.stderr.write(f"error: {exc}\n")
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
