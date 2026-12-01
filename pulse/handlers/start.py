"""Basic public commands."""

from telegram import Update
from telegram.ext import ContextTypes


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "سلام! به PULSE خوش اومدی.\nبرای دیدن دستورها /help رو بزن."
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "راهنمای PULSE\n"
            "/start - شروع ربات\n"
            "/help - راهنما\n"
            "/id - نمایش شناسه کاربر و گروه\n\n"
            "بخش بازی‌ها و مدیریت گروه در مراحل بعدی اضافه می‌شوند."
        )
