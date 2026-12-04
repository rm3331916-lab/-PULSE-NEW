# PULSE group management — unified setup

Group management runs inside the single PULSE application. There is no separate Bot 2 process and no second bot token.

## Railway settings

- Required: BOT_TOKEN — the only Telegram bot token.
- Optional: OWNER_ID — owner numeric Telegram ID.
- Optional: BOT2_OWNER_ID — overrides the owner ID for group-management features.
- Optional: BOT2_DB_PATH — SQLite path. Defaults to data/pulse_bot2.sqlite3.
- Optional: BOT_STATS_TIMEZONE — IANA timezone; defaults to Asia/Tehran.

Do not add a second bot token or put any token or secret in source files; keep BOT_TOKEN only in Railway's private Variables.

Railway start command: python bot.py. The repository railway.json requests one replica and zero deployment overlap because Telegram polling permits only one active getUpdates consumer per token.

For durable settings and subscription records, mount a Railway Volume and set BOT2_DB_PATH to a path inside that volume.

## Telegram setup

1. Add the PULSE bot to the target group.
2. Promote it to administrator.
3. Grant the permissions required for the moderation actions you plan to use.
4. In BotFather, configure group privacy as needed so the bot can receive messages for moderation.

## Main commands

- /start, /help, /ping, /id, /groupid
- /panel, /settings, /security
- /admins, /permissions
- /warn, /mute [minutes], /unmute
- /ban, /unban USER_ID, /kick
- /welcome on|off
- /filter keyword | response, /filters, /unfilter
- /report, /subscription, /support

Persian plain-text aliases include پنل, راهنما, تنظیمات, امنیت, مدیران, اخطار, سکوت, رفع سکوت, مسدودسازی, رفع مسدودی, اخراج, خوشامدگویی, فیلتر, فیلترها, حذف فیلتر, قفل, گزارش, اشتراک, پشتیبانی, and شناسه.

Owner-only commands: /owner, /grant CHAT_ID DAYS, /revoke CHAT_ID.

## Anti-spam behavior

- Flood detection uses a short in-memory time window.
- Repeated identical messages and obvious scam phrases can be deleted.
- Link and forwarded-message locks are separate group settings.
- Admin messages and the configured owner are exempt.

## Current implementation boundaries

- Subscription records, a trial default and owner grant/revoke controls exist; payment collection and automatic payment verification are not implemented.
- Group statistics count messages processed since the local database was created.
- AI is not used for ordinary member conversations or the fast moderation path.
- SQLite data is local unless a persistent Railway Volume is mounted.
