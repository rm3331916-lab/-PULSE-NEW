"""Small bridge used by game handlers to request voice playback."""

from telegram.ext import Application


async def play_game_audio(application: Application, chat_id: int, audio_path: str) -> None:
    account = application.bot_data.get("voice_account")
    if account is None:
        raise RuntimeError("PULSE ACCOUNT is not configured; add API_ID, API_HASH and TG_SESSION")
    await account.play_audio(chat_id, audio_path)


async def stop_game_audio(application: Application, chat_id: int) -> None:
    account = application.bot_data.get("voice_account")
    if account is not None:
        await account.stop_audio(chat_id)
