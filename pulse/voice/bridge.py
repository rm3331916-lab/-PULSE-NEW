"""Bridge used by game modules to play audio through PULSE ACCOUNT."""
from telegram.ext import Application


async def play_game_audio(application: Application, chat_id: int, audio_path: str) -> None:
    account = application.bot_data.get("voice_account")
    if account is None or not account.started:
        raise RuntimeError("PULSE ACCOUNT is not connected; configure API_ID, API_HASH and TG_SESSION")
    await account.play_audio(chat_id, audio_path)


async def speak_game_text(application: Application, chat_id: int, text: str) -> None:
    account = application.bot_data.get("voice_account")
    if account is None or not account.started:
        raise RuntimeError("PULSE ACCOUNT is not connected; configure API_ID, API_HASH and TG_SESSION")
    await account.speak_text(chat_id, text)


async def stop_game_audio(application: Application, chat_id: int) -> None:
    account = application.bot_data.get("voice_account")
    if account is not None and account.started:
        await account.stop_audio(chat_id)
