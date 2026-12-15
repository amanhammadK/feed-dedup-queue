"""Core data models for feed-dedup-queue."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class Severity(str, Enum):
    """Severity level of a validation finding."""

    ERROR = "error"
    WARNING = "warning"


@dataclass(frozen=True)
class MediaItem:
    """An image or media attachment referenced by a queue item."""

    src: str
    alt: str = ""
    kind: str = "image"

    def to_dict(self) -> dict[str, str]:
        return {"src": self.src, "alt": self.alt, "kind": self.kind}


@dataclass(frozen=True)
class QueueItem:
    """A single content item in a local publishing queue."""

    id: str
    title: str
    body: str
    platforms: tuple[str, ...]
    tags: tuple[str, ...] = ()
    status: str = "queued"
    scheduled_at: datetime | None = None
    pinned: bool = False
    priority: int = 0
    media: tuple[MediaItem, ...] = ()
    source_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "body": self.body,
            "platforms": list(self.platforms),
            "tags": list(self.tags),
            "status": self.status,
            "scheduled_at": self.scheduled_at.isoformat() if self.scheduled_at else None,
            "pinned": self.pinned,
            "priority": self.priority,
            "media": [m.to_dict() for m in self.media],
            "source_path": self.source_path,
        }


@dataclass(frozen=True)
class PlatformSpec:
    """Publishing limits and default cadence constraints for a platform."""

    name: str
    max_graphemes: int | None
    max_bytes: int | None
    url_counted_length: int | None = None
    max_title_graphemes: int | None = None
    min_gap_hours: float = 4.0
    max_per_day: int = 3
    default_hours: tuple[int, ...] = (9, 13, 17)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "max_graphemes": self.max_graphemes,
            "max_bytes": self.max_bytes,
            "url_counted_length": self.url_counted_length,
            "max_title_graphemes": self.max_title_graphemes,
            "min_gap_hours": self.min_gap_hours,
            "max_per_day": self.max_per_day,
            "default_hours": list(self.default_hours),
        }


@dataclass(frozen=True)
class ValidationIssue:
    """A single validation finding for a queue item."""

    item_id: str
    rule: str
    severity: Severity
    message: str
    platform: str | None = None
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "platform": self.platform,
            "rule": self.rule,
            "severity": self.severity.value,
            "message": self.message,
            "details": dict(self.details),
        }


@dataclass(frozen=True)
class DuplicateMatch:
    """A near-duplicate pair detected by shingle Jaccard similarity."""

    item_a: str
    item_b: str
    jaccard: float
    shared_shingles: int
    union_shingles: int
    shared_tags: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_a": self.item_a,
            "item_b": self.item_b,
            "jaccard": round(self.jaccard, 4),
            "shared_shingles": self.shared_shingles,
            "union_shingles": self.union_shingles,
            "shared_tags": list(self.shared_tags),
        }


@dataclass(frozen=True)
class ValidationReport:
    """Aggregated validation results for a queue."""

    items_checked: int
    issues: tuple[ValidationIssue, ...]
    duplicates: tuple[DuplicateMatch, ...]

    @property
    def error_count(self) -> int:
        return sum(1 for issue in self.issues if issue.severity == Severity.ERROR)

    @property
    def warning_count(self) -> int:
        return sum(1 for issue in self.issues if issue.severity == Severity.WARNING)

    @property
    def ok(self) -> bool:
        return self.error_count == 0

    def passed(self, *, strict: bool = False) -> bool:
        if strict:
            return self.error_count == 0 and self.warning_count == 0
        return self.error_count == 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "items_checked": self.items_checked,
            "error_count": self.error_count,
            "warning_count": self.warning_count,
            "ok": self.ok,
            "issues": [issue.to_dict() for issue in self.issues],
            "duplicates": [dup.to_dict() for dup in self.duplicates],
        }


@dataclass(frozen=True)
class ScheduledSlot:
    """A single scheduled publication slot for an item on one platform."""

    item_id: str
    platform: str
    scheduled_at: datetime
    title: str
    tags: tuple[str, ...] = ()
    pinned: bool = False
    excerpt: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "item_id": self.item_id,
            "platform": self.platform,
            "scheduled_at": self.scheduled_at.isoformat(),
            "title": self.title,
            "tags": list(self.tags),
            "pinned": self.pinned,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class SchedulePlan:
    """A deterministic publishing calendar across platforms."""

    timezone: str
    generated_from: datetime
    slots: tuple[ScheduledSlot, ...]
    skipped_items: tuple[str, ...] = ()
    burst_warnings: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        per_platform: dict[str, int] = {}
        for slot in self.slots:
            per_platform[slot.platform] = per_platform.get(slot.platform, 0) + 1
        return {
            "timezone": self.timezone,
            "generated_from": self.generated_from.isoformat(),
            "total_slots": len(self.slots),
            "per_platform": per_platform,
            "skipped_items": list(self.skipped_items),
            "burst_warnings": list(self.burst_warnings),
            "slots": [slot.to_dict() for slot in self.slots],
        }
