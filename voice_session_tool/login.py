import asyncio
import getpass
import sys

from telethon import TelegramClient
from telethon.errors import FloodWaitError, PhoneCodeExpiredError, PhoneCodeInvalidError, SessionPasswordNeededError
from telethon.sessions import StringSession


async def main():
    print('\nPULSE ACCOUNT — local Telegram login')
    print('This runs on your own phone. Never send the code or session string to anyone.\n')
    api_id_text = input('API_ID: ').strip()
    api_hash = getpass.getpass('API_HASH (hidden): ').strip()
    phone = input('Phone number with country code (e.g. +358...): ').strip()
    if not api_id_text.isdigit() or not api_hash or not phone:
        print('Missing or invalid API_ID, API_HASH, or phone number.')
        return
    client = TelegramClient(StringSession(), int(api_id_text), api_hash)
    try:
        await client.connect()
        sent = await client.send_code_request(phone)
        print(f'\nTelegram code delivery type: {type(sent.type).__name__}')
        print('Check Telegram official app/chat or the delivery method Telegram indicates.')
        print('This script cannot force Telegram to send an SMS.\n')
        code = input('Enter the Telegram login code HERE in Termux: ').strip().replace(' ', '')
        try:
            await client.sign_in(phone=phone, code=code, phone_code_hash=sent.phone_code_hash)
        except SessionPasswordNeededError:
            password = getpass.getpass('Telegram two-step verification password (hidden): ')
            await client.sign_in(password=password)
        except PhoneCodeInvalidError:
            print('Telegram rejected that code. Run the script again only with a valid code.')
            return
        except PhoneCodeExpiredError:
            print('That code has expired. Request a fresh one through Telegram.')
            return
        if not await client.is_user_authorized():
            print('Login was not completed.')
            return
        session_string = client.session.save()
        print('\nLOGIN SUCCESSFUL.')
        print('Copy the value below directly into the private Railway variable named TG_SESSION.')
        print('Do NOT paste it into GitHub, a group chat, or this ChatGPT conversation.\n')
        print('----- BEGIN TG_SESSION (SECRET) -----')
        print(session_string)
        print('----- END TG_SESSION (SECRET) -----\n')
    except FloodWaitError as exc:
        print(f'Telegram rate limit: wait {exc.seconds} seconds before trying again.')
    except Exception as exc:
        print(f'Login failed: {type(exc).__name__}: {exc}')
        print('Do not share screenshots containing codes, passwords, or session data.')
    finally:
        await client.disconnect()


if __name__ == '__main__':
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print('\nCancelled.')
        sys.exit(130)
