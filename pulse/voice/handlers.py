"""Commands for verifying PULSE ACCOUNT voice playback."""
import logging

from telegram import Update
from telegram.constants import ChatType
from telegram.ext import CommandHandler, ContextTypes

log = logging.getLogger("PULSE.voice")


async def voice_test_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not message or not chat or not user:
        return
    if chat.type == ChatType.PRIVATE:
        await message.reply_text("این دستور را داخل گروهی اجرا کن که ویس‌چت آن فعال است.")
        return
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
    except Exception:
        await message.reply_text("نتوانستم دسترسی مدیریتی شما را بررسی کنم.")
        return
    if member.status not in ("administrator", "creator"):
        await message.reply_text("برای آزمایش ویس‌چت، باید مدیر گروه باشی.")
        return
    account = context.application.bot_data.get("voice_account")
    if account is None or not account.started:
        await message.reply_text("PULSE ACCOUNT متصل نیست. تنظیمات API_ID، API_HASH و TG_SESSION را بررسی کن.")
        return
    await message.reply_text("در حال آزمایش اتصال صوتی؛ حساب شخصی تلاش می‌کند وارد ویس‌چت فعال گروه شود.")
    try:
        await account.speak_text(chat.id, "سلام! این صدای آزمایشی حساب پالس است. اگر این پیام را می‌شنوید، اتصال صوتی برقرار شده است.")
        await message.reply_text("درخواست پخش به PULSE ACCOUNT رسید. صدای گروه را بررسی کن.")
    except Exception as exc:
        await message.reply_text(f"اتصال صوتی موفق نشد: {type(exc).__name__}. مطمئن شو ویس‌چت گروه فعال است و حساب شخصی عضو گروه است.")
        log.exception("Voice test failed")


async def voice_stop_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not message or not chat or not user:
        return
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
    except Exception:
        await message.reply_text("نتوانستم دسترسی شما را بررسی کنم.")
        return
    if member.status not in ("administrator", "creator"):
        await message.reply_text("فقط مدیر گروه می‌تواند پخش صوتی را متوقف کند.")
        return
    account = context.application.bot_data.get("voice_account")
    if account is None or not account.started:
        await message.reply_text("PULSE ACCOUNT متصل نیست.")
        return
    try:
        await account.stop_audio(chat.id)
        await message.reply_text("پخش صوتی متوقف شد و حساب از ویس‌چت خارج شد.")
    except Exception as exc:
        await message.reply_text(f"توقف صدا ناموفق بود: {type(exc).__name__}.")


def register_voice_handlers(application) -> None:
    application.add_handler(CommandHandler("voicetest", voice_test_command))
    application.add_handler(CommandHandler("voicestop", voice_stop_command))
