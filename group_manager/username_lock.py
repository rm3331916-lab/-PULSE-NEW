"""Per-chat username-content lock for the standalone group manager bot."""
import logging
import re

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import TelegramError
from telegram.ext import CallbackQueryHandler, CommandHandler, ContextTypes, MessageHandler, filters

log = logging.getLogger("GROUP_MANAGER.username_lock")
# Runtime-only: no database or mounted volume is configured for this service.
LOCK_MODES: dict[int, str] = {}

USERNAME_RE = re.compile(r"(?<![A-Za-z0-9_])@[A-Za-z0-9_]{5,32}(?![A-Za-z0-9_])")
PROFILE_URL_RE = re.compile(r"(?i)(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/[A-Za-z0-9_]{5,32}(?:\b|/)")
COMMAND_RE = re.compile(r"^/")

def contains_username_content(text: str | None, entities=None) -> bool:
    """Inspect message text/entities only; never inspect sender profile fields."""
    value = text or ""
    if USERNAME_RE.search(value) or PROFILE_URL_RE.search(value):
        return True
    for entity in entities or ():
        if getattr(entity, "type", None) == "text_link":
            url = getattr(entity, "url", None) or ""
            if PROFILE_URL_RE.search(url):
                return True
        if getattr(entity, "type", None) == "mention":
            return True
    return False

async def _is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE, user_id: int) -> bool:
    chat = update.effective_chat
    if not chat:
        return False
    try:
        member = await context.bot.get_chat_member(chat.id, user_id)
        return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.CREATOR)
    except TelegramError:
        log.exception("Could not check admin status in chat %s", chat.id)
        return None

async def username_lock_panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, user, message = update.effective_chat, update.effective_user, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not user or not message:
        return
    if not await _is_admin(update, context, user.id):
        return
    mode = LOCK_MODES.get(chat.id, "off")
    status = "حذف پیام" if mode == "delete" else "خاموش"
    keyboard = InlineKeyboardMarkup([[
        InlineKeyboardButton("『𓆩 حذف پیام 𓆪』", callback_data="username_lock:delete"),
        InlineKeyboardButton("『𓆩 خاموش 𓆪』", callback_data="username_lock:off"),
    ]])
    await message.reply_text(f"قفل یوزرنیم گروه: {status}", reply_markup=keyboard)

async def username_lock_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    chat, user = update.effective_chat, update.effective_user
    if not query or not chat or not user:
        return
    if not await _is_admin(update, context, user.id):
        await query.answer("فقط مدیر گروه می‌تواند تنظیم را تغییر دهد.", show_alert=True)
        return
    mode = (query.data or "").split(":", 1)[-1]
    if mode not in ("delete", "off"):
        await query.answer()
        return
    LOCK_MODES[chat.id] = mode
    await query.answer("تنظیم ذخیره شد.")
    try:
        await query.edit_message_text(
            "قفل یوزرنیم گروه: " + ("حذف پیام" if mode == "delete" else "خاموش"),
            reply_markup=query.message.reply_markup,
        )
    except TelegramError:
        log.exception("Could not update username-lock panel in chat %s", chat.id)

async def enforce_username_lock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not message or not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    if not user or user.is_bot or message.sender_chat:
        return
    if LOCK_MODES.get(chat.id, "off") != "delete":
        return
    # Commands are not part of this content lock.
    text = message.text or message.caption or ""
    if COMMAND_RE.match(text.strip()):
        return
    entities = list(message.entities or ()) + list(message.caption_entities or ())
    if not contains_username_content(text, entities):
        return
    admin_status = await _is_admin(update, context, user.id)
    if admin_status is not False:  # Fail closed if Telegram role lookup fails.
        return
    try:
        await message.delete()
    except TelegramError:
        log.exception(
            "Username-lock could not delete message chat=%s message=%s; check bot Delete Messages permission",
            chat.id, message.message_id,
        )

def register_username_lock(application) -> None:
    # Telegram bot commands must use Latin a-z, digits, and underscores.
    # Keep the English slash command and handle the Persian alias as plain text.
    application.add_handler(CommandHandler("username", username_lock_panel))
    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND & filters.Regex(r"^قفل_یوزرنیم$"),
            username_lock_panel,
        ),
        group=0,
    )
    application.add_handler(CallbackQueryHandler(username_lock_callback, pattern=r"^username_lock:(delete|off)$"), group=-1)
    application.add_handler(
        MessageHandler(filters.ChatType.GROUPS & (filters.TEXT | filters.CAPTION), enforce_username_lock),
        group=2,
    )
