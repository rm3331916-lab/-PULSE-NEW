# PULSE ACCOUNT — local session helper

This helper runs locally in Termux on the user's own Android phone. It does not host a login webpage and does not send login codes or session credentials to a server.

## Run in Termux

```bash
pkg update -y
pkg install python -y
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
python login.py
```

Enter API_ID, API_HASH, and the phone number in Termux. The API_HASH prompt is hidden. Enter the Telegram login code only in Termux. If Telegram asks for the two-step verification password, enter it at the hidden prompt.

Telegram controls where it delivers the login code. It may send the code to an already logged-in Telegram app rather than SMS; this helper cannot force SMS delivery.

After a successful login, the script prints a StringSession. Treat it like the account password:
- Never commit it to GitHub.
- Never send it in a chat or screenshot.
- Paste it directly into the private Railway environment variable named TG_SESSION.
- Do not add it to BOT_TOKEN or any other variable.

The script uses an in-memory session and does not intentionally create a .session file. Keep the phone private while the session string is visible.

This helper only creates the Telethon login session. It does not itself connect to a Telegram voice chat; the Railway voice service must separately use the session with a compatible PyTgCalls setup.
