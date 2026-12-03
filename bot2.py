"""Independent entry point for PULSE Bot 2.

This bot uses BOT2_TOKEN and does not import or modify Bot 1.
"""
import logging
import os

from telegram import Update
from telegram.ext import Application, CommandHandler, ContextTypes

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | BOT2 | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("PULSE_BOT_2")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "ربات دوم PULSE با موفقیت وصل شد و آماده دریافت دستور است.\n"
            "برای آزمایش اتصال، دستور /ping را بفرست."
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "دستورات آزمایشی ربات دوم:\n"
            "/start - شروع ربات\n"
            "/ping - بررسی پاسخ‌گویی ربات\n"
            "/id - نمایش شناسه گفتگو"
        )


async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text("PULSE BOT 2: اتصال برقرار است ✅")


async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_message or not update.effective_chat:
        return
    await update.effective_message.reply_text(
        f"Chat ID: {update.effective_chat.id}"
    )


def main() -> None:
    token = os.getenv("BOT2_TOKEN") or os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError(
            "BOT2_TOKEN is missing. Add the second bot token in Railway Variables."
        )

    app = Application.builder().token(token).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_command))
    app.add_handler(CommandHandler("ping", ping))
    app.add_handler(CommandHandler("id", show_id))

    logger.info("PULSE BOT 2 is starting")
    app.run_polling(allowed_updates=Update.ALL_TYPES)


if __name__ == "__main__":
    main()
