"""Telegram group administration helpers."""

from telegram import Update
from telegram.constants import ChatType
from telegram.ext import ContextTypes


async def group_id_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    chat = update.effective_chat
    if not message or not chat:
        return
    if chat.type == ChatType.PRIVATE:
        await message.reply_text("این دستور را داخل گروه اجرا کن.")
        return
    await message.reply_text(f"شناسه گروه: `{chat.id}`", parse_mode="Markdown")
