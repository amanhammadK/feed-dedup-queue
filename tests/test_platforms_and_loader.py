"""Tests for platform measurements, grapheme/byte counting, and queue loaders."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from feed_dedup_queue.loader import QueueLoadError, load_queue
from feed_dedup_queue.platforms import (
    count_bytes,
    count_graphemes,
    extract_urls,
    get_platform_spec,
    measure_for_platform,
    normalize_platform,
)


def test_grapheme_counter_handles_combining_zwj_and_flags() -> None:
    # Plain ASCII
    assert count_graphemes("hello") == 5
    # Decomposed accented letter: e + combining acute accent = 1 grapheme, 3 UTF-8 bytes
    decomposed = "e\u0301"
    assert count_graphemes(decomposed) == 1
    assert count_bytes(decomposed) == 3
    # Family ZWJ sequence counts as a single grapheme cluster
    family = "\U0001f468\u200d\U0001f469\u200d\U0001f467\u200d\U0001f466"
    assert count_graphemes(family) == 1
    assert count_bytes(family) > 10
    # Regional indicator flag pair (US)
    us_flag = "\U0001f1fa\U0001f1f8"
    assert count_graphemes(us_flag) == 1
    # Skin tone modifier + CRLF
    wave_medium = "\U0001f44b\U0001f3fd"
    assert count_graphemes(wave_medium) == 1
    assert count_graphemes("a\r\nb") == 3


def test_measure_for_platform_applies_url_weighting_for_x_and_mastodon() -> None:
    long_url = "https://example.com/articles/deterministic-publishing-queues-in-python-2026"
    body = f"Read the write-up: {long_url}."
    x_spec = get_platform_spec("x")
    bsky_spec = get_platform_spec("bluesky")
    masto_spec = get_platform_spec("mastodon")
    assert x_spec is not None and bsky_spec is not None and masto_spec is not None

    x_graphemes, x_bytes = measure_for_platform(body, x_spec)
    masto_graphemes, _ = measure_for_platform(body, masto_spec)
    bsky_graphemes, bsky_bytes = measure_for_platform(body, bsky_spec)

    # "Read the write-up: " (19) + 23 (t.co/mastodon URL weight) + "." (1) = 43
    assert x_graphemes == 43
    assert masto_graphemes == 43
    assert bsky_graphemes == len(body)
    assert x_bytes == bsky_bytes == len(body.encode("utf-8"))


def test_platform_aliases_and_url_extraction() -> None:
    assert normalize_platform("Twitter") == "x"
    assert normalize_platform("bsky") == "bluesky"
    assert normalize_platform("masto") == "mastodon"
    assert normalize_platform("email") == "newsletter"

    text = (
        "Check https://example.com/docs(v2), and also "
        "https://en.wikipedia.org/wiki/Python_(programming_language)!"
    )
    urls = extract_urls(text)
    assert urls == [
        "https://example.com/docs(v2)",
        "https://en.wikipedia.org/wiki/Python_(programming_language)",
    ]


def test_load_mixed_directory_markdown_and_json(tmp_path: Path) -> None:
    md_file = tmp_path / "01-launch.md"
    md_file.write_text(
        "---\n"
        "id: post-md\n"
        "title: Deterministic Queueing\n"
        "platforms: [linkedin, bluesky]\n"
        "tags: [python, architecture]\n"
        "priority: 5\n"
        "media:\n"
        "  - src: diagrams/pipeline.png\n"
        "    alt: Queue validation and cadence scheduling dataflow diagram\n"
        "---\n"
        "Shipping a pure-stdlib publishing queue validator.\n\n"
        "![Screenshot of CLI output](screenshots/cli.png)\n",
        encoding="utf-8",
    )

    json_file = tmp_path / "02-batch.json"
    json_file.write_text(
        json.dumps(
            {
                "items": [
                    {
                        "id": "post-json",
                        "title": "Short update",
                        "body": "No tracking params on https://example.com/guide",
                        "platforms": ["twitter", "mastodon"],
                        "tags": ["cli"],
                        "scheduled_at": "2026-06-01T14:00:00Z",
                        "pinned": True,
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    items = load_queue(tmp_path)
    assert [it.id for it in items] == ["post-md", "post-json"]
    assert items[0].platforms == ("linkedin", "bluesky")
    assert items[0].priority == 5
    # Merged frontmatter media + inline markdown image
    assert len(items[0].media) == 2
    assert items[0].media[0].src == "diagrams/pipeline.png"
    assert items[0].media[1].src == "screenshots/cli.png"
    assert items[0].media[1].alt == "Screenshot of CLI output"

    assert items[1].platforms == ("x", "mastodon")
    assert items[1].pinned is True
    assert items[1].scheduled_at is not None


def test_loader_rejects_malformed_inputs(tmp_path: Path) -> None:
    bad_json = tmp_path / "broken.json"
    bad_json.write_text("{not valid json", encoding="utf-8")
    with pytest.raises(QueueLoadError, match="Invalid JSON"):
        load_queue(bad_json)

    no_fm = tmp_path / "plain.md"
    no_fm.write_text("# No frontmatter here\nBody", encoding="utf-8")
    with pytest.raises(QueueLoadError, match="frontmatter"):
        load_queue(no_fm)

    missing_platform = tmp_path / "no_plat.json"
    missing_platform.write_text(
        json.dumps([{"id": "p1", "body": "Hello world"}]),
        encoding="utf-8",
    )
    with pytest.raises(QueueLoadError, match="at least one platform"):
        load_queue(missing_platform)

    dup_ids = tmp_path / "dups.json"
    dup_ids.write_text(
        json.dumps(
            [
                {"id": "same", "body": "One", "platforms": ["x"]},
                {"id": "same", "body": "Two", "platforms": ["x"]},
            ]
        ),
        encoding="utf-8",
    )
    with pytest.raises(QueueLoadError, match="Duplicate item id"):
        load_queue(dup_ids)

    bad_date = tmp_path / "bad_date.json"
    bad_date.write_text(
        json.dumps([{"id": "p1", "body": "Hi", "platforms": ["x"], "scheduled_at": "not-a-date"}]),
        encoding="utf-8",
    )
    with pytest.raises(QueueLoadError, match="Invalid ISO-8601"):
        load_queue(bad_date)
