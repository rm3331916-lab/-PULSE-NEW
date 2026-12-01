"""Owner-only diagnostics."""

from telegram import Update
from telegram.ext import ContextTypes


async def owner_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    settings = context.application.bot_data["settings"]
    if not update.effective_user or not update.effective_message:
        return
    if settings.owner_id is None or update.effective_user.id != settings.owner_id:
        await update.effective_message.reply_text("این دستور فقط برای مدیر اصلی ربات است.")
        return
    await update.effective_message.reply_text("وضعیت PULSE: ربات فعال است.\nحالت: نسخه پایه")
