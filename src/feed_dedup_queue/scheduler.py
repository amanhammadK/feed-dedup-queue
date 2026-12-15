"""Deterministic timezone-aware cadence scheduler with anti-burst spacing."""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date, datetime, timedelta, timezone, tzinfo
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from feed_dedup_queue.models import QueueItem, ScheduledSlot, SchedulePlan
from feed_dedup_queue.platforms import get_platform_spec

FIXED_OFFSET_RE = re.compile(
    r"^(?:UTC|GMT)?\s*([+-])(\d{1,2})(?::?(\d{2}))?$",
    re.IGNORECASE,
)

# Stdlib-only fallback offsets for common IANA zones on platforms lacking OS tzdata
# (such as Windows installations without the optional tzdata wheel).
FALLBACK_IANA_OFFSETS: dict[str, int] = {
    "UTC": 0,
    "Etc/UTC": 0,
    "GMT": 0,
    "America/New_York": -5 * 60,
    "America/Chicago": -6 * 60,
    "America/Denver": -7 * 60,
    "America/Los_Angeles": -8 * 60,
    "America/Toronto": -5 * 60,
    "America/Sao_Paulo": -3 * 60,
    "Europe/London": 0,
    "Europe/Berlin": 60,
    "Europe/Paris": 60,
    "Europe/Amsterdam": 60,
    "Europe/Dublin": 0,
    "Asia/Dubai": 4 * 60,
    "Asia/Karachi": 5 * 60,
    "Asia/Kolkata": 5 * 60 + 30,
    "Asia/Singapore": 8 * 60,
    "Asia/Tokyo": 9 * 60,
    "Australia/Sydney": 10 * 60,
    "Pacific/Auckland": 12 * 60,
}


def resolve_timezone(tz_name: str) -> tzinfo:
    """Resolve an IANA timezone name or fixed offset string to a tzinfo object."""
    cleaned = tz_name.strip()
    if not cleaned:
        raise ValueError("Timezone name cannot be empty")

    upper = cleaned.upper()
    if upper in ("UTC", "Z", "GMT"):
        return timezone.utc

    match = FIXED_OFFSET_RE.match(cleaned)
    if match:
        sign = 1 if match.group(1) == "+" else -1
        hours = int(match.group(2))
        minutes = int(match.group(3) or 0)
        if hours > 23 or minutes > 59:
            raise ValueError(f"Invalid UTC offset: {tz_name!r}")
        delta = timedelta(hours=hours, minutes=minutes) * sign
        return timezone(delta, name=cleaned)

    try:
        return ZoneInfo(cleaned)
    except ZoneInfoNotFoundError:
        if cleaned in FALLBACK_IANA_OFFSETS:
            minutes = FALLBACK_IANA_OFFSETS[cleaned]
            return timezone(timedelta(minutes=minutes), name=cleaned)
        raise ValueError(
            f"Unknown or unavailable timezone {tz_name!r}; "
            "use a valid IANA name or fixed offset such as '+05:00'"
        ) from None


def _make_excerpt(body: str, max_len: int = 120) -> str:
    collapsed = " ".join(body.split())
    if len(collapsed) <= max_len:
        return collapsed
    return collapsed[: max_len - 3].rstrip() + "..."


def _interleave_by_topic(items: list[QueueItem]) -> list[QueueItem]:
    """Order items by descending priority while spreading shared primary tags."""
    if len(items) <= 1:
        return list(items)

    # Group by priority tier so high-priority items always go first.
    tiers: dict[int, list[QueueItem]] = {}
    for item in items:
        tiers.setdefault(item.priority, []).append(item)

    ordered: list[QueueItem] = []
    for priority in sorted(tiers, reverse=True):
        remaining = list(tiers[priority])
        while remaining:
            last_tags = set(ordered[-1].tags) if ordered else set()
            pick_idx = 0
            if last_tags:
                for idx, candidate in enumerate(remaining):
                    if not (last_tags & set(candidate.tags)):
                        pick_idx = idx
                        break
            ordered.append(remaining.pop(pick_idx))
    return ordered


def _candidate_hours(default_hours: tuple[int, ...], window: tuple[int, int]) -> list[int]:
    start_h, end_h = window
    preferred = [h for h in default_hours if start_h <= h <= end_h]
    extras = [h for h in range(start_h, end_h + 1) if h not in preferred]
    return preferred + extras


def detect_bursts(
    slots: Sequence[ScheduledSlot],
    *,
    cross_platform_gap_minutes: int = 30,
    min_gap_override: float | None = None,
) -> list[str]:
    """Audit a list of scheduled slots for same-platform or cross-platform bursts."""
    warnings: list[str] = []
    ordered = sorted(slots, key=lambda s: (s.scheduled_at, s.platform, s.item_id))

    # Same-platform spacing and daily cap checks.
    by_platform: dict[str, list[ScheduledSlot]] = {}
    for slot in ordered:
        by_platform.setdefault(slot.platform, []).append(slot)

    for platform, p_slots in sorted(by_platform.items()):
        spec = get_platform_spec(platform)
        min_gap_h = (
            min_gap_override
            if min_gap_override is not None
            else (spec.min_gap_hours if spec else 4.0)
        )
        max_per_day = spec.max_per_day if spec else 3

        day_counts: dict[date, int] = {}
        for idx, slot in enumerate(p_slots):
            local_day = slot.scheduled_at.date()
            day_counts[local_day] = day_counts.get(local_day, 0) + 1
            if idx > 0:
                prev = p_slots[idx - 1]
                gap_h = (slot.scheduled_at - prev.scheduled_at).total_seconds() / 3600.0
                if gap_h < min_gap_h:
                    warnings.append(
                        f"Burst on {platform}: '{prev.item_id}' and '{slot.item_id}' "
                        f"are {gap_h:.2f}h apart (min {min_gap_h:.2f}h)"
                    )

        for local_day, count in sorted(day_counts.items()):
            if count > max_per_day:
                warnings.append(
                    f"Daily burst cap exceeded on {platform} ({local_day.isoformat()}): "
                    f"{count} posts (max {max_per_day})"
                )

    # Cross-platform simultaneous burst checks.
    if cross_platform_gap_minutes > 0:
        for idx in range(1, len(ordered)):
            prev = ordered[idx - 1]
            curr = ordered[idx]
            if prev.platform == curr.platform:
                continue
            gap_min = (curr.scheduled_at - prev.scheduled_at).total_seconds() / 60.0
            if gap_min < cross_platform_gap_minutes:
                warnings.append(
                    f"Cross-platform burst: '{prev.item_id}' ({prev.platform}) and "
                    f"'{curr.item_id}' ({curr.platform}) are {gap_min:.0f}m apart "
                    f"(min {cross_platform_gap_minutes}m)"
                )

    return warnings


def schedule_queue(
    items: Sequence[QueueItem],
    *,
    start: datetime | None = None,
    tz_name: str = "UTC",
    weekdays_only: bool = False,
    window_hours: tuple[int, int] = (8, 20),
    min_gap_override: float | None = None,
    topic_gap_hours: float = 24.0,
    cross_platform_gap_minutes: int = 30,
    include_drafts: bool = False,
    max_search_days: int = 365,
) -> SchedulePlan:
    """Assign optimal timezone-aware slots without clustering bursts.

    Pinned items with a ``scheduled_at`` timestamp keep their exact slots and
    constrain surrounding placements. Remaining eligible items are placed
    deterministically while honoring per-platform minimum gaps, daily burst
    caps, cross-platform separation, and tag/topic cooldown windows.
    """
    if window_hours[0] < 0 or window_hours[1] > 23 or window_hours[0] > window_hours[1]:
        raise ValueError("window_hours must satisfy 0 <= start <= end <= 23")
    if min_gap_override is not None and min_gap_override < 0:
        raise ValueError("min_gap_override must be >= 0")
    if topic_gap_hours < 0:
        raise ValueError("topic_gap_hours must be >= 0")
    if cross_platform_gap_minutes < 0:
        raise ValueError("cross_platform_gap_minutes must be >= 0")

    tz = resolve_timezone(tz_name)
    if start is None:
        anchor = datetime.now(tz=tz).replace(minute=0, second=0, microsecond=0) + timedelta(hours=1)
    else:
        anchor = start.replace(tzinfo=tz) if start.tzinfo is None else start.astimezone(tz)

    eligible_statuses = {"queued", "scheduled"}
    if include_drafts:
        eligible_statuses.add("draft")

    pinned_items: list[QueueItem] = []
    unpinned_items: list[QueueItem] = []
    skipped: list[str] = []

    for item in items:
        if item.status not in eligible_statuses:
            skipped.append(item.id)
            continue
        if item.pinned and item.scheduled_at is not None:
            pinned_items.append(item)
        else:
            unpinned_items.append(item)

    scheduled: list[ScheduledSlot] = []

    # 1. Place pinned slots first so dynamic slots route cleanly around them.
    for item in pinned_items:
        assert item.scheduled_at is not None
        local_dt = item.scheduled_at.astimezone(tz)
        for platform in item.platforms:
            if get_platform_spec(platform) is None:
                continue
            scheduled.append(
                ScheduledSlot(
                    item_id=item.id,
                    platform=platform,
                    scheduled_at=local_dt,
                    title=item.title,
                    tags=item.tags,
                    pinned=True,
                    excerpt=_make_excerpt(item.body),
                )
            )

    # 2. Place remaining items with anti-clustering topic interleaving.
    ordered_items = _interleave_by_topic(unpinned_items)
    cross_gap = timedelta(minutes=cross_platform_gap_minutes)
    topic_gap = timedelta(hours=topic_gap_hours)

    def _slot_valid(
        candidate: datetime,
        platform: str,
        tags: set[str],
        min_gap: timedelta,
        max_per_day: int,
        enforce_topic_gap: bool,
    ) -> bool:
        if candidate < anchor:
            return False
        if weekdays_only and candidate.weekday() >= 5:
            return False

        cand_day = candidate.date()
        same_platform_day = 0

        for existing in scheduled:
            delta = abs(candidate - existing.scheduled_at)
            if existing.platform == platform:
                if existing.scheduled_at.date() == cand_day:
                    same_platform_day += 1
                    if same_platform_day >= max_per_day:
                        return False
                if delta < min_gap:
                    return False
                if enforce_topic_gap and tags and (tags & set(existing.tags)) and delta < topic_gap:
                    return False
            else:
                if cross_platform_gap_minutes > 0 and delta < cross_gap:
                    return False
        return True

    for item in ordered_items:
        item_tags = set(item.tags)
        for platform in item.platforms:
            spec = get_platform_spec(platform)
            if spec is None:
                continue

            min_gap_h = min_gap_override if min_gap_override is not None else spec.min_gap_hours
            min_gap = timedelta(hours=min_gap_h)
            hours_order = _candidate_hours(spec.default_hours, window_hours)

            chosen: datetime | None = None
            for enforce_topic in (True, False):
                for day_offset in range(max_search_days):
                    day = anchor.date() + timedelta(days=day_offset)
                    if weekdays_only and day.weekday() >= 5:
                        continue
                    # Try preferred hours first, then half-hour offsets on cross-gap collisions.
                    for hour in hours_order:
                        for minute in (0, 30):
                            cand = datetime(day.year, day.month, day.day, hour, minute, tzinfo=tz)
                            if _slot_valid(
                                cand,
                                platform,
                                item_tags,
                                min_gap,
                                spec.max_per_day,
                                enforce_topic,
                            ):
                                chosen = cand
                                break
                        if chosen is not None:
                            break
                    if chosen is not None:
                        break
                if chosen is not None:
                    break

            if chosen is None:
                raise RuntimeError(
                    f"Could not find a valid slot for '{item.id}' on '{platform}' "
                    f"within {max_search_days} days"
                )

            scheduled.append(
                ScheduledSlot(
                    item_id=item.id,
                    platform=platform,
                    scheduled_at=chosen,
                    title=item.title,
                    tags=item.tags,
                    pinned=False,
                    excerpt=_make_excerpt(item.body),
                )
            )

    scheduled.sort(key=lambda s: (s.scheduled_at, s.platform, s.item_id))
    burst_warnings = detect_bursts(
        scheduled,
        cross_platform_gap_minutes=cross_platform_gap_minutes,
        min_gap_override=min_gap_override,
    )

    return SchedulePlan(
        timezone=tz_name,
        generated_from=anchor,
        slots=tuple(scheduled),
        skipped_items=tuple(skipped),
        burst_warnings=tuple(burst_warnings),
    )
