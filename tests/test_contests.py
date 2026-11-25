import datetime

from contests import (
    classify_contest,
    contest_url,
    filter_by_division,
    filter_reminders_due,
    filter_upcoming,
    format_announcement,
    format_contest_list_description,
    format_discord_timestamp,
    format_duration,
    format_list_entry,
    format_start_time,
    sort_by_start_time,
)


def make_contest(cid=1, name="Codeforces Round 2000 (Div. 2)", phase="BEFORE", start=1_700_000_000):
    return {"id": cid, "name": name, "phase": phase, "startTimeSeconds": start}


def test_classify_blue_divisions():
    assert classify_contest("Codeforces Round 1 (Div. 1)") == "🔵"
    assert classify_contest("Codeforces Round 1 (Div. 2)") == "🔵"
    assert classify_contest("Codeforces Round 1 (Div. 1 + Div. 2)") == "🔵"


def test_classify_green_and_yellow():
    assert classify_contest("Codeforces Round 1 (Div. 3)") == "🟢"
    assert classify_contest("Codeforces Round 1 (Div. 4)") == "🟡"


def test_classify_unclassified():
    assert classify_contest("Codeforces Round 1") is None
    assert classify_contest("") is None
    assert classify_contest("ICPC World Finals 2026") is None
    assert classify_contest("Round (Div. 20)") is None


def test_classify_division_spelling_variants():
    assert classify_contest("Educational Round (rated for DIV.2)") == "🔵"
    assert classify_contest("Round (Division 3)") == "🟢"
    assert classify_contest("Round (div 4)") == "🟡"


def test_filter_upcoming_only_before_and_classified():
    contests = [
        make_contest(cid=1, name="Codeforces Round 1 (Div. 2)"),
        make_contest(cid=2, name="Codeforces Round 2 (Div. 3)"),
        make_contest(cid=3, name="Codeforces Round 3 (Div. 4)", phase="FINISHED"),
        make_contest(cid=4, name="ICPC Finals"),
    ]
    result = filter_upcoming(contests)
    assert [c["id"] for c, _ in result] == [1, 2]
    assert [emoji for _, emoji in result] == ["🔵", "🟢"]


def test_sort_by_start_time():
    contests = [(make_contest(cid=1, start=300), "🔵"), (make_contest(cid=2, start=100), "🟢")]
    result = sort_by_start_time(contests)
    assert [c["id"] for c, _ in result] == [2, 1]


def test_format_announcement_with_role_and_without():
    start = datetime.datetime.fromtimestamp(1_700_000_000, datetime.timezone.utc).strftime("%d/%m %H:%M UTC")
    expected_without = (
        f"\n📢 New contest detected!\nCodeforces Round 2000 (Div. 2)\nStarts: {start}\nhttps://codeforces.com/contest/1"
    )
    assert format_announcement(make_contest(), "🔵") == expected_without

    with_role = format_announcement(make_contest(), "🔵", role_id=123)
    assert with_role.startswith("<@&123>\n")


def test_format_list_entry():
    contest = make_contest()
    contest["durationSeconds"] = 7200
    entry = format_list_entry(contest, "🟢")
    assert "Div 3" in entry
    assert "https://codeforces.com/contest/1" in entry
    assert "<t:1700000000:F>" in entry
    assert "<t:1700000000:R>" in entry
    assert "2h" in entry


def test_format_duration_variants():
    assert format_duration(None) == "Unknown"
    assert format_duration(0) == "Unknown"
    assert format_duration(-10) == "Unknown"
    assert format_duration(30) == "<1m"
    assert format_duration(2700) == "45m"
    assert format_duration(7200) == "2h"
    assert format_duration(9000) == "2h 30m"


def test_missing_start_time_fallbacks():
    contest = {"id": 99, "name": "Mystery Round (Div. 2)"}
    assert format_start_time(contest) == "TBA"
    assert format_discord_timestamp(contest) == "TBA"
    assert contest_url(contest) == "https://codeforces.com/contest/99"
    sorted_list = sort_by_start_time([(make_contest(cid=1, start=200), "🔵"), (contest, "🔵")])
    assert [c["id"] for c, _ in sorted_list] == [1, 99]


def test_filter_reminders_due_boundaries():
    now = 1_700_000_000
    contests = [
        (make_contest(cid=1, start=now), "🔵"),  # already starting now (0s left -> excluded)
        (make_contest(cid=2, start=now - 60), "🔵"),  # in the past -> excluded
        (make_contest(cid=3, start=now + 1800), "🟢"),  # 30m away -> due
        (make_contest(cid=4, start=now + 3600), "🟡"),  # exact 60m boundary -> due
        (make_contest(cid=5, start=now + 3601), "🔵"),  # 60m+1s away -> excluded
        (make_contest(cid=6, start=now + 600), "🟢"),  # already reminded -> excluded
        ({"id": 7, "name": "No time (Div. 2)"}, "🔵"),  # missing startTimeSeconds -> excluded
    ]
    due = filter_reminders_due(contests, now_ts=now, reminder_minutes=60, already_reminded=[6])
    assert [c["id"] for c, _ in due] == [3, 4]
    assert filter_reminders_due(contests, now_ts=now, reminder_minutes=0, already_reminded=[]) == []
    assert filter_reminders_due(contests, now_ts=now, reminder_minutes=-5, already_reminded=[]) == []


def test_filter_by_division():
    contests = [
        (make_contest(cid=1), "🔵"),
        (make_contest(cid=2), "🟢"),
        (make_contest(cid=3), "🟡"),
    ]
    assert [c["id"] for c, _ in filter_by_division(contests, None)] == [1, 2, 3]
    assert [c["id"] for c, _ in filter_by_division(contests, "all")] == [1, 2, 3]
    assert [c["id"] for c, _ in filter_by_division(contests, "🟢")] == [2]


def test_format_contest_list_description_respects_limits():
    contests = [(make_contest(cid=i, name=f"Codeforces Round {i} (Div. 2)"), "🔵") for i in range(1, 15)]
    text, count = format_contest_list_description(contests, max_items=10, max_chars=260)
    assert len(text) <= 260
    assert 1 <= count < 10

    full_text, full_count = format_contest_list_description(contests, max_items=5, max_chars=3900)
    assert full_count == 5
    assert "Codeforces Round 5" in full_text
