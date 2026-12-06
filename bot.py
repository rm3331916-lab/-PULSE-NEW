"""Single entry point for all PULSE Telegram bot features."""

import logging

from telegram import Update
from telegram.ext import Application, CommandHandler

from pulse.config import Settings
from pulse.health import start_health_server
from pulse.handlers.admin import group_id_command
from bot2_app import post_init as register_group_commands
from bot2_app import register_handlers as register_group_handlers

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("PULSE")
logging.getLogger("httpx").setLevel(logging.WARNING)


async def post_init(application: Application) -> None:
    await register_group_commands(application)


def main() -> None:
    settings = Settings.from_env()
    health_server = start_health_server(settings.port)
    application = (
        Application.builder()
        .token(settings.bot_token)
        # Process incoming updates concurrently so slow media scans do not queue
        # later spam messages behind the first download/OCR/moderation request.
        # This bot does not register ConversationHandler instances.
        .concurrent_updates(16)
        .post_init(post_init)
        .build()
    )
    application.bot_data["settings"] = settings

    # All features share this one Application and the single BOT_TOKEN.
    register_group_handlers(application)
    application.add_handler(CommandHandler("groupid", group_id_command))

    logger.info("PULSE starting with group management")
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        health_server.shutdown()
        health_server.server_close()


if __name__ == "__main__":
    main()
