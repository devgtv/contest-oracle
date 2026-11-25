"""Atomic, UTF-8 safe JSON persistence helpers for Contest Oracle."""

from __future__ import annotations

import contextlib
import json
import os
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

T = TypeVar("T")


class StateFileError(ValueError):
    """An existing state file cannot be used safely."""


def load_json_dict(path: Path) -> dict[str, Any]:
    """Only a missing file represents empty state; never discard unreadable history."""
    try:
        with path.open(encoding="utf-8") as source:
            data = json.load(source)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        raise StateFileError(f"Cannot read {path}: {exc}") from exc

    if not isinstance(data, dict):
        raise StateFileError(f"Expected a JSON object in {path}")
    return data


def load_guild_dict(path: Path, valid_value: Callable[[Any], bool]) -> dict[str, Any]:
    data = load_json_dict(path)
    for guild, value in data.items():
        if not is_id_key(guild) or not valid_value(value):
            raise StateFileError(f"Invalid entry for guild {guild!r} in {path}")
    return data


def is_id_key(value: str) -> bool:
    return value.isascii() and value.isdecimal() and 1 <= len(value) <= 20 and value[0] != "0"


def is_id(value: Any) -> bool:
    return type(value) is int and value > 0


def is_id_list(value: Any) -> bool:
    return isinstance(value, list) and all(is_id(item) for item in value)


def is_start_map(value: Any) -> bool:
    return isinstance(value, dict) and all(is_id_key(key) and is_id(ts) for key, ts in value.items())


def set_guild_value(path: Path, settings: dict[str, T], guild: str, value: T | None) -> None:
    """Publish a settings change in memory only after the new file is durable."""
    updated = settings.copy()
    if value is None:
        updated.pop(guild, None)
    else:
        updated[guild] = value
    save_json_dict(path, updated)
    settings.clear()
    settings.update(updated)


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
            with contextlib.suppress(OSError):
                os.unlink(tmp_path)
        raise
