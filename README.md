# PULSE Telegram Bot

PULSE is a Persian-first Telegram group bot, rebuilt as independent, testable modules.

## Foundation currently committed

- Python 3.13 compatible runtime and `python-telegram-bot==22.5`
- `/start`, `/help`, `/id`, `/groupid`, and owner-protected `/owner`
- Railway-compatible `/health` HTTP endpoint
- Environment-based configuration; secrets are never committed
- SQLite storage foundation for persistent group settings
- Unit tests for configuration and storage

## Required environment variables

- `BOT_TOKEN` — Telegram bot token
- `PORT` — optional; Railway supplies this automatically
- `OWNER_ID` — optional numeric owner Telegram ID

## Run locally

```bash
python -m pip install -r requirements.txt
BOT_TOKEN="your-token" python bot.py
```

Run tests with `python -m unittest discover -s tests`.

## Railway

Start command: `python bot.py`. Set `BOT_TOKEN` in Railway Variables. Railway's ephemeral filesystem is not durable; before relying on SQLite for long-term game history, attach a Railway volume or migrate to PostgreSQL. Never put tokens or API keys in source files or Git commits.

## Build order

1. Core configuration, commands, logging, storage, and health endpoint.
2. Group permissions and admin tools.
3. Independent game modules (Mafia, Truth-or-Dare, Guess Number, Tic-Tac-Toe, Cat & Mouse, Rock-Paper-Scissors, Fast Reaction).
4. AI provider integration with a local fallback.
5. Voice/Telegram call integration only after confirming required Telegram account/API setup.
6. Automated tests, staging deployment, and Telegram group verification.
