# PULSE Group Manager Bot

This is a second, independent Telegram bot inside the PULSE repository. It does not import or modify the existing PULSE bot.

## Features

- /start, /help, /id, /groupid
- /ban — reply to a member's message
- /unban USER_ID — lift a ban
- /mute [minutes] — reply to a member; defaults to 60 minutes
- /unmute — reply to a member
- /kick — reply to a member; removes them but allows them to rejoin
- /pin — reply to a message to pin it

Moderation commands are limited to group administrators. The bot must be added to the group and promoted with the permissions needed for each action (Ban Users, Restrict Members, and Pin Messages).

## Username-content lock

Inside a group, an administrator can send `/username` (or `/قفل_یوزرنیم`) to open the control buttons. Choose **حذف پیام** to delete ordinary members' messages only when the message content contains an `@username` mention or a Telegram profile link such as `t.me/username`; choose **خاموش** to disable it. Ordinary messages remain, sender profile usernames are not inspected, and administrators' messages are exempt. The bot needs Telegram's **Delete Messages** permission.

The selected mode is held in memory per group and resets when the service restarts because this service currently has no database or mounted persistent volume.

## Railway deployment

Create a new service for this same repository and use branch feature/group-manager-bot.

- Root Directory: /group_manager
- Start Command: python bot.py
- Runtime: Python 3.13 (Railpack auto-detects Python)
- Required service variable: BOT_TOKEN = token for this second bot only
- Optional service variable: PORT = 8080 (Railway may provide its own PORT)

Add the token only in this service's Railway Variables tab. Do not put it in this repository, a committed .env file, or the existing PULSE service. Keep the existing PULSE service's BOT_TOKEN unchanged.

After deployment, add this bot to the target Telegram group and grant only the administrator permissions it needs. Then test /start, /help, and one moderation command with a test account.

## Local run

From this directory, install dependencies and run:

    python -m pip install -r requirements.txt
    python bot.py
