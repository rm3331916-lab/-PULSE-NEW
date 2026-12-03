# PULSE BOT 2 — Setup and group test

This guide applies only to the independent Bot 2 service. Its entry point is `python bot2.py`.

## Required Railway settings

- `BOT2_TOKEN`: token belonging to Bot 2. The current entry point temporarily supports `BOT_TOKEN` as a compatibility fallback if `BOT2_TOKEN` is absent.
- `BOT2_OWNER_ID`: owner numeric Telegram ID. Defaults to `7361198009`.
- Optional `BOT2_DB_PATH`: SQLite path. Defaults to `data/pulse_bot2.sqlite3`.

For durable settings and subscription records across replacement of the service container, mount a Railway Volume and set `BOT2_DB_PATH` to a path inside that volume.

## Telegram setup

1. Add Bot 2 to the target group.
2. Promote it to administrator.
3. Grant **Delete messages** and **Ban users** permissions. Ban users is needed for mute/ban/kick actions; invite and pin permissions are not required by the current foundation.
4. In a private chat with BotFather, run `/setprivacy`, select Bot 2, choose **Disable**. This lets the bot receive ordinary group messages for flood/spam checks. After changing privacy, remove and add the bot to the group again if Telegram requires it.
5. In BotFather, use `/setcommands` only if you want to maintain the menu manually. The application also registers its command list on startup.

Telegram delivers a message update after the message is sent. The bot then attempts deletion immediately. Therefore deletion can be fast, but no Telegram bot can guarantee that nobody sees the message before deletion. The bot also needs Delete messages permission. If the permission is missing, the failure is logged and the message remains.

## Main commands

- `/start`, `/help`, `/ping`, `/id`
- `/panel`, `/settings`, `/security`
- `/admins`, `/permissions`
- `/warn` (reply to a member)
- `/mute [minutes]` (reply to a member)
- `/unmute` (reply to a member)
- `/ban` and `/kick` (reply to a member)
- `/unban USER_ID`
- `/welcome on|off`
- `/filter keyword | response`, `/filters`
- `/report`, `/subscription`, `/support`

Owner-only commands:
- `/owner`
- `/grant CHAT_ID DAYS`
- `/revoke CHAT_ID`

## Anti-spam behavior

- Flood detection uses a short in-memory time window and deletes the triggering message, then attempts a short mute.
- Repeated identical messages and a small set of obvious scam phrases can be deleted.
- Link and forwarded-message locks are separate group settings and are off by default.
- Admin messages and the configured owner are exempt.
- Thresholds are intentionally conservative to reduce false positives. Tune them only after observing a real group.

## Current implementation boundaries

- Subscription records, a trial default and owner grant/revoke controls exist; payment collection and automatic payment verification are not implemented.
- The owner contact button opens the Telegram profile by numeric user ID. No username is assumed.
- Group statistics currently count messages processed and moderation deletions since the local database was created.
- AI is not used for ordinary member conversations or the fast moderation path.
- The current SQLite database is local to the service unless a persistent Railway Volume is mounted.
