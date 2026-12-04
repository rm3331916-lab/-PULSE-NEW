"""Commands and basic moderation actions for Telegram groups."""

from datetime import datetime, timedelta, timezone
import logging

from telegram import ChatPermissions, Update
from telegram.constants import ChatType
from telegram.error import TelegramError
from telegram.ext import Application, CommandHandler, ContextTypes

log = logging.getLogger("GROUP_MANAGER")


async def start_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "سلام! ربات مدیریت گروه آماده است. برای دیدن دستورها /help را بزن."
        )


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if update.effective_message:
        await update.effective_message.reply_text(
            "راهنمای ربات مدیریت گروه\n\n"
            "/id — شناسه کاربر و گفتگو\n"
            "/groupid — شناسه گروه\n"
            "/ban — با ریپلای روی پیام عضو\n"
            "/unban USER_ID — رفع مسدودیت با شناسه کاربر\n"
            "/mute [دقیقه] — با ریپلای؛ پیش‌فرض ۶۰ دقیقه\n"
            "/unmute — با ریپلای روی پیام عضو\n"
            "/kick — با ریپلای؛ اخراج و اجازه ورود دوباره\n"
            "/pin — با ریپلای روی پیام برای سنجاق‌کردن\n\n"
            "دستورهای مدیریتی فقط برای مدیران گروه هستند. ربات نیز باید دسترسی مدیریتی لازم را داشته باشد."
        )


async def id_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, user, chat = update.effective_message, update.effective_user, update.effective_chat
    if message and chat:
        user_id = user.id if user else "نامشخص"
        await message.reply_text(f"شناسه کاربر: {user_id}\nشناسه گفتگو: {chat.id}")


async def groupid_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, chat = update.effective_message, update.effective_chat
    if not message or not chat:
        return
    if chat.type == ChatType.PRIVATE:
        await message.reply_text("این دستور را داخل گروه اجرا کن.")
        return
    await message.reply_text(f"شناسه گروه: {chat.id}")


async def _is_group_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    chat, user = update.effective_chat, update.effective_user
    if not chat or not user or chat.type == ChatType.PRIVATE:
        if update.effective_message:
            await update.effective_message.reply_text("این دستور فقط داخل گروه قابل اجراست.")
        return False
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
        if member.status not in ("administrator", "creator"):
            await update.effective_message.reply_text("فقط مدیران گروه می‌توانند از این دستور استفاده کنند.")
            return False
        return True
    except TelegramError:
        log.exception("Could not verify the command sender's group role")
        await update.effective_message.reply_text("نتوانستم سطح دسترسی شما را بررسی کنم.")
        return False


async def _reply_target(update: Update):
    message = update.effective_message
    if not message or not message.reply_to_message or not message.reply_to_message.from_user:
        if message:
            await message.reply_text("برای این دستور باید روی پیام عضو موردنظر ریپلای کنی.")
        return None
    target = message.reply_to_message.from_user
    if target.is_bot:
        await message.reply_text("این دستور برای حساب‌های رباتی اجرا نمی‌شود.")
        return None
    return target


async def _protect_admin_target(update: Update, context: ContextTypes.DEFAULT_TYPE, target) -> bool:
    chat = update.effective_chat
    try:
        member = await context.bot.get_chat_member(chat.id, target.id)
        if member.status in ("administrator", "creator"):
            await update.effective_message.reply_text("برای جلوگیری از خطا، این دستور روی مدیران گروه اجرا نمی‌شود.")
            return False
        return True
    except TelegramError:
        await update.effective_message.reply_text("نتوانستم وضعیت این عضو را بررسی کنم.")
        return False


async def ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_group_admin(update, context):
        return
    target = await _reply_target(update)
    if target is None or not await _protect_admin_target(update, context, target):
        return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await update.effective_message.reply_text(f"عضو {target.full_name} مسدود شد.")
    except TelegramError:
        log.exception("Ban failed")
        await update.effective_message.reply_text("مسدودسازی انجام نشد؛ دسترسی Ban Users ربات را بررسی کن.")


async def unban_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_group_admin(update, context):
        return
    if not context.args or not context.args[0].isdigit():
        await update.effective_message.reply_text("روش استفاده: /unban USER_ID")
        return
    try:
        await context.bot.unban_chat_member(update.effective_chat.id, int(context.args[0]), only_if_banned=True)
        await update.effective_message.reply_text("درخواست رفع مسدودیت انجام شد.")
    except TelegramError:
        log.exception("Unban failed")
        await update.effective_message.reply_text("رفع مسدودیت انجام نشد؛ شناسه و دسترسی ربات را بررسی کن.")


async def mute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_group_admin(update, context):
        return
    target = await _reply_target(update)
    if target is None or not await _protect_admin_target(update, context, target):
        return
    minutes = 60
    if context.args:
        if not context.args[0].isdigit() or not 1 <= int(context.args[0]) <= 10080:
            await update.effective_message.reply_text("مدت باید بین ۱ تا ۱۰۰۸۰ دقیقه باشد.")
            return
        minutes = int(context.args[0])
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    try:
        await context.bot.restrict_chat_member(
            update.effective_chat.id, target.id,
            permissions=ChatPermissions(can_send_messages=False), until_date=until,
        )
        await update.effective_message.reply_text(f"محدودیت ارسال پیام برای {target.full_name} به مدت {minutes} دقیقه فعال شد.")
    except TelegramError:
        log.exception("Mute failed")
        await update.effective_message.reply_text("محدودسازی انجام نشد؛ دسترسی Restrict Members ربات را بررسی کن.")


async def unmute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_group_admin(update, context):
        return
    target = await _reply_target(update)
    if target is None or not await _protect_admin_target(update, context, target):
        return
    permissions = ChatPermissions(
        can_send_messages=True, can_send_audios=True, can_send_documents=True,
        can_send_photos=True, can_send_videos=True, can_send_video_notes=True,
        can_send_voice_notes=True, can_send_polls=True, can_send_other_messages=True,
        can_add_web_page_previews=True,
    )
    try:
        await context.bot.restrict_chat_member(update.effective_chat.id, target.id, permissions=permissions)
        await update.effective_message.reply_text(f"محدودیت ارسال پیام {target.full_name} برداشته شد.")
    except TelegramError:
        log.exception("Unmute failed")
        await update.effective_message.reply_text("رفع محدودیت انجام نشد؛ دسترسی Restrict Members ربات را بررسی کن.")


async def kick_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_group_admin(update, context):
        return
    target = await _reply_target(update)
    if target is None or not await _protect_admin_target(update, context, target):
        return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await context.bot.unban_chat_member(update.effective_chat.id, target.id, only_if_banned=True)
        await update.effective_message.reply_text(f"{target.full_name} از گروه اخراج شد و امکان ورود دوباره دارد.")
    except TelegramError:
        log.exception("Kick failed")
        await update.effective_message.reply_text("اخراج انجام نشد؛ دسترسی Ban Users ربات را بررسی کن.")


async def pin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await _is_group_admin(update, context):
        return
    message = update.effective_message
    if not message or not message.reply_to_message:
        if message:
            await message.reply_text("برای سنجاق‌کردن، روی پیام موردنظر ریپلای کن و /pin را بزن.")
        return
    try:
        await context.bot.pin_chat_message(update.effective_chat.id, message.reply_to_message.message_id, disable_notification=True)
        await message.reply_text("پیام سنجاق شد.")
    except TelegramError:
        log.exception("Pin failed")
        await message.reply_text("سنجاق انجام نشد؛ دسترسی Pin Messages ربات را بررسی کن.")


def register_handlers(application: Application) -> None:
    commands = {
        "start": start_command, "help": help_command, "id": id_command,
        "groupid": groupid_command, "ban": ban_command, "unban": unban_command,
        "mute": mute_command, "unmute": unmute_command, "kick": kick_command,
        "pin": pin_command,
    }
    for name, callback in commands.items():
        application.add_handler(CommandHandler(name, callback))

    from username_lock import register_username_lock
    register_username_lock(application)
