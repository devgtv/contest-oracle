from datetime import datetime, timedelta, timezone

from icalendar import Calendar

from calendar_export import export_calendar


def test_calendar_roundtrips_unicode_times_and_stable_ids():
    title = "São Paulo, etapa 1;\n" + "競技 " * 40
    contest = {"id": 42, "name": title, "startTimeSeconds": 1_800_000_000, "durationSeconds": 7200}
    events = export_calendar([(contest, "🔵"), ({"id": 43, "name": "TBA"}, "🟢")])
    assert events is not None
    (event,) = Calendar.from_ical(events).walk("VEVENT")
    start = datetime.fromtimestamp(contest["startTimeSeconds"], timezone.utc)
    assert event.decoded("dtstart") == start
    assert event.decoded("dtend") == start + timedelta(hours=2)
    assert str(event["summary"]) == title
    assert str(event["url"]) == "https://codeforces.com/contest/42"

    rescheduled = {**contest, "startTimeSeconds": 1_800_007_200, "durationSeconds": None}
    (later,) = Calendar.from_ical(export_calendar([(rescheduled, "🔵")])).walk("VEVENT")
    assert later["uid"] == event["uid"]
    assert "dtend" not in later


def test_calendar_requires_a_confirmed_start():
    assert export_calendar([({"id": 42, "name": "TBA"}, "🟢")]) is None
