"""End-to-end CLI tests covering subcommands, outputs, and exit codes."""

from __future__ import annotations

import json
from pathlib import Path

from feed_dedup_queue.cli import main


def _write_sample_queue(tmp_path: Path) -> Path:
    queue_file = tmp_path / "queue.json"
    queue_file.write_text(
        json.dumps(
            [
                {
                    "id": "p1",
                    "title": "Clean Queue Design",
                    "body": "Deterministic publishing queue checks https://example.com/queues",
                    "platforms": ["linkedin", "x"],
                    "tags": ["python", "cli"],
                    "media": [
                        {
                            "src": "arch.png",
                            "alt": "Pipeline diagram of validation and scheduling stages",
                        }
                    ],
                },
                {
                    "id": "p2",
                    "title": "RFC 5545 Calendar Exports",
                    "body": "Export schedules cleanly to ICS, JSON, and Markdown tables.",
                    "platforms": ["bluesky", "mastodon"],
                    "tags": ["calendar"],
                },
            ]
        ),
        encoding="utf-8",
    )
    return queue_file


def test_cli_validate_clean_and_failing_queues(tmp_path: Path, capsys) -> None:
    clean_path = _write_sample_queue(tmp_path)
    rc = main(["validate", str(clean_path), "--format", "json"])
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["ok"] is True
    assert payload["error_count"] == 0
    assert payload["items_checked"] == 2

    bad_path = tmp_path / "bad.json"
    bad_path.write_text(
        json.dumps(
            [
                {
                    "id": "bad-1",
                    "title": "Bad",
                    "body": "Visit https://example.com/x?utm_source=ads",
                    "platforms": ["x"],
                    "media": [{"src": "diagram.png", "alt": ""}],
                }
            ]
        ),
        encoding="utf-8",
    )
    rc_bad = main(["validate", str(bad_path)])
    assert rc_bad == 1
    out_bad = capsys.readouterr().out
    assert "url-tracking" in out_bad
    assert "missing-alt-text" in out_bad


def test_cli_dedup_and_fail_on_match(tmp_path: Path, capsys) -> None:
    dup_path = tmp_path / "dups.json"
    dup_path.write_text(
        json.dumps(
            [
                {
                    "id": "d1",
                    "title": "Post A",
                    "body": "Deterministic queues stop near duplicate content from flooding feeds.",
                    "platforms": ["x"],
                },
                {
                    "id": "d2",
                    "title": "Post B",
                    "body": (
                        "Deterministic queues stop near duplicate content from flooding timelines."
                    ),
                    "platforms": ["bluesky"],
                },
            ]
        ),
        encoding="utf-8",
    )
    rc = main(["dedup", str(dup_path), "--format", "json", "--fail-on-match"])
    assert rc == 1
    data = json.loads(capsys.readouterr().out)
    assert len(data["matches"]) == 1
    assert data["clusters"] == [["d1", "d2"]]


def test_cli_schedule_writes_ics_file(tmp_path: Path, capsys) -> None:
    queue_path = _write_sample_queue(tmp_path)
    out_ics = tmp_path / "out" / "calendar.ics"
    rc = main(
        [
            "schedule",
            str(queue_path),
            "--start",
            "2026-06-01T08:00:00Z",
            "--tz",
            "UTC",
            "--format",
            "ics",
            "--output",
            str(out_ics),
        ]
    )
    assert rc == 0
    assert out_ics.exists()
    content = out_ics.read_bytes().decode("utf-8")
    assert "BEGIN:VCALENDAR\r\n" in content
    assert content.count("BEGIN:VEVENT") == 4
    capsys.readouterr()


def test_cli_sanitize_urls_and_platforms_and_error_exit(tmp_path: Path, capsys) -> None:
    rc_plat = main(["platforms", "--format", "json"])
    assert rc_plat == 0
    plats = json.loads(capsys.readouterr().out)
    assert {p["name"] for p in plats} == {"bluesky", "linkedin", "mastodon", "newsletter", "x"}

    tracked = tmp_path / "tracked.json"
    tracked.write_text(
        json.dumps(
            [
                {
                    "id": "t1",
                    "body": "Link https://example.com/a?utm_medium=social&ref=ok",
                    "platforms": ["linkedin"],
                }
            ]
        ),
        encoding="utf-8",
    )
    rc_san = main(["sanitize-urls", str(tracked), "--check"])
    assert rc_san == 1
    out_san = capsys.readouterr().out
    assert "https://example.com/a?ref=ok" in out_san

    # Nonexistent path returns exit code 2
    rc_err = main(["validate", str(tmp_path / "missing.json")])
    assert rc_err == 2
    assert "error:" in capsys.readouterr().err
