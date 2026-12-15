"""Queue loaders for local Markdown (YAML frontmatter) and JSON publishing queues."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from feed_dedup_queue.models import MediaItem, QueueItem
from feed_dedup_queue.platforms import normalize_platform

MD_IMAGE_RE = re.compile(r"!\[(?P<alt>[^\]]*)\]\((?P<src>[^)\s]+)(?:\s+\"[^\"]*\")?\)")
HTML_IMG_RE = re.compile(r"<img\b(?P<attrs>[^>]*)>", re.IGNORECASE)
HTML_ATTR_RE = re.compile(
    r"""(?P<key>[a-zA-Z0-9_-]+)\s*=\s*(?:"(?P<dq>[^"]*)"|'(?P<sq>[^']*)'|(?P<bare>[^\s>]+))"""
)


class QueueLoadError(ValueError):
    """Raised when a queue file or directory cannot be parsed."""


def parse_iso_datetime(value: str, *, source: str = "") -> datetime:
    """Parse an ISO-8601 timestamp, defaulting naive values to UTC."""
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(text)
    except ValueError as exc:
        loc = f" in {source}" if source else ""
        raise QueueLoadError(f"Invalid ISO-8601 timestamp {value!r}{loc}") from exc
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def extract_body_media(body: str) -> list[MediaItem]:
    """Extract inline Markdown and HTML image references from post body text."""
    found: list[MediaItem] = []
    seen: set[str] = set()

    for match in MD_IMAGE_RE.finditer(body):
        src = match.group("src").strip()
        alt = match.group("alt").strip()
        if src and src not in seen:
            seen.add(src)
            found.append(MediaItem(src=src, alt=alt, kind="image"))

    for match in HTML_IMG_RE.finditer(body):
        attrs: dict[str, str] = {}
        for attr in HTML_ATTR_RE.finditer(match.group("attrs")):
            key = attr.group("key").lower()
            val = attr.group("dq")
            if val is None:
                val = attr.group("sq")
            if val is None:
                val = attr.group("bare") or ""
            attrs[key] = val.strip()
        src = attrs.get("src", "")
        if src and src not in seen:
            seen.add(src)
            found.append(MediaItem(src=src, alt=attrs.get("alt", ""), kind="image"))

    return found


def _coerce_scalar(raw: str) -> Any:
    val = raw.strip()
    if not val:
        return ""
    if (val.startswith('"') and val.endswith('"')) or (val.startswith("'") and val.endswith("'")):
        return val[1:-1]
    lower = val.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False
    if lower in ("null", "none", "~"):
        return None
    if re.fullmatch(r"-?\d+", val):
        return int(val)
    if val.startswith("[") and val.endswith("]"):
        inner = val[1:-1].strip()
        if not inner:
            return []
        return [_coerce_scalar(part) for part in _split_inline_list(inner)]
    return val


def _split_inline_list(text: str) -> list[str]:
    parts: list[str] = []
    buf: list[str] = []
    quote: str | None = None
    for ch in text:
        if quote:
            buf.append(ch)
            if ch == quote:
                quote = None
        elif ch in ('"', "'"):
            quote = ch
            buf.append(ch)
        elif ch == ",":
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if buf:
        parts.append("".join(buf).strip())
    return parts


def _parse_frontmatter_block(block: str, source: str) -> dict[str, Any]:
    """Parse a clean YAML-subset frontmatter block using only the stdlib."""
    data: dict[str, Any] = {}
    lines = block.splitlines()
    i = 0
    n = len(lines)

    while i < n:
        raw_line = lines[i]
        stripped = raw_line.strip()
        if not stripped or stripped.startswith("#"):
            i += 1
            continue

        if ":" not in stripped:
            raise QueueLoadError(f"Malformed frontmatter line {raw_line!r} in {source}")

        key, _, rest = raw_line.partition(":")
        key = key.strip()
        rest = rest.strip()
        i += 1

        if rest:
            data[key] = _coerce_scalar(rest)
            continue

        # Block list (scalar list or list of shallow mapping dicts like media items).
        items: list[Any] = []
        while i < n:
            next_line = lines[i]
            next_stripped = next_line.strip()
            if not next_stripped or next_stripped.startswith("#"):
                i += 1
                continue
            if not next_line.startswith((" ", "\t", "-")):
                break
            if next_stripped.startswith("- "):
                entry = next_stripped[2:].strip()
                i += 1
                if ":" in entry and not entry.startswith(("http://", "https://", '"', "'")):
                    sub_key, _, sub_val = entry.partition(":")
                    obj: dict[str, Any] = {sub_key.strip(): _coerce_scalar(sub_val)}
                    while i < n:
                        sub_line = lines[i]
                        sub_strip = sub_line.strip()
                        if not sub_strip or sub_strip.startswith("#"):
                            i += 1
                            continue
                        if sub_strip.startswith("- ") or not sub_line.startswith((" ", "\t")):
                            break
                        if ":" in sub_strip:
                            sk, _, sv = sub_strip.partition(":")
                            obj[sk.strip()] = _coerce_scalar(sv)
                        i += 1
                    items.append(obj)
                else:
                    items.append(_coerce_scalar(entry))
            else:
                break
        data[key] = items

    return data


def _build_media_list(raw_media: Any, body: str, source: str) -> tuple[MediaItem, ...]:
    items: list[MediaItem] = []
    seen: set[str] = set()

    if raw_media is not None:
        if not isinstance(raw_media, list):
            raise QueueLoadError(f"'media' must be a list in {source}")
        for entry in raw_media:
            if isinstance(entry, str):
                src = entry.strip()
                alt = ""
                kind = "image"
            elif isinstance(entry, dict):
                src = str(entry.get("src") or entry.get("url") or entry.get("path") or "").strip()
                alt = str(entry.get("alt") or "").strip()
                kind = str(entry.get("kind") or "image").strip().lower()
            else:
                raise QueueLoadError(f"Invalid media entry {entry!r} in {source}")
            if src and src not in seen:
                seen.add(src)
                items.append(MediaItem(src=src, alt=alt, kind=kind))

    for inline in extract_body_media(body):
        if inline.src not in seen:
            seen.add(inline.src)
            items.append(inline)

    return tuple(items)


def _normalize_string_list(raw: Any, field_name: str, source: str) -> tuple[str, ...]:
    if raw is None:
        return ()
    if isinstance(raw, str):
        parts = [p.strip() for p in raw.split(",") if p.strip()]
        return tuple(parts)
    if isinstance(raw, list):
        return tuple(str(x).strip() for x in raw if str(x).strip())
    raise QueueLoadError(f"Field '{field_name}' must be a list or string in {source}")


def _item_from_mapping(
    raw: dict[str, Any],
    *,
    default_id: str,
    source: str,
    body_override: str | None = None,
) -> QueueItem:
    item_id = str(raw.get("id") or default_id).strip()
    if not item_id:
        raise QueueLoadError(f"Queue item missing 'id' in {source}")

    body = body_override if body_override is not None else str(raw.get("body") or "")
    body = body.strip()

    raw_title = raw.get("title")
    if raw_title is not None and str(raw_title).strip():
        title = str(raw_title).strip()
    else:
        first_line = next(
            (ln.strip().lstrip("# ").strip() for ln in body.splitlines() if ln.strip()), ""
        )
        title = first_line[:80] if first_line else item_id

    raw_platforms = raw.get("platforms")
    if raw_platforms is None and "platform" in raw:
        raw_platforms = raw["platform"]
    platforms = tuple(
        normalize_platform(p) for p in _normalize_string_list(raw_platforms, "platforms", source)
    )
    if not platforms:
        raise QueueLoadError(
            f"Queue item {item_id!r} must specify at least one platform in {source}"
        )

    tags = tuple(t.lower() for t in _normalize_string_list(raw.get("tags"), "tags", source))
    status = str(raw.get("status") or "queued").strip().lower()

    scheduled_raw = raw.get("scheduled_at")
    scheduled_at = (
        parse_iso_datetime(str(scheduled_raw), source=source)
        if scheduled_raw is not None and str(scheduled_raw).strip()
        else None
    )

    pinned_raw = raw.get("pinned", False)
    if isinstance(pinned_raw, bool):
        pinned = pinned_raw
    else:
        pinned = str(pinned_raw).strip().lower() in ("true", "1", "yes")

    try:
        priority = int(raw.get("priority", 0))
    except (TypeError, ValueError) as exc:
        raise QueueLoadError(f"Invalid integer priority for {item_id!r} in {source}") from exc

    media = _build_media_list(raw.get("media"), body, source)

    return QueueItem(
        id=item_id,
        title=title,
        body=body,
        platforms=platforms,
        tags=tags,
        status=status,
        scheduled_at=scheduled_at,
        pinned=pinned,
        priority=priority,
        media=media,
        source_path=source,
    )


def load_json_file(path: Path) -> list[QueueItem]:
    """Load one or more QueueItems from a JSON file."""
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise QueueLoadError(f"Invalid JSON in {path}: {exc}") from exc
    except OSError as exc:
        raise QueueLoadError(f"Failed to read {path}: {exc}") from exc

    if isinstance(raw, dict):
        records = raw["items"] if "items" in raw and isinstance(raw["items"], list) else [raw]
    elif isinstance(raw, list):
        records = raw
    else:
        raise QueueLoadError(f"Expected JSON object or array in {path}")

    items: list[QueueItem] = []
    for idx, rec in enumerate(records, start=1):
        if not isinstance(rec, dict):
            raise QueueLoadError(f"Expected object at index {idx - 1} in {path}")
        default_id = f"{path.stem}-{idx}"
        items.append(_item_from_mapping(rec, default_id=default_id, source=str(path)))
    return items


def load_markdown_file(path: Path) -> list[QueueItem]:
    """Load a Markdown queue item with YAML frontmatter."""
    try:
        content = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise QueueLoadError(f"Failed to read {path}: {exc}") from exc

    text = content.lstrip("\ufeff")
    if not text.startswith("---"):
        raise QueueLoadError(f"Markdown queue file missing frontmatter delimiter '---': {path}")

    lines = text.splitlines()
    end_idx: int | None = None
    for idx in range(1, len(lines)):
        if lines[idx].strip() == "---":
            end_idx = idx
            break
    if end_idx is None:
        raise QueueLoadError(f"Unclosed frontmatter block in {path}")

    fm_text = "\n".join(lines[1:end_idx])
    body = "\n".join(lines[end_idx + 1 :]).strip()
    meta = _parse_frontmatter_block(fm_text, source=str(path))
    return [
        _item_from_mapping(
            meta,
            default_id=path.stem,
            source=str(path),
            body_override=body,
        )
    ]


def load_queue(path: str | Path) -> list[QueueItem]:
    """Load queue items from a JSON file, Markdown file, or directory of both."""
    target = Path(path)
    if not target.exists():
        raise QueueLoadError(f"Queue path does not exist: {target}")

    items: list[QueueItem] = []
    if target.is_file():
        suffix = target.suffix.lower()
        if suffix == ".json":
            items.extend(load_json_file(target))
        elif suffix in (".md", ".markdown"):
            items.extend(load_markdown_file(target))
        else:
            raise QueueLoadError(f"Unsupported queue file format {suffix!r}: {target}")
    elif target.is_dir():
        files = sorted(
            p
            for p in target.rglob("*")
            if p.is_file() and p.suffix.lower() in (".json", ".md", ".markdown")
        )
        for file_path in files:
            if file_path.suffix.lower() == ".json":
                items.extend(load_json_file(file_path))
            else:
                items.extend(load_markdown_file(file_path))
    else:
        raise QueueLoadError(f"Unsupported path type: {target}")

    seen_ids: set[str] = set()
    for item in items:
        if item.id in seen_ids:
            raise QueueLoadError(f"Duplicate item id {item.id!r} found in queue")
        seen_ids.add(item.id)

    return items
