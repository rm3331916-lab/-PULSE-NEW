# PULSE Telegram Bot

PULSE is a Persian-first Telegram group bot. The project is being rebuilt in small, testable modules.

## Current foundation

- Python 3.13 compatible runtime
- `python-telegram-bot==22.5`
- `/start`, `/help`, and `/id` commands
- Railway-compatible HTTP health endpoint (`/health`)
- Environment-based configuration; secrets are never committed

## Required environment variables

- `BOT_TOKEN` — Telegram bot token
- `PORT` — optional; Railway supplies this automatically
- `OWNER_ID` — optional numeric owner Telegram ID

## Run locally

```bash
python -m pip install -r requirements.txt
BOT_TOKEN="your-token" python bot.py
```

## Deployment

The Railway start command is `python bot.py`. Set `BOT_TOKEN` in Railway Variables. Never put tokens or API keys in source files or Git commits.

## Roadmap

1. Core configuration, commands, logging, and health endpoint.
2. Group permissions and admin tools.
3. Independent game modules (Mafia, Truth-or-Dare, and other games).
4. AI provider integration with safe local fallback.
5. Automated tests and deployment verification.
