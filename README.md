# PULSE Telegram Bot

PULSE is a single-process, Persian-first Telegram bot. One `bot.py` entry point runs group management, games, and optional personal-account voice playback in the same Telegram application and with one `BOT_TOKEN`.

## Included

- Python 3.13, python-telegram-bot 22.5
- `/start`, `/help`, `/id`, `/groupid`, `/owner`, `/panel` and group moderation commands
- `/truthdare`: one group message is edited through setup, roster, and game turns
- Player names link to Telegram profiles; public usernames appear beside names when available
- `/voicetest` and `/voicestop` for administrator-only voice checks
- Optional PULSE ACCOUNT using Telethon + PyTgCalls
- Persian neural TTS through edge-tts; public game questions can be spoken in the active group voice chat
- FFmpeg installed by Nixpacks for media processing
- Railway health endpoint and SQLite settings foundation

## Railway variables

Required: `BOT_TOKEN` (the only bot token used by this unified application)

Optional: `OWNER_ID` (also used as the group-management owner ID); `BOT2_OWNER_ID` can override the owner ID for group-management commands. `BOT2_TOKEN` is no longer used.

PULSE ACCOUNT voice:
- `API_ID` — numeric Telegram API ID
- `API_HASH` — Telegram API hash
- `TG_SESSION` — Telethon StringSession text for the personal account

Never commit or share `BOT_TOKEN`, `API_HASH`, or `TG_SESSION`. Add them only to Railway Variables. A session string grants access to the Telegram account.

## Voice chat prerequisites

1. The personal PULSE ACCOUNT must be a member of the target Telegram group.
2. A group voice chat must already be active and the account must be allowed to join/speak.
3. Run `/voicetest` as a group administrator. PyTgCalls joins the active call as media playback starts.
4. Use `/voicestop` to stop playback and leave the call.

The Telegram Bot API cannot start a group voice chat on behalf of a personal account. This implementation does not claim to create a voice chat automatically. Voice startup failures are logged without taking down PULSE BOT.

## Game panel behavior

`/truthdare` creates one panel message. Mode, question count, delivery mode, join/leave, roster, start, turn choice, question refresh, completion, skip, and cancellation are all reflected by editing that same group message. In private delivery mode, only the question text is sent to the current player's DM and is not spoken aloud; group controls remain in the single panel. In group delivery mode, PULSE ACCOUNT speaks the question when voice is connected. Player names are profile links and usernames are shown when present.

## Run and test

```bash
python -m pip install -r requirements.txt
python bot.py
python -m unittest discover -s tests -v
```

Railway start command: `python bot.py`. `bot2.py` has been removed; `bot2_app.py` is an internal module registered by `bot.py`, not a second bot process.

## Current limits

- Voice playback needs a real Telegram account session and an already-running group call; it must be smoke-tested in the target group.
- TTS requires outbound network access to edge-tts.
- SQLite data on Railway's ephemeral filesystem is not durable unless a Railway volume is mounted.
- Other legacy games (Mafia, Guess Number, Tic-Tac-Toe, Cat & Mouse, Rock-Paper-Scissors, Fast Reaction) are not yet registered in this new codebase.
