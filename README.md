<div align="center">

# 🔮 Contest Oracle

A Discord bot that announces upcoming **Codeforces** contests. Members choose which divisions to follow and get a reminder before each round starts.

</div>

## ✨ Features

- **Contest announcements:** Every minute, the bot checks which announcements and reminders are due and posts them in the configured channel. Each alert shows the start time in the reader's time zone (`<t:...:F>`), a countdown, and the contest duration.
- **Reminders:** By default, the bot sends a reminder 60 minutes before a contest starts. Set `REMINDER_MINUTES` to change the default, or set it to `0` to turn reminders off.
- **Schedule changes:** If Codeforces reschedules a round the bot has already announced, the bot posts the old and new start times. If the round moves outside the reminder window, the bot sends another reminder when the new start time approaches.
- **Division roles:** Members subscribe to alerts by reacting to a message with the emoji for each division they want to follow. The bot creates any missing roles:
  - 🔵 `Div 1/2`
  - 🟢 `Div 3`
  - 🟡 `Div 4`
- **Schedule lookup:** Use `/listdivs` to browse upcoming rounds or `/nextcontest` to see just the next one. Both commands accept a division filter. Commands and alerts share a schedule cache for up to five minutes. A round drops off the list as soon as it starts, even if the schedule is still cached.

## 🧩 Commands

| Command | Default access | Description |
| --- | --- | --- |
| `/setchannel #channel` | Administrators | Choose the channel where the bot posts alerts. |
| `/unsetchannel` | Administrators | Pause alerts for this server without deleting roles or notification history. Use `/setchannel` to resume. |
| `/setreminder [minutes]` | Administrators | Set how many minutes before a contest this server gets a reminder (1 to 10,080). Use `0` to disable reminders, or omit the argument to restore the `REMINDER_MINUTES` default. |
| `/reactionrole` | Administrators | Create any missing division roles and post the message members react to in order to subscribe. |
| `/status` | Administrators | Show the alert channel, reaction role message, division roles, reminder settings, and notification history for this server. |
| `/listdivs [division]` | Everyone | List upcoming contests in a Discord embed, optionally filtered by division. |
| `/nextcontest [division]` | Everyone | Show the next scheduled contest across all divisions or in one division. |
| `/calendar [division]` | Everyone | Download `codeforces.ics` for rounds with confirmed start times. Import it into Google Calendar, Apple Calendar, or Outlook. The file is a snapshot of the schedule at the time of export. |

## 🚀 Getting started

### 1. Create the Discord bot

1. Create an application in the [Discord Developer Portal](https://discord.com/developers/applications).
2. On the **Bot** page, generate a token. You can leave **Privileged Gateway Intents** disabled: the bot uses slash commands and reaction events.
3. Under **OAuth2 → URL Generator**, select the `bot` and `applications.commands` scopes and grant these permissions:
   - `View Channels`
   - `Send Messages`
   - `Embed Links`
   - `Attach Files` (for `/calendar`)
   - `Add Reactions`
   - `Read Message History`
   - `Manage Roles`
4. Use the generated URL to invite the bot to your server. Move its role **above** the division roles. For role mentions to notify members, either make the division roles mentionable or give the bot permission to mention all roles in the alert channel.
   Use the division roles only for subscriptions and give them no server permissions. If an existing role has the same name and extra permissions, `/reactionrole` tells you which role to adjust.

### 2. Configure the environment

```bash
cp .env.example .env
# Open .env and set DISCORD_TOKEN to your bot token.
```

Supported environment variables:

| Variable | Default | Description |
| --- | --- | --- |
| `DISCORD_TOKEN` | *Required* | Your Discord bot token. |
| `REMINDER_MINUTES` | `60` | How many minutes before a contest to send the reminder. Set to `0` to disable reminders by default. |
| `DATA_DIR` | `.` | Directory where the bot stores its JSON state files. |

### 3. Install and run

The bot requires **Python 3.10+**. CI tests Python 3.10 through 3.15.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python main.py
```

Once the bot is online, run `/setchannel` in Discord to choose the alert channel. Then run `/reactionrole` in the channel where you want members to subscribe.

The bot saves its settings, reaction role message IDs, contest start times, and notification history in `DATA_DIR`. It writes each JSON file atomically. If a file is corrupt, the bot stops at startup and reports its path. Restore that file from a backup or fix the JSON before restarting so the bot keeps its history and does not resend old alerts.

### Run with Docker

The image runs the bot as a non-root user and stores its state in `/data`. To use Docker with the `.env` file you created above:

```bash
docker build -t contest-oracle .
docker run -d --name contest-oracle --restart unless-stopped --env-file .env \
  -e DATA_DIR=/data -v contest-oracle-data:/data contest-oracle
```

With **Docker Compose**, the same volume is configured automatically:

```bash
docker compose up -d --build
docker compose logs -f bot
```

Run only one instance per token to avoid duplicate alerts. `docker compose down` keeps the volume. If you are moving from a Python installation to Docker, stop the bot and copy the JSON files from `DATA_DIR` into the volume before starting the container.

### Development

```bash
pip install -r requirements-dev.txt
ruff check .
ruff format --check .
pytest
```

## 🧠 Project layout

- [`main.py`](main.py) — Discord client, slash commands, notification loop, and reaction handlers.
- [`codeforces.py`](codeforces.py) — asynchronous HTTP client for the Codeforces schedule. Commands report API failures separately from an empty schedule.
- [`calendar_export.py`](calendar_export.py) — exports contests as iCalendar events in UTC.
- [`contests.py`](contests.py) — classifies contests by division, checks reminder windows, and sorts and formats contest listings.
- [`storage.py`](storage.py) — reads UTF-8 JSON state files and writes updates atomically.
- [`tests/`](tests/) — unit tests for contest classification, storage, and bot behavior.

## 📄 License

Released under the [MIT License](LICENSE).
