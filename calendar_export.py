"""Generate a portable iCalendar snapshot of the announced divisions."""

from datetime import datetime, timedelta, timezone

from icalendar import Calendar, Event

from contests import contest_url


def export_calendar(contests: list[tuple[dict, str]]) -> bytes | None:
    calendar = Calendar()
    calendar.add("prodid", "-//Contest Oracle//Codeforces contests//EN")
    calendar.add("version", "2.0")
    stamp = datetime.now(timezone.utc)
    for contest, _ in contests:
        timestamp = contest.get("startTimeSeconds")
        if timestamp is None:
            continue
        start = datetime.fromtimestamp(timestamp, timezone.utc)
        event = Event()
        event.add("uid", f"contest-{contest['id']}@codeforces.com")
        event.add("dtstamp", stamp)
        event.add("dtstart", start)
        if (duration := contest.get("durationSeconds")) and duration > 0:
            event.add("dtend", start + timedelta(seconds=duration))
        event.add("summary", contest["name"])
        event.add("url", contest_url(contest))
        calendar.add_component(event)
    return calendar.to_ical() if calendar.subcomponents else None
