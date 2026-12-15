"""Tests for cadence scheduling, timezone handling, anti-burst checks, and exporters."""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest

from feed_dedup_queue.exporter import export_ics, export_json, export_markdown, export_plan
from feed_dedup_queue.models import QueueItem, ScheduledSlot
from feed_dedup_queue.scheduler import detect_bursts, resolve_timezone, schedule_queue


def test_resolve_timezone_supports_utc_offsets_and_iana() -> None:
    assert resolve_timezone("UTC") == timezone.utc
    tz_pk = resolve_timezone("+05:00")
    assert datetime(2026, 6, 1, 10, 0, tzinfo=tz_pk).utcoffset().total_seconds() == 5 * 3600

    tz_ny = resolve_timezone("America/New_York")
    assert tz_ny is not None

    with pytest.raises(ValueError, match="Unknown or unavailable timezone"):
        resolve_timezone("Mars/Olympus_Mons")


def test_scheduler_enforces_platform_gaps_daily_caps_and_cross_platform_separation() -> None:
    items = [
        QueueItem(
            id=f"post-{i}",
            title=f"Engineering Note {i}",
            body=f"Distinct post number {i} covering module {i}.",
            platforms=("linkedin", "x"),
            tags=("architecture",) if i % 2 == 0 else ("testing",),
        )
        for i in range(1, 5)
    ]
    start = datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc)  # Monday
    plan = schedule_queue(
        items,
        start=start,
        tz_name="UTC",
        weekdays_only=True,
        topic_gap_hours=24.0,
        cross_platform_gap_minutes=30,
    )

    assert len(plan.slots) == 8
    assert plan.burst_warnings == ()

    # Verify weekday-only constraint
    for slot in plan.slots:
        assert slot.scheduled_at.weekday() < 5

    # Verify LinkedIn max 1/day and >= 18h apart
    li_slots = [s for s in plan.slots if s.platform == "linkedin"]
    assert len(li_slots) == 4
    assert len({s.scheduled_at.date() for s in li_slots}) == 4
    for a, b in zip(li_slots, li_slots[1:], strict=False):
        assert (b.scheduled_at - a.scheduled_at).total_seconds() >= 18 * 3600

    # Verify X >= 3h apart
    x_slots = [s for s in plan.slots if s.platform == "x"]
    for a, b in zip(x_slots, x_slots[1:], strict=False):
        assert (b.scheduled_at - a.scheduled_at).total_seconds() >= 3 * 3600

    # Verify cross-platform >= 30m apart
    for a, b in zip(plan.slots, plan.slots[1:], strict=False):
        if a.platform != b.platform:
            assert (b.scheduled_at - a.scheduled_at).total_seconds() >= 30 * 60


def test_scheduler_respects_pinned_slots_priority_and_skips_drafts_and_published() -> None:
    pinned_time = datetime(2026, 6, 2, 9, 0, tzinfo=timezone.utc)
    items = [
        QueueItem(
            id="pinned-1",
            title="Release Announcement",
            body="Announcing v1.0 release.",
            platforms=("linkedin",),
            scheduled_at=pinned_time,
            pinned=True,
        ),
        QueueItem(
            id="normal-1",
            title="Low priority",
            body="Regular weekly note.",
            platforms=("linkedin",),
            priority=1,
        ),
        QueueItem(
            id="urgent-1",
            title="High priority",
            body="Important architecture post.",
            platforms=("linkedin",),
            priority=10,
        ),
        QueueItem(
            id="draft-1",
            title="WIP",
            body="Still drafting.",
            platforms=("linkedin",),
            status="draft",
        ),
        QueueItem(
            id="done-1",
            title="Already live",
            body="Published last week.",
            platforms=("linkedin",),
            status="published",
        ),
    ]

    plan = schedule_queue(
        items,
        start=datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc),
        tz_name="UTC",
    )
    assert set(plan.skipped_items) == {"draft-1", "done-1"}
    by_id = {s.item_id: s for s in plan.slots}
    assert by_id["pinned-1"].scheduled_at == pinned_time
    assert by_id["pinned-1"].pinned is True
    # High-priority item schedules before lower-priority item
    assert by_id["urgent-1"].scheduled_at < by_id["normal-1"].scheduled_at
    # Dynamic slots must not collide with the pinned day on LinkedIn (max 1/day)
    assert by_id["urgent-1"].scheduled_at.date() != pinned_time.date()
    assert by_id["normal-1"].scheduled_at.date() != pinned_time.date()


def test_detect_bursts_flags_clustered_manual_slots() -> None:
    base = datetime(2026, 6, 1, 10, 0, tzinfo=timezone.utc)
    slots = [
        ScheduledSlot(item_id="a", platform="x", scheduled_at=base, title="A"),
        ScheduledSlot(
            item_id="b",
            platform="x",
            scheduled_at=base.replace(hour=10, minute=20),
            title="B",
        ),
        ScheduledSlot(
            item_id="c",
            platform="bluesky",
            scheduled_at=base.replace(hour=10, minute=25),
            title="C",
        ),
    ]
    warnings = detect_bursts(slots, cross_platform_gap_minutes=30)
    assert any("Burst on x" in w for w in warnings)
    assert any("Cross-platform burst" in w for w in warnings)


def test_exporters_json_ics_and_markdown() -> None:
    items = [
        QueueItem(
            id="note-1",
            title=(
                "Long title with, comma; semicolon and extra words to verify RFC 5545 line folding"
            ),
            body="Detailed body text explaining deterministic queue scheduling across timezones.",
            platforms=("linkedin", "mastodon"),
            tags=("python", "automation"),
        )
    ]
    plan = schedule_queue(
        items,
        start=datetime(2026, 6, 1, 8, 0, tzinfo=timezone.utc),
        tz_name="+05:00",
    )

    # JSON export
    js = json.loads(export_json(plan))
    assert js["timezone"] == "+05:00"
    assert js["total_slots"] == 2
    assert len(js["slots"]) == 2

    # ICS export (CRLF + RFC 5545 <= 75-octet folded lines)
    ics = export_ics(plan)
    assert "\r\n" in ics
    assert "BEGIN:VCALENDAR" in ics
    assert "END:VCALENDAR" in ics
    assert ics.count("BEGIN:VEVENT") == 2
    assert "CATEGORIES:python,automation" in ics
    for raw_line in ics.split("\r\n"):
        assert len(raw_line.encode("utf-8")) <= 75

    # Markdown export
    md = export_markdown(plan)
    assert "# Publishing Calendar" in md
    assert "| Date | Time | Platform | Item ID | Title | Tags | Pinned |" in md
    assert "`linkedin`" in md
    assert "`mastodon`" in md

    with pytest.raises(ValueError, match="Unsupported export format"):
        export_plan(plan, "yaml")
