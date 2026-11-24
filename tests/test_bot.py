import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest
import requests

import main


@pytest.fixture(autouse=True)
def isolated_bot_state(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    main.SERVER_CHANNELS.clear()
    main.SENT_CONTESTS.clear()
    main.SENT_REMINDERS.clear()
    main.REACTION_MESSAGES.clear()
    main.ROLE_IDS.clear()
    yield
    main.SERVER_CHANNELS.clear()
    main.SENT_CONTESTS.clear()
    main.SENT_REMINDERS.clear()
    main.REACTION_MESSAGES.clear()
    main.ROLE_IDS.clear()


def test_fetch_codeforces_contests_success(monkeypatch):
    fake_response = MagicMock()
    fake_response.json.return_value = {
        "status": "OK",
        "result": [
            {"id": 1, "name": "Codeforces Round 100 (Div. 2)", "phase": "BEFORE", "startTimeSeconds": 2000},
            {"id": 2, "name": "Codeforces Round 99 (Div. 3)", "phase": "FINISHED", "startTimeSeconds": 1000},
            {"id": 3, "name": "ICPC Finals", "phase": "BEFORE", "startTimeSeconds": 3000},
        ],
    }
    monkeypatch.setattr(main.requests, "get", MagicMock(return_value=fake_response))

    upcoming = main.fetch_codeforces_contests()
    assert len(upcoming) == 1
    assert upcoming[0][0]["id"] == 1
    assert upcoming[0][1] == "🔵"


def test_fetch_codeforces_contests_handles_errors(monkeypatch):
    monkeypatch.setattr(main.requests, "get", MagicMock(side_effect=requests.Timeout("timeout")))
    assert main.fetch_codeforces_contests() == []

    bad_status = MagicMock()
    bad_status.json.return_value = {"status": "FAILED"}
    monkeypatch.setattr(main.requests, "get", MagicMock(return_value=bad_status))
    assert main.fetch_codeforces_contests() == []

    bad_json = MagicMock()
    bad_json.json.side_effect = ValueError("invalid json")
    monkeypatch.setattr(main.requests, "get", MagicMock(return_value=bad_json))
    assert main.fetch_codeforces_contests() == []


def test_get_reminder_minutes(monkeypatch):
    monkeypatch.delenv("REMINDER_MINUTES", raising=False)
    assert main.get_reminder_minutes() == 60

    monkeypatch.setenv("REMINDER_MINUTES", "30")
    assert main.get_reminder_minutes() == 30

    monkeypatch.setenv("REMINDER_MINUTES", "-10")
    assert main.get_reminder_minutes() == 0

    monkeypatch.setenv("REMINDER_MINUTES", "not-a-number")
    assert main.get_reminder_minutes() == 60


def _make_mock_guild(guild_id=10, channel_id=20, roles=None):
    channel = MagicMock()
    channel.id = channel_id
    channel.name = "contests"
    channel.send = AsyncMock()

    guild = MagicMock()
    guild.id = guild_id
    guild.name = "Test Guild"
    guild.roles = roles or []
    guild.get_channel = MagicMock(return_value=channel)
    guild.get_role = MagicMock(side_effect=lambda rid: next((r for r in guild.roles if r.id == rid), None))
    return guild, channel


def test_notify_guild_announces_and_reminds_without_double_ping(monkeypatch):
    role_blue = SimpleNamespace(id=101, name="Div 1/2")
    role_green = SimpleNamespace(id=102, name="Div 3")
    guild, channel = _make_mock_guild(roles=[role_blue, role_green])
    main.ROLE_IDS["10"] = {"🔵": 101, "🟢": 102}
    monkeypatch.setattr(main.bot, "get_guild", MagicMock(return_value=guild))

    now = 1_700_000_000
    # Contest 1: new AND inside reminder window -> announced once, marked reminded (no duplicate reminder).
    # Contest 2: already announced earlier, now inside reminder window -> reminder sent.
    c1 = {"id": 1, "name": "Round 1 (Div. 2)", "startTimeSeconds": now + 1200, "durationSeconds": 7200}
    c2 = {"id": 2, "name": "Round 2 (Div. 3)", "startTimeSeconds": now + 1800, "durationSeconds": 7200}
    main.SENT_CONTESTS["10"] = [2]

    asyncio.run(main.notify_guild("10", 20, [(c1, "🔵"), (c2, "🟢")], now_ts=now, reminder_minutes=60))

    assert channel.send.await_count == 2
    first_call = channel.send.await_args_list[0].kwargs
    assert first_call["content"] == "<@&101>"
    assert "New Contest Detected" in first_call["embed"].description

    second_call = channel.send.await_args_list[1].kwargs
    assert second_call["content"] == "<@&102>"
    assert "starting soon" in second_call["embed"].description

    assert main.SENT_CONTESTS["10"] == [2, 1]
    assert set(main.SENT_REMINDERS["10"]) == {1, 2}


def test_notify_guild_continues_on_send_failure(monkeypatch):
    role_blue = SimpleNamespace(id=101, name="Div 1/2")
    guild, channel = _make_mock_guild(roles=[role_blue])
    main.ROLE_IDS["10"] = {"🔵": 101}
    monkeypatch.setattr(main.bot, "get_guild", MagicMock(return_value=guild))

    http_err = discord.HTTPException(MagicMock(status=500, reason="err"), "send failed")
    channel.send = AsyncMock(side_effect=[http_err, None])

    now = 1_700_000_000
    c1 = {"id": 1, "name": "Round 1 (Div. 2)", "startTimeSeconds": now + 10000}
    c2 = {"id": 2, "name": "Round 2 (Div. 2)", "startTimeSeconds": now + 20000}

    asyncio.run(main.notify_guild("10", 20, [(c1, "🔵"), (c2, "🔵")], now_ts=now, reminder_minutes=60))

    assert main.SENT_CONTESTS["10"] == [2]


def test_reaction_role_add_and_remove_with_uncached_member(monkeypatch):
    role_blue = SimpleNamespace(id=101, name="Div 1/2")
    guild, _ = _make_mock_guild(roles=[role_blue])
    main.ROLE_IDS["10"] = {"🔵": 101}
    main.REACTION_MESSAGES["10"] = 555

    member = MagicMock()
    member.name = "alice"
    member.bot = False
    member.add_roles = AsyncMock()
    member.remove_roles = AsyncMock()

    guild.get_member = MagicMock(return_value=None)
    guild.fetch_member = AsyncMock(return_value=member)
    monkeypatch.setattr(main.bot, "get_guild", MagicMock(return_value=guild))

    payload = SimpleNamespace(
        guild_id=10,
        user_id=999,
        message_id=555,
        emoji=SimpleNamespace(name="🔵"),
        member=None,
    )

    asyncio.run(main._handle_reaction_role(payload, add=True))
    member.add_roles.assert_awaited_once_with(role_blue)

    asyncio.run(main._handle_reaction_role(payload, add=False))
    member.remove_roles.assert_awaited_once_with(role_blue)

    # Wrong message ID is ignored.
    wrong_msg = SimpleNamespace(
        guild_id=10,
        user_id=999,
        message_id=999999,
        emoji=SimpleNamespace(name="🔵"),
        member=None,
    )
    asyncio.run(main._handle_reaction_role(wrong_msg, add=True))
    assert member.add_roles.await_count == 1
