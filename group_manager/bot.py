"""Entry point for the separate group-management bot."""

import logging

from telegram import Update
from telegram.ext import Application

from config import Settings
from handlers import register_handlers
from health import start_health_server

logging.basicConfig(level=logging.INFO, format="%(asctime)s | %(levelname)s | %(name)s | %(message)s")
log = logging.getLogger("GROUP_MANAGER")


def main() -> None:
    settings = Settings.from_env()
    health_server = start_health_server(settings.port)
    application = Application.builder().token(settings.bot_token).build()
    register_handlers(application)
    log.info("Group Manager Bot is starting")
    try:
        application.run_polling(allowed_updates=Update.ALL_TYPES)
    finally:
        health_server.shutdown()
        health_server.server_close()


if __name__ == "__main__":
    main()
