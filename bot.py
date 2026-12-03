"""Single entry point for all PULSE Telegram bot features."""

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler

from pulse.config import Settings
from pulse.health import start_health_server
from pulse.voice import VoiceAccount
from pulse.voice.handlers import register_voice_handlers
from pulse.games.truth_dare import register_handlers as register_truth_dare_handlers
from pulse.handlers.admin import group_id_command
from bot2_app import post_init as register_group_commands
from bot2_app import register_handlers as register_group_handlers

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("PULSE")

# Avoid emitting Telegram API request URLs, which may contain the bot token.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)


async def start_voice_account(application: Application) -> None:
    """Start the optional PULSE ACCOUNT without taking down the bot on failure."""
    try:
        account = VoiceAccount.from_env()
        application.bot_data["voice_account"] = account
        if account is None:
            logger.info("PULSE ACCOUNT is not configured; voice features stay disabled")
            return
        await account.start()
    except Exception:
        logger.exception("PULSE ACCOUNT could not start; other bot features remain available")


async def stop_voice_account(application: Application) -> None:
    account = application.bot_data.get("voice_account")
    if account is not None:
        await account.close()


async def post_init(application: Application) -> None:
    # Telegram command-menu registration is helpful but must not prevent the
    # bot from starting when that optional API call is temporarily unavailable.
    try:
        await register_group_commands(application)
    except Exception:
        logger.exception("Could not register Telegram commands; continuing startup")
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

    # All features share this one Application and the single BOT_TOKEN.
    register_group_handlers(application)
    register_voice_handlers(application)
    register_truth_dare_handlers(application)
    application.add_handler(CommandHandler("groupid", group_id_command))

    logger.info("PULSE starting with group management, games, and optional voice")
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    except Exception:
        logger.exception("PULSE polling stopped because of an unhandled startup/runtime error")
        raise
    finally:
        health_server.shutdown()
        health_server.server_close()


if __name__ == "__main__":
    main()
