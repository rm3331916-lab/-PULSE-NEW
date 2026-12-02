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
            "/id - شناسه کاربر و گفتگو\n"
            "/groupid - شناسه گروه\n"
            "/owner - وضعیت مدیر اصلی\n"
            "/truthdare - ساخت بازی حقیقت و جرأت\n"
            "/voicetest - آزمایش صدای PULSE ACCOUNT (ویس‌چت باید فعال باشد)\n"
            "/voicestop - توقف صدا و خروج حساب از ویس‌چت\n\n"
            "تنظیمات، فهرست بازیکنان و کنترل‌های حقیقت‌وجرأت در یک پنل واحد انجام می‌شوند."
        )
