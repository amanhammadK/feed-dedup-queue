"""Allow running the package via ``python -m feed_dedup_queue``."""

from __future__ import annotations

from feed_dedup_queue.cli import main

if __name__ == "__main__":
    raise SystemExit(main())
