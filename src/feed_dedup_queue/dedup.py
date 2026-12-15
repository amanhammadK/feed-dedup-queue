"""Near-duplicate post detection via deterministic shingle Jaccard similarity."""

from __future__ import annotations

import re
from collections.abc import Sequence

from feed_dedup_queue.models import DuplicateMatch, QueueItem
from feed_dedup_queue.platforms import URL_PATTERN

MD_LINK_RE = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)?")

STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "for",
        "from",
        "in",
        "is",
        "it",
        "of",
        "on",
        "or",
        "that",
        "the",
        "this",
        "to",
        "was",
        "with",
    }
)


def normalize_for_shingles(text: str) -> list[str]:
    """Normalize text by stripping URLs/Markdown markup and extracting word tokens."""
    cleaned = MD_LINK_RE.sub(r" \1 ", text)
    cleaned = URL_PATTERN.sub(" ", cleaned)
    cleaned = cleaned.lower()
    return TOKEN_RE.findall(cleaned)


def build_shingles(
    text: str,
    *,
    shingle_size: int = 3,
    remove_stopwords: bool = False,
) -> frozenset[str]:
    """Construct word k-shingles from text.

    If a short post has fewer tokens than ``shingle_size``, falls back to the
    longest available word n-gram (or character 4-grams for single-word posts)
    so short posts can still be compared deterministically.
    """
    if shingle_size < 1:
        raise ValueError("shingle_size must be >= 1")

    tokens = normalize_for_shingles(text)
    if remove_stopwords:
        filtered = [tok for tok in tokens if tok not in STOPWORDS]
        if filtered:
            tokens = filtered

    if not tokens:
        return frozenset()

    if len(tokens) >= shingle_size:
        return frozenset(
            " ".join(tokens[i : i + shingle_size]) for i in range(len(tokens) - shingle_size + 1)
        )

    if len(tokens) >= 2:
        return frozenset(" ".join(tokens[i : i + 2]) for i in range(len(tokens) - 1))

    # Single token fallback: character 4-grams (or token itself if shorter).
    word = tokens[0]
    if len(word) <= 4:
        return frozenset({word})
    return frozenset(word[i : i + 4] for i in range(len(word) - 3))


def jaccard_similarity(
    shingles_a: frozenset[str], shingles_b: frozenset[str]
) -> tuple[float, int, int]:
    """Compute exact Jaccard similarity and (intersection_size, union_size)."""
    if not shingles_a and not shingles_b:
        return 0.0, 0, 0
    intersection = len(shingles_a & shingles_b)
    union = len(shingles_a | shingles_b)
    if union == 0:
        return 0.0, 0, 0
    return intersection / union, intersection, union


def find_near_duplicates(
    items: Sequence[QueueItem],
    *,
    threshold: float = 0.35,
    shingle_size: int = 3,
    remove_stopwords: bool = False,
) -> list[DuplicateMatch]:
    """Find all item pairs whose shingle Jaccard similarity meets or exceeds threshold."""
    if not 0.0 <= threshold <= 1.0:
        raise ValueError("threshold must be between 0.0 and 1.0")

    shingle_map: dict[str, frozenset[str]] = {}
    for item in items:
        combined_text = (
            f"{item.title}\n{item.body}"
            if item.title and item.title not in item.body
            else item.body
        )
        shingle_map[item.id] = build_shingles(
            combined_text,
            shingle_size=shingle_size,
            remove_stopwords=remove_stopwords,
        )

    matches: list[DuplicateMatch] = []
    n = len(items)
    for i in range(n):
        a = items[i]
        sa = shingle_map[a.id]
        if not sa:
            continue
        tags_a = set(a.tags)
        for j in range(i + 1, n):
            b = items[j]
            sb = shingle_map[b.id]
            if not sb:
                continue
            score, shared, union = jaccard_similarity(sa, sb)
            if score >= threshold:
                id_a, id_b = (a.id, b.id) if a.id <= b.id else (b.id, a.id)
                shared_tags = tuple(sorted(tags_a & set(b.tags)))
                matches.append(
                    DuplicateMatch(
                        item_a=id_a,
                        item_b=id_b,
                        jaccard=score,
                        shared_shingles=shared,
                        union_shingles=union,
                        shared_tags=shared_tags,
                    )
                )

    matches.sort(key=lambda m: (-m.jaccard, m.item_a, m.item_b))
    return matches


def find_duplicate_clusters(matches: Sequence[DuplicateMatch]) -> list[tuple[str, ...]]:
    """Group near-duplicate item IDs into connected component clusters."""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        ra, rb = find(a), find(b)
        if ra != rb:
            if ra < rb:
                parent[rb] = ra
            else:
                parent[ra] = rb

    for match in matches:
        parent.setdefault(match.item_a, match.item_a)
        parent.setdefault(match.item_b, match.item_b)
        union(match.item_a, match.item_b)

    groups: dict[str, list[str]] = {}
    for node in sorted(parent):
        root = find(node)
        groups.setdefault(root, []).append(node)

    clusters = [tuple(members) for members in groups.values() if len(members) > 1]
    clusters.sort(key=lambda c: (-len(c), c[0]))
    return clusters
