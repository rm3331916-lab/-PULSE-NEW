"""Commands for verifying PULSE ACCOUNT voice playback."""
from telegram import Update
from telegram.constants import ChatType
from telegram.ext import CommandHandler, ContextTypes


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
        # Do not expose session details or credentials in chat.
        await message.reply_text(f"اتصال صوتی موفق نشد: {type(exc).__name__}. مطمئن شو ویس‌چت گروه فعال است و حساب شخصی عضو گروه است.")
        context.application.logger.exception("Voice test failed", exc_info=exc)


def register_voice_handlers(application) -> None:
    application.add_handler(CommandHandler("voicetest", voice_test_command))
