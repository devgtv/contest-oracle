import io
import logging
import os
import time
from pathlib import Path

import aiohttp
import discord
from discord import app_commands
from discord.ext import tasks
from dotenv import load_dotenv

from calendar_export import export_calendar
from codeforces import CodeforcesUnavailable, ContestFeed
from contests import (
    DIVISION_COLORS,
    REACTION_EMOJIS,
    ROLE_NAMES,
    contest_url,
    filter_by_division,
    format_contest_list_description,
    format_discord_timestamp,
    format_duration,
    in_reminder_window,
)
from storage import StateFileError, is_id, is_id_list, is_start_map, load_guild_dict, save_json_dict, set_guild_value

# ===============================
# Logging
# ===============================
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
log = logging.getLogger("contest_oracle")
logging.getLogger("discord").setLevel(logging.WARNING)

# ===============================
# bot data
# ===============================
DATA_DIR = Path(os.environ.get("DATA_DIR", "."))

SERVER_CHANNELS_FILE = "server_channels.json"
SENT_CONTESTS_FILE = "sent_contests.json"
SENT_REMINDERS_FILE = "sent_reminders.json"
REACTION_MESSAGES_FILE = "reaction_messages.json"
REMINDER_SETTINGS_FILE = "reminder_settings.json"
CONTEST_STARTS_FILE = "contest_starts.json"
DEFAULT_REMINDER_MINUTES = 60
MAX_GUILD_REMINDER = 7 * 24 * 60


def get_reminder_minutes(guild_key: str | None = None) -> int:
    if guild_key is not None and guild_key in REMINDER_SETTINGS:
        return REMINDER_SETTINGS[guild_key]
    raw = os.environ.get("REMINDER_MINUTES", str(DEFAULT_REMINDER_MINUTES)).strip()
    if not raw:
        return DEFAULT_REMINDER_MINUTES
    try:
        minutes = int(raw)
    except ValueError:
        log.warning("Invalid REMINDER_MINUTES=%r; falling back to %s.", raw, DEFAULT_REMINDER_MINUTES)
        return DEFAULT_REMINDER_MINUTES
    return max(0, minutes)


# ===============================
# INTENTS
# ===============================
INTENTS = discord.Intents(guilds=True, guild_reactions=True)


class OracleClient(discord.Client):
    feed: ContestFeed

    async def setup_hook(self) -> None:
        self.feed = ContestFeed(aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=15)))
        try:
            await tree.sync()
        except discord.HTTPException:
            log.exception("Could not sync slash commands; configured alerts will still run.")
        check_contests.start()

    async def close(self) -> None:
        check_contests.cancel()
        if hasattr(self, "feed"):
            await self.feed.close()
        await super().close()


bot = OracleClient(intents=INTENTS)
tree = app_commands.CommandTree(bot)

# ===============================
# Persistent data
# ===============================
SERVER_CHANNELS: dict[str, int] = {}
SENT_CONTESTS: dict[str, list[int]] = {}
SENT_REMINDERS: dict[str, list[int]] = {}
REACTION_MESSAGES: dict[str, int] = {}
REMINDER_SETTINGS: dict[str, int] = {}
CONTEST_STARTS: dict[str, dict[str, int]] = {}


def load_state(data_dir: Path | None = None) -> None:
    """Load persistent state files from *data_dir* (defaults to DATA_DIR)."""
    base = data_dir if data_dir is not None else DATA_DIR
    loaded = [
        (SERVER_CHANNELS, load_guild_dict(base / SERVER_CHANNELS_FILE, is_id)),
        (SENT_CONTESTS, load_guild_dict(base / SENT_CONTESTS_FILE, is_id_list)),
        (SENT_REMINDERS, load_guild_dict(base / SENT_REMINDERS_FILE, is_id_list)),
        (REACTION_MESSAGES, load_guild_dict(base / REACTION_MESSAGES_FILE, is_id)),
        (CONTEST_STARTS, load_guild_dict(base / CONTEST_STARTS_FILE, is_start_map)),
        (
            REMINDER_SETTINGS,
            load_guild_dict(base / REMINDER_SETTINGS_FILE, lambda m: type(m) is int and 0 <= m <= MAX_GUILD_REMINDER),
        ),
    ]
    for target, data in loaded:
        target.clear()
        target.update(data)


def save_sent_contests(data_dir: Path | None = None) -> None:
    base = data_dir if data_dir is not None else DATA_DIR
    save_json_dict(base / SENT_CONTESTS_FILE, SENT_CONTESTS)


def save_sent_reminders(data_dir: Path | None = None) -> None:
    base = data_dir if data_dir is not None else DATA_DIR
    save_json_dict(base / SENT_REMINDERS_FILE, SENT_REMINDERS)


def save_reaction_messages(data_dir: Path | None = None) -> None:
    base = data_dir if data_dir is not None else DATA_DIR
    save_json_dict(base / REACTION_MESSAGES_FILE, REACTION_MESSAGES)


# ===============================
# Roles per guild for emoji
# ===============================
ROLE_IDS: dict[str, dict[str, int]] = {}


class DivisionRoleUnavailable(Exception):
    """A pre-existing division role cannot be used for self-service subscriptions."""


def is_subscription_role(role: discord.Role) -> bool:
    return role.permissions.value == 0 and role.is_assignable()


async def get_division_role(guild: discord.Guild, emoji: str) -> discord.Role:
    name = ROLE_NAMES[emoji]
    mapping = ROLE_IDS.setdefault(str(guild.id), {})
    cached = guild.get_role(mapping[emoji]) if emoji in mapping else None
    if cached is not None and cached.name == name and is_subscription_role(cached):
        return cached
    matches = [role for role in guild.roles if role.name == name]
    role = next((role for role in matches if is_subscription_role(role)), None)
    if role is None:
        if matches:
            raise DivisionRoleUnavailable(
                f"`{name}` must be an assignable role below the bot with no server permissions."
            )
        role = await guild.create_role(
            name=name, permissions=discord.Permissions.none(), reason="Contest Oracle subscription"
        )
        log.info("[%s] Role created: %s (%s)", guild.name, role.name, role.id)
    mapping[emoji] = role.id
    return role


async def ensure_guild_roles(guild: discord.Guild) -> None:
    for emoji in ROLE_NAMES:
        await get_division_role(guild, emoji)


async def resolve_guild_role_id(guild: discord.Guild, emoji: str) -> int | None:
    if emoji not in ROLE_NAMES:
        return None
    try:
        return (await get_division_role(guild, emoji)).id
    except (DivisionRoleUnavailable, discord.HTTPException) as e:
        log.warning("[%s] Could not resolve/create role for %s: %s", guild.name, emoji, e)
        return None


# ===============================
# Query the shared schedule for a slash command
# ===============================
async def query_contests(interaction: discord.Interaction, division: str) -> list[tuple[dict, str]]:
    try:
        upcoming = await bot.feed.upcoming()
    except CodeforcesUnavailable as exc:
        log.warning("%s", exc)
        await interaction.followup.send("Codeforces is temporarily unavailable. Please try again shortly.")
        return []

    contests = filter_by_division(upcoming, division)
    if not contests:
        await interaction.followup.send("No upcoming contests found for the selected division.")
    return contests


# ===============================
# Automatic loop for sending contests
# ===============================
def build_contest_embed(contest: dict, emoji: str, *, title_prefix: str = "📢 New Contest Detected!") -> discord.Embed:
    division = ROLE_NAMES.get(emoji, "Codeforces")
    color = DIVISION_COLORS.get(emoji, discord.Color.blue().value)
    embed = discord.Embed(
        title=f"{emoji} {contest['name']}",
        url=contest_url(contest),
        description=title_prefix,
        color=discord.Color(color),
    )
    start_full = format_discord_timestamp(contest, "F")
    start_rel = format_discord_timestamp(contest, "R")
    start_value = f"{start_full} ({start_rel})" if start_full != "TBA" else "TBA"
    embed.add_field(name="Starts", value=start_value, inline=True)
    embed.add_field(name="Duration", value=format_duration(contest.get("durationSeconds")), inline=True)
    embed.add_field(name="Division", value=division, inline=True)
    return embed


async def notify_guild(
    guild_id,
    channel_id,
    contests,
    *,
    now_ts: int | None = None,
    reminder_minutes: int | None = None,
):
    guild = bot.get_guild(int(guild_id))
    if not guild:
        log.warning("Guild %s not found", guild_id)
        return

    channel = guild.get_channel(channel_id)
    if not channel:
        log.warning("Channel %s not found in %s", channel_id, guild.name)
        return

    guild_key = str(guild_id)
    announced = set(SENT_CONTESTS.get(guild_key, []))
    reminded = set(SENT_REMINDERS.get(guild_key, []))
    current_ts = int(time.time()) if now_ts is None else now_ts
    lead_minutes = get_reminder_minutes(guild_key) if reminder_minutes is None else reminder_minutes
    known_starts = CONTEST_STARTS.get(guild_key, {})
    active = {str(contest["id"]) for contest, _ in contests}
    next_starts = {key: ts for key, ts in known_starts.items() if key in active or ts > current_ts}

    for contest, emoji in contests:
        contest_id = contest["id"]
        key = str(contest_id)
        start = contest.get("startTimeSeconds")
        if start is not None and start <= current_ts:
            continue
        previous = known_starts.get(key)
        changed = previous is not None and start is not None and start != previous
        due = in_reminder_window(start, current_ts, lead_minutes)
        if contest_id not in announced:
            description = "📢 New Contest Detected!"
        elif changed:
            description = f"🗓️ Contest rescheduled! Previously <t:{previous}:F>."
        elif due and contest_id not in reminded:
            description = f"⏰ Contest starting soon ({format_discord_timestamp(contest, 'R')})!"
        else:
            if start is not None:
                next_starts[key] = start  # Silently seed the baseline for existing installations.
            continue

        role_id = await resolve_guild_role_id(guild, emoji)
        try:
            await channel.send(
                content=f"<@&{role_id}>" if role_id else None,
                embed=build_contest_embed(contest, emoji, title_prefix=description),
                allowed_mentions=discord.AllowedMentions(roles=True, users=False, everyone=False),
            )
        except discord.HTTPException as e:
            log.warning("[%s] Failed to send notice for contest %s: %s", guild.name, contest_id, e)
            continue
        log.info("[%s] Sent notice for contest %s to %s", guild.name, contest_id, channel.name)
        if start is not None:
            next_starts[key] = start
        if contest_id not in announced:
            announced.add(contest_id)
            SENT_CONTESTS.setdefault(guild_key, []).append(contest_id)
            save_sent_contests()
        if due and contest_id not in reminded:
            reminded.add(contest_id)
            SENT_REMINDERS.setdefault(guild_key, []).append(contest_id)
            save_sent_reminders()
        elif changed and not due and contest_id in reminded:
            reminded.remove(contest_id)
            SENT_REMINDERS[guild_key].remove(contest_id)
            save_sent_reminders()

    if next_starts != known_starts:
        set_guild_value(DATA_DIR / CONTEST_STARTS_FILE, CONTEST_STARTS, guild_key, next_starts or None)


@tasks.loop(minutes=1)
async def check_contests():
    if not SERVER_CHANNELS:
        return
    try:
        contests = await bot.feed.upcoming()
    except CodeforcesUnavailable as exc:
        log.warning("%s", exc)
        return

    for guild_id, channel_id in list(SERVER_CHANNELS.items()):
        try:
            await notify_guild(guild_id, channel_id, contests)
        except Exception:
            log.exception("Error while notifying guild %s", guild_id)


@check_contests.before_loop
async def wait_for_guilds():
    await bot.wait_until_ready()


# ===============================
# Command /reactionrole
# ===============================
@tree.command(name="reactionrole", description="Sets up reaction roles and creates roles automatically")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def reactionrole(interaction: discord.Interaction):
    guild = interaction.guild
    channel = interaction.channel
    if guild is None or channel is None:
        await interaction.response.send_message("This command can only be used inside a server.", ephemeral=True)
        return

    await interaction.response.defer(ephemeral=True)
    log.info("[%s] Command /reactionrole executed (guild id %s)", guild.name, guild.id)

    try:
        await ensure_guild_roles(guild)
    except DivisionRoleUnavailable as exc:
        await interaction.followup.send(str(exc), ephemeral=True)
        return
    except discord.Forbidden:
        await interaction.followup.send(
            "Missing **Manage Roles** permission. Please grant it to the bot and try again.",
            ephemeral=True,
        )
        return
    except discord.HTTPException as e:
        log.warning("[%s] Failed to create roles: %s", guild.name, e)
        await interaction.followup.send("Could not create division roles due to a Discord error.", ephemeral=True)
        return

    desc = "React with the contests you want to receive alerts for:\n\n🔵 Div 1/2\n🟢 Div 3\n🟡 Div 4"
    embed = discord.Embed(title="Reaction Roles — Codeforces", description=desc, color=discord.Color.blue())
    try:
        msg = await channel.send(embed=embed)
        for emoji in REACTION_EMOJIS:
            await msg.add_reaction(emoji)
    except discord.Forbidden:
        await interaction.followup.send(
            "Missing permissions to send messages or add reactions in this channel.",
            ephemeral=True,
        )
        return
    except discord.HTTPException as e:
        log.warning("[%s] Failed to post reaction role message: %s", guild.name, e)
        await interaction.followup.send("Failed to set up reaction role message.", ephemeral=True)
        return

    REACTION_MESSAGES[str(guild.id)] = msg.id
    save_reaction_messages()

    await interaction.followup.send("Reaction roles configured and roles created automatically!", ephemeral=True)


DIVISION_CHOICES = [
    app_commands.Choice(name="All divisions", value="all"),
    app_commands.Choice(name="🔵 Div 1/2", value="🔵"),
    app_commands.Choice(name="🟢 Div 3", value="🟢"),
    app_commands.Choice(name="🟡 Div 4", value="🟡"),
]


# ===============================
# Command /listdivs
# ===============================
@tree.command(name="listdivs", description="Shows upcoming contests by division")
@app_commands.describe(division="Filter by Codeforces division")
@app_commands.choices(division=DIVISION_CHOICES)
async def listdivs(interaction: discord.Interaction, division: app_commands.Choice[str] | None = None):
    guild_label = interaction.guild.name if interaction.guild else "DM"
    guild_id = interaction.guild.id if interaction.guild else "N/A"
    selected = division.value if division else "all"
    log.info("[%s] Command /listdivs called (guild id %s, division=%s)", guild_label, guild_id, selected)
    await interaction.response.defer(ephemeral=False)

    contests = await query_contests(interaction, selected)
    if not contests:
        return

    description, shown = format_contest_list_description(contests, max_items=10)
    title_suffix = f" — {ROLE_NAMES[selected]}" if selected in ROLE_NAMES else ""
    color = DIVISION_COLORS.get(selected, discord.Color.blue().value)
    embed = discord.Embed(
        title=f"📅 Upcoming Codeforces Contests{title_suffix}",
        description=description,
        color=discord.Color(color),
    )
    embed.set_footer(text=f"Showing {shown} of {len(contests)} upcoming contest(s)")
    await interaction.followup.send(embed=embed)


# ===============================
# Command /nextcontest
# ===============================
@tree.command(name="nextcontest", description="Shows the very next upcoming Codeforces contest")
@app_commands.describe(division="Optional division filter")
@app_commands.choices(division=DIVISION_CHOICES)
async def nextcontest(interaction: discord.Interaction, division: app_commands.Choice[str] | None = None):
    guild_label = interaction.guild.name if interaction.guild else "DM"
    guild_id = interaction.guild.id if interaction.guild else "N/A"
    selected = division.value if division else "all"
    log.info("[%s] Command /nextcontest called (guild id %s, division=%s)", guild_label, guild_id, selected)
    await interaction.response.defer(ephemeral=False)

    contests = await query_contests(interaction, selected)
    if not contests:
        return

    contest, emoji = contests[0]
    embed = build_contest_embed(contest, emoji, title_prefix="⏭️ Next Upcoming Contest")
    await interaction.followup.send(embed=embed)


@tree.command(name="calendar", description="Download upcoming contests as an iCalendar file")
@app_commands.describe(division="Optional division filter")
@app_commands.choices(division=DIVISION_CHOICES)
async def calendar(interaction: discord.Interaction, division: app_commands.Choice[str] | None = None):
    await interaction.response.defer(ephemeral=True)
    contests = await query_contests(interaction, division.value if division else "all")
    if not contests:
        return
    data = export_calendar(contests)
    if data is None:
        await interaction.followup.send("No confirmed start times to export.", ephemeral=True)
        return
    await interaction.followup.send(file=discord.File(io.BytesIO(data), filename="codeforces.ics"), ephemeral=True)


# ===============================
# Command /status
# ===============================
@tree.command(name="status", description="Shows the bot configuration and tracking status for this server")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def status(interaction: discord.Interaction):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("This command can only be used inside a server.", ephemeral=True)
        return

    guild_key = str(guild.id)
    channel_id = SERVER_CHANNELS.get(guild_key)
    channel_value = f"<#{channel_id}>" if channel_id else "Not configured (`/setchannel`)"

    reaction_msg_id = REACTION_MESSAGES.get(guild_key)
    reaction_value = f"Message ID `{reaction_msg_id}`" if reaction_msg_id else "Not configured (`/reactionrole`)"

    role_lines = []
    for emoji, role_name in ROLE_NAMES.items():
        role = discord.utils.get(guild.roles, name=role_name)
        role_lines.append(f"{emoji} {role.mention}" if role else f"{emoji} `{role_name}` (missing)")

    reminder_mins = get_reminder_minutes(guild_key)
    reminder_value = f"{reminder_mins} min before start" if reminder_mins > 0 else "Disabled"
    reminder_value += " (server override)" if guild_key in REMINDER_SETTINGS else " (default)"

    announced_count = len(SENT_CONTESTS.get(guild_key, []))
    reminded_count = len(SENT_REMINDERS.get(guild_key, []))

    embed = discord.Embed(title=f"🔮 Contest Oracle Status — {guild.name}", color=discord.Color.blurple())
    embed.add_field(name="Alert Channel", value=channel_value, inline=True)
    embed.add_field(name="Reaction Role Message", value=reaction_value, inline=True)
    embed.add_field(name="Pre-contest Reminder", value=reminder_value, inline=True)
    embed.add_field(name="Division Roles", value="\n".join(role_lines), inline=False)
    embed.add_field(
        name="Tracked History",
        value=f"{announced_count} announced • {reminded_count} reminded",
        inline=False,
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)


@tree.command(name="setreminder", description="Customize the reminder lead time for this server")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
@app_commands.describe(minutes="Minutes before start (0 disables); omit to restore the bot default")
async def setreminder(
    interaction: discord.Interaction, minutes: app_commands.Range[int, 0, MAX_GUILD_REMINDER] | None = None
):
    guild_key = str(interaction.guild_id)
    try:
        set_guild_value(DATA_DIR / REMINDER_SETTINGS_FILE, REMINDER_SETTINGS, guild_key, minutes)
    except OSError:
        log.exception("Could not save reminder settings for guild %s", guild_key)
        await interaction.response.send_message(
            "Could not save the reminder setting. Please try again.", ephemeral=True
        )
        return
    effective = get_reminder_minutes(guild_key)
    result = f"{effective} min before start" if effective else "disabled"
    source = "Bot default restored" if minutes is None else "Server reminder updated"
    await interaction.response.send_message(f"{source}: {result}.", ephemeral=True)


# ===============================
# Command /setchannel
# ===============================
async def update_alert_channel(interaction: discord.Interaction, channel_id: int | None) -> bool:
    try:
        set_guild_value(DATA_DIR / SERVER_CHANNELS_FILE, SERVER_CHANNELS, str(interaction.guild_id), channel_id)
    except OSError:
        log.exception("Could not save alert channel for guild %s", interaction.guild_id)
        await interaction.response.send_message("Could not save the alert channel. Please try again.", ephemeral=True)
        return False
    return True


@tree.command(name="setchannel", description="Sets the Codeforces notification channel")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def setchannel(interaction: discord.Interaction, channel: discord.TextChannel):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message("This command can only be used inside a server.", ephemeral=True)
        return

    if guild.me is None or channel.guild.id != guild.id:
        await interaction.response.send_message(
            "Could not verify access to that channel in this server.", ephemeral=True
        )
        return
    permissions = channel.permissions_for(guild.me)
    required = ("view_channel", "send_messages", "embed_links")
    missing = [name.replace("_", " ").title() for name in required if not getattr(permissions, name)]
    if missing:
        await interaction.response.send_message(
            f"Missing permissions in {channel.mention}: {', '.join(missing)}.", ephemeral=True
        )
        return
    if not await update_alert_channel(interaction, channel.id):
        return
    log.info("[%s] Notification channel set to: %s (%s)", guild.name, channel.name, channel.id)
    await interaction.response.send_message(f"Notification channel set to {channel.mention}!", ephemeral=True)


@tree.command(name="unsetchannel", description="Pause alerts in this server without deleting its history")
@app_commands.default_permissions(administrator=True)
@app_commands.guild_only()
async def unsetchannel(interaction: discord.Interaction):
    if str(interaction.guild_id) not in SERVER_CHANNELS:
        await interaction.response.send_message("Alerts are already paused.", ephemeral=True)
        return
    if await update_alert_channel(interaction, None):
        await interaction.response.send_message("Alerts paused. Use `/setchannel` to resume.", ephemeral=True)


# ===============================
# Add/remove reaction events
# ===============================
async def _handle_reaction_role(payload: discord.RawReactionActionEvent, *, add: bool) -> None:
    if payload.guild_id is None:
        return
    if bot.user is not None and payload.user_id == bot.user.id:
        return

    message_id = REACTION_MESSAGES.get(str(payload.guild_id))
    if payload.message_id != message_id:
        return

    emoji = payload.emoji.name
    if emoji not in ROLE_NAMES:
        return

    guild = bot.get_guild(payload.guild_id)
    if guild is None:
        return

    role_id = await resolve_guild_role_id(guild, emoji)
    if role_id is None:
        return

    role = guild.get_role(role_id)
    if role is None:
        return

    member = getattr(payload, "member", None) or guild.get_member(payload.user_id)
    if member is None:
        try:
            member = await guild.fetch_member(payload.user_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException) as e:
            log.warning("[%s] Could not fetch member %s: %s", guild.name, payload.user_id, e)
            return

    if member.bot:
        return

    try:
        if add:
            await member.add_roles(role)
            log.info("Added role %s to %s (%s)", role.name, member.name, guild.name)
        else:
            await member.remove_roles(role)
            log.info("Removed role %s from %s (%s)", role.name, member.name, guild.name)
    except (discord.Forbidden, discord.HTTPException) as e:
        action = "add" if add else "remove"
        log.warning("[%s] Failed to %s role %s for %s: %s", guild.name, action, role.name, member.name, e)


@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
    await _handle_reaction_role(payload, add=True)


@bot.event
async def on_raw_reaction_remove(payload: discord.RawReactionActionEvent):
    await _handle_reaction_role(payload, add=False)


@bot.event
async def on_guild_join(guild: discord.Guild):
    log.info("Joined guild: %s (%s)", guild.name, guild.id)
    try:
        await ensure_guild_roles(guild)
    except (DivisionRoleUnavailable, discord.HTTPException) as e:
        log.warning("[%s] Could not initialize roles on join: %s", guild.name, e)


# ===============================
# Event on_ready
# ===============================
@bot.event
async def on_ready():
    log.info("Bot connected as %s", bot.user)


def main() -> None:
    global DATA_DIR
    load_dotenv()
    DATA_DIR = Path(os.environ.get("DATA_DIR", "."))
    try:
        load_state(DATA_DIR)
    except StateFileError as exc:
        raise SystemExit(f"{exc}. Repair the file or restore a backup before starting Contest Oracle.") from exc

    token = os.environ.get("DISCORD_TOKEN", "").strip()
    if not token:
        raise SystemExit(
            "DISCORD_TOKEN is not set. Copy .env.example to .env and fill it in, or export DISCORD_TOKEN in your shell."
        )

    bot.run(token)


if __name__ == "__main__":
    main()
