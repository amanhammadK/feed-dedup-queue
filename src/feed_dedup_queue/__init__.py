"""feed-dedup-queue: deterministic publishing queue validator and cadence scheduler."""

from __future__ import annotations

__version__ = "0.1.0"

from feed_dedup_queue.dedup import (
    build_shingles,
    find_duplicate_clusters,
    find_near_duplicates,
    jaccard_similarity,
)
from feed_dedup_queue.exporter import export_ics, export_json, export_markdown, export_plan
from feed_dedup_queue.loader import QueueLoadError, load_queue
from feed_dedup_queue.models import (
    DuplicateMatch,
    MediaItem,
    PlatformSpec,
    QueueItem,
    ScheduledSlot,
    SchedulePlan,
    Severity,
    ValidationIssue,
    ValidationReport,
)
from feed_dedup_queue.platforms import (
    PLATFORMS,
    count_bytes,
    count_graphemes,
    get_platform_spec,
    measure_for_platform,
    normalize_platform,
)
from feed_dedup_queue.scheduler import detect_bursts, resolve_timezone, schedule_queue
from feed_dedup_queue.validator import (
    sanitize_queue_urls,
    strip_tracking_params,
    validate_queue,
)

__all__ = [
    "PLATFORMS",
    "DuplicateMatch",
    "MediaItem",
    "PlatformSpec",
    "QueueItem",
    "QueueLoadError",
    "SchedulePlan",
    "ScheduledSlot",
    "Severity",
    "ValidationIssue",
    "ValidationReport",
    "__version__",
    "build_shingles",
    "count_bytes",
    "count_graphemes",
    "detect_bursts",
    "export_ics",
    "export_json",
    "export_markdown",
    "export_plan",
    "find_duplicate_clusters",
    "find_near_duplicates",
    "get_platform_spec",
    "jaccard_similarity",
    "load_queue",
    "measure_for_platform",
    "normalize_platform",
    "resolve_timezone",
    "sanitize_queue_urls",
    "schedule_queue",
    "strip_tracking_params",
    "validate_queue",
]
