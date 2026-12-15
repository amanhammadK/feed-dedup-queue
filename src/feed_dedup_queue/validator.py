"""Validation engine for platform limits, URL hygiene, alt-text, and duplicates."""

from __future__ import annotations

import re
from collections.abc import Sequence
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from feed_dedup_queue.dedup import find_near_duplicates
from feed_dedup_queue.models import (
    DuplicateMatch,
    QueueItem,
    Severity,
    ValidationIssue,
    ValidationReport,
)
from feed_dedup_queue.platforms import (
    count_graphemes,
    extract_urls,
    get_platform_spec,
    measure_for_platform,
)

TRACKING_QUERY_PARAMS: frozenset[str] = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "utm_id",
        "utm_source_platform",
        "utm_creative_format",
        "utm_marketing_tactic",
        "fbclid",
        "gclid",
        "dclid",
        "gbraid",
        "wbraid",
        "msclkid",
        "mc_cid",
        "mc_eid",
        "igshid",
        "si",
        "ref_src",
        "ref_url",
        "mkt_tok",
        "yclid",
        "_hsenc",
        "_hsmi",
        "vero_id",
        "oly_enc_id",
        "oly_anon_id",
        "s_cid",
    }
)

URL_SHORTENER_HOSTS: frozenset[str] = frozenset(
    {
        "bit.ly",
        "tinyurl.com",
        "t.co",
        "ow.ly",
        "buff.ly",
        "goo.gl",
        "is.gd",
        "rb.gy",
        "shorturl.at",
        "cutt.ly",
        "tiny.cc",
    }
)

GENERIC_ALT_LABELS: frozenset[str] = frozenset(
    {
        "image",
        "img",
        "photo",
        "picture",
        "pic",
        "screenshot",
        "graphic",
        "diagram",
        "untitled",
        "placeholder",
        "alt",
        "alt text",
    }
)

FILENAME_ALT_RE = re.compile(
    r"^(?:img|dsc|pxl|screenshot|screen[_ -]?shot|photo|image)?[_ -]?\d*"
    r"\.(?:png|jpe?g|gif|webp|svg)$",
    re.IGNORECASE,
)

MAX_ALT_GRAPHEMES = 1000


def strip_tracking_params(url: str) -> tuple[str, list[str]]:
    """Strip known tracking query parameters from a URL.

    Returns (cleaned_url, removed_param_names).
    """
    parts = urlsplit(url)
    if not parts.query:
        return url, []

    kept: list[tuple[str, str]] = []
    removed: list[str] = []
    for key, val in parse_qsl(parts.query, keep_blank_values=True):
        lower_key = key.lower()
        if lower_key in TRACKING_QUERY_PARAMS or lower_key.startswith("utm_"):
            removed.append(key)
        else:
            kept.append((key, val))

    if not removed:
        return url, []

    new_query = urlencode(kept, doseq=True)
    cleaned = urlunsplit((parts.scheme, parts.netloc, parts.path, new_query, parts.fragment))
    return cleaned, removed


def check_url_hygiene(item: QueueItem) -> list[ValidationIssue]:
    """Validate URLs in an item body for tracking params, shorteners, and HTTP."""
    issues: list[ValidationIssue] = []
    seen_urls: set[str] = set()

    for url in extract_urls(item.body):
        if url in seen_urls:
            continue
        seen_urls.add(url)

        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
        cleaned, removed = strip_tracking_params(url)

        if removed:
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    rule="url-tracking",
                    severity=Severity.ERROR,
                    message=(f"URL contains tracking parameters ({', '.join(removed)}): {url}"),
                    details={
                        "url": url,
                        "cleaned_url": cleaned,
                        "removed_params": removed,
                    },
                )
            )

        if host in URL_SHORTENER_HOSTS:
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    rule="url-shortener",
                    severity=Severity.WARNING,
                    message=f"Opaque URL shortener host '{host}' should be expanded: {url}",
                    details={"url": url, "host": host},
                )
            )

        if parts.scheme.lower() == "http" and host not in ("localhost", "127.0.0.1", "::1"):
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    rule="insecure-url",
                    severity=Severity.WARNING,
                    message=f"Insecure HTTP link should use HTTPS: {url}",
                    details={"url": url},
                )
            )

    return issues


def check_media_alt_text(item: QueueItem) -> list[ValidationIssue]:
    """Validate alt-text presence and quality on all image attachments."""
    issues: list[ValidationIssue] = []
    for media in item.media:
        if media.kind != "image":
            continue
        alt = media.alt.strip()
        if not alt:
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    rule="missing-alt-text",
                    severity=Severity.ERROR,
                    message=f"Image '{media.src}' is missing alt text",
                    details={"src": media.src},
                )
            )
            continue

        normalized_alt = alt.lower()
        if normalized_alt in GENERIC_ALT_LABELS or FILENAME_ALT_RE.match(alt):
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    rule="generic-alt-text",
                    severity=Severity.WARNING,
                    message=(
                        f"Image '{media.src}' has generic/filename alt text ({alt!r}); "
                        "describe the actual visual content"
                    ),
                    details={"src": media.src, "alt": alt},
                )
            )
            continue

        alt_len = count_graphemes(alt)
        if alt_len > MAX_ALT_GRAPHEMES:
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    rule="alt-text-too-long",
                    severity=Severity.WARNING,
                    message=(
                        f"Image '{media.src}' alt text is {alt_len} graphemes "
                        f"(recommended <= {MAX_ALT_GRAPHEMES})"
                    ),
                    details={"src": media.src, "graphemes": alt_len, "limit": MAX_ALT_GRAPHEMES},
                )
            )

    return issues


def check_platform_limits(item: QueueItem) -> list[ValidationIssue]:
    """Validate content presence and per-platform grapheme/byte/title limits."""
    issues: list[ValidationIssue] = []
    if not item.body.strip():
        issues.append(
            ValidationIssue(
                item_id=item.id,
                rule="empty-body",
                severity=Severity.ERROR,
                message="Post body is empty",
            )
        )
        return issues

    for platform in item.platforms:
        spec = get_platform_spec(platform)
        if spec is None:
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    platform=platform,
                    rule="unknown-platform",
                    severity=Severity.ERROR,
                    message=f"Unknown target platform '{platform}'",
                    details={"platform": platform},
                )
            )
            continue

        graphemes, byte_len = measure_for_platform(item.body, spec)
        if spec.max_graphemes is not None and graphemes > spec.max_graphemes:
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    platform=spec.name,
                    rule="length-limit",
                    severity=Severity.ERROR,
                    message=(
                        f"Body exceeds {spec.name} grapheme limit: "
                        f"{graphemes} > {spec.max_graphemes}"
                    ),
                    details={
                        "graphemes": graphemes,
                        "limit": spec.max_graphemes,
                        "excess": graphemes - spec.max_graphemes,
                    },
                )
            )

        if spec.max_bytes is not None and byte_len > spec.max_bytes:
            issues.append(
                ValidationIssue(
                    item_id=item.id,
                    platform=spec.name,
                    rule="byte-limit",
                    severity=Severity.ERROR,
                    message=(
                        f"Body exceeds {spec.name} UTF-8 byte limit: {byte_len} > {spec.max_bytes}"
                    ),
                    details={
                        "bytes": byte_len,
                        "limit": spec.max_bytes,
                        "excess": byte_len - spec.max_bytes,
                    },
                )
            )

        if spec.max_title_graphemes is not None:
            title_len = count_graphemes(item.title)
            if title_len > spec.max_title_graphemes:
                issues.append(
                    ValidationIssue(
                        item_id=item.id,
                        platform=spec.name,
                        rule="title-length-limit",
                        severity=Severity.ERROR,
                        message=(
                            f"Title exceeds {spec.name} subject limit: "
                            f"{title_len} > {spec.max_title_graphemes}"
                        ),
                        details={
                            "graphemes": title_len,
                            "limit": spec.max_title_graphemes,
                        },
                    )
                )

    return issues


def validate_queue(
    items: Sequence[QueueItem],
    *,
    check_duplicates: bool = True,
    dup_threshold: float = 0.35,
    dup_error_threshold: float = 0.70,
    shingle_size: int = 3,
    remove_stopwords: bool = False,
) -> ValidationReport:
    """Run all validation rules across a publishing queue."""
    issues: list[ValidationIssue] = []

    for item in items:
        issues.extend(check_platform_limits(item))
        issues.extend(check_url_hygiene(item))
        issues.extend(check_media_alt_text(item))

    duplicates: list[DuplicateMatch] = []
    if check_duplicates and len(items) > 1:
        duplicates = find_near_duplicates(
            items,
            threshold=dup_threshold,
            shingle_size=shingle_size,
            remove_stopwords=remove_stopwords,
        )
        for match in duplicates:
            severity = Severity.ERROR if match.jaccard >= dup_error_threshold else Severity.WARNING
            tag_note = f"; shared tags: {', '.join(match.shared_tags)}" if match.shared_tags else ""
            issues.append(
                ValidationIssue(
                    item_id=match.item_a,
                    rule="near-duplicate",
                    severity=severity,
                    message=(
                        f"Near-duplicate with '{match.item_b}' "
                        f"(Jaccard {match.jaccard:.2f}, "
                        f"{match.shared_shingles}/{match.union_shingles} shingles{tag_note})"
                    ),
                    details=match.to_dict(),
                )
            )

    return ValidationReport(
        items_checked=len(items),
        issues=tuple(issues),
        duplicates=tuple(duplicates),
    )


def sanitize_queue_urls(items: Sequence[QueueItem]) -> list[dict[str, object]]:
    """Return a structured list of URLs containing tracking parameters and their clean forms."""
    results: list[dict[str, object]] = []
    for item in items:
        seen: set[str] = set()
        for url in extract_urls(item.body):
            if url in seen:
                continue
            seen.add(url)
            cleaned, removed = strip_tracking_params(url)
            if removed:
                results.append(
                    {
                        "item_id": item.id,
                        "original_url": url,
                        "cleaned_url": cleaned,
                        "removed_params": removed,
                    }
                )
    return results
