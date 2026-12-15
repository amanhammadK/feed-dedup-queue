"""Publishing calendar exporters for JSON, RFC 5545 ICS, and Markdown."""

from __future__ import annotations

import hashlib
import json
from datetime import timedelta, timezone

from feed_dedup_queue.models import SchedulePlan


def export_json(plan: SchedulePlan, *, indent: int = 2) -> str:
    """Export a SchedulePlan as formatted JSON."""
    return json.dumps(plan.to_dict(), indent=indent, ensure_ascii=False) + "\n"


def _escape_ics_text(value: str) -> str:
    return (
        value.replace("\\", "\\\\")
        .replace(";", "\\;")
        .replace(",", "\\,")
        .replace("\r\n", "\\n")
        .replace("\n", "\\n")
    )


def _fold_ics_line(line: str, limit: int = 75) -> str:
    """Fold a single iCalendar content line to <= 75 UTF-8 octets per RFC 5545."""
    raw = line.encode("utf-8")
    if len(raw) <= limit:
        return line

    chunks: list[str] = []
    buf: list[str] = []
    buf_bytes = 0
    current_limit = limit

    for ch in line:
        ch_bytes = len(ch.encode("utf-8"))
        if buf and buf_bytes + ch_bytes > current_limit:
            chunks.append("".join(buf))
            buf = [" ", ch]
            buf_bytes = 1 + ch_bytes
            current_limit = limit
        else:
            buf.append(ch)
            buf_bytes += ch_bytes
    if buf:
        chunks.append("".join(buf))
    return "\r\n".join(chunks)


def export_ics(plan: SchedulePlan, *, duration_minutes: int = 15) -> str:
    """Export a SchedulePlan as an RFC 5545 iCalendar (.ics) document."""
    dtstamp = plan.generated_from.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines: list[str] = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//feed-dedup-queue//Publishing Calendar//EN",
        "CALSCALE:GREGORIAN",
        "METHOD:PUBLISH",
        f"X-WR-TIMEZONE:{_escape_ics_text(plan.timezone)}",
    ]

    for slot in plan.slots:
        start_utc = slot.scheduled_at.astimezone(timezone.utc)
        end_utc = start_utc + timedelta(minutes=duration_minutes)
        uid_seed = f"{slot.item_id}|{slot.platform}|{start_utc.isoformat()}".encode()
        uid_hash = hashlib.sha256(uid_seed).hexdigest()[:16]
        uid = f"{uid_hash}@feed-dedup-queue"

        summary = _escape_ics_text(f"[{slot.platform}] {slot.title}")
        desc_parts = [f"Item ID: {slot.item_id}", f"Platform: {slot.platform}"]
        if slot.tags:
            desc_parts.append(f"Tags: {', '.join(slot.tags)}")
        if slot.pinned:
            desc_parts.append("Pinned: true")
        if slot.excerpt:
            desc_parts.append(f"Excerpt: {slot.excerpt}")
        description = _escape_ics_text("\n".join(desc_parts))

        lines.extend(
            [
                "BEGIN:VEVENT",
                f"UID:{uid}",
                f"DTSTAMP:{dtstamp}",
                f"DTSTART:{start_utc.strftime('%Y%m%dT%H%M%SZ')}",
                f"DTEND:{end_utc.strftime('%Y%m%dT%H%M%SZ')}",
                f"SUMMARY:{summary}",
                f"DESCRIPTION:{description}",
            ]
        )
        if slot.tags:
            categories = ",".join(_escape_ics_text(tag) for tag in slot.tags)
            lines.append(f"CATEGORIES:{categories}")
        lines.append("END:VEVENT")

    lines.append("END:VCALENDAR")
    folded = [_fold_ics_line(line) for line in lines]
    return "\r\n".join(folded) + "\r\n"


def _escape_md_cell(value: str) -> str:
    return value.replace("|", "\\|").replace("\n", " ").strip()


def export_markdown(plan: SchedulePlan) -> str:
    """Export a SchedulePlan as a clean Markdown publishing calendar."""
    lines: list[str] = [
        "# Publishing Calendar",
        "",
        f"- **Timezone:** `{plan.timezone}`",
        f"- **Window start:** `{plan.generated_from.isoformat()}`",
        f"- **Scheduled slots:** `{len(plan.slots)}`",
    ]
    if plan.skipped_items:
        lines.append(f"- **Skipped items:** `{', '.join(plan.skipped_items)}`")
    lines.append("")

    if not plan.slots:
        lines.append("_No items scheduled._")
        return "\n".join(lines) + "\n"

    lines.append("| Date | Time | Platform | Item ID | Title | Tags | Pinned |")
    lines.append("| --- | --- | --- | --- | --- | --- | --- |")

    for slot in plan.slots:
        date_str = slot.scheduled_at.strftime("%Y-%m-%d")
        time_str = slot.scheduled_at.strftime("%H:%M %Z").strip()
        tags_str = ", ".join(slot.tags) if slot.tags else "-"
        pinned_str = "yes" if slot.pinned else "no"
        lines.append(
            f"| {date_str} | {time_str} | `{slot.platform}` | `{_escape_md_cell(slot.item_id)}` "
            f"| {_escape_md_cell(slot.title)} | {_escape_md_cell(tags_str)} | {pinned_str} |"
        )

    if plan.burst_warnings:
        lines.extend(["", "## Burst Warnings", ""])
        for warn in plan.burst_warnings:
            lines.append(f"- {warn}")

    return "\n".join(lines) + "\n"


def export_plan(plan: SchedulePlan, fmt: str) -> str:
    """Dispatch SchedulePlan export by format name ('json', 'ics', or 'markdown')."""
    normalized = fmt.strip().lower()
    if normalized == "json":
        return export_json(plan)
    if normalized == "ics":
        return export_ics(plan)
    if normalized in ("md", "markdown"):
        return export_markdown(plan)
    raise ValueError(f"Unsupported export format {fmt!r}; expected json, ics, or markdown")
