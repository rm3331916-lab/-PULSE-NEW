"""PULSE Telegram bot entry point."""

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

from pulse.config import Settings
from pulse.handlers import help_command, start_command
from pulse.handlers.admin import group_id_command
from pulse.handlers.owner import owner_command
from pulse.health import start_health_server
from pulse.voice import VoiceAccount
from pulse.voice.handlers import register_voice_handlers
from pulse.games.truth_dare import register_handlers as register_truth_dare_handlers

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
logger = logging.getLogger("PULSE")


async def id_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message:
        return
    user_id = update.effective_user.id if update.effective_user else "نامشخص"
    chat_id = update.effective_chat.id if update.effective_chat else "نامشخص"
    await update.effective_message.reply_text(
        f"شناسه کاربر: `{user_id}`\nشناسه گفتگو: `{chat_id}`", parse_mode="Markdown"
    )


async def start_voice_account(application: Application) -> None:
    """Start PULSE ACCOUNT when its three private Railway variables exist."""
    try:
        account = VoiceAccount.from_env()
        application.bot_data["voice_account"] = account
        if account is None:
            logger.info("PULSE ACCOUNT is not configured; bot will run without voice")
            return
        await account.start()
    except Exception:
        # Voice-account problems must not take down the working bot.
        logger.exception("PULSE ACCOUNT could not start; PULSE BOT will continue")


async def stop_voice_account(application: Application) -> None:
    account = application.bot_data.get("voice_account")
    if account is not None:
        await account.close()


async def post_init(application: Application) -> None:
    await start_voice_account(application)


async def post_shutdown(application: Application) -> None:
    await stop_voice_account(application)


def main() -> None:
    settings = Settings.from_env()
    health_server = start_health_server(settings.port)
    application = (
        Application.builder()
        .token(settings.bot_token)
        .post_init(post_init)
        .post_shutdown(post_shutdown)
        .build()
    )
    application.bot_data["settings"] = settings
    application.add_handler(CommandHandler("start", start_command))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("id", id_command))
    application.add_handler(CommandHandler("groupid", group_id_command))
    application.add_handler(CommandHandler("owner", owner_command))
    register_voice_handlers(application)
    register_truth_dare_handlers(application)
    logger.info("PULSE starting")
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        health_server.shutdown()
        health_server.server_close()


if __name__ == "__main__":
    main()
