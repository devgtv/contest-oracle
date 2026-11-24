"""Atomic, UTF-8 safe JSON persistence helpers for Contest Oracle."""

from __future__ import annotations

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any

log = logging.getLogger("contest_oracle.storage")


def load_json_dict(path: Path) -> dict[str, Any]:
    """Load a JSON object from *path*, returning ``{}`` if missing or invalid."""
    if not path.exists():
        return {}
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        log.warning("Failed to read %s: %s", path, exc)
        return {}

    if not raw.strip():
        return {}

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        log.warning("Corrupted JSON in %s (%s); starting with empty state.", path, exc)
        return {}

    if not isinstance(data, dict):
        log.warning("Expected JSON object in %s, got %s; starting with empty state.", path, type(data).__name__)
        return {}

    return data


def save_json_dict(path: Path, data: dict[str, Any]) -> None:
    """Atomically write *data* as formatted UTF-8 JSON to *path*."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as tmp:
            tmp_path = tmp.name
            json.dump(data, tmp, indent=4, ensure_ascii=False)
            tmp.write("\n")
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path is not None:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
        raise
