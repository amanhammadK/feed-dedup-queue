"""Tests for validation rules (limits, URLs, alt-text) and shingle deduplication."""

from __future__ import annotations

from feed_dedup_queue.dedup import (
    build_shingles,
    find_duplicate_clusters,
    find_near_duplicates,
    jaccard_similarity,
)
from feed_dedup_queue.models import MediaItem, QueueItem, Severity
from feed_dedup_queue.validator import (
    sanitize_queue_urls,
    strip_tracking_params,
    validate_queue,
)


def test_platform_length_and_byte_limit_checks() -> None:
    over_x = QueueItem(
        id="long-x",
        title="Long post",
        body="a" * 281,
        platforms=("x", "bluesky"),
    )
    report = validate_queue([over_x], check_duplicates=False)
    rules = [(i.platform, i.rule, i.severity) for i in report.issues]
    # Exceeds X (280) but fits Bluesky (300)
    assert rules == [("x", "length-limit", Severity.ERROR)]

    # 300 4-byte emoji = 300 graphemes (fits Bluesky 300), 1200 bytes (fits 1200);
    # 301 4-byte emoji exceeds both graphemes and bytes on Bluesky.
    emoji_heavy = QueueItem(
        id="emoji-heavy",
        title="Emoji post",
        body="\U0001f680" * 301,
        platforms=("bluesky",),
    )
    report2 = validate_queue([emoji_heavy], check_duplicates=False)
    rules2 = {i.rule for i in report2.issues}
    assert "length-limit" in rules2
    assert "byte-limit" in rules2

    # Newsletter subject line limit (150 graphemes)
    long_subject = QueueItem(
        id="news-1",
        title="S" * 155,
        body="Full newsletter edition body text.",
        platforms=("newsletter",),
    )
    report3 = validate_queue([long_subject], check_duplicates=False)
    assert [(i.platform, i.rule) for i in report3.issues] == [("newsletter", "title-length-limit")]


def test_url_tracking_hygiene_and_sanitization() -> None:
    dirty_url = "https://example.com/post?id=42&utm_source=linkedin&fbclid=abc123&ref_src=tw"
    cleaned, removed = strip_tracking_params(dirty_url)
    assert cleaned == "https://example.com/post?id=42"
    assert removed == ["utm_source", "fbclid", "ref_src"]

    item = QueueItem(
        id="url-post",
        title="Links",
        body=(
            f"Read {dirty_url} and short link https://bit.ly/3xyz123 "
            "plus legacy http://legacy.example.org/notes"
        ),
        platforms=("linkedin",),
    )
    report = validate_queue([item], check_duplicates=False)
    by_rule = {i.rule: i for i in report.issues}
    assert "url-tracking" in by_rule
    assert by_rule["url-tracking"].severity == Severity.ERROR
    assert by_rule["url-tracking"].details["cleaned_url"] == "https://example.com/post?id=42"
    assert "url-shortener" in by_rule
    assert by_rule["url-shortener"].severity == Severity.WARNING
    assert "insecure-url" in by_rule
    assert by_rule["insecure-url"].severity == Severity.WARNING

    sanitized = sanitize_queue_urls([item])
    assert len(sanitized) == 1
    assert sanitized[0]["cleaned_url"] == "https://example.com/post?id=42"


def test_image_alt_text_validation() -> None:
    item = QueueItem(
        id="img-post",
        title="Diagrams",
        body="See attached architecture diagram.",
        platforms=("linkedin",),
        media=(
            MediaItem(src="a.png", alt=""),
            MediaItem(src="b.png", alt="screenshot"),
            MediaItem(src="c.png", alt="IMG_4021.jpg"),
            MediaItem(src="d.png", alt="Sequence diagram showing retry backoff between workers"),
        ),
    )
    report = validate_queue([item], check_duplicates=False)
    findings = [(i.details["src"], i.rule, i.severity) for i in report.issues]
    assert findings == [
        ("a.png", "missing-alt-text", Severity.ERROR),
        ("b.png", "generic-alt-text", Severity.WARNING),
        ("c.png", "generic-alt-text", Severity.WARNING),
    ]


def test_shingle_jaccard_dedup_and_clusters() -> None:
    base = (
        "Deterministic publishing queues prevent duplicate posts and bursty posting "
        "schedules across LinkedIn, Bluesky, and Mastodon feeds."
    )
    near_copy = (
        "Deterministic publishing queues prevent duplicate posts and bursty posting "
        "schedules across LinkedIn, X, and Mastodon feeds today."
    )
    third_copy = (
        "Deterministic publishing queues prevent duplicate posts and bursty posting "
        "schedules across every engineering feed."
    )
    distinct = (
        "Measuring SQLite write-ahead log checkpoint latency under concurrent read "
        "transactions on NVMe storage volumes."
    )

    items = [
        QueueItem(id="p1", title="Queues", body=base, platforms=("linkedin",), tags=("ops",)),
        QueueItem(id="p2", title="Queues 2", body=near_copy, platforms=("x",), tags=("ops",)),
        QueueItem(id="p3", title="Queues 3", body=third_copy, platforms=("bluesky",)),
        QueueItem(id="p4", title="SQLite WAL", body=distinct, platforms=("linkedin",)),
    ]

    matches = find_near_duplicates(items, threshold=0.35, shingle_size=3)
    pair_ids = {(m.item_a, m.item_b) for m in matches}
    assert ("p1", "p2") in pair_ids
    assert ("p1", "p3") in pair_ids
    assert all("p4" not in pair for pair in pair_ids)

    p1_p2 = next(m for m in matches if (m.item_a, m.item_b) == ("p1", "p2"))
    assert p1_p2.jaccard > 0.5
    assert p1_p2.shared_tags == ("ops",)

    clusters = find_duplicate_clusters(matches)
    assert clusters == [("p1", "p2", "p3")]


def test_short_post_shingle_fallback_and_validation_severity() -> None:
    s1 = build_shingles("release notes")
    s2 = build_shingles("release notes")
    score, shared, union = jaccard_similarity(s1, s2)
    assert score == 1.0 and shared == 1 and union == 1

    # Exact duplicate exceeds dup_error_threshold (0.70) -> ERROR
    items = [
        QueueItem(
            id="a", title="Same", body="Exact identical post body for testing.", platforms=("x",)
        ),
        QueueItem(
            id="b", title="Same", body="Exact identical post body for testing.", platforms=("x",)
        ),
    ]
    report = validate_queue(items, dup_threshold=0.35, dup_error_threshold=0.70)
    assert not report.ok
    assert report.error_count == 1
    assert report.issues[0].rule == "near-duplicate"
    assert report.issues[0].severity == Severity.ERROR


def test_unknown_platform_and_empty_body_errors() -> None:
    items = [
        QueueItem(id="empty", title="Empty", body="   ", platforms=("x",)),
        QueueItem(id="badplat", title="Unknown", body="Valid body text.", platforms=("threads",)),
    ]
    report = validate_queue(items, check_duplicates=False)
    rules = {(i.item_id, i.rule) for i in report.issues}
    assert rules == {("empty", "empty-body"), ("badplat", "unknown-platform")}
