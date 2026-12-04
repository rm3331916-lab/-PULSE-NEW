# PULSE Telegram Bot

PULSE is a Persian-first Telegram group bot with group management and a single-message Truth or Dare game panel. It uses only the Telegram Bot API; personal Telegram-account voice-chat integration has been completely removed.

## Included

- Python 3.13, python-telegram-bot 22.5
- `/start`, `/help`, `/id`, `/groupid`, `/owner`
- `/truthdare`: one group message is edited through setup, roster and game turns
- Player names link to Telegram profiles; public usernames appear beside names when available
- Group moderation, settings, statistics and Persian command aliases
- Optional OpenAI-backed moderation features (when configured)
- Railway health endpoint and SQLite settings foundation

## Railway variables

Required: `BOT_TOKEN`

Optional: `OWNER_ID` and the group-management settings documented in [BOT2_GUIDE.md](BOT2_GUIDE.md).

No `TG_SESSION`, `API_ID`, or `API_HASH` variables are used. Do not add them to Railway. PULSE does not log in through a personal Telegram account and has no voice-chat playback commands.

## Game panel behavior

`/truthdare` creates one panel message. Mode, question count, delivery mode, join/leave, roster, start, turn choice, question refresh, completion, skip and cancellation are all reflected by editing that same group message. In private delivery mode, the question text is sent to the current player's DM; in group delivery mode, the question appears in the group panel. There is no audio playback.

## Run and test

```bash
python -m pip install -r requirements.txt
python bot.py
python -m unittest discover -s tests -v
```

Railway start command: `python bot.py`.

## Current limits

- SQLite data on Railway's ephemeral filesystem is not durable unless a Railway volume is mounted.
- Other legacy games (Mafia, Guess Number, Tic-Tac-Toe, Cat & Mouse, Rock-Paper-Scissors, Fast Reaction) are not yet registered in this codebase.
