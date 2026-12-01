# PULSE Telegram Bot

PULSE is a Persian-first Telegram group bot with an optional user-account voice client.

## Current foundation

- Python 3.13 and `python-telegram-bot==22.5`
- `/start`, `/help`, `/id`, `/groupid`, and owner-protected `/owner`
- Railway-compatible health endpoint
- SQLite settings foundation
- Optional PULSE ACCOUNT integration using Telethon + PyTgCalls
- Voice account is optional: the bot remains online if voice credentials are not configured

## Railway variables

Required:
- `BOT_TOKEN` — Telegram bot token

For PULSE ACCOUNT voice support:
- `API_ID` — numeric Telegram API ID
- `API_HASH` — Telegram API hash
- `TG_SESSION` — Telethon StringSession text generated for the same Telegram account

Optional:
- `PORT` — supplied by Railway
- `OWNER_ID` — numeric owner Telegram ID

Keep `TG_SESSION`, `API_HASH`, and `BOT_TOKEN` private. Add them only in Railway Variables; never commit them to GitHub or send them in chat. Anyone with the session string may be able to access the Telegram account.

## Run locally

```bash
python -m pip install -r requirements.txt
BOT_TOKEN="your-token" python bot.py
```

Run tests with `python -m unittest discover -s tests`.

## Railway

Start command: `python bot.py`. The bot and optional voice-account client currently start in the same service and event-loop lifecycle. Voice is not automatically joined to a group call yet; game handlers will call the voice bridge when those game features are added. The target group must already have an active voice chat for playback.

Railway's ephemeral filesystem is not durable; before relying on SQLite for long-term game history, attach a Railway volume or migrate to PostgreSQL.

## Build order

1. Core configuration, commands, logging, storage, and health endpoint.
2. PULSE ACCOUNT authentication and voice-call smoke test.
3. Group permissions and admin tools.
4. Independent game modules (Mafia, Truth-or-Dare, Guess Number, Tic-Tac-Toe, Cat & Mouse, Rock-Paper-Scissors, Fast Reaction).
5. AI provider integration with a local fallback.
6. Automated tests and Telegram group verification.
