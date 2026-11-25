import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import discord
import pytest

import main


@pytest.fixture(autouse=True)
def isolated_bot_state(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DATA_DIR", tmp_path)
    main.SERVER_CHANNELS.clear()
    main.SENT_CONTESTS.clear()
    main.SENT_REMINDERS.clear()
    main.REACTION_MESSAGES.clear()
    main.ROLE_IDS.clear()
    main.REMINDER_SETTINGS.clear()
    main.CONTEST_STARTS.clear()
    yield
    main.SERVER_CHANNELS.clear()
    main.SENT_CONTESTS.clear()
    main.SENT_REMINDERS.clear()
    main.REACTION_MESSAGES.clear()
    main.ROLE_IDS.clear()
    main.REMINDER_SETTINGS.clear()
    main.CONTEST_STARTS.clear()


def test_unavailable_schedule_is_not_reported_as_empty(monkeypatch):
    feed = SimpleNamespace(upcoming=AsyncMock(side_effect=main.CodeforcesUnavailable("offline")))
    monkeypatch.setattr(main.bot, "feed", feed, raising=False)
    interaction = MagicMock()
    interaction.response.defer = AsyncMock()
    interaction.followup.send = AsyncMock()
    asyncio.run(main.nextcontest.callback(interaction))
    interaction.followup.send.assert_awaited_once()
    assert "unavailable" in interaction.followup.send.await_args.args[0]


def test_sync_failure_and_reconnect_do_not_interrupt_polling(monkeypatch):
    sync = AsyncMock(side_effect=discord.HTTPException(MagicMock(status=503, reason="offline"), "failed"))
    start = MagicMock()
    monkeypatch.setattr(main.tree, "sync", sync)
    monkeypatch.setattr(main.check_contests, "start", start)
    client = main.OracleClient(intents=main.INTENTS)

    async def run():
        async with client:
            await client.setup_hook()
            await main.on_ready()
            await main.on_ready()
        assert client.feed.session.closed

    asyncio.run(run())
    start.assert_called_once()
    sync.assert_awaited_once()


def test_get_reminder_minutes(monkeypatch):
    monkeypatch.delenv("REMINDER_MINUTES", raising=False)
    assert main.get_reminder_minutes() == 60

    monkeypatch.setenv("REMINDER_MINUTES", "30")
    assert main.get_reminder_minutes() == 30

    monkeypatch.setenv("REMINDER_MINUTES", "-10")
    assert main.get_reminder_minutes() == 0

    monkeypatch.setenv("REMINDER_MINUTES", "not-a-number")
    assert main.get_reminder_minutes() == 60


def test_bad_history_does_not_partially_replace_loaded_state(tmp_path):
    main.SERVER_CHANNELS["10"] = 20
    (tmp_path / main.SERVER_CHANNELS_FILE).write_text('{"10": 999}')
    (tmp_path / main.SENT_CONTESTS_FILE).write_text('{"10": "42"}')
    with pytest.raises(main.StateFileError, match=main.SENT_CONTESTS_FILE):
        main.load_state(tmp_path)
    assert main.SERVER_CHANNELS == {"10": 20}


def test_server_reminder_override_survives_restart_and_can_return_to_default(monkeypatch):
    monkeypatch.setenv("REMINDER_MINUTES", "45")
    interaction = SimpleNamespace(guild_id=10, response=SimpleNamespace(send_message=AsyncMock()))
    asyncio.run(main.setreminder.callback(interaction, 0))
    main.REMINDER_SETTINGS.clear()
    main.load_state()
    assert main.get_reminder_minutes("10") == 0
    assert main.get_reminder_minutes("20") == 45
    asyncio.run(main.setreminder.callback(interaction, 15))
    assert main.get_reminder_minutes("10") == 15
    asyncio.run(main.setreminder.callback(interaction))
    main.load_state()
    assert main.get_reminder_minutes("10") == 45


def test_setchannel_keeps_working_channel_until_replacement_is_usable(tmp_path):
    main.SERVER_CHANNELS["10"] = 20
    guild, replacement = _make_mock_guild(channel_id=30)
    replacement.guild = guild
    interaction = SimpleNamespace(guild=guild, guild_id=guild.id, response=SimpleNamespace(send_message=AsyncMock()))
    replacement.permissions_for.return_value = discord.Permissions(view_channel=True, send_messages=True)
    asyncio.run(main.setchannel.callback(interaction, replacement))
    assert "Embed Links" in interaction.response.send_message.await_args.args[0]
    assert main.SERVER_CHANNELS["10"] == 20
    replacement.permissions_for.return_value.embed_links = True
    asyncio.run(main.setchannel.callback(interaction, replacement))
    main.load_state(tmp_path)
    assert main.SERVER_CHANNELS["10"] == 30


def test_unsetchannel_preserves_history_and_other_guilds():
    main.SERVER_CHANNELS.update({"10": 20, "11": 21})
    main.SENT_CONTESTS["10"] = [42]
    main.save_sent_contests()
    interaction = SimpleNamespace(guild_id=10, response=SimpleNamespace(send_message=AsyncMock()))
    asyncio.run(main.unsetchannel.callback(interaction))
    main.load_state()
    assert main.SERVER_CHANNELS == {"11": 21}
    assert main.SENT_CONTESTS == {"10": [42]}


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


def _role(role_id, name):
    return SimpleNamespace(id=role_id, name=name, permissions=discord.Permissions.none(), is_assignable=lambda: True)


def test_notify_guild_announces_and_reminds_without_double_ping(monkeypatch):
    role_blue = _role(101, "Div 1/2")
    role_green = _role(102, "Div 3")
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
    role_blue = _role(101, "Div 1/2")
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


def test_failed_announcement_is_retried_before_any_reminder(monkeypatch):
    role = _role(101, "Div 1/2")
    guild, channel = _make_mock_guild(roles=[role])
    monkeypatch.setattr(main.bot, "get_guild", lambda _: guild)
    channel.send.side_effect = [discord.HTTPException(MagicMock(status=503, reason="offline"), "failed"), None]
    contests = [({"id": 42, "name": "Round (Div. 2)", "startTimeSeconds": 1300}, "🔵")]

    for now in (1000, 1060, 1120):
        asyncio.run(main.notify_guild("10", 20, contests, now_ts=now, reminder_minutes=10))
    assert channel.send.await_count == 2
    assert all("New Contest" in call.kwargs["embed"].description for call in channel.send.await_args_list)
    assert main.SENT_CONTESTS["10"] == main.SENT_REMINDERS["10"] == [42]


def test_postponed_round_rearms_reminder_without_repeating_schedule_notice(monkeypatch):
    guild, channel = _make_mock_guild(roles=[_role(101, "Div 1/2")])
    monkeypatch.setattr(main.bot, "get_guild", lambda _: guild)
    contest = {"id": 42, "name": "Round (Div. 2)", "startTimeSeconds": 1600}

    def poll(now):
        asyncio.run(main.notify_guild("10", 20, [(contest, "🔵")], now_ts=now, reminder_minutes=10))

    poll(1000)  # The announcement already counted as the reminder.
    contest["startTimeSeconds"] = 4000
    poll(1060)
    main.load_state()
    poll(1120)
    poll(3400)
    poll(3460)
    notes = [call.kwargs["embed"].description for call in channel.send.await_args_list]
    assert len(notes) == 3
    assert "New Contest" in notes[0]
    assert "rescheduled" in notes[1] and "<t:1600:F>" in notes[1]
    assert "starting soon" in notes[2] and "<t:4000:R>" in notes[2]


def test_legacy_history_seeds_silently_and_failed_reschedule_is_retried(monkeypatch):
    guild, channel = _make_mock_guild(roles=[_role(101, "Div 1/2")])
    monkeypatch.setattr(main.bot, "get_guild", lambda _: guild)
    main.SENT_CONTESTS["10"] = [42]
    contest = {"id": 42, "name": "Round (Div. 2)", "startTimeSeconds": 5000}

    def poll():
        asyncio.run(main.notify_guild("10", 20, [(contest, "🔵")], now_ts=1000, reminder_minutes=10))

    poll()
    channel.send.assert_not_awaited()
    contest["startTimeSeconds"] = 1500
    channel.send.side_effect = [discord.HTTPException(MagicMock(status=503, reason="offline"), "failed"), None]
    poll()
    assert main.CONTEST_STARTS["10"]["42"] == 5000
    poll()
    poll()
    assert channel.send.await_count == 2
    assert main.CONTEST_STARTS["10"]["42"] == 1500
    assert main.SENT_REMINDERS["10"] == [42]


def test_reaction_role_add_and_remove_with_uncached_member(monkeypatch):
    role_blue = _role(101, "Div 1/2")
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


def test_cached_subscription_role_is_rechecked_if_its_permissions_change():
    role = _role(101, "Div 1/2")
    guild, _ = _make_mock_guild(roles=[role])
    assert asyncio.run(main.resolve_guild_role_id(guild, "🔵")) == role.id
    role.permissions.manage_messages = True
    assert asyncio.run(main.resolve_guild_role_id(guild, "🔵")) is None
    guild.create_role.assert_not_called()
