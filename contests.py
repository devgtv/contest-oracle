"""Pure helpers for classifying and formatting Codeforces contests.

No network or Discord imports here on purpose, so the helpers can be
unit-tested without a running bot.
"""

from __future__ import annotations

import datetime
import re

REACTION_EMOJIS = ["🔵", "🟢", "🟡"]
ROLE_NAMES = {"🔵": "Div 1/2", "🟢": "Div 3", "🟡": "Div 4"}
DIVISION_COLORS = {"🔵": 0x3498DB, "🟢": 0x2ECC71, "🟡": 0xF1C40F}
_DIVISION = re.compile(r"\bdiv(?:ision)?\.?\s*([1-4])\b", re.IGNORECASE)
_DIVISION_EMOJI = {"1": "🔵", "2": "🔵", "3": "🟢", "4": "🟡"}


def classify_contest(name: str) -> str | None:
    """Map a contest name to its reaction emoji, or None if not classified."""
    match = _DIVISION.search(name)
    return _DIVISION_EMOJI[match[1]] if match else None


def filter_upcoming(contests: list[dict]) -> list[tuple[dict, str]]:
    """Keep only classified contests whose phase is BEFORE."""
    upcoming = []
    seen = set()
    for contest in contests:
        if not isinstance(contest, dict) or contest.get("phase") != "BEFORE":
            continue
        contest_id = contest.get("id")
        if type(contest_id) is not int or contest_id <= 0 or contest_id in seen:
            continue
        name = contest.get("name")
        if not isinstance(name, str):
            continue
        if any(
            contest.get(key) is not None and type(contest[key]) is not int
            for key in ("startTimeSeconds", "durationSeconds")
        ):
            continue
        emoji = classify_contest(name)
        if emoji is not None:
            seen.add(contest_id)
            upcoming.append((contest, emoji))
    return upcoming


def sort_by_start_time(contests: list[tuple[dict, str]]) -> list[tuple[dict, str]]:
    return sorted(
        contests, key=lambda entry: (entry[0].get("startTimeSeconds") is None, entry[0].get("startTimeSeconds"))
    )


def contest_url(contest: dict) -> str:
    return f"https://codeforces.com/contest/{contest['id']}"


def format_start_time(contest: dict) -> str:
    ts = contest.get("startTimeSeconds")
    if ts is None:
        return "TBA"
    start = datetime.datetime.fromtimestamp(ts, datetime.timezone.utc)
    return start.strftime("%d/%m %H:%M UTC")


def format_discord_timestamp(contest: dict, style: str = "F") -> str:
    ts = contest.get("startTimeSeconds")
    if ts is None:
        return "TBA"
    return f"<t:{int(ts)}:{style}>"


def format_duration(duration_seconds: int | None) -> str:
    if not duration_seconds or duration_seconds <= 0:
        return "Unknown"
    hours, remainder = divmod(int(duration_seconds), 3600)
    minutes = remainder // 60
    if hours and minutes:
        return f"{hours}h {minutes}m"
    if hours:
        return f"{hours}h"
    if minutes:
        return f"{minutes}m"
    return "<1m"


def format_announcement(contest: dict, emoji: str, role_id: int | None = None) -> str:
    role_mention = f"<@&{role_id}>" if role_id else ""
    return (
        f"{role_mention}\n"
        f"📢 New contest detected!\n"
        f"{contest['name']}\n"
        f"Starts: {format_start_time(contest)}\n"
        f"{contest_url(contest)}"
    )


def format_list_entry(contest: dict, emoji: str) -> str:
    division = ROLE_NAMES.get(emoji, "")
    start_full = format_discord_timestamp(contest, "F")
    start_rel = format_discord_timestamp(contest, "R")
    timing = f"{start_full} ({start_rel})" if start_full != "TBA" else "TBA"
    duration_sec = contest.get("durationSeconds")
    duration_part = f" • ⏱️ {format_duration(duration_sec)}" if duration_sec else ""
    return f"{emoji} **[{contest['name']}]({contest_url(contest)})** ({division})\n📅 {timing}{duration_part}\n"


def filter_by_division(contests: list[tuple[dict, str]], emoji: str | None) -> list[tuple[dict, str]]:
    """Filter classified contests by division emoji, or return all if emoji is None/empty."""
    if not emoji or emoji == "all":
        return contests
    return [(contest, div_emoji) for contest, div_emoji in contests if div_emoji == emoji]


def format_contest_list_description(
    contests: list[tuple[dict, str]],
    *,
    max_items: int = 10,
    max_chars: int = 3900,
) -> tuple[str, int]:
    """Build an embed-safe contest list string and return ``(text, shown_count)``."""
    chunks: list[str] = []
    total_len = 0
    for contest, emoji in contests[:max_items]:
        entry = format_list_entry(contest, emoji)
        separator_len = 1 if chunks else 0
        if total_len + separator_len + len(entry) > max_chars:
            break
        chunks.append(entry)
        total_len += separator_len + len(entry)
    return "\n".join(chunks), len(chunks)


def in_reminder_window(start_ts: int | None, now_ts: int, reminder_minutes: int) -> bool:
    return start_ts is not None and 0 < start_ts - now_ts <= reminder_minutes * 60


def filter_reminders_due(
    contests: list[tuple[dict, str]],
    now_ts: int,
    reminder_minutes: int,
    already_reminded: set[int] | list[int],
) -> list[tuple[dict, str]]:
    """Return upcoming contests starting within *reminder_minutes* that have not been reminded yet."""
    if reminder_minutes <= 0:
        return []

    reminded_ids = set(already_reminded)
    due: list[tuple[dict, str]] = []
    for contest, emoji in contests:
        contest_id = contest.get("id")
        start_ts = contest.get("startTimeSeconds")
        if contest_id is None or start_ts is None or contest_id in reminded_ids:
            continue
        if in_reminder_window(start_ts, now_ts, reminder_minutes):
            due.append((contest, emoji))
    return due
