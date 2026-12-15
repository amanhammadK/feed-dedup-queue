# feed-dedup-queue

Deterministic content publishing queue validator, near-duplicate topic detector, and anti-burst cadence scheduler for local Markdown and JSON queues.

`feed-dedup-queue` validates multi-platform queues across LinkedIn, X, Bluesky, Mastodon, and newsletters using only the Python 3.10+ standard library. It checks per-platform extended Unicode grapheme and UTF-8 byte limits, enforces URL tracking hygiene, verifies image alt text, flags near-duplicate posts using word k-shingle Jaccard similarity, and assigns timezone-aware publishing slots without burst clustering.

## Architecture

```
  Markdown (.md) / JSON (.json) Queue
                  |
                  v
       +--------------------+
       |   loader.py        |  Frontmatter + JSON parser, inline image extraction
       +--------------------+
                  |
                  v
       +--------------------+      +--------------------+
       |   validator.py     | <--> |    platforms.py    |  Grapheme & UTF-8 byte limits,
       |   - length/bytes   |      |    (X/Mastodon 23) |  URL weighting, alias normalization
       |   - URL hygiene    |      +--------------------+
       |   - image alt-text |
       +--------------------+
                  |
                  v
       +--------------------+
       |    dedup.py        |  Word k-shingle Jaccard similarity + cluster grouping
       +--------------------+
                  |
                  v
       +--------------------+
       |   scheduler.py     |  Timezone slot allocation, per-platform min gaps,
       |                    |  daily burst caps, tag cooldown, cross-platform gap
       +--------------------+
                  |
                  v
       +--------------------+
       |   exporter.py      |  JSON | RFC 5545 ICS (folded CRLF) | Markdown table
       +--------------------+
```

## Installation

Requires Python 3.10 or newer. Zero third-party runtime dependencies.

```bash
pip install git+https://github.com/amanhammadK/feed-dedup-queue.git
```

Or run directly from a local checkout:

```bash
git clone https://github.com/amanhammadK/feed-dedup-queue.git
cd feed-dedup-queue
pip install -e ".[dev]"
```

## Queue File Formats

Point any subcommand at a single `.md` file, a `.json` file, or a directory containing both.

### Markdown with Frontmatter

```markdown
---
id: 2026-06-queue-design
title: Deterministic Queue Validation
platforms: [linkedin, x, bluesky]
tags: [python, cli]
priority: 5
media:
  - src: diagrams/dataflow.png
    alt: Dataflow diagram from Markdown queue files to validated ICS calendar export
---
Catch character overflows, tracking parameters, and near-duplicate posts before scheduling.

https://example.com/posts/queue-validation
```

Inline Markdown images (`![alt](path)`) and HTML `<img>` tags in the body are also extracted and checked for alt text.

### JSON Queue

```json
{
  "items": [
    {
      "id": "note-01",
      "title": "Short Status Update",
      "body": "Exporting schedules to RFC 5545 ICS and Markdown tables.",
      "platforms": ["mastodon", "bluesky"],
      "tags": ["calendar", "python"],
      "scheduled_at": "2026-06-01T14:00:00Z",
      "pinned": true
    }
  ]
}
```

## CLI Usage

### Validate a Queue

```bash
feed-dedup-queue validate ./queue --strict
```

Sample output:

```text
Checked 4 queue item(s): 2 error(s), 1 warning(s).

ERROR   launch-x [x] (length-limit): Body exceeds x grapheme limit: 294 > 280
ERROR   promo-02 (url-tracking): URL contains tracking parameters (utm_source, fbclid): https://example.com/guide?utm_source=social&fbclid=xyz
WARNING post-03 (near-duplicate): Near-duplicate with 'post-04' (Jaccard 0.48, 12/25 shingles; shared tags: python)
```

### Detect Near-Duplicate Topics

```bash
feed-dedup-queue dedup ./queue --threshold 0.35 --shingle-size 3 --fail-on-match
```

Sample output:

```text
Scanned 4 item(s) (shingle_size=3, threshold=0.35): 1 near-duplicate pair(s).

  0.48  post-03 <-> post-04 (12/25 shingles | shared tags: python)

Clusters:
  1. post-03, post-04
```

### Generate an Anti-Burst Publishing Calendar

```bash
feed-dedup-queue schedule ./queue \
  --start 2026-06-01T08:00:00Z \
  --tz America/New_York \
  --weekdays-only \
  --format markdown
```

Sample output:

```markdown
# Publishing Calendar

- **Timezone:** `America/New_York`
- **Window start:** `2026-06-01T04:00:00-04:00`
- **Scheduled slots:** `3`

| Date | Time | Platform | Item ID | Title | Tags | Pinned |
| --- | --- | --- | --- | --- | --- | --- |
| 2026-06-01 | 09:00 EDT | `linkedin` | `note-01` | Deterministic Queue Validation | python, cli | no |
| 2026-06-01 | 09:30 EDT | `x` | `note-01` | Deterministic Queue Validation | python, cli | no |
| 2026-06-01 | 10:00 EDT | `bluesky` | `note-01` | Deterministic Queue Validation | python, cli | no |
```

Export directly to an RFC 5545 `.ics` file or JSON:

```bash
feed-dedup-queue schedule ./queue --tz UTC --format ics --output calendar.ics
feed-dedup-queue schedule ./queue --tz +05:00 --format json --output calendar.json
```

### Inspect Tracking URLs and Platform Limits

```bash
feed-dedup-queue sanitize-urls ./queue --check
feed-dedup-queue platforms
```

## Subcommand Reference

| Subcommand | Description | Key Flags |
| --- | --- | --- |
| `validate <path>` | Check platform grapheme/byte limits, URL hygiene, alt text, and near-duplicates | `--format text\|json`, `--dup-threshold`, `--dup-error-threshold`, `--shingle-size`, `--remove-stopwords`, `--no-dedup`, `--strict` |
| `dedup <path>` | Run standalone shingle Jaccard similarity analysis and connected-component clustering | `--threshold`, `--shingle-size`, `--remove-stopwords`, `--format text\|json`, `--fail-on-match` |
| `schedule <path>` | Build a timezone-aware, burst-free publishing calendar | `--start`, `--tz`, `--weekdays-only`, `--window-start`, `--window-end`, `--min-gap`, `--topic-gap`, `--cross-gap`, `--include-drafts`, `--format markdown\|json\|ics`, `--output` |
| `sanitize-urls <path>` | List URLs containing tracking parameters (`utm_*`, `fbclid`, `gclid`, etc.) with clean replacements | `--format text\|json`, `--check` |
| `platforms` | Print built-in platform specifications (grapheme/byte limits, URL weighting, cadence defaults) | `--format text\|json` |

### Exit Codes

- `0`: Success (or validation passed)
- `1`: Validation errors found, warnings under `--strict`, duplicates under `--fail-on-match`, or dirty URLs under `--check`
- `2`: Invalid CLI arguments, unreadable path, malformed JSON/frontmatter, or unknown timezone

## Platform Defaults

| Platform | Max Graphemes | Max UTF-8 Bytes | URL Length Rule | Min Gap (h) | Max / Day | Default Hours |
| --- | --- | --- | --- | --- | --- | --- |
| `bluesky` | 300 | 1200 | raw | 4.0 | 4 | 10:00, 14:00, 18:00 |
| `linkedin` | 3000 | 12000 | raw | 18.0 | 1 | 09:00, 13:00 |
| `mastodon` | 500 | 2000 | 23 | 4.0 | 4 | 10:00, 14:00, 19:00 |
| `newsletter` | 100000 | 250000 | raw (title <= 150) | 144.0 | 1 | 08:00 |
| `x` | 280 | 1120 | 23 | 3.0 | 4 | 09:00, 12:00, 15:00, 18:00 |

## Development and Testing

```bash
ruff format src tests
ruff check src tests
pytest -q
```

## License

MIT License. See [LICENSE](LICENSE).
