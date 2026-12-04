# PULSE Telegram Bot

PULSE is a Persian-first Telegram group-management bot. Personal-account voice-chat integration and the Truth or Dare game have been removed.

## Included

- Python 3.13, python-telegram-bot 22.5
- `/start`, `/help`, `/id`, `/groupid`, `/owner`
- Group moderation, settings, statistics and Persian command aliases
- Optional OpenAI-backed moderation features (when configured)
- Railway health endpoint and SQLite settings foundation

## Railway variables

Required: `BOT_TOKEN`

Optional: `OWNER_ID` and the group-management settings documented in [BOT2_GUIDE.md](BOT2_GUIDE.md).

No `TG_SESSION`, `API_ID`, or `API_HASH` variables are used. PULSE does not log in through a personal Telegram account, provide voice-chat playback, or include Truth or Dare.

## Run and test

```bash
python -m pip install -r requirements.txt
python bot.py
python -m unittest discover -s tests -v
```

Railway start command: `python bot.py`.

## Current limits

- SQLite data on Railway's ephemeral filesystem is not durable unless a Railway volume is mounted.
- Other legacy games (Mafia, Guess Number, Tic-Tac-Toe, Cat & Mouse, Rock-Paper-Scissors, Fast Reaction) are not registered in this codebase.
