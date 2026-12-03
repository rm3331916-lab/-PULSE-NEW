# PULSE group management — unified setup

Group management is now part of the main PULSE bot. There is no separate Bot 2 process or second bot token.

## Railway settings

- Required: \`BOT_TOKEN\` — the same single token used by the main PULSE application.
- Optional: \`OWNER_ID\` — owner numeric Telegram ID; used by both the main bot and group-management features.
- Optional: \`BOT2_OWNER_ID\` — overrides the owner ID for group-management features only.
- Optional: \`BOT2_DB_PATH\` — SQLite path. Defaults to \`data/pulse_bot2.sqlite3\`.

Do not configure \`BOT2_TOKEN\`. It is no longer read by the application.

Railway start command: \`python bot.py\`.

For durable settings and subscription records across replacement of the service container, mount a Railway Volume and set \`BOT2_DB_PATH\` to a path inside that volume.

## Telegram setup

1. Add the PULSE bot to the target group.
2. Promote it to administrator.
3. Grant **Delete messages** and **Ban users** permissions. Ban users is needed for mute/ban/kick actions; invite and pin permissions are not required by the current foundation.
4. In a private chat with BotFather, run \`/setprivacy\`, select PULSE, choose **Disable**. This lets the bot receive ordinary group messages for flood/spam checks. After changing privacy, remove and add the bot to the group again if Telegram requires it.
5. The application registers its command list on startup.

## Main commands

- \`/start\`, \`/help\`, \`/ping\`, \`/id\`, \`/groupid\`
- \`/panel\`, \`/settings\`, \`/security\`
- \`/admins\`, \`/permissions\`
- \`/warn\`, \`/mute [minutes]\`, \`/unmute\`
- \`/ban\`, \`/unban USER_ID\`, \`/kick\`
- \`/welcome on|off\`
- \`/filter keyword | response\`, \`/filters\`, \`/unfilter\`
- \`/report\`, \`/subscription\`, \`/support\`
- \`/truthdare\`, \`/voicetest\`, \`/voicestop\`

Persian plain-text aliases include \`پنل\`, \`راهنما\`, \`تنظیمات\`, \`امنیت\`, \`مدیران\`, \`اخطار\`, \`سکوت\`, \`رفع سکوت\`, \`مسدودسازی\`, \`رفع مسدودی\`, \`اخراج\`, \`خوشامدگویی\`, \`فیلتر\`, \`فیلترها\`, \`حذف فیلتر\`, \`قفل\`, \`گزارش\`, \`اشتراک\`, \`پشتیبانی\`, and \`شناسه\`.
- Channel membership is checked for group-management commands used by admins. Game, voice, help, ping, and basic ID commands are not blocked by that management gate; ordinary members are not required to join the channel.

Owner-only commands:
- \`/owner\`
- \`/grant CHAT_ID DAYS\`
- \`/revoke CHAT_ID\`

## Anti-spam behavior

- Flood detection uses a short in-memory time window and deletes the triggering message, then attempts a short mute.
- Repeated identical messages and a small set of obvious scam phrases can be deleted.
- Link and forwarded-message locks are separate group settings and are off by default. Their panel action can be cycled between delete-only, a five-minute mute, and a ban.
- The global **قفل گروه / باز کردن گروه** control is separate from content locks. Locking disables message sending for ordinary members through Telegram's default chat permissions; administrators retain their admin privileges. Unlocking restores the exact default permissions saved before the lock.
- Media, text, Persian/English character, username, hashtag, location, emoji, inline-bot, and video-note restrictions are available in the five lock pages.
- The profanity matcher uses a small built-in Persian word list; review it for your group's language before enabling it.
- Admin messages and the configured owner are exempt.
- Thresholds are intentionally conservative to reduce false positives.

## Current implementation boundaries

- Subscription records, a trial default and owner grant/revoke controls exist; payment collection and automatic payment verification are not implemented.
- Group statistics count messages processed and moderation deletions since the local database was created.
- AI is not used for ordinary member conversations or the fast moderation path.
- The SQLite database is local to the service unless a persistent Railway Volume is mounted.


## Group activity statistics

- Send `آمار` or `/report` in the group as an administrator to open the statistics panel.
- The panel includes today, yesterday, the last seven days, all recorded activity, administrator activity, member activity, and the top 20 active members.
- Names in rankings are clickable Telegram profile links. Lists are paginated in groups of ten; the weekly view shows message counts by weekday.
- Per-member statistics begin accumulating after this version is deployed. Earlier messages cannot be reconstructed by the bot.
- The default reporting timezone is `Asia/Tehran`. Set the Railway variable `BOT_STATS_TIMEZONE` to an IANA timezone (for example `Europe/Helsinki`) if the group uses another timezone.
