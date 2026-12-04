# PULSE Telegram Bot

PULSE is a Persian-first Telegram group-management bot. It runs from one entry point (bot.py), creates one Telegram application, and uses one BOT_TOKEN.

## Included

- Python 3.13 and python-telegram-bot 22.5
- Persian group-management panel and text aliases
- Admin tools, moderation, filters, group settings, and activity statistics
- Railway health endpoint and SQLite settings

## Railway variables

Required: BOT_TOKEN.

Optional: OWNER_ID, BOT2_OWNER_ID, BOT2_DB_PATH, and BOT_STATS_TIMEZONE.

Never put the bot token in source code or commit it to GitHub. Keep it in Railway's private Variables.

## Run and test

Install requirements with: python -m pip install -r requirements.txt
Start locally with: python bot.py
Run tests with: python -m unittest discover -s tests -v

Railway start command: python bot.py.

## Single-instance polling

Telegram polling allows only one active getUpdates consumer per bot token. The included railway.json requests one replica and disables deployment overlap. Make sure no second Railway service or local process is using the same BOT_TOKEN.

## Data storage

SQLite data is local to the service unless a persistent Railway Volume is mounted. Set BOT2_DB_PATH to a path inside that volume if group settings must survive container replacement.
