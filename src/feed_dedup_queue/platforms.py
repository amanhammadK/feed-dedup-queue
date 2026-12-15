"""Platform specifications and Unicode grapheme/byte measurement utilities."""

from __future__ import annotations

import re
import unicodedata

from feed_dedup_queue.models import PlatformSpec

URL_PATTERN = re.compile(r"https?://[^\s<>\"'\]]+")
TRAILING_URL_PUNCT = ".,;:!?)]}\"'"

PLATFORMS: dict[str, PlatformSpec] = {
    "linkedin": PlatformSpec(
        name="linkedin",
        max_graphemes=3000,
        max_bytes=12000,
        url_counted_length=None,
        max_title_graphemes=None,
        min_gap_hours=18.0,
        max_per_day=1,
        default_hours=(9, 13),
    ),
    "x": PlatformSpec(
        name="x",
        max_graphemes=280,
        max_bytes=1120,
        url_counted_length=23,
        max_title_graphemes=None,
        min_gap_hours=3.0,
        max_per_day=4,
        default_hours=(9, 12, 15, 18),
    ),
    "bluesky": PlatformSpec(
        name="bluesky",
        max_graphemes=300,
        max_bytes=1200,
        url_counted_length=None,
        max_title_graphemes=None,
        min_gap_hours=4.0,
        max_per_day=4,
        default_hours=(10, 14, 18),
    ),
    "mastodon": PlatformSpec(
        name="mastodon",
        max_graphemes=500,
        max_bytes=2000,
        url_counted_length=23,
        max_title_graphemes=None,
        min_gap_hours=4.0,
        max_per_day=4,
        default_hours=(10, 14, 19),
    ),
    "newsletter": PlatformSpec(
        name="newsletter",
        max_graphemes=100000,
        max_bytes=250000,
        url_counted_length=None,
        max_title_graphemes=150,
        min_gap_hours=144.0,
        max_per_day=1,
        default_hours=(8,),
    ),
}

PLATFORM_ALIASES: dict[str, str] = {
    "twitter": "x",
    "bsky": "bluesky",
    "masto": "mastodon",
    "email": "newsletter",
    "li": "linkedin",
}


def normalize_platform(name: str) -> str:
    """Normalize a platform identifier to its canonical lowercase key."""
    key = name.strip().lower()
    return PLATFORM_ALIASES.get(key, key)


def get_platform_spec(name: str) -> PlatformSpec | None:
    """Return the PlatformSpec for a platform name or alias, or None if unknown."""
    return PLATFORMS.get(normalize_platform(name))


def _is_regional_indicator(cp: int) -> bool:
    return 0x1F1E6 <= cp <= 0x1F1FF


def _is_skin_tone_modifier(cp: int) -> bool:
    return 0x1F3FB <= cp <= 0x1F3FF


def _is_variation_selector(cp: int) -> bool:
    return (0xFE00 <= cp <= 0xFE0F) or (0xE0100 <= cp <= 0xE01EF)


def _is_extend_char(ch: str) -> bool:
    cp = ord(ch)
    if _is_variation_selector(cp) or _is_skin_tone_modifier(cp):
        return True
    if cp == 0x20E3:  # combining enclosing keycap
        return True
    if 0xE0020 <= cp <= 0xE007F:  # tag characters for subdivision flags
        return True
    cat = unicodedata.category(ch)
    return cat in ("Mn", "Me", "Mc")


def count_graphemes(text: str) -> int:
    """Count extended Unicode grapheme clusters using stdlib unicodedata.

    Handles CRLF pairs, combining marks, variation selectors, Fitzpatrick skin
    tone modifiers, ZWJ emoji sequences, keycap sequences, and regional indicator
    flag pairs without external dependencies.
    """
    if not text:
        return 0

    count = 0
    i = 0
    n = len(text)

    while i < n:
        ch = text[i]
        cp = ord(ch)
        count += 1
        i += 1

        # CRLF counts as one grapheme cluster.
        if ch == "\r" and i < n and text[i] == "\n":
            i += 1
            continue

        # Regional indicator pairs (flags such as US/GB).
        if _is_regional_indicator(cp) and i < n and _is_regional_indicator(ord(text[i])):
            i += 1
            while i < n and _is_extend_char(text[i]):
                i += 1
            continue

        # Consume trailing extenders and ZWJ chains.
        while i < n:
            nxt = text[i]
            if _is_extend_char(nxt):
                i += 1
                continue
            if nxt == "\u200d":  # Zero-Width Joiner
                i += 1
                if i < n:
                    # Attach the joined base character and keep scanning extenders.
                    i += 1
                    continue
                break
            break

    return count


def count_bytes(text: str) -> int:
    """Count UTF-8 encoded byte length of text."""
    return len(text.encode("utf-8"))


def extract_urls(text: str) -> list[str]:
    """Extract all HTTP(S) URLs from text, trimming trailing sentence punctuation."""
    urls: list[str] = []
    for match in URL_PATTERN.finditer(text):
        cleaned = _clean_url_token(match.group(0))
        if cleaned:
            urls.append(cleaned)
    return urls


def _clean_url_token(raw: str) -> str:
    """Trim trailing punctuation from a URL while preserving balanced parentheses."""
    cleaned = raw
    while cleaned and cleaned[-1] in TRAILING_URL_PUNCT:
        if cleaned[-1] == ")" and cleaned.count("(") >= cleaned.count(")"):
            break
        cleaned = cleaned[:-1]
    return cleaned


def measure_for_platform(text: str, spec: PlatformSpec) -> tuple[int, int]:
    """Return (effective_graphemes, utf8_bytes) for a given platform specification.

    Platforms like X and Mastodon count every HTTP(S) URL as a fixed number of
    characters (23) regardless of actual URL length.
    """
    byte_len = count_bytes(text)
    if spec.url_counted_length is None:
        return count_graphemes(text), byte_len

    # Replace each URL occurrence with a placeholder of exact counted length.
    placeholder = "u" * spec.url_counted_length
    parts: list[str] = []
    cursor = 0
    for match in URL_PATTERN.finditer(text):
        start, end = match.span()
        raw = match.group(0)
        cleaned = _clean_url_token(raw)
        trailing = raw[len(cleaned) :]
        parts.append(text[cursor:start])
        parts.append(placeholder)
        parts.append(trailing)
        cursor = end
    parts.append(text[cursor:])
    normalized = "".join(parts)
    return count_graphemes(normalized), byte_len
