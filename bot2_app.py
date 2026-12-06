"""PULSE BOT 2 - independent group management application."""
from __future__ import annotations

import asyncio
import json
import html
import logging
import os
import re
import random
import sqlite3
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from pulse.ai_moderation import analyze_message, ai_moderation_configured, image_contains_profanity
from pulse.chat_ai import ask_chat_ai, chat_ai_configured
from pulse.spam_detection import text_spam_reason, media_signature
from pulse.user_intelligence import (
    register_user_intelligence, member_report, suspicious_member_check,
    member_statistics, active_members, member_topics,
)

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand, MessageEntity,
    BotCommandScopeAllGroupChats, BotCommandScopeDefault, ChatPermissions,
)
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import (
    Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler, ContextTypes,
    MessageHandler, ChatMemberHandler, filters,
)

OWNER_ID = int(os.getenv("BOT2_OWNER_ID") or os.getenv("OWNER_ID") or "7361198009")
CHANNEL_ID = int(os.getenv("PULSE_CHANNEL_ID", "-1003471377338"))
CHANNEL_JOIN_URL = os.getenv("PULSE_CHANNEL_URL", "https://t.me/p5ks00gxMmEO")
DB_PATH = Path(os.getenv("BOT2_DB_PATH", "data/pulse_bot2.sqlite3"))
LOG = logging.getLogger("PULSE_BOT_2")
FLOOD_WINDOW = 8.0
FLOOD_LIMIT = 6
FLOOD_MUTE_MINUTES = 2
USER_ACTIVITY: dict[tuple[int, int], deque[float]] = defaultdict(deque)
ADMIN_CACHE: dict[int, tuple[float, set[int]]] = {}
REPEAT_ACTIVITY: dict[tuple[int, int], deque[str]] = defaultdict(deque)
MEDIA_REPEAT_ACTIVITY: dict[tuple[int, int], deque[tuple[float, str]]] = defaultdict(deque)
SPAM_MESSAGE_ACTIVITY: dict[tuple[int, int], deque[tuple[float, str, Optional[str], int]]] = defaultdict(deque)
WELCOME_DEFAULT = "به گروه خوش آمدید، {name}."
STATS_TIMEZONE_NAME = os.getenv("BOT_STATS_TIMEZONE", "Asia/Tehran")
try:
    STATS_TIMEZONE = ZoneInfo(STATS_TIMEZONE_NAME)
except Exception:
    STATS_TIMEZONE = timezone.utc
WEEKDAY_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]

def repeated_burst_message_ids(entries, *, text: str = "", signature: str | None = None) -> list[int]:
    """Return IDs for a confirmed 3-message repeat of the same text or media."""
    if bool(text) == bool(signature):
        return []
    if text:
        matches = [entry[3] for entry in entries if entry[1] == text]
    else:
        matches = [entry[3] for entry in entries if entry[2] == signature]
    return matches if len(matches) >= 3 else []


# Plain Persian text aliases are supported in groups alongside the existing /commands.
PERSIAN_COMMAND_ALIASES = {
    "شروع": "start", "راهنما": "help", "هوش مصنوعی": "ask_ai", "پنل": "panel", "پنل لینک": "link_panel", "لینک": "link_panel", "نصب": "install", "لقب ربات": "nickname",
    "ادمین": "admin_panel", "مدیران": "admin_panel", "تنظیم ادمین": "admin_panel", "افزودن مدیر": "admin_panel",
    "دسترسی مدیران": "admin_access", "دسترسی": "admin_access", "ویژه": "special_member", "تنظیم ویژه": "special_member", "لغو ویژه": "special_revoke",
    "حذف ادمین": "demote_admin", "حذف مدیر": "demote_admin", "promoteadmin": "admin_panel", "demoteadmin": "demote_admin",
    "تگ": "tag", "tag": "tag",
    "پین": "pin_message", "سنجاق": "pin_message",
    "مالک": "owner", "پشتیبانی": "support",
    "پاکسازی لیست سکوت": "clear_mutes", "لیست سکوت": "list_mutes",
    "پاکسازی لیست بن": "clear_bans", "لیست بن": "list_bans",
    "پاکسازی لیست اخطار": "clear_warnings", "لیست اخطار": "list_warnings", "حذف اخطار": "clearwarn", "لغو اخطار": "clearwarn",
    "تعداد اخطار": "warning_config",
    "اخطار": "warn", "سکوت": "mute", "رفع سکوت": "unmute", "حذف سکوت": "unmute",
    "بن": "ban", "مسدود": "ban", "مسدودسازی": "ban", "رفع مسدودی": "unban", "حذف بن": "unban", "سیک": "kick", "اخراج": "kick",
    "خوشامدگویی فعال": "welcome_enable", "خوشامدگویی غیرفعال": "welcome_disable",
    "تنظیم خوشامدگویی": "welcome_set", "حذف خوشامدگویی": "welcome_delete",
    "خوشامدگویی": "welcome", "فیلتر": "filter", "فیلترها": "filters",
    "حذف فیلتر": "unfilter", "قفل": "lock", "گزارش": "report",
    "اشتراک": "subscription", "اتصال": "ping", "شناسه": "id",
    "شناسه گروه": "id", "آیدی": "id", "آمار کاربر": "id",
    "قفل لینک": "link_enable", "بازکردن لینک": "link_disable", "باز کردن لینک": "link_disable", "غیرفعال کردن قفل لینک": "link_disable",
    "قفل رسانه": "media_enable", "بازکردن رسانه": "media_disable", "باز کردن رسانه": "media_disable",
    "قفل یوزرنیم": "username_enable", "قفل_یوزرنیم": "username_enable", "قفل گیف": "gif_enable", "بازکردن گیف": "gif_disable", "باز کردن گیف": "gif_disable", "قفل استیکر": "sticker_enable", "بازکردن استیکر": "sticker_disable", "باز کردن استیکر": "sticker_disable", "قفل عکس": "photo_enable", "بازکردن عکس": "photo_disable", "باز کردن عکس": "photo_disable",
    "عضویت اجباری غیرفعال": "force_join_disable", "عضویت اجباری": "force_join_enable",
    "عضویت چت": "force_join_enable", "عضویت لینک": "force_join_enable", "عضویت فوروارد": "force_join_enable",
    "عضویت عکس": "force_join_enable", "عضویت فیلم": "force_join_enable", "عضویت گیف": "force_join_enable",
    "عضویت موزیک": "force_join_enable", "عضویت فایل": "force_join_enable",
    "وضعیت ربات محدود": "bot_status_limited", "وضعیت ربات مسدود": "bot_status_blocked",
    "وضعیت فوروارد کانال": "forward_status_channel", "وضعیت فوروارد کاربر": "forward_status_user", "وضعیت فوروارد کلی": "forward_status_all",
    "آمار": "report", "آمار گروه": "report",
    "شناسایی عضو": "member_report", "پرونده عضو": "member_report", "گزارش عضو": "member_report",
    "بررسی عضو": "suspicious_member_check", "آمار اعضا": "member_statistics",
    "اعضای فعال": "active_members", "تحلیل پیام": "member_topics",
    "قفل هکر فعال": "hacker_lock_enable", "قفل هکر غیر فعال": "hacker_lock_disable", "قفل هکر غیرفعال": "hacker_lock_disable",
}

def fancy_button_label(text: str) -> str:
    """Apply PULSE decorative typography to Telegram inline-button labels."""
    return f"『𓆩 {text} 𓆪』"

def normalize_text_command(value: str) -> str:
    """Normalize common Arabic/Persian keyboard variants and whitespace."""
    value = value.replace("ي", "ی").replace("ك", "ک")
    value = value.replace("\u200c", " ")
    return " ".join(value.strip().split()).casefold()

def resolve_text_alias(value: str):
    """Return (command_name, args) for a plain-text alias, or None."""
    normalized = normalize_text_command(value)
    for alias in sorted(PERSIAN_COMMAND_ALIASES, key=len, reverse=True):
        key = normalize_text_command(alias)
        if normalized == key:
            return PERSIAN_COMMAND_ALIASES[alias], []
        if normalized.startswith(key + " "):
            remainder = normalized[len(key):].strip()
            return PERSIAN_COMMAND_ALIASES[alias], remainder.split()
    return None


# SQLite operations are deliberately small and local. No network calls are made here.
def db() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn

LOCK_PAGES = (
    (("link", "لینک"), ("forward", "فوروارد"), ("username", "یوزرنیم"), ("hashtag", "هشتگ")),
    (("persian", "فارسی"), ("english", "انگلیسی"), ("profanity", "فحش"), ("location", "موقعیت"), ("emoji", "ایموجی")),
    (("text", "متن"), ("wallet", "کیف"), ("contact", "مخاطب"), ("photo", "عکس")),
    (("video", "فیلم"), ("voice", "صدا"), ("music", "موزیک"), ("game", "بازی")),
    (("sticker", "استیکر"), ("file", "فایل"), ("inline", "اینلاین"), ("selfie", "سلفی")),
)
LOCK_ACTIONS = {
    0: "غیرفعال",
    1: "حذف پیام",
    2: "مسدود کردن",
    3: "اخطار",
    4: "سکوت",
}
LOCK_ACTION_FIELDS = {key: f"lock_{key}_action" for page in LOCK_PAGES for key, _ in page}
# The umbrella media lock is a content scanner, not a blanket media-type lock.
LOCK_ACTION_FIELDS["media"] = "lock_media_action"
LOCK_ACTION_KEYS = {0: "off", 1: "delete", 2: "ban", 3: "warn", 4: "mute"}
LOCK_ACTION_IDS = {value: key for key, value in LOCK_ACTION_KEYS.items()}
LOCK_REASON_LABELS = {key: label for page in LOCK_PAGES for key, label in page}
LOCK_REASON_LABELS["media"] = "رسانه"

def lock_page_keyboard(page: int, current: dict) -> InlineKeyboardMarkup:
    page = max(1, min(5, int(page)))
    rows = []
    for key, label in LOCK_PAGES[page - 1]:
        action = int(current.get(LOCK_ACTION_FIELDS[key], 0) or 0)
        suffix = f" : {LOCK_ACTIONS[action]}" if action else ""
        title = f"{toggle(action)} قفل {label}{suffix}"
        rows.append([InlineKeyboardButton(fancy_button_label(title), callback_data=f"lock:choose:{key}:{page}")])
    if page == 1:
        media_action = int(current.get("lock_media_action", 0) or 0)
        media_suffix = f" : {LOCK_ACTIONS[media_action]}" if media_action else ""
        rows.append([InlineKeyboardButton(
            fancy_button_label(f"{toggle(media_action)} قفل رسانه{media_suffix}"),
            callback_data="lock:choose:media:1",
        )])
    navigation = []
    previous = "panel:settings" if page == 1 else f"lock:page:{page - 1}"
    navigation.append(InlineKeyboardButton(fancy_button_label("صفحه قبل"), callback_data=previous))
    if page < 5:
        navigation.append(InlineKeyboardButton(fancy_button_label("صفحه بعد"), callback_data=f"lock:page:{page + 1}"))
    rows.append(navigation)
    if page > 1:
        rows.append([InlineKeyboardButton(fancy_button_label("تایید و برگشت"), callback_data="panel:settings")])
    return InlineKeyboardMarkup(rows)

def lock_action_keyboard(key: str, page: int) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(fancy_button_label(label), callback_data=f"lock:select:{key}:{LOCK_ACTION_KEYS[action]}:{page}")]
            for action, label in LOCK_ACTIONS.items()]
    rows.append([InlineKeyboardButton(fancy_button_label("بازگشت به قفل‌ها"), callback_data=f"lock:page:{page}")])
    return InlineKeyboardMarkup(rows)

FORCE_JOIN_TYPES = (
    ("chat", "چت"), ("link", "لینک"), ("forward", "فوروارد"), ("photo", "عکس"),
    ("video", "فیلم"), ("gif", "گیف"), ("music", "موزیک"), ("file", "فایل"),
)
FORCE_JOIN_LABELS = dict(FORCE_JOIN_TYPES)
FORCE_JOIN_TYPE_ALIASES = {
    "چت": "chat", "پیام": "chat", "کانال": "chat", "همه": "chat",
    "لینک": "link", "فوروارد": "forward", "عکس": "photo", "تصویر": "photo",
    "فیلم": "video", "ویدیو": "video", "ویدئو": "video", "گیف": "gif",
    "موزیک": "music", "موسیقی": "music", "آهنگ": "music", "فایل": "file",
}

def force_join_rows(chat_id: int) -> dict:
    with db() as c:
        rows = c.execute(
            "SELECT content_type,channel_id,channel_ref,enabled FROM force_join_requirements WHERE chat_id=?",
            (chat_id,),
        ).fetchall()
    return {row["content_type"]: dict(row) for row in rows}

def set_force_join(chat_id: int, content_type: str, channel_id: int, channel_ref: str, enabled: int = 1) -> None:
    if content_type not in FORCE_JOIN_LABELS:
        raise ValueError("نوع محتوا نامعتبر است.")
    ensure_group(chat_id)
    with db() as c:
        c.execute(
            "INSERT INTO force_join_requirements(chat_id,content_type,channel_id,channel_ref,enabled) VALUES(?,?,?,?,?) "
            "ON CONFLICT(chat_id,content_type) DO UPDATE SET channel_id=excluded.channel_id,channel_ref=excluded.channel_ref,enabled=excluded.enabled,updated_at=CURRENT_TIMESTAMP",
            (chat_id, content_type, channel_id, channel_ref, int(bool(enabled))),
        )
        c.commit()

def toggle_force_join(chat_id: int, content_type: str) -> bool:
    with db() as c:
        row = c.execute(
            "SELECT enabled FROM force_join_requirements WHERE chat_id=? AND content_type=?",
            (chat_id, content_type),
        ).fetchone()
        if not row:
            return False
        value = 0 if row["enabled"] else 1
        c.execute(
            "UPDATE force_join_requirements SET enabled=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=? AND content_type=?",
            (value, chat_id, content_type),
        )
        c.commit()
    return True

def force_join_keyboard(chat_id: int) -> InlineKeyboardMarkup:
    configured = force_join_rows(chat_id)
    rows = []
    for key, label in FORCE_JOIN_TYPES:
        entry = configured.get(key)
        state = "★" if entry and entry["enabled"] else "☆"
        rows.append([InlineKeyboardButton(
            fancy_button_label(f"{state} عضویت اجباری {label}"),
            callback_data=f"forcejoin:toggle:{key}",
        )])
    rows.append([InlineKeyboardButton(fancy_button_label("توضیحات و راهنما ؟"), callback_data="forcejoin:help")])
    rows.append([InlineKeyboardButton(fancy_button_label("تایید و برگشت"), callback_data="panel:advanced_settings")])
    return InlineKeyboardMarkup(rows)

def force_join_help_text() -> str:
    return (
        "┈┅┅━┃اطلاعات مهم┃━┅┅┈\n\n"
        "💡 توضیحات ├با فعال‌سازی عضویت اجباری، اعضا برای ارسال محتوای انتخاب‌شده باید در کانال مشخص‌شده عضو باشند. "
        "با فعال‌سازی عضویت اجباری چت، تا پیش از عضویت در کانال امکان ارسال پیام در گروه ندارند.\n\n"
        "📝 انواع محتوا ├چت، لینک، فوروارد، عکس، فیلم، گیف، موزیک و فایل\n\n"
        "👨‍💼 سطح دسترسی ├مدیران مجاز\n\n"
        "┈┅┅━┃دستورات┃━┅┅┈\n\n"
        "🔐 فعال‌سازی با یوزرنیم یا لینک عمومی کانال:\n"
        "⅏ عضویت اجباری عکس @ChannelUsername\n"
        "⅏ عضویت اجباری کانال https://t.me/ChannelUsername\n"
        "⅏ عضویت عکس @ChannelUsername\n\n"
        "🔐 فعال‌سازی با شناسه عددی کانال:\n"
        "⅏ عضویت اجباری عکس -1001234567890\n"
        "⅏ عضویت اجباری چت -1001234567890\n\n"
        "🔓 غیرفعال‌سازی یک نوع محتوا:\n"
        "⅏ عضویت اجباری غیرفعال عکس @ChannelUsername\n"
        "⅏ عضویت اجباری غیرفعال عکس -1001234567890\n\n"
        "🔓 غیرفعال‌سازی همه تنظیم‌های همان کانال:\n"
        "⅏ عضویت اجباری غیرفعال @ChannelUsername\n"
        "⅏ عضویت اجباری غیرفعال -1001234567890\n\n"
        "📌موقعیت در فهرست ◄ تنظیمات › تنظیمات پیشرفته › تنظیم محتوا پیشرفته\n\n"
        "🏅امتیاز دستور ◄ ⭐️⭐️⭐️"
    )

async def resolve_force_join_channel(raw_channel: str, bot, require_bot_admin: bool = True):
    value = (raw_channel or "").strip().strip("<>()[]{}.,")
    if not value:
        raise ValueError("شناسه یا یوزرنیم کانال را بفرست.")
    if value.startswith("https://t.me/") or value.startswith("http://t.me/"):
        value = value.split("t.me/", 1)[1].split("?", 1)[0].strip("/")
        if value.startswith("+") or value.startswith("joinchat/") or value.startswith("c/"):
            raise ValueError("برای کانال خصوصی، شناسه عددی کانال را بفرست؛ لینک دعوت به‌تنهایی قابل بررسی نیست.")
        value = "@" + value.split("/", 1)[0]
    elif value.startswith("t.me/"):
        value = "@" + value[5:].split("/", 1)[0]
    if value.startswith("@"):
        lookup = value
    elif value.lstrip("-").isdigit():
        lookup = int(value)
    else:
        raise ValueError("فرمت کانال درست نیست؛ از @username یا شناسه عددی -100... استفاده کن.")
    channel = await bot.get_chat(lookup)
    if channel.type != ChatType.CHANNEL:
        raise ValueError("شناسه واردشده مربوط به یک کانال نیست.")
    if require_bot_admin:
        bot_member = await bot.get_chat_member(channel.id, bot.id)
        if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator"):
            raise ValueError("ربات باید در کانال موردنظر مدیر باشد تا بتواند عضویت کاربران را بررسی کند.")
    channel_ref = ("https://t.me/" + channel.username) if getattr(channel, "username", None) else (getattr(channel, "invite_link", None) or "")
    if not channel_ref:
        try:
            channel_ref = await bot.export_chat_invite_link(channel.id)
        except TelegramError:
            channel_ref = ""
    if require_bot_admin and not channel_ref:
        raise ValueError("ربات نتوانست لینک عضویت کانال را بسازد؛ دسترسی دعوت اعضا را برای ربات فعال کن.")
    return channel, channel_ref

async def force_join_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    if not await require_admin(update, context):
        return
    try:
        bot_group_member = await context.bot.get_chat_member(chat.id, context.bot.id)
    except TelegramError:
        await message.reply_text("وضعیت دسترسی ربات در گروه بررسی نشد.")
        return
    if bot_group_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") or not getattr(bot_group_member, "can_delete_messages", False):
        await message.reply_text("برای اجرای عضویت اجباری، ربات باید مدیر گروه و دارای مجوز حذف پیام باشد.")
        return
    args = list(getattr(context, "_args", []) or [])
    raw_text = normalize_text_command(message.text or "")
    content_type = None
    for phrase, kind in (
        ("عضویت چت", "chat"), ("عضویت لینک", "link"), ("عضویت فوروارد", "forward"),
        ("عضویت عکس", "photo"), ("عضویت فیلم", "video"), ("عضویت گیف", "gif"),
        ("عضویت موزیک", "music"), ("عضویت فایل", "file"),
    ):
        if raw_text.startswith(normalize_text_command(phrase) + " "):
            content_type = kind
            break
    if args and normalize_text_command(args[0]) in FORCE_JOIN_TYPE_ALIASES:
        content_type = FORCE_JOIN_TYPE_ALIASES[normalize_text_command(args.pop(0))]
    if content_type is None and args:
        content_type = "chat"
    if content_type is None or not args:
        await message.reply_text(
            "فرمت دستور:\nعضویت اجباری عکس @ChannelUsername\nیا\nعضویت اجباری عکس -1001234567890\n"
            "برای عضویت اجباری همه پیام‌ها از «چت» استفاده کن."
        )
        return
    try:
        channel, channel_ref = await resolve_force_join_channel(args[0], context.bot)
        set_force_join(chat.id, content_type, channel.id, channel_ref, 1)
    except (ValueError, TelegramError) as exc:
        await message.reply_text(f"تنظیم عضویت اجباری انجام نشد: {html.escape(str(exc))}", parse_mode="HTML")
        return
    label = FORCE_JOIN_LABELS[content_type]
    await message.reply_text(
        f"عضویت اجباری {label} برای کانال {html.escape(getattr(channel, 'title', str(channel.id)))} فعال شد.",
        parse_mode="HTML",
    )

async def force_join_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    if not await require_admin(update, context):
        return
    args = list(getattr(context, "_args", []) or [])
    if not args:
        await message.reply_text(
            "فرمت: عضویت اجباری غیرفعال @ChannelUsername\n"
            "یا: عضویت اجباری غیرفعال -1001234567890\n"
            "برای غیرفعال‌سازی فقط یک نوع، نام آن را هم بنویس؛ مثلاً: عضویت اجباری غیرفعال عکس @ChannelUsername"
        )
        return
    content_type = None
    if len(args) >= 2 and normalize_text_command(args[0]) in FORCE_JOIN_TYPE_ALIASES:
        content_type = FORCE_JOIN_TYPE_ALIASES[normalize_text_command(args.pop(0))]
    try:
        channel, _ = await resolve_force_join_channel(args[0], context.bot, require_bot_admin=False)
    except (ValueError, TelegramError) as exc:
        await message.reply_text(f"کانال شناسایی نشد: {html.escape(str(exc))}", parse_mode="HTML")
        return
    with db() as c:
        if content_type:
            cur = c.execute(
                "DELETE FROM force_join_requirements WHERE chat_id=? AND content_type=? AND channel_id=?",
                (chat.id, content_type, channel.id),
            )
        else:
            cur = c.execute(
                "DELETE FROM force_join_requirements WHERE chat_id=? AND channel_id=?",
                (chat.id, channel.id),
            )
        deleted = cur.rowcount
        c.commit()
    if deleted:
        await message.reply_text("عضویت اجباری این کانال غیرفعال شد.")
    else:
        await message.reply_text("برای این کانال، تنظیم عضویت اجباری فعالی پیدا نشد.")

def force_join_message_types(msg, text: str) -> set[str]:
    kinds = {"chat"}
    matches = set(message_lock_matches(msg, text))
    for kind in ("link", "forward", "photo", "video", "gif", "music", "file"):
        if kind in matches:
            kinds.add(kind)
    return kinds

async def enforce_force_join(msg, chat, user, context: ContextTypes.DEFAULT_TYPE) -> bool:
    configured = force_join_rows(chat.id)
    required = force_join_message_types(msg, msg.text or msg.caption or "")
    for kind in required:
        entry = configured.get(kind)
        if not entry or not entry["enabled"]:
            continue
        try:
            member = await context.bot.get_chat_member(int(entry["channel_id"]), user.id)
            if member.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED):
                continue
        except TelegramError as exc:
            # Fail open when Telegram cannot verify channel membership.
            # An API/permission error is not proof that the sender is outside
            # the channel; deleting every message here can silence the whole group.
            LOG.warning("Force-join membership check failed chat=%s channel=%s user=%s; message left untouched: %s",
                        chat.id, entry["channel_id"], user.id, exc)
            continue
        try:
            await msg.delete()
        except TelegramError as exc:
            LOG.warning("Could not delete message blocked by force-join in %s: %s", chat.id, exc)
        label = FORCE_JOIN_LABELS.get(kind, kind)
        keyboard = InlineKeyboardMarkup(
            [[InlineKeyboardButton(fancy_button_label("عضویت در کانال"), url=entry["channel_ref"])]]
        ) if entry["channel_ref"] else None
        try:
            await context.bot.send_message(
                chat.id,
                f"برای ارسال {label} ابتدا باید عضو کانال مشخص‌شده شوی.",
                reply_markup=keyboard,
            )
        except TelegramError as exc:
            LOG.warning("Could not send force-join prompt in %s: %s", chat.id, exc)
        return True
    return False

def set_lock_action(chat_id: int, key: str, action: int) -> None:
    if key not in LOCK_ACTION_FIELDS or action not in LOCK_ACTIONS:
        return
    ensure_group(chat_id)
    field = LOCK_ACTION_FIELDS[key]
    with db() as c:
        c.execute(f"UPDATE group_settings SET {field}=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?",
                  (action, chat_id))
        if key == "link":
            c.execute("UPDATE group_settings SET lock_links=? WHERE chat_id=?", (int(action != 0), chat_id))
        elif key == "forward":
            c.execute("UPDATE group_settings SET lock_forward=? WHERE chat_id=?", (int(action != 0), chat_id))
        c.commit()

def lock_action_required_permission(action: int) -> tuple[str, str] | None:
    """Return the Telegram bot permission required by a moderation action."""
    return {
        1: ("can_delete_messages", "حذف پیام‌ها"),
        2: ("can_restrict_members", "محدودکردن و اخراج اعضا"),
        4: ("can_restrict_members", "محدودکردن و اخراج اعضا"),
    }.get(int(action or 0))


def select_message_lock_action(matches: list[str], current_settings: dict) -> tuple[Optional[str], int]:
    """Resolve the first enabled matching lock and its configured action."""
    for lock_key in matches:
        field = LOCK_ACTION_FIELDS.get(lock_key)
        if not field:
            continue
        selected_action = int(current_settings.get(field, 0) or 0)
        if selected_action in LOCK_ACTIONS and selected_action != 0:
            return lock_key, selected_action
    return None, 0


def message_media_types(msg) -> list[str]:
    """Return actual Telegram media payload types; plain text and emoji are never media."""
    fields = (
        ("photo", "photo"),
        ("video", "video"),
        ("animation", "animation"),
        ("document", "document"),
        ("voice", "voice"),
        ("audio", "audio"),
        ("sticker", "sticker"),
        ("video_note", "video_note"),
    )
    # Telegram's photo field is a sequence; an empty sequence is not a media payload.
    # Use truthiness consistently so empty optional collections cannot activate
    # the umbrella media lock for an otherwise ordinary text message.
    return [label for field, label in fields if bool(getattr(msg, field, None))]


def message_lock_matches(msg, text: str) -> list[str]:
    """Return all message categories that match, from most specific to broadest."""
    matches = []
    if msg.forward_origin is not None:
        matches.append("forward")
    entities = list(msg.entities or []) + list(msg.caption_entities or [])
    if re.search(r"(?:https?://|t\.me/|www\.)", text, re.I) or any(
        entity.type in (MessageEntity.URL, MessageEntity.TEXT_LINK) for entity in entities
    ):
        matches.append("link")
    # Telegram may mark @usernames as MENTION entities; also inspect the
    # raw text with ASCII-only boundaries so Persian text next to an @name
    # does not prevent detection.
    # Accept both ordinary @username entities and Telegram's explicit
    # text-mention entities. Also inspect raw text/captions because clients
    # do not always provide entities consistently.
    mention_types = {MessageEntity.MENTION, MessageEntity.TEXT_MENTION}
    has_username_entity = any(entity.type in mention_types for entity in entities)

    # A Telegram profile can also arrive as a clickable text URL rather than
    # a visible @username. Detect profile links in both entity.url and raw URL
    # text; do not treat invite links (t.me/+...) as usernames.
    telegram_profile_link = re.compile(
        r"(?i)(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/"
        r"[A-Za-z][A-Za-z0-9_]{4,31}(?:[/?#]|$)"
    )
    telegram_resolve_link = re.compile(
        r"(?i)tg://resolve\?[^\s]*domain=[A-Za-z][A-Za-z0-9_]{4,31}(?:&|$)"
    )
    has_username_link = any(
        entity.type == MessageEntity.TEXT_LINK
        and (
            telegram_profile_link.search(entity.url or "")
            or telegram_resolve_link.search(entity.url or "")
        )
        for entity in entities
    ) or bool(
        telegram_profile_link.search(text or "")
        or telegram_resolve_link.search(text or "")
    )

    # Strip invisible formatting characters sometimes inserted by mobile
    # keyboards/copy-paste, then scan both ordinary text and captions.
    username_scan_text = re.sub(r"[\u200b\u200c\u200d\ufeff\u2066-\u2069]", "", text or "")
    has_username_text = re.search(
        r"(?<![A-Za-z0-9_@])@[A-Za-z][A-Za-z0-9_]{4,31}(?![A-Za-z0-9_])",
        username_scan_text,
        re.ASCII,
    ) is not None

    # The username lock applies only to usernames/profile mentions contained
    # in the message being sent. The sender's own Telegram username shown in
    # the message header must never trigger this lock.
    if has_username_entity or has_username_text or has_username_link:
        matches.append("username")
    if re.search(r"#[\wآ-ی]+", text):
        matches.append("hashtag")
    # The wallet lock targets Telegram payment payloads only. Ordinary text
    # mentioning a wallet/payment must remain unaffected.
    wallet_fields = ("invoice", "successful_payment", "refunded_payment")
    if any(getattr(msg, field, None) is not None for field in wallet_fields):
        matches.append("wallet")
    if getattr(msg, "location", None) is not None or getattr(msg, "venue", None) is not None:
        matches.append("location")
    if re.search(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]", text):
        matches.append("emoji")
    if re.search(r"(?<![\w])(?:کصکش|کص|کیر|جنده|حرومزاده)(?![\w])|(?<![A-Za-z])(?:fuck|shit|bitch)(?![A-Za-z])", text, re.I):
        matches.append("profanity")
    if getattr(msg, "contact", None) is not None:
        matches.append("contact")
    if getattr(msg, "photo", None):
        matches.append("photo")
    if getattr(msg, "video", None):
        matches.append("video")
    # Telegram represents GIF-style animations as Message.animation; some clients
    # may upload an actual GIF file as a document with image/gif MIME type.
    animation = getattr(msg, "animation", None)
    document = getattr(msg, "document", None)
    if animation is not None or (document is not None and (getattr(document, "mime_type", "") or "").lower() == "image/gif"):
        matches.append("gif")
    if getattr(msg, "voice", None):
        matches.append("voice")
    if getattr(msg, "audio", None):
        matches.append("music")
    if getattr(msg, "game", None) is not None:
        matches.append("game")
    if getattr(msg, "sticker", None) is not None:
        matches.append("sticker")
    # GIF documents are animations, not ordinary downloadable files; never let
    # the generic file lock remove them. Their visible frames are checked only
    # by the separate profanity OCR path when that setting is enabled.
    if document is not None and (getattr(document, "mime_type", "") or "").lower() != "image/gif":
        matches.append("file")
    if getattr(msg, "via_bot", None) is not None:
        matches.append("inline")
    if getattr(msg, "video_note", None) is not None:
        matches.append("selfie")
    # Do not treat every uploaded media item as prohibited content.
    # Media is moderated only by an explicitly enabled type-specific lock,
    # or by a separate content signal (for example, text/caption profanity).
    if re.search(r"[آ-ی]", text):
        matches.append("persian")
    if re.search(r"[A-Za-z]", text):
        matches.append("english")
    if getattr(msg, "text", None) or getattr(msg, "caption", None):
        matches.append("text")
    return matches

def init_db() -> None:
    with db() as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS group_settings(
            chat_id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
            welcome INTEGER NOT NULL DEFAULT 1,
            lock_links INTEGER NOT NULL DEFAULT 0,
            lock_forward INTEGER NOT NULL DEFAULT 0,
            anti_flood INTEGER NOT NULL DEFAULT 1,
            anti_spam INTEGER NOT NULL DEFAULT 1,
            ai_moderation INTEGER NOT NULL DEFAULT 1,
            auto_kick_bots INTEGER NOT NULL DEFAULT 1,
            bot_nickname TEXT NOT NULL DEFAULT '',
            anti_betrayal_enabled INTEGER NOT NULL DEFAULT 0,
            anti_betrayal_mode TEXT NOT NULL DEFAULT 'smart',
            anti_betrayal_minutes INTEGER NOT NULL DEFAULT 2,
            anti_betrayal_sensitivity INTEGER NOT NULL DEFAULT 8,
            hacker_lock_enabled INTEGER NOT NULL DEFAULT 0,
            hacker_lock_action INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS anti_betrayal_events(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            chat_id INTEGER NOT NULL, admin_id INTEGER NOT NULL, target_id INTEGER NOT NULL,
            action TEXT NOT NULL, occurred_at REAL NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_anti_betrayal_window ON anti_betrayal_events(chat_id,admin_id,occurred_at);
        CREATE TABLE IF NOT EXISTS warnings(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS moderation_records(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            kind TEXT NOT NULL, until_at TEXT,
            username TEXT, full_name TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,user_id,kind)
        );
        CREATE TABLE IF NOT EXISTS tabchi_signals(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            username TEXT, full_name TEXT NOT NULL DEFAULT '',
            reason TEXT NOT NULL, last_seen TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS blocked_sticker_ids(
            file_unique_id TEXT PRIMARY KEY,
            category TEXT NOT NULL DEFAULT 'sexual_content',
            threshold_used REAL NOT NULL,
            detected_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS seen_members(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            username TEXT, full_name TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE INDEX IF NOT EXISTS idx_seen_members_username ON seen_members(chat_id, username);
        CREATE TABLE IF NOT EXISTS welcome_messages(
            chat_id INTEGER PRIMARY KEY,
            text_templates TEXT NOT NULL DEFAULT '',
            media_type TEXT NOT NULL DEFAULT '',
            media_file_id TEXT NOT NULL DEFAULT '',
            caption_templates TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS filters(
            chat_id INTEGER NOT NULL, keyword TEXT NOT NULL, response TEXT NOT NULL,
            PRIMARY KEY(chat_id,keyword)
        );
        CREATE TABLE IF NOT EXISTS subscriptions(
            chat_id INTEGER PRIMARY KEY, plan TEXT NOT NULL DEFAULT 'uninstalled',
            expires_at TEXT, updated_by INTEGER, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS group_installations(
            chat_id INTEGER PRIMARY KEY, plan TEXT NOT NULL,
            installed_at TEXT NOT NULL, expires_at TEXT NOT NULL, installed_by INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS force_join_requirements(
            chat_id INTEGER NOT NULL, content_type TEXT NOT NULL,
            channel_id INTEGER NOT NULL, channel_ref TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,content_type)
        );
        CREATE TABLE IF NOT EXISTS activity(
            chat_id INTEGER PRIMARY KEY, messages INTEGER NOT NULL DEFAULT 0,
            deleted INTEGER NOT NULL DEFAULT 0, last_seen TEXT
        );
        CREATE TABLE IF NOT EXISTS daily_user_activity(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            activity_date TEXT NOT NULL, messages INTEGER NOT NULL DEFAULT 0,
            username TEXT, full_name TEXT NOT NULL DEFAULT '', last_seen TEXT,
            PRIMARY KEY(chat_id,user_id,activity_date)
        );
        CREATE TABLE IF NOT EXISTS invited_members(
            chat_id INTEGER NOT NULL, inviter_id INTEGER NOT NULL,
            added_user_id INTEGER NOT NULL, added_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id, added_user_id)
        );
        CREATE TABLE IF NOT EXISTS bot_managed_admins(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            username TEXT, full_name TEXT NOT NULL DEFAULT '',
            rights_json TEXT NOT NULL DEFAULT '{}',
            added_by INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS pending_admin_changes(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            mode TEXT NOT NULL, rights_json TEXT NOT NULL DEFAULT '{}',
            requested_by INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS bot_admin_permissions(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            permissions_json TEXT NOT NULL DEFAULT '{}',
            updated_by INTEGER NOT NULL, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS special_members(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            granted_by INTEGER NOT NULL, expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE INDEX IF NOT EXISTS idx_daily_activity_date
            ON daily_user_activity(chat_id,activity_date);
        """)
        try:
            c.execute("ALTER TABLE group_settings ADD COLUMN bot_nickname TEXT NOT NULL DEFAULT ''")
        except sqlite3.OperationalError:
            pass
        for field, default in (("anti_betrayal_enabled", 0), ("anti_betrayal_mode", "smart"), ("anti_betrayal_minutes", 2), ("anti_betrayal_sensitivity", 8)):
            try:
                sql_type = "TEXT" if isinstance(default, str) else "INTEGER"
                if isinstance(default, str):
                    c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} {sql_type} NOT NULL DEFAULT '{default}'")
                else:
                    c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} {sql_type} NOT NULL DEFAULT {default}")
            except sqlite3.OperationalError:
                pass
        for field, default in (("anti_spam_action", 1),):
            try:
                c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} INTEGER NOT NULL DEFAULT {default}")
            except sqlite3.OperationalError:
                pass
        for field, default in (("hacker_lock_enabled", 0), ("hacker_lock_action", 0)):
            try:
                c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} INTEGER NOT NULL DEFAULT {default}")
            except sqlite3.OperationalError:
                pass
        for field, default in (("warning_limit", 3), ("warning_action", "kick"), ("warning_mute_minutes", 60)):
            try:
                sql_type = "TEXT" if isinstance(default, str) else "INTEGER"
                if isinstance(default, str):
                    c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} {sql_type} NOT NULL DEFAULT '{default}'")
                else:
                    c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} {sql_type} NOT NULL DEFAULT {default}")
            except sqlite3.OperationalError:
                pass
        for field, default in (("ai_moderation", 1), ("auto_kick_bots", 1), ("bot_status_mode", 2), ("forward_status_mode", 3)):
            try:
                c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} INTEGER NOT NULL DEFAULT {default}")
            except sqlite3.OperationalError:
                pass
        # Independent toggles for advanced settings page 2. Migrate legacy
        # single-choice values only when these columns are first introduced.
        independent_defaults = {
            "bot_status_limited_enabled": 0,
            "bot_status_blocked_enabled": 1,
            "forward_channel_enabled": 0,
            "forward_user_enabled": 0,
            "forward_all_enabled": 1,
        }
        existing_columns = {row["name"] for row in c.execute("PRAGMA table_info(group_settings)").fetchall()}
        added_independent_columns = False
        for field, default in independent_defaults.items():
            if field not in existing_columns:
                c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} INTEGER NOT NULL DEFAULT {default}")
                added_independent_columns = True
        if added_independent_columns:
            c.execute("UPDATE group_settings SET bot_status_limited_enabled=CASE WHEN bot_status_mode=1 THEN 1 ELSE 0 END, bot_status_blocked_enabled=CASE WHEN bot_status_mode=2 THEN 1 ELSE 0 END")
            c.execute("UPDATE group_settings SET forward_channel_enabled=CASE WHEN forward_status_mode=1 THEN 1 ELSE 0 END, forward_user_enabled=CASE WHEN forward_status_mode=2 THEN 1 ELSE 0 END, forward_all_enabled=CASE WHEN forward_status_mode=3 THEN 1 ELSE 0 END")
        for field in LOCK_ACTION_FIELDS.values():
            # All content locks start disabled. Administrators opt in explicitly;
            # existing saved values (including intentional settings) survive restarts.
            default = 0
            try:
                c.execute(f"ALTER TABLE group_settings ADD COLUMN {field} INTEGER NOT NULL DEFAULT {default}")
            except sqlite3.OperationalError:
                pass
        # Preserve the old binary link/forward settings as the delete-message action.
        c.execute("UPDATE group_settings SET lock_link_action=1 WHERE lock_links=1 AND lock_link_action=0")
        c.execute("UPDATE group_settings SET lock_links=1 WHERE lock_link_action=1")
        c.execute("UPDATE group_settings SET lock_forward_action=1 WHERE lock_forward=1 AND lock_forward_action=0")
        c.commit()

def ensure_group(chat_id: int, title: str = "") -> None:
    with db() as c:
        c.execute(
            "INSERT INTO group_settings(chat_id,title,lock_links,lock_username_action,lock_link_action) VALUES(?,?,1,1,1) "
            "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title",
            (chat_id, title),
        )
        c.execute(
            "INSERT OR IGNORE INTO subscriptions(chat_id,plan,expires_at) "
            "VALUES(?,?,?)",
            (chat_id, "uninstalled", None),
        )
        c.execute("INSERT OR IGNORE INTO activity(chat_id) VALUES(?)", (chat_id,))
        c.commit()

def settings(chat_id: int) -> dict:
    ensure_group(chat_id)
    with db() as c:
        row = c.execute("SELECT * FROM group_settings WHERE chat_id=?", (chat_id,)).fetchone()
        return dict(row) if row else {}

def set_setting(chat_id: int, key: str, value: int) -> None:
    allowed = {"welcome", "lock_links", "lock_forward", "anti_flood", "anti_spam", "ai_moderation", "auto_kick_bots"}
    if key not in allowed:
        return
    if key == "lock_links":
        set_lock_action(chat_id, "link", 1 if value else 0)
        return
    if key == "lock_forward":
        set_lock_action(chat_id, "forward", 1 if value else 0)
        return
    ensure_group(chat_id)
    with db() as c:
        c.execute(f"UPDATE group_settings SET {key}=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?",
                  (int(value), chat_id))
        c.commit()

def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID


BOT_PERMISSION_SECTIONS = (
    ("locks", "قفل‌ها"), ("mute", "دسترسی سکوت"), ("warn", "دسترسی اخطار"),
    ("ban", "دسترسی بن"), ("panel_access", "دسترسی پنل"), ("group_locks", "دسترسی قفل گروه"),
    ("unban", "دسترسی رهایی"), ("pin", "دسترسی سنجاق"), ("modes", "دسترسی حالت‌ها"),
    ("tag", "دسترسی تگ"), ("cleanup", "دسترسی پاکسازی"), ("report_dm", "دسترسی گزارش پیوی"),
    ("filters", "دسترسی فیلتر"), ("configuration", "دسترسی پیکربندی"), ("welcome", "دسترسی خوش‌آمد"),
    ("links", "دسترسی لینک"),
    ("advanced_settings", "تنظیمات پیشرفته"), ("security", "امنیت و ضداسپم"),
    ("members", "اعضا و فیلترها"), ("stats", "گزارش و آمار"), ("lists", "لیست‌ها"),
)
def bot_permissions_for(chat_id: int, user_id: int) -> dict:
    result = {key: False for key, _ in BOT_PERMISSION_SECTIONS}
    with db() as c:
        row = c.execute("SELECT permissions_json FROM bot_admin_permissions WHERE chat_id=? AND user_id=?", (chat_id,user_id)).fetchone()
    if row:
        try:
            stored = json.loads(row["permissions_json"] or "{}")
            if isinstance(stored, dict):
                result.update({key: bool(stored.get(key, False)) for key in result})
        except (TypeError, ValueError):
            pass
    return result

def panel_section_feature(section: str) -> str | None:
    if section == "home": return "panel_access"
    if section == "links": return "links"
    if section == "settings": return "configuration"
    if section == "locks" or re.fullmatch(r"locks_[2-5]", section): return "locks"
    if section == "group_locks": return "group_locks"
    if section in ("advanced_settings","advanced_settings_last","force_join_settings"): return "configuration"
    if section == "security": return "security"
    if section in ("lists_1","lists_2"): return "lists"
    if section == "members": return "members"
    if section == "stats": return "stats"
    return None

def command_bot_feature(update: Update) -> str | None:
    message = update.effective_message
    raw = (message.text or "").strip() if message else ""
    if not raw:
        return None
    resolved = resolve_text_alias(raw)
    command = resolved[0] if resolved else raw.split(maxsplit=1)[0].split("@", 1)[0].lstrip("/").casefold()
    mapping = {
        "lock": "locks", "link_enable": "locks", "link_disable": "locks",
        "username": "locks", "username_enable": "locks", "username_disable": "locks",
        "photo_enable": "locks", "photo_disable": "locks", "gif_enable": "locks", "gif_disable": "locks",
        "media_enable": "locks", "media_disable": "locks",
        "sticker_enable": "locks", "sticker_disable": "locks",
        "force_join_enable": "configuration", "force_join_disable": "configuration",
        "bot_status_limited": "modes", "bot_status_blocked": "modes",
        "forward_status_channel": "modes", "forward_status_user": "modes", "forward_status_all": "modes",
        "security": "security", "tag": "tag",
        "filter": "filters", "filters": "filters", "unfilter": "filters",
        "member_report": "report_dm", "suspicious_member_check": "report_dm",
        "member_statistics": "report_dm", "active_members": "report_dm", "member_topics": "report_dm",
        "warn": "warn", "mute": "mute", "unmute": "mute", "ban": "ban", "kick": "ban", "unban": "unban",
        "clearwarn": "cleanup", "list_mutes": "cleanup", "clear_mutes": "cleanup",
        "list_bans": "cleanup", "clear_bans": "cleanup", "list_warnings": "cleanup", "clear_warnings": "cleanup",
        "warning_config": "configuration",
        "welcome": "welcome", "welcome_enable": "welcome", "welcome_disable": "welcome",
        "welcome_set": "welcome", "welcome_delete": "welcome",
        "report": "report_dm", "subscription": "configuration", "link_panel": "links", "links": "links",
        "admin_panel": "admin_management", "admin_access": "admin_management", "admins": "admin_management", "panel": "panel_access", "settings": "configuration",
        "special_member": "admin_management", "special_revoke": "admin_management",
        "pin_message": "pin",
    }
    return mapping.get(command)

async def bot_feature_allowed(chat_id: int, user_id: int, feature: str, bot) -> bool:
    if is_owner(user_id):
        return True
    try:
        member = await bot.get_chat_member(chat_id, user_id)
    except TelegramError:
        return False
    if str(member.status) == "creator":
        return True
    if member.status != ChatMemberStatus.ADMINISTRATOR:
        return False
    if feature == "admin_management":
        return False
    return bool(bot_permissions_for(chat_id, user_id).get(feature, False))

async def is_group_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    chat, user = update.effective_chat, update.effective_user
    if not chat or not user:
        return False
    if is_owner(user.id):
        return True
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return False
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
        return member.status in (ChatMemberStatus.ADMINISTRATOR, "creator")
    except TelegramError:
        return False

async def is_group_installed(chat_id: int) -> bool:
    with db() as c:
        row = c.execute("SELECT expires_at FROM group_installations WHERE chat_id=?", (chat_id,)).fetchone()
    if not row:
        return False
    try:
        return datetime.fromisoformat(row["expires_at"]) > datetime.now(timezone.utc)
    except (TypeError, ValueError):
        return False

async def is_channel_member(user_id: int, bot) -> bool:
    # The bot owner is exempt from the public channel-membership gate.
    if is_owner(user_id):
        return True
    try:
        member = await bot.get_chat_member(CHANNEL_ID, user_id)
        return member.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED)
    except TelegramError as exc:
        LOG.warning("Could not verify channel membership for %s in %s: %s", user_id, CHANNEL_ID, exc)
        return False

async def channel_join_prompt(message) -> None:
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("『𓆩 ورود به کانال 𓆪』", url=CHANNEL_JOIN_URL)]])
    await message.reply_text("برای استفاده از دستورات مدیریتی ربات، ابتدا باید عضو کانال رسمی PULSE شوی.", reply_markup=keyboard)

async def require_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if not await is_group_admin(update, context):
        return False
    chat, user, message = update.effective_chat, update.effective_user, update.effective_message
    if not chat or not user or not await is_group_installed(chat.id):
        return False
    if not await is_channel_member(user.id, context.bot):
        if message:
            await channel_join_prompt(message)
        return False
    feature = command_bot_feature(update)
    if feature and not await bot_feature_allowed(chat.id, user.id, feature, context.bot):
        if message:
            await message.reply_text("برای استفاده از این بخش، مالک گروه باید دسترسی مربوط به آن را در «دسترسی‌های ربات» برایت روشن کند.")
        return False
    return True

def panel_actor(update: Update) -> str:
    user = update.effective_user
    if not user:
        return "درخواست توسط: کاربر"
    name = html.escape(user.full_name or "کاربر")
    return f'درخواست توسط: <a href="tg://user?id={user.id}">{name}</a>'
def panel_header(title: str, update: Update, hint: str = "") -> str:
    result = f"<b>{html.escape(title)}</b>\n{panel_actor(update)}"
    return result + (f"\n\n{html.escape(hint)}" if hint else "")
def panel_footer(rows: list[list[InlineKeyboardButton]], back: str | None = "panel:home") -> InlineKeyboardMarkup:
    nav = []
    if back:
        nav.append(InlineKeyboardButton(fancy_button_label("بازگشت"), callback_data=back))
    nav.append(InlineKeyboardButton(fancy_button_label("بستن"), callback_data="panel:close"))
    rows.append(nav)
    return InlineKeyboardMarkup(rows)
MAIN_PANEL_ITEMS = [
    ("لیست ها", "panel:lists_1"),
    ("پنل لینک", "panel:links"),
    ("تنظیمات", "panel:settings"),
    ("راهنما", "panel:help"),
    ("پشتیبانی", "panel:support"),
    ("تایید و بستن", "panel:close"),
]
LIST_PAGE_1 = [
    ("لیست بن", "banned"),
    ("لیست سکوت", "muted"),
    ("لیست اخطار", "warnings"),
    ("لیست تبچی", "tabchi"),
]
LIST_PAGE_2 = []

def _button_rows(items, width=2):
    rows = []
    for i in range(0, len(items), width):
        rows.append([InlineKeyboardButton(fancy_button_label(label), callback_data=callback)
                     for label, callback in items[i:i + width]])
    return rows

def main_keyboard(owner: bool = False) -> InlineKeyboardMarkup:
    # The owner console remains available only through the owner command.
    return InlineKeyboardMarkup(_button_rows(MAIN_PANEL_ITEMS, 1))

def list_page_keyboard(page: int = 1) -> InlineKeyboardMarkup:
    rows = _button_rows([(label, f"list:{key}") for label, key in LIST_PAGE_1], 2)
    rows.append([InlineKeyboardButton(fancy_button_label("بازگشت به پنل"), callback_data="panel:home")])
    return InlineKeyboardMarkup(rows)

SETTINGS_ITEMS = [
    ("قفل ها", "panel:locks"),
    ("قفل هوشمند", "panel:group_locks"),
    ("تنظیمات پیشرفته", "panel:advanced_settings"),
    ("تایید و برگشت", "panel:home"),
]
def anti_betrayal_keyboard(s: dict) -> InlineKeyboardMarkup:
    enabled = int(s.get("anti_betrayal_enabled", 0) or 0)
    mode = str(s.get("anti_betrayal_mode", "smart") or "smart")
    minutes = max(1, min(60, int(s.get("anti_betrayal_minutes", 2) or 2)))
    sensitivity = max(1, min(50, int(s.get("anti_betrayal_sensitivity", 8) or 8)))
    mode_label = "هوشمند" if mode == "smart" else "مطلق"
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(fancy_button_label(f"{toggle(enabled)} حالت ضد خیانت"), callback_data="anti_betrayal:toggle")],
        [InlineKeyboardButton(fancy_button_label(f"وضعیت ضد خیانت: {mode_label}"), callback_data="anti_betrayal:mode")],
        [InlineKeyboardButton(fancy_button_label(f"زمان ضد خیانت: {persian_digits(minutes)} دقیقه"), callback_data="anti_betrayal:minutes:0")],
        [InlineKeyboardButton(fancy_button_label("≪≪"), callback_data="anti_betrayal:minutes:-5"),
         InlineKeyboardButton(fancy_button_label("≪"), callback_data="anti_betrayal:minutes:-1"),
         InlineKeyboardButton(fancy_button_label("≫"), callback_data="anti_betrayal:minutes:1"),
         InlineKeyboardButton(fancy_button_label("≫≫"), callback_data="anti_betrayal:minutes:5")],
        [InlineKeyboardButton(fancy_button_label(f"حساسیت ضد خیانت: {persian_digits(sensitivity)}"), callback_data="anti_betrayal:sensitivity:0")],
        [InlineKeyboardButton(fancy_button_label("≪≪"), callback_data="anti_betrayal:sensitivity:-5"),
         InlineKeyboardButton(fancy_button_label("≪"), callback_data="anti_betrayal:sensitivity:-1"),
         InlineKeyboardButton(fancy_button_label("≫"), callback_data="anti_betrayal:sensitivity:1"),
         InlineKeyboardButton(fancy_button_label("≫≫"), callback_data="anti_betrayal:sensitivity:5")],
        [InlineKeyboardButton(fancy_button_label("◀ برگشت"), callback_data="panel:home")],
    ])

HACKER_LOCK_ACTIONS = (
    ("mute", 4, "حالت سکوت"),
    ("delete", 1, "حالت حذف"),
    ("ban", 2, "حالت مسدود"),
    ("warn", 3, "حالت اخطار"),
    ("off", 0, "حالت غیرفعال"),
)

def hacker_lock_keyboard(s: dict) -> InlineKeyboardMarkup:
    selected = int(s.get("hacker_lock_action", 0) or 0)
    enabled = int(s.get("hacker_lock_enabled", 0) or 0)
    rows = [[InlineKeyboardButton(fancy_button_label(f"{toggle(enabled)} قفل هکر"), callback_data="hackerlock:toggle")]]
    for key, action, label in HACKER_LOCK_ACTIONS:
        mark = "★" if selected == action else "☆"
        rows.append([InlineKeyboardButton(fancy_button_label(f"{mark} {label}"), callback_data=f"hackerlock:mode:{key}")])
    rows.append([InlineKeyboardButton(fancy_button_label("بازگشت به قفل هوشمند"), callback_data="panel:group_locks")])
    return InlineKeyboardMarkup(rows)

SPAM_ACTIONS = (
    ("delete", 1, "حالت حذف"),
    ("mute", 4, "حالت سکوت"),
    ("warn", 3, "حالت اخطار"),
    ("ban", 2, "حالت مسدود"),
    ("off", 0, "حالت غیرفعال"),
)

def spam_action_keyboard(s: dict) -> InlineKeyboardMarkup:
    selected = int(s.get("anti_spam_action", 1) or 0)
    enabled = int(s.get("anti_spam", 1) or 0)
    rows = [[InlineKeyboardButton(fancy_button_label(f"{toggle(enabled)} اسپم هوشمند"), callback_data="toggle:anti_spam:group_locks")]]
    for key, action, label in SPAM_ACTIONS:
        mark = "★" if selected == action else "☆"
        rows.append([InlineKeyboardButton(fancy_button_label(f"{mark} {label}"), callback_data=f"spam:mode:{key}")])
    rows.append([InlineKeyboardButton(fancy_button_label("بازگشت به تنظیمات هوشمند"), callback_data="panel:group_locks")])
    return InlineKeyboardMarkup(rows)

def settings_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(fancy_button_label(label), callback_data=callback)]
        for label, callback in SETTINGS_ITEMS
    ])

def settings_submenu_keyboard(section: str = "advanced_settings", s: dict | None = None) -> InlineKeyboardMarkup:
    rows = []
    s = s or {}
    if section == "group_locks":
        rows.append([InlineKeyboardButton(fancy_button_label("قفل هکر"), callback_data="hackerlock:open")])
        rows.append([InlineKeyboardButton("『𓆩اسپم هوشمند 𓆪』", callback_data="spam:open")])
        rows.append([InlineKeyboardButton(fancy_button_label(f"{toggle(int(s.get('anti_flood', 1)))} سیل هوشمند"), callback_data="toggle:anti_flood:group_locks")])
    if section == "advanced_settings":
        rows.append([InlineKeyboardButton(fancy_button_label("تنظیم محتوا پیشرفته"), callback_data="panel:force_join_settings")])
        rows.append([InlineKeyboardButton(fancy_button_label("صفحه بعد"), callback_data="panel:advanced_settings_last")])
    rows.append([InlineKeyboardButton(fancy_button_label("تایید و برگشت"), callback_data="panel:settings")])
    return InlineKeyboardMarkup(rows)

def advanced_settings_page2_keyboard(s: dict) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(fancy_button_label(f"{toggle(int(s.get('bot_status_limited_enabled', 0)))} وضعیت ربات محدود"), callback_data="botstatus:toggle:limited")],
        [InlineKeyboardButton(fancy_button_label(f"{toggle(int(s.get('bot_status_blocked_enabled', 0)))} وضعیت ربات مسدود"), callback_data="botstatus:toggle:blocked")],
        [InlineKeyboardButton(fancy_button_label(f"{toggle(int(s.get('forward_channel_enabled', 0)))} وضعیت فوروارد کانال"), callback_data="forwardstatus:toggle:channel")],
        [InlineKeyboardButton(fancy_button_label(f"{toggle(int(s.get('forward_user_enabled', 0)))} وضعیت فوروارد کاربر"), callback_data="forwardstatus:toggle:user")],
        [InlineKeyboardButton(fancy_button_label(f"{toggle(int(s.get('forward_all_enabled', 0)))} وضعیت فوروارد کلی"), callback_data="forwardstatus:toggle:all")],
        [InlineKeyboardButton(fancy_button_label("صفحه قبل"), callback_data="panel:advanced_settings")],
        [InlineKeyboardButton(fancy_button_label("تایید و برگشت"), callback_data="panel:settings")],
    ])

def toggle(v: int) -> str:
    """Show enabled settings with a filled star and disabled settings with an empty star."""
    return "★" if v else "☆"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    chat = update.effective_chat
    if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        if not await is_group_installed(chat.id):
            return
        ensure_group(chat.id, chat.title or "")
        await update.effective_message.reply_text("PULSE فعال است. برای بازکردن پنل، «پنل» را بفرست.")
        return
    if context.args and context.args[0].startswith("group_link_"):
        try:
            group_id = int(context.args[0].removeprefix("group_link_"))
            group = await context.bot.get_chat(group_id)
            if not await is_group_installed(group_id):
                await update.effective_message.reply_text("نصب ربات در این گروه فعال نیست.")
                return
            member = await context.bot.get_chat_member(group_id, user.id)
            if member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") and not is_owner(user.id):
                await update.effective_message.reply_text("فقط مدیران همان گروه می‌توانند لینک آن را در پیوی دریافت کنند.")
                return
            if not await is_channel_member(user.id, context.bot):
                await update.effective_message.reply_text("ابتدا باید عضو کانال رسمی PULSE شوی.")
                return
            if not await bot_feature_allowed(group_id, user.id, "links", context.bot):
                await update.effective_message.reply_text("دسترسی لینک برای شما فعال نشده است.")
                return
            if not await _require_bot_invite_right(group_id, context.bot):
                await update.effective_message.reply_text("ربات باید در گروه مدیر و دارای دسترسی دعوت از طریق لینک باشد.")
                return
            invite_link = await _get_group_invite_url(group, context.bot)
            await update.effective_message.reply_text(
                "<b>لینک دعوت گروه</b>\n\n<code>" + html.escape(invite_link) + "</code>",
                parse_mode="HTML",
                disable_web_page_preview=True,
                reply_markup=_group_link_result_keyboard(invite_link),
            )
        except (ValueError, TelegramError) as exc:
            LOG.warning("Private group-link delivery failed for user %s: %s", user.id if user else None, exc)
            await update.effective_message.reply_text("دریافت لینک گروه در پیوی انجام نشد؛ دسترسی ربات و وضعیت گروه را بررسی کن.")
        return
    await update.effective_message.reply_text(panel_header("مرکز مدیریت PULSE", update, "بخش موردنظر را انتخاب کن."), reply_markup=main_keyboard(bool(user and is_owner(user.id))), parse_mode="HTML")

HELP_PAGES = [
    ("شروع و راه‌اندازی", "ربات را به گروه اضافه کن و از بخش مدیران تلگرام، آن را مدیر کن. برای حذف پیام‌ها و محدودکردن اعضا، مجوزهای مربوط را فعال کن.\n\nبعد از نصب، در گروه «پنل» را بفرست و بخش موردنظرت را با دکمه‌ها باز کن. همه دستورهای قابل استفاده برای اعضا به‌صورت عبارت فارسی هستند."),
    ("مدیریت اعضا | سکوت", "برای سکوت عضو، روی پیام او پاسخ بده و دستور را بفرست؛ یا شناسه عددی / یوزرنیم ثبت‌شده را وارد کن.\n\nدستورها:\n• سکوت ۱۰ — سکوت برای ۱۰ دقیقه\n• سکوت ۲ ساعت — سکوت برای ۲ ساعت\n• سکوت ۱ تا ۱۰ ساعت — سکوت ساعتی\n• رفع سکوت — با ریپلای یا شناسه عضو\n• لیست سکوت — نمایش افراد سکوت‌شده و مدت باقی‌مانده\n• پاکسازی لیست سکوت — رفع سکوت همه افراد ثبت‌شده در فهرست\n\nنام هر عضو به پروفایل تلگرامش پیوند دارد. فهرست شامل محدودیت‌هایی است که ربات ثبت کرده یا از اعضای شناخته‌شده گروه توانسته تشخیص دهد."),
    ("مدیریت اعضا | بن و اخراج", "دستورها:\n• بن — مسدودکردن دائمی عضو (با ریپلای یا شناسه)\n• مسدود — همان دستور بن\n• سیک — اخراج عضو بدون نگه‌داشتن مسدودی\n• اخراج — همان دستور سیک\n• رفع مسدودی — با شناسه یا یوزرنیم ثبت‌شده\n• لیست بن — نمایش افراد بن‌شده و وضعیت ثبت‌شده\n• پاکسازی لیست بن — رفع بن همه افراد ثبت‌شده در فهرست\n\nدر فهرست، نام عضو قابل انتخاب است و در صورت نبود یوزرنیم، نام و شناسه تلگرام نمایش داده می‌شود. سوابق قبلی فقط تا جایی قابل بازیابی‌اند که تلگرام و اطلاعات اعضای شناخته‌شده گروه اجازه بدهند."),
    ("مدیریت اعضا | اخطار", "دستورها:\n• اخطار — ثبت یک اخطار برای عضو (با ریپلای یا شناسه)\n• لیست اخطار — نمایش افراد و تعداد اخطارها\n• پاکسازی لیست اخطار — صفرکردن اخطارهای ثبت‌شده گروه\n• حذف اخطار — پاک‌کردن اخطارهای یک عضو\n• تعداد اخطار ۳ تا ۱۰ — تعیین حد اخطار\n• تعداد اخطار ۵ اخراج — با رسیدن به حد، عضو اخراج می‌شود\n• تعداد اخطار ۵ سکوت ۶۰ — با رسیدن به حد، عضو ۶۰ دقیقه سکوت می‌شود\n\nحالت پیش‌فرض، اخراج پس از ۳ اخطار است. حد مجاز از ۳ تا ۱۰ است. بعد از اجرای موفق اقدام نهایی، شمارش اخطارهای آن عضو از نو آغاز می‌شود."),
    ("مدیریت اعضا | شناسایی", "برای پرونده و بررسی عضو، روی پیام او پاسخ بده و «پرونده عضو» یا «بررسی عضو» را بفرست. همچنین «آمار اعضا» و «اعضای فعال» گزارش گروه را نمایش می‌دهند."),
    ("قفل لینک", "با فعال‌سازی قفل لینک، پیام‌های دارای لینک معمولی یا هایپرلینک حذف یا طبق اقدام انتخاب‌شده مدیریت می‌شوند.\n\nنمونه مشابه: https://t.me/go\n\nدستورها:\n• قفل لینک — فعال‌سازی قفل با حالت پیش‌فرض حذف پیام\n• بازکردن لینک (یا باز کردن لینک) — غیرفعال‌سازی قفل\n\nتنظیم نوع برخورد: از مسیر تنظیمات ← قفل‌ها، روی قفل لینک بزن و یکی از حالت‌های حذف پیام، مسدودکردن، اخطار یا سکوت را انتخاب کن. این انتخاب برای پیام‌های دارای لینک اجرا می‌شود.\n\nسطح دسترسی: مدیران مجاز.\nموقعیت در فهرست: تنظیمات ← قفل چندوضعیتی ← صفحه اول.\nامتیاز دستور: ⭐️⭐️⭐️⭐️⭐️."),
    ("قفل یوزرنیم", "قفل یوزرنیم برای حذف پیام‌های حاوی تگ و منشن کانال یا کاربر مانند @username است.\n\nدستورها:\n• قفل یوزرنیم — فعال‌کردن قفل و حذف پیام‌های دارای یوزرنیم/منشن\n• باز کردن یوزرنیم (یا بازکردن یوزرنیم) — غیرفعال‌کردن این قفل\n\nسطح دسترسی: مدیران مجاز.\nموقعیت در فهرست: تنظیمات ← قفل‌ها ← صفحه اول.\nامتیاز دستور: ⭐️⭐️⭐️."),
    ("قفل گیف", "┈┅┅━┃اطلاعات مهم┃━┅┅┈\n\n💡 توضیحات ├با فعال سازی قفل گیف تمامی پیام ها حاوی گیف ، حذف خواهند شد.\n\n📝 نمونه مشابه ├تصاویر با فرمت gif و انیمیشن‌های گیف تلگرام\n\n🧑‍💻 سطح دسترسی ├مدیران مجاز\n\n┈┅┅━┃دستورات┃━┅┅┈\n\n🔓 فعال سازی دستور :\n\n⅏ قفل گیف\n\n🔓 غیرفعال سازی دستور :\n\n⅏ بازکردن گیف\n\n┈┅┅━┃دانستنی┃━┅┅┈\n\n📌موقعیت در فهرست ◄ تنظیمات › قفل چند وضعیت › صفحه سوم\n\n🏅امتیاز دستور ◄ ⭐️⭐️⭐️⭐️"),
    ("قفل استیکر", "┈┅┅━┃اطلاعات مهم┃━┅┅┈\n\n💡 توضیحات ├با فعال سازی قفل استیکر تمامی پیام های حاوی استیکر ثابت یا متحرک، مطابق حالت انتخاب شده در تنظیمات قفل‌ها مدیریت می‌شوند.\n\n📝 نمونه مشابه ├استیکرهای ثابت با فرمت webp و استیکرهای متحرک با فرمت tgs\n\n👨‍💼 سطح دسترسی ├مدیران مجاز\n\n┈┅┅━┃دستورات┃━┅┅┈\n\n🔐 فعال سازی دستور :\n\n⅏ قفل استیکر\n\n🔓 غیرفعال سازی دستور :\n\n⅏ بازکردن استیکر\n\n┈┅┅━┃دانستنی┃━┅┅┈\n\n📌موقعیت در فهرست ◄ تنظیمات › قفل چند وضعیت › صفحه پنجم\n\n🏅امتیاز دستور ◄ ⭐️⭐️⭐️⭐️"),
    ("قفل عکس", "┈┅┅━┃اطلاعات مهم┃━┅┅┈\n\n💡 توضیحات ├با فعال سازی قفل عکس تمامی پیام ها حاوی عکس ، حذف خواهند شد.\n\n📝 نمونه مشابه ├تمامی فرمت های عکس مثل jpg یا png و..\n\n🧑‍💻 سطح دسترسی ├مدیران مجاز\n\n┈┅┅━┃دستورات┃━┅┅┈\n\n🔓 فعال سازی دستور :\n\n⅏ قفل عکس\n\n🔓 غیرفعال سازی دستور :\n\n⅏ بازکردن عکس\n\n┈┅┅━┃دانستنی┃━┅┅┈\n\n🗺موقعیت در فهرست ◄ تنظیمات › قفل چند وضعیت › صفحه سوم\n\n🥇امتیاز دستور ◄ ⭐️⭐️⭐️⭐️"),
    ("خوشامدگویی و فیلتر", "مدیریت خوشامدگویی اعضای تازه‌وارد:\n• خوشامدگویی فعال — روشن‌کردن پیام ورود\n• خوشامدگویی غیرفعال — خاموش‌کردن پیام ورود\n• تنظیم خوشامدگویی متن شما — ذخیره پیام متنی؛ برای چند متن تصادفی، هر متن را در یک خط جداگانه بنویس یا با || جدا کن.\n• تنظیم خوشامدگویی با ریپلای به رسانه و نوشتن کپشن — ذخیره رسانه و کپشن آن\n• حذف خوشامدگویی — پاک‌کردن متن و رسانه ذخیره‌شده\n\nمتغیرها: {groupname} نام گروه، {firstname} نام، {lastname} نام خانوادگی، {username} یوزرنیم، {grouprules} توضیحات/قوانین گروه، {grouplink} لینک گروه، {userid} شناسه عضو و {time} زمان.\nموقعیت در فهرست: مدیریت ← صفحه آخر؛ موقعیت در پاکسازی: صفحه دوم.\n\nساخت پاسخ خودکار:\nفیلتر کلمه | پاسخ\nمثال: فیلتر سلام | سلام، خوش اومدی!\nبرای دیدن فیلترها «فیلترها» و برای حذف «حذف فیلتر کلمه» را بفرست."),
    ("امنیت و تحلیل", "در پنل امنیت دو قابلیت «اسپم هوشمند» و «سیل هوشمند» قرار دارد. هرکدام جداگانه روشن یا خاموش می‌شود. اسپم هوشمند برای تشخیص پیام‌های مشکوک باید چندلایه توسعه داده شود و متن، استیکر، گیف و رسانه را بررسی کند."),
    ("وضعیت ربات", "┈┅┅━┃وضعیت ربات┃━┅┅┈\n\n👨‍💼 سطح دسترسی ├مدیران مجاز\n\n💡 توضیحات ├با فعال‌سازی وضعیت ربات محدود، ربات‌های تلگرامی با پسوند bot در گروه محدود می‌شوند و امکان ارسال پیام نخواهند داشت.\n\n🔓 فعال‌سازی دستور:\n⅏ وضعیت ربات محدود\n\n💡 توضیحات ├با فعال‌سازی وضعیت ربات مسدود، ربات‌های تلگرامی با پسوند bot از گروه اخراج می‌شوند. این حالت پیش‌فرض است.\n\n🔓 فعال‌سازی دستور (پیش‌فرض):\n⅏ وضعیت ربات مسدود\n\n📌موقعیت در فهرست ◄ تنظیمات › تنظیمات پیشرفته › صفحه دوم\n\n🏅امتیاز دستور ◄ ⭐️⭐️"),
    ("وضعیت فوروارد", "┈┅┅━┃وضعیت فوروارد┃━┅┅┈\n\n👨‍💼 سطح دسترسی ├مدیران مجاز\n\n💡 توضیحات ├با فعال‌سازی وضعیت فوروارد کانال، پیام‌های فورواردی از کانال حذف می‌شوند.\n\n🔓 فعال‌سازی دستور:\n⅏ وضعیت فوروارد کانال\n\n💡 توضیحات ├با فعال‌سازی وضعیت فوروارد کاربر، پیام‌های فورواردی از کاربر حذف می‌شوند.\n\n🔓 فعال‌سازی دستور:\n⅏ وضعیت فوروارد کاربر\n\n💡 توضیحات ├با فعال‌سازی وضعیت فوروارد کلی، تمامی فورواردها حذف می‌شوند. این حالت پیش‌فرض است.\n\n🔓 فعال‌سازی دستور (پیش‌فرض):\n⅏ وضعیت فوروارد کلی\n\n📌موقعیت در فهرست ◄ تنظیمات › تنظیمات پیشرفته › صفحه دوم\n\n🏅امتیاز دستور ◄ ⭐️⭐️⭐️⭐️⭐️"),
    ("عضویت اجباری | محتوای جداگانه", "┈┅┅━┃اطلاعات مهم┃━┅┅┈\n\n💡 توضیحات ├با فعال‌سازی عضویت اجباری، اعضا برای ارسال محتوای انتخاب‌شده باید در کانال مشخص‌شده عضو باشند. با فعال‌سازی عضویت اجباری چت، تا پیش از عضویت در کانال امکان ارسال پیام در گروه ندارند.\n\n📝 لیست محتوا ├چت، لینک، فوروارد، عکس، فیلم، گیف، موزیک و فایل\n\n👨‍💼 سطح دسترسی ├مدیران مجاز\n\n┈┅┅━┃دستورات┃━┅┅┈\n\n🔐 فعال‌سازی با یوزرنیم یا لینک عمومی کانال:\n⅏ عضویت اجباری عکس @ChannelUsername\n⅏ عضویت اجباری کانال https://t.me/ChannelUsername\n⅏ عضویت عکس @ChannelUsername\n\n🔐 فعال‌سازی با شناسه عددی کانال:\n⅏ عضویت اجباری عکس -1001234567890\n⅏ عضویت اجباری چت -1001234567890\n\n🔓 غیرفعال‌سازی یک نوع محتوا:\n⅏ عضویت اجباری غیرفعال عکس @ChannelUsername\n⅏ عضویت اجباری غیرفعال عکس -1001234567890\n\n🔓 غیرفعال‌سازی همه تنظیم‌های همان کانال:\n⅏ عضویت اجباری غیرفعال @ChannelUsername\n⅏ عضویت اجباری غیرفعال -1001234567890\n\n📌موقعیت در فهرست ◄ تنظیمات › تنظیمات پیشرفته › تنظیم محتوا پیشرفته\n\n🏅امتیاز دستور ◄ ⭐️⭐️⭐️")
]
def help_keyboard(page: int) -> InlineKeyboardMarkup:
    row = []
    if page > 0:
        row.append(InlineKeyboardButton(fancy_button_label("قبلی"), callback_data=f"help:{page - 1}"))
    if page < len(HELP_PAGES) - 1:
        row.append(InlineKeyboardButton(fancy_button_label("بعدی"), callback_data=f"help:{page + 1}"))
    rows = [row] if row else []
    rows.append([InlineKeyboardButton(fancy_button_label("بستن"), callback_data="help:close")])
    return InlineKeyboardMarkup(rows)
def help_page_text(page: int, user) -> str:
    title, body = HELP_PAGES[page]
    name = html.escape(user.full_name if user else "کاربر")
    uid = user.id if user else 0
    return (f"<b>راهنمای PULSE | صفحه {page + 1} از {len(HELP_PAGES)} — {html.escape(title)}</b>\n"
            f"درخواست توسط: <a href=\"tg://user?id={uid}\">{name}</a>\n\n{html.escape(body)}")
async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) and not await require_admin(update, context):
        return
    await update.effective_message.reply_text(help_page_text(0, update.effective_user), reply_markup=help_keyboard(0), parse_mode="HTML", disable_web_page_preview=True)

async def install_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, user, message = update.effective_chat, update.effective_user, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    if not user or not is_owner(user.id):
        return

    # Installation is an owner-only action. Do not apply the channel join gate
    # to the owner; only confirm that the bot can administer this group.
    try:
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
    except TelegramError as exc:
        LOG.warning("Could not verify bot admin status in group %s: %s", chat.id, exc)
        await message.reply_text("دسترسی ربات در این گروه بررسی نشد؛ ربات را به گروه اضافه کن و مدیرش کن.")
        return
    if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator"):
        await message.reply_text("برای نصب، ابتدا ربات را در همین گروه مدیر کن.")
        return

    # Channel admin status is required for reliable membership checks of users.
    # It must not prevent the owner from opening the installation flow.
    try:
        channel_bot_member = await context.bot.get_chat_member(CHANNEL_ID, context.bot.id)
        if channel_bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator"):
            LOG.warning("Bot is not an administrator in required channel %s", CHANNEL_ID)
    except TelegramError as exc:
        LOG.warning("Could not verify bot admin status in channel %s: %s", CHANNEL_ID, exc)

    ensure_group(chat.id, chat.title or "")
    rows = [
        [InlineKeyboardButton(fancy_button_label("اشتراک سه‌ماهه"), callback_data="install:plan:3")],
        [InlineKeyboardButton(fancy_button_label("اشتراک شش‌ماهه"), callback_data="install:plan:6")],
        [InlineKeyboardButton(fancy_button_label("اشتراک یک‌ساله"), callback_data="install:plan:12")],
    ]
    await message.reply_text(panel_header("نصب و فعال‌سازی PULSE", update, "مدت اشتراک این گروه را انتخاب کن."), reply_markup=InlineKeyboardMarkup(rows), parse_mode="HTML")

async def chat_ai_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or not user or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    if not await is_group_installed(chat.id):
        return
    prompt = " ".join(getattr(context, "args", []) or []).strip()
    if not prompt and msg.reply_to_message and msg.reply_to_message.from_user:
        if msg.reply_to_message.from_user.id == context.bot.id:
            prompt = (msg.text or msg.caption or "").strip()
    if not prompt:
        await msg.reply_text("برای پرسیدن سؤال، بنویس: هوش مصنوعی سؤال شما")
        return
    await _send_chat_ai_answer(msg, chat.id, user.id, prompt)


async def _send_chat_ai_answer(message, chat_id: int, user_id: int, prompt: str) -> None:
    if not chat_ai_configured():
        await message.reply_text("دستیار هوشمند هنوز توسط مدیر ربات پیکربندی و فعال نشده است.")
        return
    try:
        answer = await ask_chat_ai(chat_id, user_id, prompt)
    except Exception as exc:
        LOG.warning("Conversational AI request failed in chat=%s: %s", chat_id, exc)
        await message.reply_text("فعلاً پاسخ‌گویی هوشمند در دسترس نیست؛ کمی بعد دوباره امتحان کن.")
        return
    await message.reply_text(answer[:4000])


async def chat_ai_mention_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or not user or user.is_bot:
        return
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not await is_group_installed(chat.id):
        return
    addressed = bool(
        msg.reply_to_message
        and msg.reply_to_message.from_user
        and msg.reply_to_message.from_user.id == context.bot.id
    )
    text_value = msg.text or msg.caption or ""
    bot_username = (getattr(context.bot, "username", None) or "").strip()
    if bot_username and re.search(r"(?i)(?<![\w])@" + re.escape(bot_username) + r"(?![\w])", text_value):
        addressed = True
        text_value = re.sub(r"(?i)(?<![\w])@" + re.escape(bot_username) + r"(?![\w])", "", text_value).strip()
    if not addressed:
        return
    if not text_value and msg.reply_to_message:
        text_value = (msg.reply_to_message.text or msg.reply_to_message.caption or "").strip()
    if text_value:
        await _send_chat_ai_answer(msg, chat.id, user.id, text_value)


async def bot_keyword_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, chat = update.effective_message, update.effective_chat
    if not msg or not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    if normalize_text_command(msg.text or "") != "ربات" or not await is_group_installed(chat.id):
        return
    s = settings(chat.id)
    nickname = (s.get("bot_nickname") or "").strip()
    await msg.reply_text(nickname if nickname else "جانم؟ ربات فعاله!")

async def nickname_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat, message = update.effective_chat, update.effective_message
    if not chat or not message:
        return
    value = " ".join(context.args).strip()
    if not value:
        current = settings(chat.id).get("bot_nickname") or "تنظیم نشده"
        await message.reply_text(f"لقب فعلی ربات: {current}\nبرای تغییر: لقب ربات متن دلخواه")
        return
    if value.casefold() in ("حذف", "پاک", "خاموش", "off"):
        value = ""
    with db() as c:
        c.execute("UPDATE group_settings SET bot_nickname=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (value[:100], chat.id))
        c.commit()
    await message.reply_text("لقب ربات پاک شد." if not value else f"لقب ربات ثبت شد: {value[:100]}")

async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) and not await require_admin(update, context):
        return
    await update.effective_message.reply_text("PULSE BOT 2: اتصال برقرار است.")

async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, chat, actor = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or not actor:
        return
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await msg.reply_text(f"شناسه عددی شما: <code>{actor.id}</code>", parse_mode="HTML")
        return

    target = msg.reply_to_message.from_user if msg.reply_to_message and msg.reply_to_message.from_user else None
    if not target:
        for entity in (msg.entities or []):
            if entity.type == MessageEntity.TEXT_MENTION and entity.user:
                target = entity.user
                break
    if not target and context.args:
        raw = context.args[0].strip()
        if raw.isdigit():
            try:
                target = await context.bot.get_chat(int(raw))
            except TelegramError:
                target = None
        elif raw.startswith("@"):
            with db() as c:
                row = c.execute(
                    "SELECT user_id FROM seen_members WHERE chat_id=? AND lower(username)=?",
                    (chat.id, raw[1:].lower())
                ).fetchone()
            if row:
                try:
                    target = await context.bot.get_chat(int(row["user_id"]))
                except TelegramError:
                    target = None
    if not target:
        target = actor
    current_member = None
    try:
        current_member = await context.bot.get_chat_member(chat.id, target.id)
        target = current_member.user
    except TelegramError:
        if target.id != actor.id:
            await msg.reply_text("اطلاعات این کاربر در گروه پیدا نشد. روی پیام خودش ریپلای کن و «آیدی» را بفرست.")
            return

    today = stats_today().isoformat()
    with db() as c:
        today_row = c.execute(
            "SELECT COALESCE(SUM(messages),0) FROM daily_user_activity WHERE chat_id=? AND user_id=? AND activity_date=?",
            (chat.id, target.id, today)
        ).fetchone()
        total_row = c.execute(
            "SELECT COALESCE(SUM(messages),0) FROM daily_user_activity WHERE chat_id=? AND user_id=?",
            (chat.id, target.id)
        ).fetchone()
        rank_rows = c.execute(
            "SELECT user_id,SUM(messages) AS total FROM daily_user_activity WHERE chat_id=? GROUP BY user_id ORDER BY total DESC,user_id",
            (chat.id,)
        ).fetchall()
        added_row = c.execute(
            "SELECT COUNT(*) FROM invited_members WHERE chat_id=? AND inviter_id=?",
            (chat.id, target.id)
        ).fetchone()
    rank = next((i for i, row in enumerate(rank_rows, 1) if row["user_id"] == target.id), None)
    status_map = {
        "creator": "مالک گروه",
        ChatMemberStatus.ADMINISTRATOR: "مدیر",
        ChatMemberStatus.MEMBER: "فرد عادی",
        ChatMemberStatus.RESTRICTED: "محدودشده",
        ChatMemberStatus.LEFT: "خارج‌شده",
        ChatMemberStatus.BANNED: "مسدودشده",
    }
    role = status_map.get(current_member.status, "نامشخص") if current_member else "نامشخص"
    custom_title = (getattr(current_member, "custom_title", None) or "---") if current_member else "---"

    name = html.escape(target.full_name or "کاربر")
    body = (
        f"🔸نام کاربر : <a href=\"tg://user?id={target.id}\">{name}</a>\n"
        f"🔸مقام : {html.escape(role)} ✈️\n"
        f"🔸ایدی عددی : <code>{target.id}</code>\n"
        f"🔸لقب کاربر : {html.escape(custom_title)}\n"
        f"🔹شناسه گروه : <code>{chat.id}</code>\n\n"
        f"─┅━ آمار کاربر ━┅─\n\n"
        f"📄پیام های امروز : {today_row[0]} عدد\n"
        f"✏️پیام های کل : {total_row[0]} عدد\n"
        f"🔹ادد کل : {added_row[0]} نفر\n"
        f"🥇رتبه کاربر : {rank if rank is not None else 'ثبت نشده'}"
    )
    # Try both Bot API photo sources. Log failures instead of silently hiding them.
    photo_file_id = None
    try:
        photos = await context.bot.get_user_profile_photos(target.id, limit=1)
        if photos.total_count and photos.photos and photos.photos[0]:
            photo_file_id = photos.photos[0][-1].file_id
        else:
            LOG.info("No profile photos returned for user_id=%s in chat_id=%s", target.id, chat.id)
    except TelegramError as exc:
        LOG.warning("get_user_profile_photos failed for user_id=%s: %s", target.id, exc)

    # getChat may expose a chat photo even when the profile-photo list is empty.
    if not photo_file_id:
        try:
            target_chat = await context.bot.get_chat(target.id)
            chat_photo = getattr(target_chat, "photo", None)
            if chat_photo:
                photo_file_id = chat_photo.big_file_id
        except TelegramError as exc:
            LOG.warning("get_chat photo fallback failed for user_id=%s: %s", target.id, exc)

    if photo_file_id:
        try:
            await msg.reply_photo(
                photo=photo_file_id,
                caption=body,
                parse_mode="HTML",
            )
            return
        except TelegramError as exc:
            LOG.warning("reply_photo failed for user_id=%s: %s", target.id, exc)

    await msg.reply_text(body, parse_mode="HTML", disable_web_page_preview=True)

async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        ensure_group(chat.id, chat.title or "")
        if not await require_admin(update, context): return
    await update.effective_message.reply_text(panel_header("پنل مدیریت PULSE", update, "بخش موردنظر را انتخاب کن."), reply_markup=main_keyboard(bool(update.effective_user and is_owner(update.effective_user.id))), parse_mode="HTML")
async def settings_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await require_admin(update, context): await show_panel(update, context, "settings")

async def link_lock_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Enable the link lock using its default delete-message action."""
    if not await require_admin(update, context):
        return
    chat = update.effective_chat
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    set_lock_action(chat.id, "link", 1)
    await update.effective_message.reply_text("قفل لینک فعال شد.")


async def link_lock_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Disable the link lock without changing other lock settings."""
    if not await require_admin(update, context):
        return
    chat = update.effective_chat
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    set_lock_action(chat.id, "link", 0)
    await update.effective_message.reply_text("قفل لینک غیرفعال شد.")


async def username_lock_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open the database-backed Persian content-lock panel at its first page."""
    if await require_admin(update, context):
        await show_panel(update, context, "locks")

async def username_lock_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat = update.effective_chat
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    try:
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
        if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") or not getattr(bot_member, "can_delete_messages", False):
            await update.effective_message.reply_text("برای فعال‌کردن قفل یوزرنیم، ربات باید مجوز حذف پیام‌ها داشته باشد.")
            return
    except TelegramError:
        await update.effective_message.reply_text("مجوز حذف پیام‌های ربات بررسی نشد؛ دسترسی ربات را بررسی کن.")
        return
    set_lock_action(chat.id, "username", 1)
    await update.effective_message.reply_text("قفل یوزرنیم فعال شد.")

async def username_lock_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat = update.effective_chat
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    set_lock_action(chat.id, "username", 0)
    await update.effective_message.reply_text("قفل یوزرنیم غیرفعال شد.")

async def enable_content_lock_command(
    update: Update, context: ContextTypes.DEFAULT_TYPE, key: str, label: str
) -> None:
    """Enable a media lock without overwriting its configured moderation action."""
    if not await require_admin(update, context):
        return
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return

    current_action = int(settings(chat.id).get(LOCK_ACTION_FIELDS[key], 0) or 0)
    selected_action = current_action or 1
    try:
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
    except TelegramError:
        await message.reply_text("دسترسی ربات بررسی نشد؛ دسترسی‌های مدیریتی ربات را بررسی کن.")
        return

    if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator"):
        await message.reply_text("برای فعال‌کردن این قفل، ربات باید مدیر گروه باشد.")
        return

    required = lock_action_required_permission(selected_action)
    if required and not getattr(bot_member, required[0], False):
        await message.reply_text(
            f"برای حالت انتخاب‌شدهٔ قفل {label}، ربات باید مجوز «{required[1]}» داشته باشد."
        )
        return

    # A never-configured lock defaults to delete; an existing panel selection
    # (delete/ban/warn/mute) is preserved.
    if current_action == 0:
        set_lock_action(chat.id, key, 1)
    await message.reply_text(f"قفل {label} فعال شد؛ حالت انتخاب‌شده حفظ شد.")


async def media_lock_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await enable_content_lock_command(update, context, "media", "رسانه")


async def media_lock_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    set_lock_action(chat.id, "media", 0)
    await message.reply_text("قفل رسانه باز شد.")


async def photo_lock_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await enable_content_lock_command(update, context, "photo", "عکس")


async def photo_lock_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    set_lock_action(chat.id, "photo", 0)
    await message.reply_text("قفل عکس غیرفعال شد.")


async def gif_lock_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await enable_content_lock_command(update, context, "gif", "گیف")


async def gif_lock_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    set_lock_action(chat.id, "gif", 0)
    await message.reply_text("قفل گیف غیرفعال شد.")


async def sticker_lock_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Enable sticker moderation with delete as its initial action."""
    if not await require_admin(update, context):
        return
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    current_action = int(settings(chat.id).get("lock_sticker_action", 0) or 0)
    selected_action = current_action or 1
    try:
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
    except TelegramError:
        await message.reply_text("دسترسی لازم ربات بررسی نشد؛ دسترسی ربات را بررسی کن.")
        return
    required = "can_delete_messages" if selected_action == 1 else "can_restrict_members"
    if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") or not getattr(bot_member, required, False):
        permission_label = "حذف پیام‌ها" if selected_action == 1 else "محدودکردن و اخراج اعضا"
        await message.reply_text(f"برای فعال‌کردن قفل استیکر با این حالت، ربات باید مجوز «{permission_label}» داشته باشد.")
        return
    if current_action == 0:
        set_lock_action(chat.id, "sticker", 1)
    await message.reply_text("قفل استیکر فعال شد؛ حالت انتخاب‌شده در تنظیمات حفظ شد.")


async def sticker_lock_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    set_lock_action(chat.id, "sticker", 0)
    await message.reply_text("قفل استیکر غیرفعال شد.")


def set_bot_status_mode(chat_id: int, mode: int) -> None:
    if mode not in (1, 2):
        return
    ensure_group(chat_id)
    with db() as c:
        c.execute(
            "UPDATE group_settings SET bot_status_mode=?,auto_kick_bots=?,bot_status_limited_enabled=?,bot_status_blocked_enabled=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?",
            (mode, int(mode == 2), int(mode == 1), int(mode == 2), chat_id),
        )
        c.commit()

async def bot_status_limited_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat = update.effective_chat
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    set_bot_status_mode(chat.id, 1)
    await update.effective_message.reply_text("وضعیت ربات محدود فعال شد.")

async def bot_status_blocked_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    chat = update.effective_chat
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    set_bot_status_mode(chat.id, 2)
    await update.effective_message.reply_text("وضعیت ربات مسدود فعال شد.")


def set_forward_status_mode(chat_id: int, mode: int) -> None:
    if mode not in (1, 2, 3):
        return
    ensure_group(chat_id)
    with db() as c:
        c.execute(
            "UPDATE group_settings SET forward_status_mode=?,forward_channel_enabled=?,forward_user_enabled=?,forward_all_enabled=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?",
            (mode, int(mode == 1), int(mode == 2), int(mode == 3), chat_id),
        )
        c.commit()


async def forward_status_command(update: Update, context: ContextTypes.DEFAULT_TYPE, mode: int) -> None:
    if not await require_admin(update, context):
        return
    chat = update.effective_chat
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    set_forward_status_mode(chat.id, mode)
    label = {1: "کانال", 2: "کاربر", 3: "کلی"}[mode]
    await update.effective_message.reply_text(f"وضعیت فوروارد {label} فعال شد.")


async def forward_status_channel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await forward_status_command(update, context, 1)


async def forward_status_user_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await forward_status_command(update, context, 2)


async def forward_status_all_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await forward_status_command(update, context, 3)

async def anti_betrayal_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    user = update.effective_user
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not user:
        return
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
    except TelegramError:
        return
    if member.status != "creator" and not is_owner(user.id):
        await update.effective_message.reply_text("فقط مالک گروه یا سودو می‌تواند پنل ضد خیانت را باز کند.")
        return
    await show_panel(update, context, "anti_betrayal")


async def anti_betrayal_notice(bot, chat_id: int) -> None:
    owner_mention = "مالک محترم"
    try:
        admins = await bot.get_chat_administrators(chat_id)
        creator = next((m.user for m in admins if getattr(m, "status", None) == "creator"), None)
        if creator:
            name = html.escape(creator.full_name or "مالک")
            owner_mention = f'<a href="tg://user?id={creator.id}">{name}</a>'
    except TelegramError:
        pass
    await bot.send_message(chat_id, f"{owner_mention}، کاربر خیانتکار درآمد.", parse_mode="HTML")


async def anti_betrayal_reminder(bot, chat_id: int) -> None:
    await asyncio.sleep(300)
    try:
        await anti_betrayal_notice(bot, chat_id)
    except TelegramError as exc:
        LOG.warning("Could not send anti-betrayal reminder in %s: %s", chat_id, exc)


async def anti_betrayal_member_update(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    event = getattr(update, "chat_member", None)
    if not event:
        return
    chat = event.chat
    if chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not await is_group_installed(chat.id):
        return
    config = settings(chat.id)
    if not int(config.get("anti_betrayal_enabled", 0) or 0):
        return
    actor = event.from_user
    target = event.new_chat_member.user
    if not actor or actor.is_bot or actor.id == target.id or is_owner(actor.id):
        return
    try:
        actor_member = await context.bot.get_chat_member(chat.id, actor.id)
    except TelegramError:
        return
    if actor_member.status != ChatMemberStatus.ADMINISTRATOR:
        return
    old_status = str(getattr(event.old_chat_member, "status", "")).lower()
    new_status = str(getattr(event.new_chat_member, "status", "")).lower()
    action = None
    if new_status in ("kicked", "banned"):
        action = "ban"
    elif new_status == "restricted" and not getattr(event.new_chat_member, "can_send_messages", True):
        action = "mute"
    if not action:
        return
    if config.get("anti_betrayal_mode", "smart") == "smart":
        if old_status in ("kicked", "banned", "restricted"):
            return
        with db() as c:
            tabchi = c.execute("SELECT 1 FROM tabchi_signals WHERE chat_id=? AND user_id=?", (chat.id, target.id)).fetchone()
        if tabchi:
            return
    now = time.time()
    window = max(1, min(60, int(config.get("anti_betrayal_minutes", 2) or 2))) * 60
    threshold = max(1, min(50, int(config.get("anti_betrayal_sensitivity", 8) or 8)))
    with db() as c:
        c.execute("DELETE FROM anti_betrayal_events WHERE chat_id=? AND occurred_at<?", (chat.id, now - window))
        c.execute("INSERT INTO anti_betrayal_events(chat_id,admin_id,target_id,action,occurred_at) VALUES(?,?,?,?,?)",
                  (chat.id, actor.id, target.id, action, now))
        count = c.execute("SELECT COUNT(*) FROM anti_betrayal_events WHERE chat_id=? AND admin_id=? AND occurred_at>=?",
                          (chat.id, actor.id, now - window)).fetchone()[0]
        c.commit()
    if count < threshold:
        return
    try:
        await context.bot.promote_chat_member(
            chat.id, actor.id, can_manage_chat=False, can_delete_messages=False,
            can_manage_video_chats=False, can_restrict_members=False,
            can_promote_members=False, can_change_info=False, can_invite_users=False,
            can_pin_messages=False, can_post_messages=False, can_edit_messages=False,
        )
    except TelegramError as exc:
        LOG.warning("Anti-betrayal could not demote admin %s in %s: %s", actor.id, chat.id, exc)
        return
    with db() as c:
        c.execute("DELETE FROM anti_betrayal_events WHERE chat_id=? AND admin_id=?", (chat.id, actor.id))
        c.commit()
    try:
        await anti_betrayal_notice(context.bot, chat.id)
        context.application.create_task(anti_betrayal_reminder(context.bot, chat.id))
    except TelegramError as exc:
        LOG.warning("Anti-betrayal notice failed in %s: %s", chat.id, exc)


async def security_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await require_admin(update, context): await show_panel(update, context, "security")

ADMIN_RIGHTS_FIELDS = (
    # Start with no Telegram admin rights selected. The owner grants only
    # the permissions explicitly enabled on the first screen.
    ("can_change_info", "تغییر اطلاعات گروه", False),
    ("can_restrict_members", "اخراج و محدودکردن", False),
    ("can_delete_messages", "حذف پیام‌ها", False),
    ("can_invite_users", "دعوت عضو جدید", False),
    ("can_pin_messages", "سنجاق پیام‌ها", False),
    ("can_manage_video_chats", "مدیریت ویس‌چت", False),
    ("can_promote_members", "افزودن مدیر", False),
    ("can_manage_topics", "مدیریت موضوع‌ها", False),
)
def bot_permission_keyboard(chat_id: int, target_id: int) -> InlineKeyboardMarkup:
    current = bot_permissions_for(chat_id, target_id)
    rows = [[InlineKeyboardButton(f"{toggle(int(current.get(key, False)))} {label}", callback_data=f"adminbotperm:toggle:{target_id}:{key}")]
            for key, label in BOT_PERMISSION_SECTIONS if key not in ("advanced_settings","security","members","stats","lists")]
    rows.append([InlineKeyboardButton("تأیید و بستن", callback_data=f"adminbotperm:close:{target_id}")])
    return InlineKeyboardMarkup(rows)

ADMIN_ACCESS_KEYS = (
    "locks", "mute", "warn", "ban", "panel_access", "group_locks",
    "unban", "pin", "modes", "tag", "cleanup", "report_dm",
    "filters", "configuration", "welcome", "links",
)

def admin_access_keyboard(chat_id: int, admin_ids: list[int]) -> InlineKeyboardMarkup:
    rows = []
    labels = dict(BOT_PERMISSION_SECTIONS)
    for key in ADMIN_ACCESS_KEYS:
        # A filled star means every current group admin has this permission.
        enabled = bool(admin_ids) and all(bot_permissions_for(chat_id, uid).get(key, False) for uid in admin_ids)
        label = labels.get(key, key)
        # Permission section labels already include "دسترسی"; show it only once.
        if label.startswith("دسترسی "):
            label = label[len("دسترسی "):]
        if key == "tag":
            label = "تگ"
        rows.append([InlineKeyboardButton(
            fancy_button_label(f"دسترسی {label} {toggle(int(enabled))}"),
            callback_data=f"adminaccess:toggle:{key}",
        )])
    rows.append([InlineKeyboardButton(fancy_button_label("بستن"), callback_data="adminaccess:close")])
    return InlineKeyboardMarkup(rows)

def special_duration_keyboard(target_id: int) -> InlineKeyboardMarkup:
    rows = [[InlineKeyboardButton(f"{h} ساعت", callback_data=f"special:set:{target_id}:{h}") for h in (2,3,4,5,6)],
            [InlineKeyboardButton(f"{h} ساعت", callback_data=f"special:set:{target_id}:{h}") for h in (7,8,9,10)]]
    rows.append([InlineKeyboardButton("لغو ویژه", callback_data=f"special:revoke:{target_id}")])
    return InlineKeyboardMarkup(rows)

def is_special_member(chat_id: int, user_id: int) -> bool:
    with db() as c:
        row = c.execute("SELECT expires_at FROM special_members WHERE chat_id=? AND user_id=?", (chat_id,user_id)).fetchone()
        if not row: return False
        try: active = datetime.fromisoformat(row["expires_at"]) > datetime.now(timezone.utc)
        except (TypeError,ValueError): active = False
        if not active:
            c.execute("DELETE FROM special_members WHERE chat_id=? AND user_id=?", (chat_id,user_id)); c.commit()
        return active

def admin_rights_keyboard(chat_id: int, target_id: int) -> InlineKeyboardMarkup:
    with db() as c:
        row = c.execute("SELECT rights_json FROM pending_admin_changes WHERE chat_id=? AND user_id=?", (chat_id, target_id)).fetchone()
    try: rights = json.loads(row["rights_json"]) if row else {}
    except (TypeError, ValueError): rights = {}
    rows = [[InlineKeyboardButton(f"{'☑' if rights.get(k, default) else '◻'} {label}", callback_data=f"adminrights:toggle:{target_id}:{k}")]
            for k, label, default in ADMIN_RIGHTS_FIELDS]
    rows += [[InlineKeyboardButton("تأیید و تغییرات", callback_data=f"adminrights:confirm:{target_id}")],
             [InlineKeyboardButton("انصراف", callback_data=f"adminrights:cancel:{target_id}")]]
    return InlineKeyboardMarkup(rows)


async def owner_group_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    chat, user = update.effective_chat, update.effective_user
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not user: return False
    try: member = await context.bot.get_chat_member(chat.id, user.id)
    except TelegramError: return False
    if member.status != "creator":
        if update.effective_message: await update.effective_message.reply_text("فقط صاحب گروه می‌تواند مدیر اضافه یا حذف کند.")
        return False
    if not await is_group_installed(chat.id):
        if update.effective_message: await update.effective_message.reply_text("ابتدا نصب ربات در گروه را فعال کن.")
        return False
    # The Telegram group creator is exempt from the channel-join gate.
    return True


async def admin_panel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await owner_group_check(update, context): return
    message = update.effective_message
    target = message.reply_to_message.from_user if message and message.reply_to_message else None
    if not target or target.is_bot:
        await message.reply_text("روی پیام کاربر ریپلای کن و بنویس «ادمین».")
        return
    if target.id == update.effective_user.id:
        await message.reply_text("نمی‌توانی برای خودت دسترسی مدیر تعریف کنی.")
        return
    try: current = await context.bot.get_chat_member(update.effective_chat.id, target.id)
    except TelegramError:
        await message.reply_text("کاربر در گروه پیدا نشد.")
        return
    if current.status == "creator":
        await message.reply_text("صاحب گروه قابل تغییر نیست.")
        return
    if current.status == ChatMemberStatus.ADMINISTRATOR:
        await message.reply_text(
            " <b>این کاربر از قبل مدیر گروه بود.</b>",
            parse_mode="HTML",
        )
        return
    with db() as c:
        row = c.execute("SELECT rights_json FROM bot_managed_admins WHERE chat_id=? AND user_id=?", (update.effective_chat.id, target.id)).fetchone()
        rights_json = row["rights_json"] if row else json.dumps({k:False for k,_,_ in ADMIN_RIGHTS_FIELDS})
        c.execute("INSERT INTO pending_admin_changes(chat_id,user_id,mode,rights_json,requested_by) VALUES(?,?,?,?,?) "
                  "ON CONFLICT(chat_id,user_id) DO UPDATE SET mode='promote',rights_json=excluded.rights_json,requested_by=excluded.requested_by,created_at=CURRENT_TIMESTAMP",
                  (update.effective_chat.id,target.id,"promote",rights_json,update.effective_user.id))
        c.commit()
    await message.reply_text(f"تنظیم دسترسی‌های مدیر\\nکاربر: {html.escape(target.full_name)}\\n\\nفقط مجوزهای موردنیاز را انتخاب کن و «تأیید و تغییرات» را بزن.",
                             reply_markup=admin_rights_keyboard(update.effective_chat.id,target.id),parse_mode="HTML")


async def demote_admin_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await owner_group_check(update, context): return
    message=update.effective_message
    target=message.reply_to_message.from_user if message and message.reply_to_message else None
    if not target:
        await message.reply_text("روی پیام مدیر ریپلای کن و بنویس «حذف مدیر».")
        return
    try:
        current=await context.bot.get_chat_member(update.effective_chat.id,target.id)
        bot_member=await context.bot.get_chat_member(update.effective_chat.id,context.bot.id)
        if current.status=="creator":
            await message.reply_text("صاحب گروه قابل حذف نیست."); return
        if current.status!=ChatMemberStatus.ADMINISTRATOR:
            await message.reply_text("این کاربر مدیر گروه نیست."); return
        if not getattr(bot_member,"can_promote_members",False):
            await message.reply_text("ربات مجوز افزودن مدیران را ندارد."); return
        await context.bot.promote_chat_member(update.effective_chat.id,target.id,
            can_change_info=False,can_delete_messages=False,can_invite_users=False,
            can_restrict_members=False,can_pin_messages=False,can_promote_members=False,
            can_manage_video_chats=False,can_manage_topics=False)
        with db() as c:
            c.execute("DELETE FROM bot_managed_admins WHERE chat_id=? AND user_id=?",(update.effective_chat.id,target.id))
            c.execute("DELETE FROM pending_admin_changes WHERE chat_id=? AND user_id=?",(update.effective_chat.id,target.id)); c.commit()
        target_name = html.escape(target.full_name)
        invoked_text = (message.text or "").strip()
        if invoked_text.startswith("حذف ادمین"):
            result_text = (
                f"<b>کاربر<a href=\"tg://user?id={target.id}\">{target_name}</a>حذف ادمین شد</b>"
            )
        else:
            result_text = (
                f"<b>کاربر<a href=\"tg://user?id={target.id}\">{target_name}</a> حذف مدیر شد</b>"
            )
        await message.reply_text(result_text,parse_mode="HTML")
    except TelegramError as exc:
        LOG.warning("Demote admin failed: %s",exc)
        await message.reply_text("حذف مدیر انجام نشد؛ دسترسی ربات را بررسی کن.")


async def admin_rights_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q=update.callback_query
    chat=q.message.chat if q.message else None
    if not chat or chat.type not in (ChatType.GROUP,ChatType.SUPERGROUP):
        await q.answer("این بخش فقط داخل گروه است.",show_alert=True); return
    try: actor=await context.bot.get_chat_member(chat.id,q.from_user.id)
    except TelegramError:
        await q.answer("بررسی مالک گروه ممکن نشد.",show_alert=True); return
    if actor.status!="creator":
        await q.answer("فقط صاحب گروه اجازه تغییر دسترسی‌ها را دارد.",show_alert=True); return
    parts=q.data.split(":")
    try: target_id=int(parts[2])
    except (ValueError,IndexError):
        await q.answer("درخواست نامعتبر است.",show_alert=True); return
    with db() as c:
        row=c.execute("SELECT rights_json,requested_by FROM pending_admin_changes WHERE chat_id=? AND user_id=?",(chat.id,target_id)).fetchone()
    if not row or int(row["requested_by"])!=q.from_user.id:
        await q.answer("درخواست منقضی شده؛ دوباره دستور ادمین را روی پیام کاربر بزن.",show_alert=True); return
    try: rights=json.loads(row["rights_json"] or "{}")
    except (TypeError,ValueError): rights={}
    if parts[1]=="toggle" and len(parts)==4:
        key=parts[3]
        defaults={k:d for k,_,d in ADMIN_RIGHTS_FIELDS}
        if key not in defaults:
            await q.answer("دسترسی نامعتبر است.",show_alert=True); return
        rights[key]=not bool(rights.get(key,defaults[key]))
        with db() as c:
            c.execute("UPDATE pending_admin_changes SET rights_json=? WHERE chat_id=? AND user_id=?",(json.dumps(rights),chat.id,target_id)); c.commit()
        await q.edit_message_reply_markup(reply_markup=admin_rights_keyboard(chat.id,target_id))
        await q.answer("دسترسی تغییر کرد."); return
    if parts[1]=="cancel":
        with db() as c:
            c.execute("DELETE FROM pending_admin_changes WHERE chat_id=? AND user_id=?",(chat.id,target_id)); c.commit()
        await q.edit_message_text("تنظیم دسترسی مدیر لغو شد."); return
    if parts[1]=="confirm":
        try:
            target=await context.bot.get_chat_member(chat.id,target_id)
            bot_member=await context.bot.get_chat_member(chat.id,context.bot.id)
            if target.status=="creator":
                await q.answer("صاحب گروه قابل تغییر نیست.",show_alert=True); return
            if bot_member.status!=ChatMemberStatus.ADMINISTRATOR or not getattr(bot_member,"can_promote_members",False):
                await q.answer("ربات باید مدیر و دارای مجوز افزودن مدیران باشد.",show_alert=True); return
            kwargs={k:bool(rights.get(k,d)) for k,_,d in ADMIN_RIGHTS_FIELDS}
            promoted = await context.bot.promote_chat_member(chat.id,target_id,**kwargs)
            if not promoted:
                await q.answer("تلگرام تغییر دسترسی‌ها را تأیید نکرد؛ انتخاب‌ها حفظ شدند.",show_alert=True)
                return
            with db() as c:
                c.execute("INSERT INTO bot_managed_admins(chat_id,user_id,username,full_name,rights_json,added_by) VALUES(?,?,?,?,?,?) "
                          "ON CONFLICT(chat_id,user_id) DO UPDATE SET username=excluded.username,full_name=excluded.full_name,rights_json=excluded.rights_json,added_by=excluded.added_by,updated_at=CURRENT_TIMESTAMP",
                          (chat.id,target_id,target.user.username,target.user.full_name,json.dumps(kwargs),q.from_user.id))
                c.execute("INSERT OR IGNORE INTO bot_admin_permissions(chat_id,user_id,permissions_json,updated_by) VALUES(?,?,?,?)",
                          (chat.id,target_id,json.dumps({key:False for key,_ in BOT_PERMISSION_SECTIONS}),q.from_user.id))
                c.execute("DELETE FROM pending_admin_changes WHERE chat_id=? AND user_id=?",(chat.id,target_id)); c.commit()
            target_name = html.escape(target.user.full_name or str(target_id))
            next_text = (
                '<b>『 پنل دسترسی مدیران 』</b>\n\n'
                f'𓃦━.━━ <a href="tg://user?id={target_id}">{target_name}</a> ━━.━𓃦'
            )
            next_keyboard = bot_permission_keyboard(chat.id,target_id)
            try:
                await q.edit_message_text(next_text, reply_markup=next_keyboard, parse_mode="HTML")
            except TelegramError as edit_exc:
                LOG.warning("Could not replace admin-rights screen for %s in %s: %s", target_id, chat.id, edit_exc)
                await q.message.reply_text(next_text, reply_markup=next_keyboard, parse_mode="HTML")
            await q.answer("دسترسی‌های انتخاب‌شده ثبت شد.")
        except TelegramError as exc:
            LOG.warning("Promote admin failed: %s",exc)
            await q.answer(f"ثبت مدیر انجام نشد: {str(exc)[:180]}\nانتخاب‌های شما حفظ شده‌اند.",show_alert=True)
        return
    await q.answer("عملیات نامعتبر است.",show_alert=True)



async def admin_access_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await owner_group_check(update, context): return
    chat=update.effective_chat
    try:
        admins=await context.bot.get_chat_administrators(chat.id)
        admin_ids=[m.user.id for m in admins if m.status==ChatMemberStatus.ADMINISTRATOR]
    except TelegramError:
        admin_ids=[]
    body=panel_header("دسترسی مدیران",update,"با ستاره، دسترسی مدیران را روشن یا خاموش کن.")
    await update.effective_message.reply_text(
        body,reply_markup=admin_access_keyboard(chat.id,admin_ids),parse_mode="HTML"
    )


async def special_member_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await owner_group_check(update, context): return
    message=update.effective_message
    target=message.reply_to_message.from_user if message and message.reply_to_message else None
    if not target or target.is_bot or target.id==update.effective_user.id:
        await message.reply_text("برای ویژه‌کردن عضو عادی، روی پیام او ریپلای کن و بنویس «ویژه»."); return
    try: member=await context.bot.get_chat_member(update.effective_chat.id,target.id)
    except TelegramError:
        await message.reply_text("کاربر در گروه پیدا نشد."); return
    if member.status in (ChatMemberStatus.ADMINISTRATOR,"creator"):
        await message.reply_text("این قابلیت فقط برای اعضای عادی گروه است."); return
    await message.reply_text(
        f"مدت دسترسی ویژه برای {html.escape(target.full_name)} را انتخاب کن.\nاین دسترسی مقام ادمین تلگرام نمی‌دهد و فقط قفل‌های محتوایی را دور می‌زند.",
        reply_markup=special_duration_keyboard(target.id),parse_mode="HTML")


async def special_revoke_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await owner_group_check(update, context): return
    message=update.effective_message
    target=message.reply_to_message.from_user if message and message.reply_to_message else None
    if not target:
        await message.reply_text("برای لغو دسترسی ویژه، روی پیام کاربر ریپلای کن و بنویس «لغو ویژه»."); return
    with db() as c:
        c.execute("DELETE FROM special_members WHERE chat_id=? AND user_id=?",(update.effective_chat.id,target.id)); c.commit()
    await message.reply_text("دسترسی ویژه این کاربر لغو شد.")


async def admin_bot_permission_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q=update.callback_query; chat=q.message.chat if q.message else None
    if not chat or chat.type not in (ChatType.GROUP,ChatType.SUPERGROUP):
        await q.answer("این بخش فقط داخل گروه است.",show_alert=True); return
    try: actor=await context.bot.get_chat_member(chat.id,q.from_user.id)
    except TelegramError:
        await q.answer("بررسی مالک گروه ممکن نشد.",show_alert=True); return
    if actor.status!="creator":
        await q.answer("فقط صاحب گروه اجازه تغییر دسترسی‌ها را دارد.",show_alert=True); return
    parts=q.data.split(":")
    try: target_id=int(parts[2])
    except (ValueError,IndexError):
        await q.answer("درخواست نامعتبر است.",show_alert=True); return
    try: target=await context.bot.get_chat_member(chat.id,target_id)
    except TelegramError:
        await q.answer("مدیر دیگر در گروه نیست.",show_alert=True); return
    if target.status!=ChatMemberStatus.ADMINISTRATOR:
        await q.answer("این کاربر دیگر مدیر گروه نیست.",show_alert=True); return
    permissions=bot_permissions_for(chat.id,target_id)
    if parts[1]=="toggle" and len(parts)==4:
        key=parts[3]
        if key not in {k for k,_ in BOT_PERMISSION_SECTIONS}:
            await q.answer("دسترسی نامعتبر است.",show_alert=True); return
        permissions[key]=not permissions.get(key,False)
        with db() as c:
            c.execute("INSERT INTO bot_admin_permissions(chat_id,user_id,permissions_json,updated_by) VALUES(?,?,?,?) "
                      "ON CONFLICT(chat_id,user_id) DO UPDATE SET permissions_json=excluded.permissions_json,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP",
                      (chat.id,target_id,json.dumps(permissions),q.from_user.id)); c.commit()
        await q.edit_message_reply_markup(reply_markup=bot_permission_keyboard(chat.id,target_id))
        await q.answer("دسترسی تغییر کرد."); return
    if parts[1]=="close":
        await q.edit_message_text("<b>پنل مدیران با موفقیت بسته شد</b>", parse_mode="HTML"); return
    await q.answer("عملیات نامعتبر است.",show_alert=True)


async def admin_access_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q=update.callback_query; chat=q.message.chat if q.message else None
    if not chat or chat.type not in (ChatType.GROUP,ChatType.SUPERGROUP):
        await q.answer("این بخش فقط داخل گروه است.",show_alert=True); return
    try: actor=await context.bot.get_chat_member(chat.id,q.from_user.id)
    except TelegramError:
        await q.answer("بررسی مالک گروه ممکن نشد.",show_alert=True); return
    if actor.status!="creator":
        await q.answer("فقط صاحب گروه اجازه دارد.",show_alert=True); return
    parts=q.data.split(":")
    if len(parts)==2 and parts[1]=="close":
        await q.edit_message_text("پنل دسترسی مدیران بسته شد.")
        await q.answer("بسته شد.")
        return
    if len(parts)==3 and parts[1]=="toggle" and parts[2] in ADMIN_ACCESS_KEYS:
        feature=parts[2]
    else:
        await q.answer("گزینه نامعتبر است.",show_alert=True); return
    try: admins=await context.bot.get_chat_administrators(chat.id)
    except TelegramError:
        await q.answer("فهرست مدیران دریافت نشد.",show_alert=True); return
    admin_ids=[admin.user.id for admin in admins if admin.status==ChatMemberStatus.ADMINISTRATOR]
    if not admin_ids:
        await q.answer("مدیر فعالی برای تغییر دسترسی پیدا نشد.",show_alert=True); return
    # If all admins currently have it, turn it off for everyone; otherwise grant it to everyone.
    grant = not all(bot_permissions_for(chat.id,uid).get(feature,False) for uid in admin_ids)
    updates=[]
    for uid in admin_ids:
        permissions=bot_permissions_for(chat.id,uid)
        permissions[feature]=grant
        updates.append((chat.id,uid,json.dumps(permissions),q.from_user.id))
    with db() as c:
        c.executemany("INSERT INTO bot_admin_permissions(chat_id,user_id,permissions_json,updated_by) VALUES(?,?,?,?) "
                      "ON CONFLICT(chat_id,user_id) DO UPDATE SET permissions_json=excluded.permissions_json,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP",
                      updates)
        c.commit()
    label="تگ" if feature=="tag" else dict(BOT_PERMISSION_SECTIONS).get(feature,feature)
    await q.edit_message_reply_markup(reply_markup=admin_access_keyboard(chat.id,admin_ids))
    await q.answer(
        f"دسترسی «{label}» برای همه مدیران {'فعال شد' if grant else 'غیرفعال شد'}.",
        show_alert=True,
    )


async def special_member_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q=update.callback_query; chat=q.message.chat if q.message else None
    if not chat or chat.type not in (ChatType.GROUP,ChatType.SUPERGROUP):
        await q.answer("این بخش فقط داخل گروه است.",show_alert=True); return
    try: actor=await context.bot.get_chat_member(chat.id,q.from_user.id)
    except TelegramError:
        await q.answer("بررسی مالک گروه ممکن نشد.",show_alert=True); return
    if actor.status!="creator":
        await q.answer("فقط صاحب گروه اجازه دارد.",show_alert=True); return
    parts=q.data.split(":")
    try: target_id=int(parts[2])
    except (ValueError,IndexError):
        await q.answer("کاربر نامعتبر است.",show_alert=True); return
    if parts[1]=="revoke":
        with db() as c:
            c.execute("DELETE FROM special_members WHERE chat_id=? AND user_id=?",(chat.id,target_id)); c.commit()
        await q.edit_message_text("دسترسی ویژه لغو شد."); return
    if parts[1]!="set" or len(parts)!=4:
        await q.answer("عملیات نامعتبر است.",show_alert=True); return
    try: hours=int(parts[3])
    except ValueError:
        await q.answer("مدت نامعتبر است.",show_alert=True); return
    if not 2<=hours<=10:
        await q.answer("مدت باید بین ۲ تا ۱۰ ساعت باشد.",show_alert=True); return
    try: member=await context.bot.get_chat_member(chat.id,target_id)
    except TelegramError:
        await q.answer("کاربر در گروه پیدا نشد.",show_alert=True); return
    if member.status in (ChatMemberStatus.ADMINISTRATOR,"creator"):
        await q.answer("این قابلیت فقط برای اعضای عادی است.",show_alert=True); return
    expiry=datetime.now(timezone.utc)+timedelta(hours=hours)
    with db() as c:
        c.execute("INSERT INTO special_members(chat_id,user_id,granted_by,expires_at) VALUES(?,?,?,?) "
                  "ON CONFLICT(chat_id,user_id) DO UPDATE SET granted_by=excluded.granted_by,expires_at=excluded.expires_at,created_at=CURRENT_TIMESTAMP",
                  (chat.id,target_id,q.from_user.id,expiry.isoformat())); c.commit()
    await q.edit_message_text(f"دسترسی ویژه برای {persian_digits(hours)} ساعت فعال شد. این کاربر ادمین تلگرام نشده است.")
    await q.answer("دسترسی ویژه فعال شد.")


async def owner_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not is_owner(update.effective_user.id):
        return
    await show_panel(update, context, "owner")
async def support_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await show_panel(update, context, "support")

def stats_rank_medal(position: int) -> str:
    return {1: "🥇", 2: "🥈", 3: "🥉"}.get(position, f"{position}.")


def stats_today():
    return datetime.now(STATS_TIMEZONE).date()

def stats_date_range(view: str):
    today = stats_today()
    if view == "yesterday":
        day = today - timedelta(days=1)
        return day.isoformat(), day.isoformat()
    if view == "weekly":
        return (today - timedelta(days=6)).isoformat(), today.isoformat()
    if view == "today":
        return today.isoformat(), today.isoformat()
    if view in ("admins", "members", "top"):
        return today.isoformat(), today.isoformat()
    return None, None

def stats_keyboard(view: str = "home", page: int = 0) -> InlineKeyboardMarkup:
    if view == "home":
        rows = [
            [InlineKeyboardButton(fancy_button_label("آمار امروز"), callback_data="stats:view:today:0"),
             InlineKeyboardButton(fancy_button_label("آمار دیروز"), callback_data="stats:view:yesterday:0")],
            [InlineKeyboardButton(fancy_button_label("آمار هفتگی"), callback_data="stats:view:weekly:0"),
             InlineKeyboardButton(fancy_button_label("آمار کل"), callback_data="stats:view:all:0")],
            [InlineKeyboardButton(fancy_button_label("آمار مدیران"), callback_data="stats:view:admins:0"),
             InlineKeyboardButton(fancy_button_label("آمار اعضا"), callback_data="stats:view:members:0")],
            [InlineKeyboardButton(fancy_button_label("۲۰ عضو برتر"), callback_data="stats:view:top:0")],
        ]
        return panel_footer(rows, back="panel:home")
    rows = []
    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton(fancy_button_label("صفحه قبل"), callback_data=f"stats:view:{view}:{page-1}"))
    if page < 1:
        nav.append(InlineKeyboardButton(fancy_button_label("صفحه بعد"), callback_data=f"stats:view:{view}:{page+1}"))
    if nav: rows.append(nav)
    return panel_footer(rows, back="stats:home")

async def render_stats(chat_id: int, actor, context: ContextTypes.DEFAULT_TYPE,
                       view: str = "home", page: int = 0):
    today = stats_today()
    start, end = stats_date_range(view)
    admin_ids = set()
    if view in ("admins", "members"):
        try:
            admin_ids = {m.user.id for m in await context.bot.get_chat_administrators(chat_id)}
        except TelegramError:
            admin_ids = set()
    if view in ("admins", "members") and not admin_ids:
        admin_filter_empty = True
    else:
        admin_filter_empty = False
    where = ["chat_id=?"]
    params = [chat_id]
    if start:
        where.append("activity_date>=?"); params.append(start)
    if end:
        where.append("activity_date<=?"); params.append(end)
    if view == "admins" and admin_ids:
        where.append("user_id IN (" + ",".join("?" for _ in admin_ids) + ")")
        params.extend(sorted(admin_ids))
    elif view == "members" and admin_ids:
        where.append("user_id NOT IN (" + ",".join("?" for _ in admin_ids) + ")")
        params.extend(sorted(admin_ids))
    clause = " AND ".join(where)
    with db() as c:
        summary = c.execute(
            f"SELECT COALESCE(SUM(messages),0) AS messages, COUNT(DISTINCT user_id) AS users "
            f"FROM daily_user_activity WHERE {clause}", params).fetchone()
        rows = c.execute(
            f"SELECT user_id,username,full_name,SUM(messages) AS messages "
            f"FROM daily_user_activity WHERE {clause} "
            f"GROUP BY user_id,username,full_name ORDER BY messages DESC,user_id LIMIT 10 OFFSET ?",
            [*params, max(0,page)*10]).fetchall()
        top3 = c.execute(
            f"SELECT user_id,username,full_name,SUM(messages) AS messages "
            f"FROM daily_user_activity WHERE {clause} "
            f"GROUP BY user_id,username,full_name ORDER BY messages DESC,user_id LIMIT 3",
            params).fetchall()
        weekdays = []
        weekly_user_days = []
        if view == "weekly":
            day_rows = c.execute(
                f"SELECT activity_date,SUM(messages) AS messages FROM daily_user_activity "
                f"WHERE {clause} GROUP BY activity_date ORDER BY activity_date", params).fetchall()
            weekdays = [(datetime.fromisoformat(r["activity_date"]).weekday(),r["messages"]) for r in day_rows]
            weekly_user_days = c.execute(
                f"SELECT user_id,activity_date,SUM(messages) AS messages FROM daily_user_activity "
                f"WHERE {clause} GROUP BY user_id,activity_date", params).fetchall()
        if view == "home":
            day = today.isoformat()
            summary = c.execute(
                "SELECT COALESCE(SUM(messages),0) AS messages,COUNT(DISTINCT user_id) AS users "
                "FROM daily_user_activity WHERE chat_id=? AND activity_date=?",
                (chat_id,day)).fetchone()
            top3 = c.execute(
                "SELECT user_id,username,full_name,SUM(messages) AS messages FROM daily_user_activity "
                "WHERE chat_id=? AND activity_date=? GROUP BY user_id,username,full_name "
                "ORDER BY messages DESC LIMIT 3",(chat_id,day)).fetchall()
            total = c.execute("SELECT COALESCE(SUM(messages),0) FROM daily_user_activity WHERE chat_id=?",(chat_id,)).fetchone()[0]
    actor_name = html.escape(actor.full_name or "مدیر")
    actor_line = f'درخواست توسط: <a href="tg://user?id={actor.id}">{actor_name}</a>'
    date_label = today.strftime("%Y/%m/%d")
    if view == "home":
        body = (f"<b>『𓆩 آمار گروه 𓆪』</b>\n{actor_line}\n\n"
                f"تاریخ: {date_label}\nپیام‌های امروز: <b>{summary['messages']}</b>\n"
                f"اعضای فعال امروز: <b>{summary['users']}</b>\n"
                f"کل پیام‌های ثبت‌شده: <b>{total}</b>\n\n<b>سه عضو برتر امروز</b>")
        for i,r in enumerate(top3,1):
            name = html.escape(r["full_name"] or r["username"] or str(r["user_id"]))
            medal = stats_rank_medal(i)
            body += f'\n{medal} <a href="tg://user?id={r["user_id"]}">{name}</a> — {r["messages"]} پیام'
        if not top3: body += "\nهنوز فعالیتی ثبت نشده است."
        return body, stats_keyboard("home"), "آمار گروه"
    title_map = {"today":"آمار امروز","yesterday":"آمار دیروز","weekly":"آمار هفتگی",
                 "all":"آمار کل","admins":"آمار مدیران","members":"آمار اعضا","top":"۲۰ عضو برتر"}
    title = title_map.get(view, "آمار گروه")
    body = f"<b>『𓆩 {title} 𓆪』</b>\n{actor_line}\n\n"
    if admin_filter_empty:
        body += "فهرست اعضای این بخش از تلگرام دریافت نشد؛ دوباره تلاش کن."
    elif view == "weekly":
        body += f"بازه: {start} تا {end}\nپیام‌ها: <b>{summary['messages']}</b> | اعضای فعال: <b>{summary['users']}</b>\n\n<b>فعالیت به تفکیک روز</b>"
        day_map = {d:n for d,n in weekdays}
        for day in [5,6,0,1,2,3,4]:
            body += f"\n{WEEKDAY_FA[day]}: {day_map.get(day,0)} پیام"
        detail_map = {}
        for item in weekly_user_days:
            detail_map.setdefault(item["user_id"], {})[datetime.fromisoformat(item["activity_date"]).weekday()] = item["messages"]
        body += "\n\n<b>فعالیت هفتگی اعضا</b>"
        if not rows:
            body += "\nهنوز فعالیتی ثبت نشده است."
        for rank, member_row in enumerate(rows, page*10+1):
            name = html.escape(member_row["full_name"] or member_row["username"] or str(member_row["user_id"]))
            day_counts = detail_map.get(member_row["user_id"], {})
            details = "، ".join(f"{WEEKDAY_FA[d]} {count}" for d,count in sorted(day_counts.items()))
            medal = stats_rank_medal(rank)
            body += f'\n{medal} <a href="tg://user?id={member_row["user_id"]}">{name}</a> — {member_row["messages"]} پیام'
            if details: body += f"\n   {details}"
    else:
        body += f"پیام‌ها: <b>{summary['messages']}</b>\nاعضای فعال: <b>{summary['users']}</b>"
        if start: body += f"\nبازه: {start}"
        body += "\n\n<b>رتبه‌بندی اعضا</b>"
        if not rows:
            body += "\nهنوز آماری برای این بازه ثبت نشده است."
        else:
            for i,r in enumerate(rows, page*10+1):
                name = html.escape(r["full_name"] or r["username"] or str(r["user_id"]))
                medal = stats_rank_medal(i)
                body += f'\n{medal} <a href="tg://user?id={r["user_id"]}">{name}</a> — <b>{r["messages"]}</b> پیام'
    return body, stats_keyboard(view,page), title




def group_links_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(fancy_button_label("لینک گروه"), callback_data="grouplink:group")],
        [InlineKeyboardButton(fancy_button_label("لینک یک‌بار مصرف"), callback_data="grouplink:once")],
        [InlineKeyboardButton(fancy_button_label("لینک بنر"), callback_data="grouplink:banner")],
        [InlineKeyboardButton(fancy_button_label("لینک تأیید عضویت"), callback_data="grouplink:approval")],
        [InlineKeyboardButton(fancy_button_label("لینک پیوی"), callback_data="grouplink:private")],
        [InlineKeyboardButton(fancy_button_label("تغییر لینک اصلی"), callback_data="grouplink:rotate")],
        [
            InlineKeyboardButton(fancy_button_label("بازگشت به پنل اصلی"), callback_data="grouplink:home"),
            InlineKeyboardButton(fancy_button_label("بستن پنل"), callback_data="grouplink:close"),
        ],
    ])


def _group_link_result_keyboard(link: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [InlineKeyboardButton(fancy_button_label("باز کردن لینک"), url=link)],
        [InlineKeyboardButton(fancy_button_label("بازگشت به پنل لینک"), callback_data="grouplink:back")],
    ])


async def _require_bot_invite_right(chat_id: int, bot) -> bool:
    try:
        member = await bot.get_chat_member(chat_id, bot.id)
    except TelegramError:
        return False
    return (
        member.status in (ChatMemberStatus.ADMINISTRATOR, "creator")
        and bool(getattr(member, "can_invite_users", False))
    )


async def _get_group_invite_url(chat, bot) -> str:
    group = await bot.get_chat(chat.id)
    invite = getattr(group, "invite_link", None)
    if invite:
        return invite
    username = getattr(group, "username", None)
    if username:
        return "https://t.me/" + username
    return await bot.export_chat_invite_link(chat.id)


async def link_panel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    await show_panel(update, context, "links")


async def group_link_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    chat = q.message.chat if q.message else None
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await q.answer("این بخش فقط داخل گروه قابل استفاده است.", show_alert=True)
        return
    if not await is_group_installed(chat.id):
        await q.answer("ابتدا نصب ربات و اشتراک گروه را فعال کن.", show_alert=True)
        return
    try:
        actor = await context.bot.get_chat_member(chat.id, q.from_user.id)
    except TelegramError:
        await q.answer("بررسی دسترسی شما ممکن نشد.", show_alert=True)
        return
    if actor.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") and not is_owner(q.from_user.id):
        await q.answer("فقط مدیران گروه می‌توانند از پنل لینک استفاده کنند.", show_alert=True)
        return
    if not await is_channel_member(q.from_user.id, context.bot):
        await q.answer("ابتدا باید عضو کانال رسمی PULSE شوی.", show_alert=True)
        return
    if not await bot_feature_allowed(chat.id, q.from_user.id, "links", context.bot):
        await q.answer("دسترسی لینک برای شما فعال نشده است.", show_alert=True)
        return

    action = (q.data or "").split(":")
    action = action[1] if len(action) > 1 else ""
    if action == "close":
        await q.answer()
        await q.edit_message_text("<b>پنل لینک با موفقیت بسته شد</b>", parse_mode="HTML")
        return
    if action == "home":
        await q.answer()
        await show_panel(Update(update.update_id, callback_query=q), context, "home")
        return
    if action == "private":
        await q.answer()
        try:
            bot_info = await context.bot.get_me()
            if not bot_info.username:
                raise ValueError("نام کاربری ربات در دسترس نیست.")
            private_url = f"https://t.me/{bot_info.username}?start=group_link_{chat.id}"
            await q.edit_message_text(
                "<b>ارسال لینک گروه در پیوی ربات</b>\n\n"
                "دکمه زیر را بزن و در گفت‌وگوی خصوصی ربات «شروع» را انتخاب کن؛ "
                "ربات لینک دعوت همین گروه را برایت ارسال می‌کند.",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(fancy_button_label("رفتن به پیوی ربات"), url=private_url)],
                    [InlineKeyboardButton(fancy_button_label("بازگشت به پنل لینک"), callback_data="grouplink:back")],
                ]),
                parse_mode="HTML",
            )
        except (TelegramError, ValueError) as exc:
            LOG.warning("Could not create private group-link deep link for chat %s: %s", chat.id, exc)
            await q.message.reply_text("ساخت لینک پیوی ربات ممکن نشد.")
        return
    if action == "back":
        await q.answer()
        await show_panel(Update(update.update_id, callback_query=q), context, "links")
        return
    if action == "rotate":
        await q.answer()
        warning = (
            "<b>تغییر لینک اصلی گروه</b>\n\n"
            "با تأیید این عملیات، لینک دعوت اصلی قبلی باطل می‌شود و لینک تازه‌ای ساخته خواهد شد.\n"
            "لینک‌های دعوت جداگانه‌ای که خارج از این لینک اصلی ساخته شده‌اند، لزوماً باطل نمی‌شوند.\n\n"
            "آیا ادامه می‌دهی؟"
        )
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton(fancy_button_label("بله، تغییر لینک"), callback_data="grouplink:rotate_confirm")],
            [InlineKeyboardButton(fancy_button_label("انصراف"), callback_data="grouplink:back")],
        ])
        await q.edit_message_text(warning, reply_markup=keyboard, parse_mode="HTML")
        return

    if not await _require_bot_invite_right(chat.id, context.bot):
        await q.answer("ربات باید مدیر گروه و دارای دسترسی «دعوت از طریق لینک» باشد.", show_alert=True)
        return
    await q.answer()

    try:
        if action == "group":
            link = await _get_group_invite_url(chat, context.bot)
            await q.edit_message_text(
                "<b>لینک گروه</b>\n\n<code>" + html.escape(link) + "</code>",
                reply_markup=_group_link_result_keyboard(link),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return

        if action == "once":
            invite = await context.bot.create_chat_invite_link(
                chat.id, member_limit=1, name="PULSE one-time invite"
            )
            link = invite.invite_link
            await q.edit_message_text(
                "<b>لینک یک‌بار مصرف ساخته شد.</b>\n"
                "این لینک فقط برای ورود یک نفر معتبر است.\n\n<code>" + html.escape(link) + "</code>",
                reply_markup=_group_link_result_keyboard(link),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return

        if action == "approval":
            invite = await context.bot.create_chat_invite_link(
                chat.id, creates_join_request=True, name="PULSE join request"
            )
            link = invite.invite_link
            await q.edit_message_text(
                "<b>لینک تأیید عضویت ساخته شد.</b>\n"
                "درخواست ورود افراد با این لینک باید توسط مدیران تأیید شود.\n\n<code>"
                + html.escape(link) + "</code>",
                reply_markup=_group_link_result_keyboard(link),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return

        if action == "rotate_confirm":
            link = await context.bot.export_chat_invite_link(chat.id)
            await q.edit_message_text(
                "<b>لینک اصلی گروه تغییر کرد.</b>\n"
                "لینک اصلی قبلی باطل شد. لینک جدید:\n\n<code>" + html.escape(link) + "</code>",
                reply_markup=_group_link_result_keyboard(link),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return

        if action == "banner":
            group = await context.bot.get_chat(chat.id)
            link = await _get_group_invite_url(chat, context.bot)
            title = html.escape(group.title or chat.title or "گروه")
            description = html.escape((getattr(group, "description", None) or "توضیحاتی برای این گروه ثبت نشده است.").strip())
            caption = (
                "<b>" + title + "</b>\n\n" + description[:650]
                + "\n\n🔗 <b>لینک عضویت:</b>\n" + html.escape(link)
            )
            photo = getattr(group, "photo", None)
            if photo and getattr(photo, "big_file_id", None):
                try:
                    await context.bot.send_photo(
                        chat_id=chat.id,
                        photo=photo.big_file_id,
                        caption=caption[:1024],
                        parse_mode="HTML",
                        reply_markup=InlineKeyboardMarkup([
                            [InlineKeyboardButton(fancy_button_label("عضویت در گروه"), url=link)]
                        ]),
                    )
                    return
                except TelegramError as photo_error:
                    LOG.warning("Could not send group banner photo in %s: %s", chat.id, photo_error)
            await context.bot.send_message(
                chat_id=chat.id,
                text=caption,
                parse_mode="HTML",
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(fancy_button_label("عضویت در گروه"), url=link)]
                ]),
                disable_web_page_preview=False,
            )
            return

        if q.message:
            await q.message.reply_text("گزینه نامعتبر است.")
    except TelegramError as exc:
        LOG.warning("Group link action %s failed in chat %s: %s", action, chat.id, exc)
        if q.message:
            await q.message.reply_text("ساخت یا دریافت لینک انجام نشد. دسترسی دعوت ربات را بررسی کن.")



async def show_panel(update: Update, context: ContextTypes.DEFAULT_TYPE, section: str) -> None:
    chat = update.effective_chat
    if not chat:
        return
    gid = chat.id
    s = settings(gid) if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) else {}
    owner = bool(update.effective_user and is_owner(update.effective_user.id))
    if section == "home":
        text = panel_header("پنل مدیریت PULSE", update, "بخش موردنظر را انتخاب کن.")
        markup = main_keyboard(owner)
    elif section in ("lists_1", "lists_2"):
        text = panel_header("لیست‌های گروه", update, "فهرست موردنظر را انتخاب کن. اطلاعات هر فهرست از سوابق ثبت‌شده گروه خوانده می‌شود.")
        markup = list_page_keyboard(1)
    elif section == "settings":
        text = panel_header("تنظیمات PULSE", update, "یکی از بخش‌های تنظیمات را انتخاب کن.")
        markup = settings_keyboard()
    elif section == "anti_betrayal":
        text = panel_header("ضد خیانت", update, "تنظیمات مورد نظر خود را اعمال کنید.")
        markup = anti_betrayal_keyboard(s)
    elif section == "locks" or re.fullmatch(r"locks_[2-5]", section):
        page = 1 if section == "locks" else int(section.rsplit("_", 1)[1])
        text = panel_header(f"قفل ها | صفحه {page} از ۵", update, "برای انتخاب عملکرد هر قفل، دکمه آن را بزن.")
        markup = lock_page_keyboard(page, s)
    elif section in ("group_locks", "advanced_settings", "advanced_settings_last"):
        titles = {
            "group_locks": "قفل هوشمند",
            "advanced_settings": "تنظیمات پیشرفته | صفحه اول",
            "advanced_settings_last": "تنظیمات پیشرفته | صفحه دوم",
        }
        hints = {
            "group_locks": "محافظت هوشمند در برابر پیوندهای فیشینگ، کلاهبرداری، بدافزار و اسپم مشکوک.",
            "advanced_settings": "تنظیم محتوا پیشرفته و سایر تنظیمات گروه در صفحه‌های بعدی قرار دارند.",
            "advanced_settings_last": "وضعیت ربات‌ها و نوع فورواردهای قابل حذف را انتخاب کن.",
        }
        text = panel_header(titles[section], update, hints[section])
        markup = advanced_settings_page2_keyboard(s) if section == "advanced_settings_last" else settings_submenu_keyboard(section, s)
    elif section == "spam_settings":
        text = panel_header("اسپم هوشمند", update, "برای پیام‌های تبلیغاتی، تکراری و رسانه‌های تکراری، نوع برخورد را انتخاب کن.")
        markup = spam_action_keyboard(s)
    elif section == "hacker_lock":
        enabled = int(s.get("hacker_lock_enabled", 0) or 0)
        action = int(s.get("hacker_lock_action", 0) or 0)
        action_label = next((label for _, value, label in HACKER_LOCK_ACTIONS if value == action), "حالت غیرفعال")
        text = panel_header("قفل هکر", update, "تحلیل پیام‌ها و پیوندهای مشکوک؛ تشخیص بر پایه محتوای پیام است، نه هویت یا صرف ورود عضو. برای تحلیل هوش مصنوعی باید OPENAI_API_KEY در Railway تنظیم باشد.")
        text += f"\n\nوضعیت: {'فعال' if enabled else 'غیرفعال'}\nعملکرد انتخاب‌شده: {action_label}"
        markup = hacker_lock_keyboard(s)
    elif section == "links":
        text = (
            "<b>『𓆩 پنل لینک گروه 𓆪』</b>\n"
            "𓃦━.━━ 𝓐𝓗🇮🇩 ━━.━𓃦\n\n"
            "ساخت و مدیریت لینک‌های دعوت گروه."
        )
        markup = group_links_keyboard()
    elif section == "force_join_settings":
        text = panel_header("تنظیم محتوا پیشرفته", update, "وضعیت هر نوع عضویت اجباری را جداگانه روشن یا خاموش کن.")
        markup = force_join_keyboard(gid)
    elif section == "core_permissions":
        if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
            try:
                bot_member = await context.bot.get_chat_member(gid, context.bot.id)
                keys = ("can_delete_messages", "can_restrict_members", "can_invite_users",
                        "can_pin_messages", "can_manage_chat", "can_change_info")
                labels = ("حذف پیام", "محدودکردن اعضا", "دعوت اعضا", "سنجاق پیام", "مدیریت گروه", "تغییر اطلاعات")
                body = "\n".join(f"{label}: {'★' if getattr(bot_member, key, False) else '☆'}"
                                  for label, key in zip(labels, keys))
            except TelegramError:
                body = "امکان دریافت دسترسی‌های ربات وجود ندارد."
        else:
            body = "این بخش را از داخل گروه باز کن."
        text = panel_header("دسترسی‌های اصلی", update) + "\n\n" + body
        markup = panel_footer([])
    elif section == "security":
        text = panel_header(
            "ضد سیل و ضد اسپم",
            update,
            "در این بخش فقط تنظیمات اسپم هوشمند و سیل هوشمند قرار دارد.",
        )
        markup = panel_footer([
            [InlineKeyboardButton(fancy_button_label(f"{toggle(s.get('anti_spam',1))}اسپم هوشمند"), callback_data="toggle:anti_spam:security"),
             InlineKeyboardButton(fancy_button_label(f"{toggle(s.get('anti_flood',1))}سیل هوشمند"), callback_data="toggle:anti_flood:security")],
        ])
    elif section == "members":
        text = panel_header("اعضا و فیلترها", update)
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("نمایش فیلترها"), callback_data="do:filters")], [InlineKeyboardButton(fancy_button_label("راهنمای مدیریت اعضا"), callback_data="help:1")]])
    elif section == "stats":
        text, markup, _ = await render_stats(gid, update.effective_user, context, "home")
    elif section == "subscription":
        with db() as c:
            row = c.execute("SELECT plan,expires_at FROM subscriptions WHERE chat_id=?", (gid,)).fetchone()
        text = panel_header("تنظیمات اشتراک", update) + f"\n\nطرح: {html.escape(row['plan'] if row else 'trial')}\nپایان: {html.escape(row['expires_at'] if row and row['expires_at'] else 'نامشخص')}"
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("درخواست اشتراک"), callback_data="panel:support")]])
    elif section == "support":
        text = panel_header("پشتیبانی PULSE", update, "برای پیگیری، شناسه گروه و شرح مشکل را برای مالک ارسال کن.")
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("ارتباط با مالک ربات"), url=f"tg://user?id={OWNER_ID}")]])
    elif section == "help":
        text = help_page_text(0, update.effective_user)
        markup = help_keyboard(0)
    elif section == "digianti":
        text = panel_header("DIGIANTI", update, "این بخش در نسخه فعلی هنوز قابلیت عملیاتی تعریف‌شده‌ای ندارد.")
        markup = panel_footer([])
    elif section == "owner":
        if not owner:
            text, markup = panel_header("دسترسی غیرمجاز", update), panel_footer([])
        else:
            with db() as c:
                count = c.execute("SELECT COUNT(*) FROM group_settings").fetchone()[0]
            text = panel_header("پنل مالک PULSE", update) + f"\n\nگروه‌های ثبت‌شده: {count}"
            markup = panel_footer([[InlineKeyboardButton(fancy_button_label("گزارش گروه‌ها"), callback_data="do:groups")]])
    else:
        text, markup = panel_header("بخش پیدا نشد", update), panel_footer([])
    if update.callback_query:        await update.callback_query.edit_message_text(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
    elif update.effective_message:
        await update.effective_message.reply_text(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if not q:
        return
    data = q.data or ""
    if data.startswith("grouplink:"):
        await group_link_callback(update, context)
        return
    if not data.startswith(("install:plan:", "tag:")):
        await q.answer()
    if data.startswith("tag:"):
        await tag_callback(update, context)
        return
    if data.startswith("install:plan:"):
        chat = q.message.chat if q.message else None
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not is_owner(q.from_user.id):
            await q.answer("فقط سازنده ربات می‌تواند اشتراک را فعال کند.", show_alert=True)
            return
        try:
            months = int(data.rsplit(":", 1)[1])
        except ValueError:
            await q.answer("مدت اشتراک نامعتبر است.", show_alert=True)
            return
        if months not in (3, 6, 12):
            await q.answer("مدت اشتراک نامعتبر است.", show_alert=True)
            return
        now = datetime.now(timezone.utc)
        expiry = now + timedelta(days={3: 90, 6: 180, 12: 365}[months])
        plan = {3: "سه‌ماهه", 6: "شش‌ماهه", 12: "یک‌ساله"}[months]
        with db() as c:
            c.execute("INSERT INTO group_installations(chat_id,plan,installed_at,expires_at,installed_by) VALUES(?,?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET plan=excluded.plan,installed_at=excluded.installed_at,expires_at=excluded.expires_at,installed_by=excluded.installed_by", (chat.id, plan, now.isoformat(), expiry.isoformat(), q.from_user.id))
            c.execute("INSERT INTO subscriptions(chat_id,plan,expires_at,updated_by) VALUES(?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET plan=excluded.plan,expires_at=excluded.expires_at,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP", (chat.id, plan, expiry.isoformat(), q.from_user.id))
            c.commit()
        try:
            group = await context.bot.get_chat(chat.id)
            bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
            invite = getattr(group, "invite_link", None) or getattr(group, "username", None)
            invite_text = ("https://t.me/" + invite if getattr(group, "username", None) else invite) if invite else "در دسترس نیست"
            permissions = []
            for attr, label in (("can_delete_messages","حذف پیام"),("can_restrict_members","محدودکردن اعضا"),("can_invite_users","دعوت اعضا"),("can_pin_messages","سنجاق پیام"),("can_manage_chat","مدیریت گروه")):
                permissions.append(label + (": دارد" if getattr(bot_member, attr, False) else ": ندارد"))
            photo = getattr(group, "photo", None)
            details = (f"<b>نصب PULSE با موفقیت فعال شد</b>\n\nنام گروه: {html.escape(group.title or chat.title or '---')}\nشناسه گروه: <code>{chat.id}</code>\nلینک گروه: {html.escape(invite_text)}\nاشتراک: {plan}\nتاریخ پایان: {expiry.astimezone(STATS_TIMEZONE).strftime('%Y/%m/%d %H:%M')}\n\n<b>دسترسی‌های ربات</b>\n" + "\n".join("• " + html.escape(x) for x in permissions))
            # ChatPhoto is a profile-photo object, not a sendable photo payload.
            # Show the complete installation report as text to avoid a chatphoto send error.
            await q.edit_message_text(details, parse_mode="HTML", disable_web_page_preview=True)
        except TelegramError as exc:
            LOG.warning("Installed group %s but could not display full group report: %s", chat.id, exc)
            await q.edit_message_text(f"اشتراک {plan} برای گروه ثبت شد و نصب فعال است. شناسه گروه: <code>{chat.id}</code>\nتاریخ پایان: {expiry.isoformat()}", parse_mode="HTML")
        return
    if data in ("panel:close", "help:close"):
        if q.message: await q.message.delete()
        return
    if data.startswith("help:"):
        try: page = int(data.split(":", 1)[1])
        except ValueError: page = 0
        page = max(0, min(page, len(HELP_PAGES) - 1))
        await q.edit_message_text(help_page_text(page, q.from_user), reply_markup=help_keyboard(page), parse_mode="HTML", disable_web_page_preview=True)
        return
    chat = q.message.chat if q.message else None
    if data.startswith("adminrights:"):
        await admin_rights_callback(update, context)
        return
    if data.startswith("adminbotperm:"):
        await admin_bot_permission_callback(update, context)
        return
    if data.startswith("adminaccess:"):
        await admin_access_callback(update, context)
        return
    if data.startswith("special:"):
        await special_member_callback(update, context)
        return
    if data.startswith(("panel:", "toggle:", "stats:", "do:", "list:", "lock:", "forcejoin:", "botstatus:", "forwardstatus:", "anti_betrayal:")) and chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        if not await is_group_installed(chat.id):
            await q.answer("ابتدا سازنده باید دستور نصب را اجرا و اشتراک را فعال کند.", show_alert=True)
            return
        try:
            member = await context.bot.get_chat_member(chat.id, q.from_user.id)
            is_admin = (
                member.status in (ChatMemberStatus.ADMINISTRATOR, "creator")
                or is_owner(q.from_user.id)
            )
        except TelegramError:
            is_admin = False
        if not is_admin:
            await q.answer("فقط مدیران گروه اجازه استفاده از این بخش را دارند.", show_alert=True)
            return
        if not await is_channel_member(q.from_user.id, context.bot):
            await q.answer("برای استفاده از پنل، ابتدا عضو کانال رسمی PULSE شو.", show_alert=True)
            if q.message:
                await q.message.reply_text("عضویت در کانال برای اجرای دستورات مدیریتی الزامی است.", reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("عضویت در کانال PULSE", url=CHANNEL_JOIN_URL)]]))
            return
        required_feature = None
        if data.startswith("panel:"):
            required_feature = panel_section_feature(data.split(":", 1)[1])
        elif data.startswith("lock:"):
            required_feature = "locks"
        elif data.startswith("forcejoin:"):
            required_feature = "configuration"
        elif data.startswith(("botstatus:", "forwardstatus:")):
            required_feature = "modes"
        elif data.startswith("toggle:"):
            required_feature = "security"
        elif data.startswith("stats:"):
            required_feature = "report_dm"
        elif data.startswith("list:"):
            required_feature = "lists"
        elif data.startswith("do:"):
            action_name = data.split(":", 1)[1]
            required_feature = "filters" if action_name == "filters" else None
        if required_feature and not await bot_feature_allowed(chat.id, q.from_user.id, required_feature, context.bot):
            await q.answer("مالک گروه دسترسی این بخش را برایت فعال نکرده است.", show_alert=True)
            return
    if data.startswith("spam:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل استفاده است.", show_alert=True)
            return
        try:
            member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        except TelegramError:
            await q.answer("بررسی دسترسی شما ممکن نشد.", show_alert=True)
            return
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") and not is_owner(q.from_user.id):
            await q.answer("فقط مدیران گروه می‌توانند حالت اسپم را تغییر دهند.", show_alert=True)
            return
        parts = data.split(":")
        if len(parts) == 2 and parts[1] == "open":
            await show_panel(Update(update.update_id, callback_query=q), context, "spam_settings")
            return
        if len(parts) == 3 and parts[1] == "mode":
            action_map = {key: action for key, action, _ in SPAM_ACTIONS}
            if parts[2] not in action_map:
                await q.answer("حالت انتخاب‌شده معتبر نیست.", show_alert=True)
                return
            action = action_map[parts[2]]
            if action in (1, 2, 4):
                try:
                    bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
                except TelegramError:
                    await q.answer("دسترسی ربات بررسی نشد.", show_alert=True)
                    return
                required = "can_delete_messages" if action == 1 else "can_restrict_members"
                if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") or not getattr(bot_member, required, False):
                    await q.answer("برای این حالت، ربات باید مدیر و دارای دسترسی لازم باشد.", show_alert=True)
                    return
            with db() as c:
                c.execute("UPDATE group_settings SET anti_spam_action=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (action, chat.id))
                c.commit()
        else:
            await q.answer("گزینه اسپم نامعتبر است.", show_alert=True)
            return
        await show_panel(Update(update.update_id, callback_query=q), context, "spam_settings")
        return
    if data.startswith("hackerlock:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل استفاده است.", show_alert=True)
            return
        try:
            member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        except TelegramError:
            await q.answer("بررسی دسترسی شما ممکن نشد.", show_alert=True)
            return
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") and not is_owner(q.from_user.id):
            await q.answer("فقط مدیران گروه می‌توانند تنظیم قفل هوشمند را تغییر دهند.", show_alert=True)
            return
        parts = data.split(":")
        if len(parts) == 2 and parts[1] == "open":
            await show_panel(Update(update.update_id, callback_query=q), context, "hacker_lock")
            return
        if len(parts) == 2 and parts[1] == "toggle":
            current = int(settings(chat.id).get("hacker_lock_enabled", 0) or 0)
            with db() as c:
                c.execute("UPDATE group_settings SET hacker_lock_enabled=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (0 if current else 1, chat.id))
                c.commit()
        elif len(parts) == 3 and parts[1] == "mode":
            action_map = {key: action for key, action, _ in HACKER_LOCK_ACTIONS}
            if parts[2] not in action_map:
                await q.answer("حالت انتخاب‌شده معتبر نیست.", show_alert=True)
                return
            action = action_map[parts[2]]
            if action in (1, 2, 4):
                try:
                    bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
                except TelegramError:
                    await q.answer("دسترسی ربات بررسی نشد.", show_alert=True)
                    return
                required = "can_delete_messages" if action == 1 else "can_restrict_members"
                if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") or not getattr(bot_member, required, False):
                    await q.answer("برای این حالت، ربات باید مدیر و دارای دسترسی لازم باشد.", show_alert=True)
                    return
            with db() as c:
                c.execute("UPDATE group_settings SET hacker_lock_action=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (action, chat.id))
                c.commit()
        else:
            await q.answer("گزینه قفل هکر نامعتبر است.", show_alert=True)
            return
        await show_panel(Update(update.update_id, callback_query=q), context, "hacker_lock")
        return
    if data.startswith("anti_betrayal:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل استفاده است.", show_alert=True)
            return
        try:
            member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        except TelegramError:
            await q.answer("مالک گروه بررسی نشد.", show_alert=True)
            return
        group_owner = member.status == "creator"
        sudo = is_owner(q.from_user.id)
        if not (group_owner or sudo):
            await q.answer("فقط مالک گروه اجازه تغییر تنظیمات ضد خیانت را دارد.", show_alert=True)
            return
        parts = data.split(":")
        config = settings(chat.id)
        if parts[1] == "toggle":
            current = int(config.get("anti_betrayal_enabled", 0) or 0)
            if not current and not sudo:
                await q.answer("فعال‌سازی اولیه ضد خیانت فقط توسط سودو انجام می‌شود.", show_alert=True)
                return
            if not current:
                try:
                    bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
                except TelegramError:
                    await q.answer("دسترسی ربات بررسی نشد.", show_alert=True)
                    return
                if bot_member.status != ChatMemberStatus.ADMINISTRATOR or not getattr(bot_member, "can_promote_members", False):
                    await q.answer("برای عزل خودکار مدیران، ربات باید مدیر باشد و مجوز افزودن مدیران را داشته باشد.", show_alert=True)
                    return
            value = 0 if current else 1
            with db() as c:
                c.execute("UPDATE group_settings SET anti_betrayal_enabled=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (value, chat.id))
                c.commit()
        elif parts[1] == "mode":
            value = "absolute" if config.get("anti_betrayal_mode", "smart") == "smart" else "smart"
            with db() as c:
                c.execute("UPDATE group_settings SET anti_betrayal_mode=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (value, chat.id))
                c.commit()
        elif parts[1] in ("minutes", "sensitivity") and len(parts) == 3:
            try:
                delta = int(parts[2])
            except ValueError:
                await q.answer("مقدار نامعتبر است.", show_alert=True)
                return
            field = "anti_betrayal_minutes" if parts[1] == "minutes" else "anti_betrayal_sensitivity"
            low, high = (1, 60) if parts[1] == "minutes" else (1, 50)
            default = 2 if parts[1] == "minutes" else 8
            value = max(low, min(high, int(config.get(field, default) or default) + delta))
            with db() as c:
                c.execute(f"UPDATE group_settings SET {field}=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (value, chat.id))
                c.commit()
        else:
            await q.answer("گزینه ضد خیانت نامعتبر است.", show_alert=True)
            return
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, "anti_betrayal")
        return
    if data.startswith("lock:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این بخش فقط داخل گروه قابل استفاده است.", show_alert=True)
            return
        parts = data.split(":")
        try:
            if parts[1] == "page" and len(parts) == 3:
                page = max(1, min(5, int(parts[2])))
                section = "locks" if page == 1 else f"locks_{page}"
                fake = Update(update.update_id, callback_query=q)
                await show_panel(fake, context, section)
                return
            if parts[1] == "choose" and len(parts) == 4:
                key, page = parts[2], max(1, min(5, int(parts[3])))
                if key not in LOCK_ACTION_FIELDS or not any(k == key for k, _ in LOCK_PAGES[page - 1]):
                    raise ValueError
                label = next(label for k, label in LOCK_PAGES[page - 1] if k == key)
                await q.edit_message_text(
                    panel_header(f"قفل {label}", Update(update.update_id, callback_query=q), "عملکرد موردنظر را انتخاب کن."),
                    reply_markup=lock_action_keyboard(key, page), parse_mode="HTML",
                )
                return
            if parts[1] == "select" and len(parts) == 5:
                key, raw_action, page = parts[2], parts[3], max(1, min(5, int(parts[4])))
                # Accept old numeric callback payloads while issuing English IDs going forward.
                action = int(raw_action) if raw_action.isdigit() else LOCK_ACTION_IDS.get(raw_action, -1)
                if key not in LOCK_ACTION_FIELDS or action not in LOCK_ACTIONS or not any(k == key for k, _ in LOCK_PAGES[page - 1]):
                    raise ValueError
                if action in (1, 2, 3, 4):
                    try:
                        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
                    except TelegramError as exc:
                        LOG.warning("Could not verify PULSE permissions in %s: %s", chat.id, exc)
                        await q.edit_message_text(
                            panel_header(f"قفل {LOCK_REASON_LABELS[key]}", Update(update.update_id, callback_query=q),
                                         "دسترسی ربات بررسی نشد. ربات را مدیر گروه کن و دوباره تلاش کن."),
                            reply_markup=lock_action_keyboard(key, page), parse_mode="HTML",
                        )
                        return
                    required = lock_action_required_permission(action)
                    if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") or (
                        required and not getattr(bot_member, required[0], False)
                    ):
                        permission_label = required[1] if required else "مدیر گروه بودن"
                        await q.edit_message_text(
                            panel_header(f"قفل {LOCK_REASON_LABELS[key]}", Update(update.update_id, callback_query=q),
                                         f"این عملکرد ذخیره نشد؛ ربات باید مجوز «{permission_label}» داشته باشد."),
                            reply_markup=lock_action_keyboard(key, page), parse_mode="HTML",
                        )
                        return
                set_lock_action(chat.id, key, action)
                section = "locks" if page == 1 else f"locks_{page}"
                fake = Update(update.update_id, callback_query=q)
                await show_panel(fake, context, section)
                return
        except (ValueError, IndexError):
            await q.answer("گزینه قفل نامعتبر است.", show_alert=True)
            return
    if data.startswith("forcejoin:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل استفاده است.", show_alert=True)
            return
        parts = data.split(":")
        if len(parts) == 2 and parts[1] == "help":
            body = force_join_help_text()
            actor = html.escape(q.from_user.full_name or "کاربر")
            await q.edit_message_text(
                f'<b>راهنمای عضویت اجباری | محتوای جداگانه</b>\nدرخواست توسط: <a href="tg://user?id={q.from_user.id}">{actor}</a>\n\n{html.escape(body)}',
                reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton(fancy_button_label("بازگشت به تنظیم محتوا"), callback_data="panel:force_join_settings")]]),
                parse_mode="HTML",
                disable_web_page_preview=True,
            )
            return
        if len(parts) == 3 and parts[1] == "toggle":
            kind = parts[2]
            if kind not in FORCE_JOIN_LABELS:
                await q.answer("نوع محتوا نامعتبر است.", show_alert=True)
                return
            configured = force_join_rows(chat.id).get(kind)
            if not configured:
                await q.answer(
                    f"ابتدا کانال را با دستور «عضویت اجباری {FORCE_JOIN_LABELS[kind]} @ChannelUsername» تنظیم کن.",
                    show_alert=True,
                )
                return
            toggle_force_join(chat.id, kind)
            fake = Update(update.update_id, callback_query=q)
            await show_panel(fake, context, "force_join_settings")
            return
        await q.answer("درخواست نامعتبر است.", show_alert=True)
        return
    if data.startswith("list:"):
        action = data.split(":", 1)[1]
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این فهرست فقط داخل گروه قابل مشاهده است.", show_alert=True)
            return
        if action == "admins":
            await q.answer("این گزینه دیگر در دسترس نیست.", show_alert=True)
            return
        else:
            labels = {key: label for label, key in LIST_PAGE_1 + LIST_PAGE_2}
            title = labels.get(action, "فهرست")
            if action == "warnings":
                with db() as c:
                    rows = c.execute(
                        "SELECT w.user_id,w.count,COALESCE(s.full_name,'') AS full_name,s.username "
                        "FROM warnings w LEFT JOIN seen_members s ON s.chat_id=w.chat_id AND s.user_id=w.user_id "
                        "WHERE w.chat_id=? AND w.count>0 ORDER BY w.count DESC LIMIT 50", (chat.id,)
                    ).fetchall()
                detail = "\n".join(
                    f"• {html.escape(row['full_name'] or ('@'+row['username'] if row['username'] else str(row['user_id'])))} "
                    f"— {persian_digits(row['count'])} اخطار"
                    for row in rows
                ) or "فهرست اخطار خالی است."
            elif action in ("banned", "muted"):
                kind = "ban" if action == "banned" else "mute"
                with db() as c:
                    rows = c.execute(
                        "SELECT m.user_id,m.until_at,COALESCE(m.full_name,s.full_name,'') AS full_name,"
                        "COALESCE(m.username,s.username) AS username "
                        "FROM moderation_records m LEFT JOIN seen_members s "
                        "ON s.chat_id=m.chat_id AND s.user_id=m.user_id "
                        "WHERE m.chat_id=? AND m.kind=? ORDER BY m.updated_at DESC LIMIT 50",
                        (chat.id, kind)
                    ).fetchall()
                detail = "\n".join(
                    f"• {html.escape(row['full_name'] or ('@'+row['username'] if row['username'] else str(row['user_id'])))} "
                    f"(<code>{row['user_id']}</code>)"
                    + (f" — تا {html.escape(row['until_at'][:16].replace('T',' '))}" if row['until_at'] else "")
                    for row in rows
                ) or ("فهرست بن خالی است." if kind == "ban" else "فهرست سکوت خالی است.")
            elif action == "tabchi":
                with db() as c:
                    rows = c.execute(
                        "SELECT user_id,username,full_name,reason,last_seen FROM tabchi_signals "
                        "WHERE chat_id=? ORDER BY last_seen DESC LIMIT 50", (chat.id,)
                    ).fetchall()
                detail = (
                    "این فهرست حساب‌هایی را نشان می‌دهد که پیام‌هایشان با الگوهای ضداسپم ربات تطبیق داشته؛ "
                    "این نشانه به‌تنهایی اثبات جعلی یا غیررسمی بودن حساب نیست.\n\n"
                    + "\n".join(
                        f"• {html.escape(row['full_name'] or ('@'+row['username'] if row['username'] else str(row['user_id'])))} "
                        f"— {html.escape(row['reason'])}"
                        for row in rows
                    )
                ) if rows else "هنوز حسابی بر اساس نشانه‌های ضداسپم ثبت نشده است."
            elif action == "word_filters":
                with db() as c:
                    rows = c.execute("SELECT keyword,response FROM filters WHERE chat_id=? ORDER BY keyword LIMIT 30", (chat.id,)).fetchall()
                detail = "\n".join(f"• {html.escape(row['keyword'])} → {html.escape(row['response'])}" for row in rows) or "فیلتر کلمه‌ای ثبت نشده است."
            elif action == "chat_stats":
                with db() as c:
                    row = c.execute("SELECT messages,deleted FROM activity WHERE chat_id=?", (chat.id,)).fetchone()
                detail = f"پیام‌های ثبت‌شده: {row['messages'] if row else 0}\nپیام‌های حذف‌شده: {row['deleted'] if row else 0}"
            elif action == "admin_activity":
                body, _, _ = await render_stats(chat.id, q.from_user, context, "admins")
                detail = body.split("\n", 1)[-1]
            elif action == "configuration":
                conf = settings(chat.id)
                detail = "\n".join(f"{name}: {toggle(conf.get(key, 0))}" for name, key in (("خوشامدگویی","welcome"),("اسپم هوشمند","anti_spam"),("سیل هوشمند","anti_flood"),("قفل لینک","lock_links"),("قفل فوروارد","lock_forward")))
            else:
                detail = "برای این فهرست هنوز داده‌ای در ربات ثبت نشده یا نمایش آن از طریق API تلگرام در دسترس نیست."
        actor = html.escape(q.from_user.full_name or "کاربر")
        body = f'<b>{html.escape(title)}</b>\nدرخواست توسط: <a href="tg://user?id={q.from_user.id}">{actor}</a>\n\n{detail}'
        await q.edit_message_text(body, reply_markup=panel_footer([]), parse_mode="HTML", disable_web_page_preview=True)
        return
    if data == "stats:home" or data.startswith("stats:view:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            return
        member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") and not is_owner(q.from_user.id):
            return
        if data == "stats:home":
            view, page = "home", 0
        else:
            parts = data.split(":")
            view = parts[2] if len(parts) > 2 else "home"
            try: page = max(0,min(int(parts[3]),1)) if len(parts)>3 else 0
            except ValueError: page = 0
            if view not in ("today","yesterday","weekly","all","admins","members","top"):
                view, page = "home", 0
        body, markup, _ = await render_stats(chat.id, q.from_user, context, view, page)
        await q.edit_message_text(body, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
        return
    if data.startswith("panel:"):
        section = data.split(":",1)[1]
        if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
            member = await context.bot.get_chat_member(chat.id, q.from_user.id)
            if member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") and not is_owner(q.from_user.id):
                return
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, section)
        return
    if data.startswith("botstatus:toggle:") or data.startswith("forwardstatus:toggle:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل تغییر است.", show_alert=True)
            return
        member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") and not is_owner(q.from_user.id):
            return
        parts = data.split(":")
        field_map = {
            ("botstatus", "limited"): "bot_status_limited_enabled",
            ("botstatus", "blocked"): "bot_status_blocked_enabled",
            ("forwardstatus", "channel"): "forward_channel_enabled",
            ("forwardstatus", "user"): "forward_user_enabled",
            ("forwardstatus", "all"): "forward_all_enabled",
        }
        field = field_map.get((parts[0], parts[2])) if len(parts) == 3 else None
        if not field:
            await q.answer("گزینه نامعتبر است.", show_alert=True)
            return
        current = settings(chat.id).get(field, 0)
        ensure_group(chat.id)
        with db() as c:
            c.execute(
                f"UPDATE group_settings SET {field}=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?",
                (0 if int(current or 0) else 1, chat.id),
            )
            c.commit()
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, "advanced_settings_last")
        return
    if data.startswith("toggle:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل تغییر است.", show_alert=True)
            return
        member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") and not is_owner(q.from_user.id):
            return
        parts = data.split(":")
        key = parts[1]
        return_to = parts[2] if len(parts) > 2 and parts[2] in ("settings", "security", "group_locks") else "settings"
        s = settings(chat.id)
        new_value = 0 if s.get(key, 0) else 1
        if key == "ai_moderation" and new_value and not ai_moderation_configured():
            await q.answer("برای فعال‌کردن هوش مصنوعی، OPENAI_API_KEY را در Variables سرویس Railway تنظیم کن.", show_alert=True)
            return
        set_setting(chat.id, key, new_value)
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, return_to)
        return
    if data.startswith("do:"):
        action = data.split(":",1)[1]
        if action == "admins":
            await q.answer("این گزینه دیگر در دسترس نیست.", show_alert=True)
            return
        elif action == "permissions":
            body = "PULSE باید مدیر گروه باشد و مجوز حذف پیام‌ها و محدودکردن اعضا را داشته باشد."
        elif action == "filters":
            if chat:
                with db() as c:
                    rows = c.execute("SELECT keyword,response FROM filters WHERE chat_id=? ORDER BY keyword LIMIT 40", (chat.id,)).fetchall()
                body = "فیلترهای فعال:\n" + ("\n".join(f"• {r['keyword']} → {r['response']}" for r in rows) or "هنوز فیلتری ثبت نشده است.")
            else:
                body = "این گزینه را داخل گروه اجرا کنید."
        elif action == "groups":
            if not is_owner(q.from_user.id):
                await q.answer("فقط مالک ربات.", show_alert=True); return
            with db() as c:
                rows = c.execute("SELECT chat_id,title FROM group_settings ORDER BY title LIMIT 40").fetchall()
            body = "گروه‌های ثبت‌شده:\n" + ("\n".join(f"• {r['title'] or 'بدون عنوان'} — {r['chat_id']}" for r in rows) or "گروهی ثبت نشده است.")
        else:
            body = "درخواست ناشناخته."
        title, sep, detail = body.partition("\n")
        actor = html.escape(q.from_user.full_name or "کاربر")
        panel_body = f'<b>{html.escape(title)}</b>\nدرخواست توسط: <a href="tg://user?id={q.from_user.id}">{actor}</a>'
        if sep:
            panel_body += "\n\n" + html.escape(detail)
        await q.edit_message_text(panel_body, reply_markup=panel_footer([]), parse_mode="HTML", disable_web_page_preview=True)
        return

def target_mention(user) -> str:
    name = html.escape(user.full_name or user.username or str(user.id))
    return f'<a href="tg://user?id={user.id}">{name}</a>'


def persian_digits(value: int) -> str:
    return str(value).translate(str.maketrans("0123456789", "۰۱۲۳۴۵۶۷۸۹"))


def lock_notice_reason(reason: str) -> str:
    """Human-readable reason used in automatic moderation notices."""
    if reason == "link":
        return "لینک‌های نامناسب"
    label = LOCK_REASON_LABELS.get(reason, "گروه")
    return f"قفل {label}"


def lock_warning_text(user, reason: str, count: int, kicked: bool = False, kick_failed: bool = False) -> str:
    """Build a concise clickable warning naming the exact lock and Persian count."""
    if reason == "link":
        message = f"{target_mention(user)} به دلیل لینک‌های نامناسب اخطار گرفت. تعداد اخطار: {persian_digits(count)}."
    else:
        label = LOCK_REASON_LABELS.get(reason, "گروه")
        message = f"{target_mention(user)} به دلیل قفل {label} اخطار گرفت. تعداد اخطار: {persian_digits(count)}."
    if kicked:
        return message + " به دلیل رسیدن به حد اخطار از گروه اخراج شد."
    if kick_failed:
        return message + " اما اخراج از گروه انجام نشد؛ دسترسی ربات به اخراج اعضا را بررسی کنید."
    return message


def lock_action_notice(user, reason: str, action: int) -> str:
    """Build success notices only for moderation actions that need a group notice."""
    subject = f"کاربر گرامی {target_mention(user)}"
    cause = lock_notice_reason(reason)
    if action == 2:
        return f"{subject} به دلیل {cause} از گروه مسدود شد."
    if action == 4:
        return f"{subject} به دلیل {cause} در گروه برای ۱۰ دقیقه سکوت شد."
    return ""


def normalize_user_id_digits(value: str) -> str:
    """Convert Persian and Arabic-Indic numerals to ASCII digits."""
    return str(value).translate(str.maketrans(
        "۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩",
        "01234567890123456789",
    ))


def mute_duration(args: list[str], has_reply: bool = False) -> tuple[Optional[int], str]:
    """No duration means permanent mute; a bare number means minutes."""
    values = list(args or [])
    if not has_reply and values:
        first = values[0].lstrip("@")
        if first.isdigit() or (values[0].startswith("@") and re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{4,31}", first)):
            values = values[1:]

    number_words = {
        "یک": 1, "يک": 1, "اول": 1,
        "دو": 2, "سه": 3, "چهار": 4, "پنج": 5,
        "شش": 6, "شیش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10,
        "یازده": 11, "دوازده": 12, "سیزده": 13, "چهارده": 14, "پانزده": 15,
        "شانزده": 16, "هفده": 17, "هجده": 18, "نوزده": 19, "بیست": 20,
    }
    hour_units = ("ساعت", "ساعته", "ساعتی", "ساعتها", "ساعت ها", "h", "hr", "hrs", "hour", "hours")
    minute_units = ("دقیقه", "دقیقه ای", "دقیقه‌ای", "دقیقهها", "دقیقه ها", "m", "min", "mins", "minute", "minutes")

    for index, token in enumerate(values):
        normalized = normalize_text_command(token.strip())
        compact = normalize_user_id_digits(normalized)
        match = re.fullmatch(r"(\d+)(m|min|mins|minute|minutes|h|hr|hrs|hour|hours)?", compact)
        if match:
            amount = max(1, int(match.group(1)))
            unit = match.group(2) or ""
        elif normalized in number_words:
            amount = number_words[normalized]
            unit = ""
        else:
            continue

        next_unit = normalize_text_command(values[index + 1]) if index + 1 < len(values) else ""
        is_hours = unit in ("h", "hr", "hrs", "hour", "hours") or next_unit in hour_units
        total = min(max(amount * 60 if is_hours else amount, 1), 525600)
        if is_hours:
            return total, f"{persian_digits(amount)} ساعت"
        return total, f"{persian_digits(amount)} دقیقه"

    return 10, "۱۰ دقیقه"


async def resolve_target(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """Resolve an explicit ID/username before ever falling back to the reply author."""
    message, chat = update.effective_message, update.effective_chat
    if not message or not chat:
        return None

    reference_pattern = r"(?<![A-Za-z0-9_])@[A-Za-z][A-Za-z0-9_]{4,31}(?![A-Za-z0-9_])|(?<!\d)[0-9۰-۹٠-٩]{5,}(?!\d)"

    # An explicit text-mention always identifies its embedded user object.
    replied = message.reply_to_message
    if replied:
        for entity in (replied.entities or []):
            if entity.type == MessageEntity.TEXT_MENTION and entity.user:
                return entity.user

        replied_text = replied.text or replied.caption or ""
        match = re.search(reference_pattern, replied_text)
        if match:
            # Do not fall back to replied.from_user when an explicit reference
            # was supplied but could not be resolved: that author may be the
            # administrator who typed the ID/username, not the intended target.
            return await resolve_user_reference(match.group(0), chat.id, context)

        # Only a reply with no explicit ID/username targets the message author.
        if replied.from_user:
            return replied.from_user

    for entity in (message.entities or []):
        if entity.type == MessageEntity.TEXT_MENTION and entity.user:
            return entity.user

    # Support both Telegram slash-command arguments and Persian text aliases.
    for argument in (context.args or []):
        candidate = argument.strip().strip(".,;:()[]{}")
        if candidate.startswith("@") or normalize_user_id_digits(candidate).isdigit():
            return await resolve_user_reference(candidate, chat.id, context)

    # Some clients/entities may not populate context.args consistently.
    # Parse only the text after the first command/alias word to avoid treating
    # an unrelated number in the command label as a user ID.
    command_text = message.text or ""
    parts = command_text.split(maxsplit=1)
    if len(parts) > 1:
        match = re.search(reference_pattern, parts[1])
        if match:
            return await resolve_user_reference(match.group(0), chat.id, context)

    return None


async def resolve_user_reference(raw: str, chat_id: int, context: ContextTypes.DEFAULT_TYPE):
    """Resolve a numeric Telegram ID or a previously-seen group username."""
    raw = raw.strip().rstrip(",")
    cached_user = None
    if raw.startswith("@"):
        username = raw[1:].casefold()
        if not re.fullmatch(r"[a-z][a-z0-9_]{4,31}", username):
            return None
        with db() as c:
            cached_user = c.execute(
                "SELECT user_id,username,full_name FROM seen_members "
                "WHERE chat_id=? AND lower(username)=?",
                (chat_id, username),
            ).fetchone()
        if not cached_user:
            return None
        user_id = int(cached_user["user_id"])
    else:
        normalized_id = normalize_user_id_digits(raw)
        if not normalized_id.isdigit() or int(normalized_id) <= 0:
            return None
        user_id = int(normalized_id)
        with db() as c:
            cached_user = c.execute(
                "SELECT user_id,username,full_name FROM seen_members WHERE chat_id=? AND user_id=?",
                (chat_id, user_id),
            ).fetchone()

    try:
        return (await context.bot.get_chat_member(chat_id, user_id)).user
    except TelegramError:
        if not cached_user:
            return None
        from telegram import User
        return User(
            id=user_id,
            first_name=(cached_user["full_name"] or "") or str(user_id),
            is_bot=False,
            username=cached_user["username"],
        )


async def target_or_silent(update: Update, context: ContextTypes.DEFAULT_TYPE, protect_group_admins: bool = False):
    if not await require_admin(update, context):
        return None
    target = await resolve_target(update, context)
    if not target and update.effective_message:
        await update.effective_message.reply_text(
            "کاربر را با ریپلای، آیدی عددی یا @username مشخص کن. "
            "برای یوزرنیم، کاربر باید قبلاً در گروه شناسایی شده باشد."
        )
        return None
    if target and protect_group_admins:
        try:
            member = await context.bot.get_chat_member(update.effective_chat.id, target.id)
        except TelegramError:
            await update.effective_message.reply_text(
                "نقش کاربر در گروه قابل بررسی نیست؛ اقدامی انجام نشد."
            )
            return None
        if member.status in (ChatMemberStatus.ADMINISTRATOR, "creator"):
            await update.effective_message.reply_text(
                f"{target_mention(target)} مدیر گروه است و قابل مدیریت نیست.",
                parse_mode="HTML",            )
            return None
    return target


def record_moderation(chat_id: int, user, kind: str, until=None) -> None:
    until_text = until.isoformat() if hasattr(until, "isoformat") else None
    with db() as c:
        c.execute("INSERT INTO moderation_records(chat_id,user_id,kind,until_at,username,full_name,updated_at) VALUES(?,?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(chat_id,user_id,kind) DO UPDATE SET until_at=excluded.until_at,username=excluded.username,full_name=excluded.full_name,updated_at=CURRENT_TIMESTAMP", (chat_id,user.id,kind,until_text,getattr(user,"username",None),getattr(user,"full_name","") or ""))
        c.commit()


def forget_moderation(chat_id: int, user_id: int, kind: str) -> None:
    with db() as c:
        c.execute("DELETE FROM moderation_records WHERE chat_id=? AND user_id=? AND kind=?", (chat_id,user_id,kind))
        c.commit()


async def restore_member_permissions(bot, chat_id: int, user_id: int) -> None:
    """Remove a member-specific restriction while respecting the group's default permissions."""
    chat = await bot.get_chat(chat_id)
    defaults = getattr(chat, "permissions", None)
    permission_fields = (
        "can_send_messages",
        "can_send_audios",
        "can_send_documents",
        "can_send_photos",
        "can_send_videos",
        "can_send_video_notes",
        "can_send_voice_notes",
        "can_send_polls",
        "can_send_other_messages",
        "can_add_web_page_previews",
    )
    # Restore the group's actual defaults, not a partial permission object.
    # This clears every media/text restriction applied specifically to the member
    # without overriding restrictions configured for the whole group.
    restored = {
        field: (getattr(defaults, field, True) is not False) if defaults else True
        for field in permission_fields
    }
    await bot.restrict_chat_member(
        chat_id,
        user_id,
        permissions=ChatPermissions(**restored),
        use_independent_chat_permissions=True,
    )
    member = await bot.get_chat_member(chat_id, user_id)
    if member.status == ChatMemberStatus.RESTRICTED:
        actual = getattr(member, "can_send_messages", None)
        expected = restored["can_send_messages"]
        if actual is False or (expected and actual is False):
            raise RuntimeError("Telegram still reports this member as unable to send messages")


async def known_moderation_members(chat_id: int, context, kind: str) -> list[dict]:
    with db() as c:
        rows=c.execute("SELECT user_id,username,full_name,until_at FROM moderation_records WHERE chat_id=? AND kind=?",(chat_id,kind)).fetchall()
        seen=c.execute("SELECT user_id,username,full_name FROM seen_members WHERE chat_id=?",(chat_id,)).fetchall()
    found={}
    for r in rows:
        uid=int(r["user_id"])
        try:
            current=await context.bot.get_chat_member(chat_id,uid)
            active=(current.status==ChatMemberStatus.KICKED) if kind=="ban" else (current.status==ChatMemberStatus.RESTRICTED and not getattr(current,"can_send_messages",True))
            if active: found[uid]=dict(r)
            else: forget_moderation(chat_id,uid,kind)
        except TelegramError:
            found[uid]=dict(r)
    # Do not rebuild the mute list from seen_members: doing so resurrects
    # entries after an administrator has explicitly removed their mute record.
    # Bot-issued mutes are tracked in moderation_records and verified above.
    if kind == "ban":
        for member in seen:
            uid=int(member["user_id"])
            try:
                status=await context.bot.get_chat_member(chat_id,uid)
                if status.status==ChatMemberStatus.KICKED:
                    found[uid]={"user_id":uid,"username":member["username"],"full_name":member["full_name"],"until_at":None}
            except TelegramError:
                continue
    return list(found.values())


def moderation_member_link(row: dict) -> str:
    name=html.escape((row.get("full_name") or "").strip() or ("@"+row["username"] if row.get("username") else str(row["user_id"])))
    if row.get("username"): name += " (@" + html.escape(row["username"]) + ")"
    return f'<a href="tg://user?id={int(row["user_id"])}">{name}</a> <code>{int(row["user_id"])}</code>'


async def moderation_list_command(update: Update, context: ContextTypes.DEFAULT_TYPE, kind: str) -> None:
    if not await require_admin(update,context): return
    rows=await known_moderation_members(update.effective_chat.id,context,kind)
    title="افراد سکوت‌شده" if kind=="mute" else "افراد بن‌شده"
    if not rows:
        await update.effective_message.reply_text(title+": فهرستی ثبت یا شناسایی نشد.")
        return
    now=datetime.now(timezone.utc); lines=[]
    for i,row in enumerate(rows[:80],1):
        extra=" | بن ثبت‌شده"
        until=row.get("until_at")
        if kind=="mute":
            if isinstance(until,str):
                try: until=datetime.fromisoformat(until)
                except ValueError: until=None
            if until and getattr(until,"tzinfo",None) is None: until=until.replace(tzinfo=timezone.utc)
            extra=f" | باقی‌مانده: {persian_digits(max(0,int((until-now).total_seconds()//60)))} دقیقه" if until else " | مدت نامشخص"
        lines.append(f"{persian_digits(i)}. {moderation_member_link(row)}{extra}")
    await update.effective_message.reply_text(title+":\n"+"\n".join(lines)+f"\n\nتعداد: {persian_digits(len(rows))}",parse_mode="HTML",disable_web_page_preview=True)


async def clear_moderation_list(update: Update, context: ContextTypes.DEFAULT_TYPE, kind: str) -> None:
    if not await require_admin(update,context): return
    chat_id=update.effective_chat.id; rows=await known_moderation_members(chat_id,context,kind)
    success=failed=0
    for row in rows:
        uid=int(row["user_id"])
        try:
            member=await context.bot.get_chat_member(chat_id,uid)
            if member.status in (ChatMemberStatus.ADMINISTRATOR,"creator"):
                failed+=1; continue
            if kind=="mute":
                await restore_member_permissions(context.bot, chat_id, uid)
            else:
                await context.bot.unban_chat_member(chat_id,uid,only_if_banned=True)
            forget_moderation(chat_id,uid,kind); success+=1
        except (TelegramError, RuntimeError) as exc:
            LOG.warning("Bulk %s clear failed for %s in %s: %s",kind,uid,chat_id,exc); failed+=1
    await update.effective_message.reply_text(f"پاکسازی فهرست {'سکوت' if kind=='mute' else 'بن'} انجام شد.\nموفق: {persian_digits(success)} | ناموفق/غیرقابل‌دسترسی: {persian_digits(failed)}")


async def list_mutes_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await moderation_list_command(update,context,"mute")
async def list_bans_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await moderation_list_command(update,context,"ban")
async def clear_mutes_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await clear_moderation_list(update,context,"mute")
async def clear_bans_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await clear_moderation_list(update,context,"ban")


async def list_warnings_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update,context): return
    with db() as c:
        rows=c.execute("SELECT w.user_id,w.count,s.username,s.full_name FROM warnings w LEFT JOIN seen_members s ON s.chat_id=w.chat_id AND s.user_id=w.user_id WHERE w.chat_id=? AND w.count>0 ORDER BY w.count DESC,w.user_id LIMIT 80",(update.effective_chat.id,)).fetchall()
    if not rows:
        await update.effective_message.reply_text("فهرست اخطارها خالی است."); return
    lines=[f"{persian_digits(i)}. {moderation_member_link(dict(row))} | اخطار: {persian_digits(row['count'])}" for i,row in enumerate(rows,1)]
    await update.effective_message.reply_text("فهرست اخطارها:\n"+"\n".join(lines),parse_mode="HTML",disable_web_page_preview=True)


async def clear_warnings_list_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update,context): return
    with db() as c:
        cur=c.execute("DELETE FROM warnings WHERE chat_id=?",(update.effective_chat.id,)); c.commit()
    await update.effective_message.reply_text(f"اخطارهای ثبت‌شده پاک شد: {persian_digits(cur.rowcount)} مورد.")


def warning_settings(chat_id: int) -> tuple[int,str,int]:
    row=settings(chat_id)
    return max(3,min(10,int(row.get("warning_limit",3) or 3))), (row.get("warning_action") if row.get("warning_action") in ("kick","mute") else "kick"), max(1,min(14400,int(row.get("warning_mute_minutes",60) or 60)))


async def register_warning(chat_id: int, user, bot) -> tuple[int, bool, str]:
    """Record a warning and apply the configured action when the threshold is reached."""
    limit, action, minutes = warning_settings(chat_id)
    with db() as c:
        c.execute(
            "INSERT INTO warnings(chat_id,user_id,count) VALUES(?,?,1) "
            "ON CONFLICT(chat_id,user_id) DO UPDATE SET count=count+1",
            (chat_id, user.id),
        )
        row = c.execute(
            "SELECT count FROM warnings WHERE chat_id=? AND user_id=?",
            (chat_id, user.id),
        ).fetchone()
        c.commit()
    count = int(row["count"]) if row else 1
    if count < limit:
        return count, False, action

    try:
        if action == "mute":
            until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
            await bot.restrict_chat_member(
                chat_id,
                user.id,
                permissions=ChatPermissions(
                    can_send_messages=False,
                    can_send_audios=False,
                    can_send_documents=False,
                    can_send_photos=False,
                    can_send_videos=False,
                    can_send_video_notes=False,
                    can_send_voice_notes=False,
                    can_send_polls=False,
                    can_send_other_messages=False,
                    can_add_web_page_previews=False,
                ),
                until_date=until,
            )
            record_moderation(chat_id, user, "mute", until)
        else:
            await bot.ban_chat_member(chat_id, user.id)
            await bot.unban_chat_member(chat_id, user.id, only_if_banned=True)
        return count, True, action
    except TelegramError as exc:
        LOG.warning("Warning threshold action failed for user %s in group %s: %s", user.id, chat_id, exc)
        return count, False, action


async def warn_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context, protect_group_admins=True)
    if not target:
        return
    count, completed, action = await register_warning(
        update.effective_chat.id, target, context.bot
    )
    limit, _, minutes = warning_settings(update.effective_chat.id)
    if completed and action == "mute":
        message = (
            f"{target_mention(target)} به حد اخطار رسید و برای "
            f"{persian_digits(minutes)} دقیقه سکوت شد."
        )
    elif completed:
        message = f"{target_mention(target)} به حد اخطار رسید و از گروه اخراج شد."
    elif count >= limit:
        message = (
            f"اخطار {target_mention(target)} ثبت شد ({persian_digits(count)}). "
            "اقدام خودکار انجام نشد؛ دسترسی ربات را بررسی کنید."
        )
    else:
        message = (
            f"به {target_mention(target)} اخطار داده شد. "
            f"تعداد: {persian_digits(count)} از {persian_digits(limit)}."
        )
    await update.effective_message.reply_text(message, parse_mode="HTML")


async def warning_config_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update,context): return
    args=[normalize_user_id_digits(x).casefold() for x in (context.args or [])]
    if not args:
        limit,action,minutes=warning_settings(update.effective_chat.id)
        await update.effective_message.reply_text(f"تنظیم فعلی: {persian_digits(limit)} اخطار | اقدام: {'اخراج' if action=='kick' else 'سکوت '+persian_digits(minutes)+' دقیقه'}\nنمونه: تعداد اخطار ۵ اخراج یا تعداد اخطار ۵ سکوت ۶۰"); return
    try: limit=int(args[0])
    except ValueError:
        await update.effective_message.reply_text("فرمت: تعداد اخطار ۳ تا ۱۰ [اخراج|سکوت دقیقه]"); return
    if not 3<=limit<=10:
        await update.effective_message.reply_text("تعداد اخطار باید بین ۳ تا ۱۰ باشد."); return
    _, current_action, current_minutes = warning_settings(update.effective_chat.id)
    action=current_action; minutes=current_minutes
    if len(args)>1:
        if args[1] in ("سکوت","mute"):
            action="mute"
            if len(args)>2:
                try: minutes=max(1,min(14400,int(args[2])))
                except ValueError:
                    await update.effective_message.reply_text("مدت سکوت را به دقیقه وارد کن؛ نمونه: تعداد اخطار ۵ سکوت ۶۰"); return
        elif args[1] not in ("اخراج","kick"):
            await update.effective_message.reply_text("اقدام باید «اخراج» یا «سکوت» باشد."); return
    with db() as c:
        c.execute("UPDATE group_settings SET warning_limit=?,warning_action=?,warning_mute_minutes=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?",(limit,action,minutes,update.effective_chat.id)); c.commit()
    await update.effective_message.reply_text(f"تنظیم اخطار ذخیره شد: {persian_digits(limit)} اخطار | {'اخراج' if action=='kick' else 'سکوت '+persian_digits(minutes)+' دقیقه'}.")


async def clearwarn_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context, protect_group_admins=True)
    if not target: return
    with db() as c:
        c.execute("DELETE FROM warnings WHERE chat_id=? AND user_id=?", (update.effective_chat.id,target.id))
        c.commit()
    await update.effective_message.reply_text(f"اخطارهای {target_mention(target)} پاک شد.", parse_mode="HTML")


async def mute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context, protect_group_admins=True)
    if not target:
        return
    has_reply = bool(
        update.effective_message
        and (
            update.effective_message.reply_to_message
            or any(entity.type == MessageEntity.TEXT_MENTION for entity in (update.effective_message.entities or []))
        )
    )
    minutes, duration_label = mute_duration(context.args or [], has_reply=has_reply)
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes) if minutes is not None else None
    try:
        mute_permissions = ChatPermissions(
            can_send_messages=False,
            can_send_audios=False,
            can_send_documents=False,
            can_send_photos=False,
            can_send_videos=False,
            can_send_video_notes=False,
            can_send_voice_notes=False,
            can_send_polls=False,
            can_send_other_messages=False,
            can_add_web_page_previews=False,
        )
        if until is None:
            await context.bot.restrict_chat_member(
                update.effective_chat.id, target.id, permissions=mute_permissions
            )
        else:
            await context.bot.restrict_chat_member(
                update.effective_chat.id, target.id,
                permissions=mute_permissions, until_date=until
            )
        record_moderation(update.effective_chat.id,target,"mute",until)
        if minutes is None:
            result_text = f"کاربر{target_mention(target)} به لیست سکوت اضافه شد"
        else:
            result_text = f"کاربر {target_mention(target)} برای {duration_label} سکوت شد."
        await update.effective_message.reply_text(result_text, parse_mode="HTML")
    except TelegramError as exc:
        LOG.warning("Mute failed for user %s in group %s: %s", target.id, update.effective_chat.id, exc)
        await update.effective_message.reply_text("سکوت کاربر انجام نشد.")


async def unmute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context, protect_group_admins=True)
    if not target: return
    chat_id = update.effective_chat.id
    try:
        # Check Telegram's live state first. The member may have been muted
        # manually or by another bot and therefore have no local DB record.
        current = await context.bot.get_chat_member(chat_id, target.id)
        is_muted = (
            current.status == ChatMemberStatus.RESTRICTED
            and not getattr(current, "can_send_messages", True)
        )
        if not is_muted:
            # Remove a stale local entry, but never claim that a mute was lifted
            # when Telegram says the member can already send messages.
            forget_moderation(chat_id, target.id, "mute")
            await update.effective_message.reply_text(
                f"کاربر{target_mention(target)} در لیست سکوت نبود.",
                parse_mode="HTML",
            )
            return

        await restore_member_permissions(context.bot, chat_id, target.id)
        # Delete the record only after Telegram confirms the restriction is gone.
        forget_moderation(chat_id, target.id, "mute")
        await update.effective_message.reply_text(
            f"کاربر{target_mention(target)} از لیست سکوت اخراج شد.",            parse_mode="HTML",
        )
    except (TelegramError, RuntimeError) as exc:
        LOG.warning("Unmute failed for user %s in group %s: %s", target.id, chat_id, exc)
        await update.effective_message.reply_text("رفع سکوت کامل نشد؛ محدودیت هنوز در تلگرام برقرار است یا مجوز ربات کافی نیست.")


async def ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context, protect_group_admins=True)
    if not target: return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id,target.id)
        record_moderation(update.effective_chat.id,target,"ban")
        await update.effective_message.reply_text(f"کاربر {target_mention(target)} مسدود شد.",parse_mode="HTML")
    except TelegramError:
        await update.effective_message.reply_text("مسدودسازی انجام نشد.")


async def unban_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    target = await resolve_target(update, context)
    if not target:
        await update.effective_message.reply_text("برای رفع مسدودی، شناسه عددی یا @username ثبت‌شده را وارد کن.")
        return
    try:
        await context.bot.unban_chat_member(update.effective_chat.id,target.id,only_if_banned=True)
        forget_moderation(update.effective_chat.id,target.id,"ban")
        await update.effective_message.reply_text(f"مسدودی {target_mention(target)} برداشته شد.",parse_mode="HTML")
    except TelegramError:
        await update.effective_message.reply_text("رفع مسدودی انجام نشد.")


async def kick_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context, protect_group_admins=True)
    if not target: return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id,target.id)
        await context.bot.unban_chat_member(update.effective_chat.id,target.id,only_if_banned=True)
        await update.effective_message.reply_text(f"کاربر {target_mention(target)} از گروه اخراج شد.",parse_mode="HTML")
    except TelegramError:
        await update.effective_message.reply_text("اخراج انجام نشد.")

WELCOME_TEXT_DEFAULTS = (
    "سلام {username} به گروه {groupname} خوش آمدید.",
    "درود {username}، به محفل گرم گروه {groupname} خوش آمدید.",
)
WELCOME_CAPTION_DEFAULTS = (
    "درود {username}، به گروه {groupname} خوش آمدید.",
    "سلام {firstname} عزیز؛ خوش آمدی به {groupname}.",
)

def _welcome_templates(raw: str, defaults: tuple[str, ...]) -> str:
    value = (raw or "").strip()
    if not value:
        return "\n".join(defaults)
    parts = [part.strip() for part in re.split(r"\n|\|\|", value) if part.strip()]
    return "\n".join(parts[:20]) if parts else "\n".join(defaults)

def _welcome_media(message):
    if not message:
        return None, None
    if message.photo:
        return "photo", message.photo[-1].file_id
    if message.sticker:
        return "sticker", message.sticker.file_id
    for kind in ("video", "animation", "document", "audio", "voice"):
        item = getattr(message, kind, None)
        if item:
            return kind, item.file_id
    return None, None

def _welcome_render(template: str, chat, member, rules: str, link: str) -> str:
    username = ("@" + member.username) if member.username else member.full_name
    values = {
        "{groupname}": chat.title or "",
        "{firstname}": (member.first_name or "").strip(),
        "{lastname}": (member.last_name or "").strip(),
        "{username}": username,
        "{grouprules}": rules or "قوانین ثبت نشده است",
        "{grouplink}": link or "لینک گروه در دسترس نیست",
        "{userid}": str(member.id),
        "{time}": datetime.now(STATS_TIMEZONE).strftime("%H:%M"),
    }
    for key, value in values.items():
        template = template.replace(key, value)
    return template[:1024]

async def welcome_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    val = 0 if context.args and context.args[0].lower() in ("off","خاموش","0","غیرفعال") else 1
    set_setting(update.effective_chat.id, "welcome", val)
    await update.effective_message.reply_text(f"خوشامدگویی {toggle(val)} شد.")

async def welcome_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    set_setting(update.effective_chat.id, "welcome", 1)
    await update.effective_message.reply_text("خوشامدگویی فعال شد.")

async def welcome_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    set_setting(update.effective_chat.id, "welcome", 0)
    await update.effective_message.reply_text("خوشامدگویی غیرفعال شد.")

async def welcome_set_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    message = update.effective_message
    if not message or not update.effective_chat:
        return
    raw = re.sub(r"(?is)^تنظیم\s+خوشامدگویی\s*", "", message.text or "", count=1).strip()
    reply = message.reply_to_message
    media_type, media_file_id = _welcome_media(reply)
    raw = re.sub(r"^بدون\s+ریپلای\s*", "", raw).strip()
    raw = re.sub(r"^متن\s+تصادفی\s*", "", raw).strip()
    raw = re.sub(r"^با\s+ریپلای\s+رسانه\s*", "", raw).strip()
    raw = re.sub(r"^کپشن\s+تصادفی\s*", "", raw).strip()
    if media_type:
        captions = _welcome_templates(raw or (reply.caption or ""), WELCOME_CAPTION_DEFAULTS)
        with db() as c:
            c.execute(
                "INSERT INTO welcome_messages(chat_id,text_templates,media_type,media_file_id,caption_templates) VALUES(?,?,?,?,?) "
                "ON CONFLICT(chat_id) DO UPDATE SET text_templates='',media_type=excluded.media_type,media_file_id=excluded.media_file_id,caption_templates=excluded.caption_templates,updated_at=CURRENT_TIMESTAMP",
                (update.effective_chat.id, "", media_type, media_file_id, captions),
            )
            c.commit()
        await message.reply_text("رسانه خوشامدگویی و کپشن آن ذخیره شد.")
        return
    if reply:
        await message.reply_text("برای ذخیره رسانه، روی پیام دارای عکس، ویدئو یا فایل ریپلای کن؛ برای متن، دستور را بدون ریپلای بفرست.")
        return
    templates = _welcome_templates(raw, WELCOME_TEXT_DEFAULTS)
    with db() as c:
        c.execute(
            "INSERT INTO welcome_messages(chat_id,text_templates,media_type,media_file_id,caption_templates) VALUES(?,?, '', '', '') "
            "ON CONFLICT(chat_id) DO UPDATE SET text_templates=excluded.text_templates,media_type='',media_file_id='',caption_templates='',updated_at=CURRENT_TIMESTAMP",
            (update.effective_chat.id, templates),
        )
        c.commit()
    await message.reply_text("پیام متنی خوشامدگویی ذخیره شد.")

async def welcome_delete_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    with db() as c:
        c.execute("DELETE FROM welcome_messages WHERE chat_id=?", (update.effective_chat.id,))
        c.commit()
    await update.effective_message.reply_text("پیام خوشامدگویی حذف شد.")

async def filter_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    raw = " ".join(context.args)
    if "|" not in raw:
        await update.effective_message.reply_text("فرمت: /filter کلمه | پاسخ"); return
    keyword, response = [x.strip() for x in raw.split("|",1)]
    if not keyword or not response:
        await update.effective_message.reply_text("کلمه و پاسخ نباید خالی باشند.")
        return
    with db() as c:
        c.execute("INSERT INTO filters(chat_id,keyword,response) VALUES(?,?,?) ON CONFLICT(chat_id,keyword) DO UPDATE SET response=excluded.response",
                  (update.effective_chat.id,keyword.casefold(),response[:800]))
        c.commit()
    await update.effective_message.reply_text("فیلتر ذخیره شد.")

async def filters_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    with db() as c:
        rows = c.execute("SELECT keyword,response FROM filters WHERE chat_id=? ORDER BY keyword LIMIT 40",
                         (update.effective_chat.id,)).fetchall()
    await update.effective_message.reply_text("فیلترهای ثبت‌شده:\n" +
        ("\n".join(f"• {r['keyword']} → {r['response']}" for r in rows) or "فیلتری ثبت نشده است."))

async def lock_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    args = context.args or []
    if len(args) < 2:
        await update.effective_message.reply_text("فرمت: /lock links|forward|flood on|off")
        return
    target, mode = args[0].lower(), args[1].lower()
    keys = {"links":"lock_links","forward":"lock_forward","flood":"anti_flood","لینک":"lock_links","فوروارد":"lock_forward","سیل":"anti_flood"}
    if target not in keys or mode not in ("on","off","روشن","خاموش"):
        await update.effective_message.reply_text("فرمت: /lock links|forward|flood on|off")
        return
    value = 0 if mode in ("off","خاموش") else 1
    set_setting(update.effective_chat.id, keys[target], value)
    await update.effective_message.reply_text(f"قفل {target} {toggle(value)} شد.")

async def unfilter_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    if not context.args:
        await update.effective_message.reply_text("فرمت: /unfilter کلمه")
        return
    keyword = " ".join(context.args).strip().casefold()
    with db() as c:
        cur = c.execute("DELETE FROM filters WHERE chat_id=? AND keyword=?",
                        (update.effective_chat.id, keyword))
        c.commit()
    await update.effective_message.reply_text("فیلتر حذف شد." if cur.rowcount else "این فیلتر پیدا نشد.")

async def report_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    await show_panel(update, context, "stats")

async def subscription_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await require_admin(update, context):
        await show_panel(update, context, "subscription")

async def grant_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("فقط مالک ربات اجازه دارد."); return
    if len(context.args) < 2 or not context.args[0].lstrip("-").isdigit() or not context.args[1].isdigit():
        await update.effective_message.reply_text("فرمت: /grant CHAT_ID روز"); return
    chat_id, days = int(context.args[0]), max(1,min(int(context.args[1]),3650))
    expiry = (datetime.now(timezone.utc)+timedelta(days=days)).isoformat()
    with db() as c:
        c.execute("INSERT INTO subscriptions(chat_id,plan,expires_at,updated_by) VALUES(?,?,?,?) "
                  "ON CONFLICT(chat_id) DO UPDATE SET plan='premium',expires_at=excluded.expires_at,updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP",
                  (chat_id,"premium",expiry,OWNER_ID)); c.commit()
    await update.effective_message.reply_text(f"اشتراک گروه {chat_id} برای {days} روز ثبت شد.")

async def revoke_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("فقط مالک ربات اجازه دارد."); return
    if not context.args or not context.args[0].lstrip("-").isdigit():
        await update.effective_message.reply_text("فرمت: /revoke CHAT_ID"); return
    gid = int(context.args[0])
    with db() as c:
        c.execute("UPDATE subscriptions SET plan='free',expires_at=NULL,updated_by=? WHERE chat_id=?", (OWNER_ID,gid)); c.commit()
    await update.effective_message.reply_text(f"اشتراک ویژه گروه {gid} لغو شد.")

SPAM_PATTERNS = (
    re.compile(r"(?:crypto|casino|betting|giveaway|airdrop|double your money|free prize)", re.I),
)

async def cached_admin_ids(chat_id: int, bot) -> set[int]:
    now = time.monotonic()
    cached = ADMIN_CACHE.get(chat_id)
    if cached and now - cached[0] < 60:
        return cached[1]
    admins = await bot.get_chat_administrators(chat_id)
    ids = {m.user.id for m in admins}
    ADMIN_CACHE[chat_id] = (now, ids)
    return ids

async def preinstall_gate(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, user, message = update.effective_chat, update.effective_user, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    if await is_group_installed(chat.id):
        if user and message and message.text and (message.text.startswith("/") or resolve_text_alias(message.text) is not None):
            try:
                member = await context.bot.get_chat_member(chat.id, user.id)
                admin_sender = member.status in (ChatMemberStatus.ADMINISTRATOR, "creator") or is_owner(user.id)
            except TelegramError:
                admin_sender = False
            if admin_sender and not await is_channel_member(user.id, context.bot):
                await channel_join_prompt(message)
                raise ApplicationHandlerStop
        return
    if user and is_owner(user.id) and message and message.text:
        raw = normalize_text_command(message.text)
        if raw == "نصب" or raw.startswith("/install"):
            return
    # Before installation or after expiry, the bot remains silent in this group.
    raise ApplicationHandlerStop

async def delete_join_leave_service_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Automatically remove Telegram's own join/leave notices in installed groups."""
    message = update.effective_message
    chat = update.effective_chat
    if not message or not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    if not await is_group_installed(chat.id):
        return
    # Deliberately target only join/leave service notices. Welcome messages sent
    # by this bot and pin/unpin notices are not included.
    if not (getattr(message, "new_chat_members", None) or getattr(message, "left_chat_member", None) or getattr(message, "pinned_message", None)):
        return
    try:
        await message.delete()
    except TelegramError as exc:
        LOG.warning("Could not delete join/leave service message in group %s: %s", chat.id, exc)


async def pin_message_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, user, message = update.effective_chat, update.effective_user, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not user or not message:
        return
    raw = normalize_text_command(message.text or "")
    is_sanjagh = raw == "سنجاق"
    denied_text = (
        "● شما در گروه دسترسی سنجاق کردن غیر فعال است"
        if is_sanjagh else "● شما دسترسی پین کردن در گروه غیر فعال است"
    )
    if not await is_group_admin(update, context):
        return
    if not await is_group_installed(chat.id):
        return
    if not await is_channel_member(user.id, context.bot):
        await channel_join_prompt(message)
        return
    if not await bot_feature_allowed(chat.id, user.id, "pin", context.bot):
        await message.reply_text(f"<b>{html.escape(denied_text)}</b>", parse_mode="HTML")
        return
    target = message.reply_to_message
    if not target:
        await message.reply_text("برای سنجاق‌کردن، روی پیام موردنظر ریپلای کن و بنویس «پین» یا «سنجاق».")
        return
    try:
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
        if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator") or not getattr(bot_member, "can_pin_messages", False):
            await message.reply_text("ربات باید مدیر گروه و دارای دسترسی سنجاق‌کردن پیام‌ها باشد.")
            return
        await context.bot.pin_chat_message(chat_id=chat.id, message_id=target.message_id, disable_notification=True)
    except TelegramError as exc:
        LOG.warning("Could not pin message %s in group %s: %s", target.message_id, chat.id, exc)
        await message.reply_text("سنجاق‌کردن پیام انجام نشد؛ دسترسی ربات و امکان سنجاق این پیام را بررسی کن.")
        return
    success_text = "● پیام مورد نظر سنجاق شد" if is_sanjagh else "● پیام مورد نظر پین شد"
    await message.reply_text(f"<b>{html.escape(success_text)}</b>", parse_mode="HTML")


async def hacker_lock_enable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    if not await require_admin(update, context):
        return
    ensure_group(chat.id, chat.title or "")
    with db() as c:
        c.execute("UPDATE group_settings SET hacker_lock_enabled=1,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (chat.id,))
        c.commit()
    await message.reply_text("● هکر هوشمند فعال شد")


async def hacker_lock_disable_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, message = update.effective_chat, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not message:
        return
    if not await require_admin(update, context):
        return
    ensure_group(chat.id, chat.title or "")
    with db() as c:
        c.execute("UPDATE group_settings SET hacker_lock_enabled=0,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?", (chat.id,))
        c.commit()
    await message.reply_text("● هکر هوشمند غیرفعال شد")


async def moderation_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, chat = update.effective_message, update.effective_chat
    # Prefer the sender attached to the message itself; this is the Telegram
    # profile object whose public username is displayed in the message header.
    user = (getattr(msg, "from_user", None) if msg else None) or update.effective_user
    if not msg or not chat or not user or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    if not await is_group_installed(chat.id):
        return
    if user.is_bot:
        return
    ensure_group(chat.id, chat.title or "")
    with db() as c:
        c.execute("INSERT INTO seen_members(chat_id,user_id,username,full_name) VALUES(?,?,?,?) "
                  "ON CONFLICT(chat_id,user_id) DO UPDATE SET username=excluded.username,full_name=excluded.full_name",
                  (chat.id,user.id,user.username,user.full_name or ""))
        c.commit()
    s = settings(chat.id)
    now_utc = datetime.now(timezone.utc)
    local_day = now_utc.astimezone(STATS_TIMEZONE).date().isoformat()
    with db() as c:
        c.execute("UPDATE activity SET messages=messages+1,last_seen=? WHERE chat_id=?",
                  (now_utc.isoformat(),chat.id))
        c.execute(
            "INSERT INTO daily_user_activity(chat_id,user_id,activity_date,messages,username,full_name,last_seen) "
            "VALUES(?,?,?,1,?,?,?) ON CONFLICT(chat_id,user_id,activity_date) DO UPDATE SET "
            "messages=messages+1,username=excluded.username,full_name=excluded.full_name,last_seen=excluded.last_seen",
            (chat.id,user.id,local_day,user.username,user.full_name or "",now_utc.isoformat()))
        c.commit()
    if is_owner(user.id):
        return
    # Cache the admin roster so normal messages do not each trigger a Telegram API call.
    # If the roster cannot be refreshed, fail safe and do not moderate this message.
    try:
        admin_ids = await cached_admin_ids(chat.id, context.bot)
    except TelegramError as exc:
        # If the full admin roster endpoint is temporarily unavailable, retry
        # only this sender's status instead of silently disabling every lock.
        LOG.warning("Could not refresh admin list for %s; checking sender directly: %s", chat.id, exc)
        try:
            sender_member = await context.bot.get_chat_member(chat.id, user.id)
            if sender_member.status in (ChatMemberStatus.ADMINISTRATOR, "creator"):
                return
        except TelegramError as member_exc:
            LOG.warning("Could not verify sender %s in %s; moderation skipped: %s", user.id, chat.id, member_exc)
            return
    else:
        if user.id in admin_ids:
            return
    # A visually confirmed sticker is remembered globally for this bot's
    # managed groups. Check the durable unique ID before burst/repeat logic.
    sticker = getattr(msg, "sticker", None)
    sticker_unique_id = getattr(sticker, "file_unique_id", None) if sticker else None
    if sticker_unique_id:
        with db() as c:
            known_sticker = c.execute(
                "SELECT 1 FROM blocked_sticker_ids WHERE file_unique_id=?",
                (sticker_unique_id,),
            ).fetchone()
        if known_sticker:
            LOG.info("Moderation decision chat=%s reason=known_blocked_sticker action=delete", chat.id)
            try:
                await context.bot.delete_message(chat.id, msg.message_id)
                with db() as c:
                    c.execute("UPDATE activity SET deleted=deleted+1 WHERE chat_id=?", (chat.id,))
                    c.commit()
            except TelegramError as exc:
                LOG.warning("Could not delete known blocked sticker in chat=%s: %s", chat.id, exc)
            return

        # Only the visual sexual-content score can seed the shared blocklist.
        # OCR/caption profanity, repeated use, and provider errors never do.
        if await image_contains_profanity(context.bot, msg, sexual_only=True):
            with db() as c:
                c.execute(
                    "INSERT OR IGNORE INTO blocked_sticker_ids(file_unique_id,category,threshold_used) "
                    "VALUES(?, 'sexual_content', ?)",
                    (sticker_unique_id, float(os.getenv("PULSE_IMAGE_SEXUAL_THRESHOLD", "0.80"))),
                )
                c.commit()
            LOG.info("Moderation decision chat=%s reason=new_blocked_sticker action=delete", chat.id)
            try:
                await context.bot.delete_message(chat.id, msg.message_id)
                with db() as c:
                    c.execute("UPDATE activity SET deleted=deleted+1 WHERE chat_id=?", (chat.id,))
                    c.commit()
            except TelegramError as exc:
                LOG.warning("Could not delete newly blocked sticker in chat=%s: %s", chat.id, exc)
            return

    if await enforce_force_join(msg, chat, user, context):
        return
    text = msg.text or msg.caption or ""
    key = (chat.id,user.id)
    now = time.monotonic()
    q = USER_ACTIVITY[key]
    q.append(now)
    while q and now-q[0] > FLOOD_WINDOW:
        q.popleft()
    # Keep message IDs briefly so confirmed repeat bursts can remove earlier
    # messages as well as the message that crosses the detection threshold.
    spam_activity = SPAM_MESSAGE_ACTIVITY[key]
    normalized_text = re.sub(r"\s+", " ", text.casefold()).strip()[:180] if text.strip() else ""
    current_signature = media_signature(msg)
    spam_activity.append((now, normalized_text, current_signature, msg.message_id))
    while spam_activity and now - spam_activity[0][0] > 30.0:
        spam_activity.popleft()
    while len(spam_activity) > 12:
        spam_activity.popleft()
    delete_message_ids: list[int] = []
    reason: Optional[str] = None
    action = 0
    matched_locks = message_lock_matches(msg, text)
    # A message containing another user's username must use the exact action
    # selected for the username lock, even when broader text/link locks also
    # match the same message.
    # Special members bypass content locks temporarily; anti-flood, anti-spam
    # and AI moderation remain active as separate safety protections.
    special_exempt = is_special_member(chat.id, user.id)
    if special_exempt:
        matched_locks = []
    if "username" in matched_locks:
        matched_locks = ["username"] + [key for key in matched_locks if key != "username"]
    forward_origin = getattr(msg, "forward_origin", None)
    origin_type = getattr(forward_origin, "type", "") if forward_origin is not None else ""
    origin_type = getattr(origin_type, "value", origin_type)
    origin_type = str(origin_type).lower().rsplit(".", 1)[-1]
    forward_matches = (not special_exempt) and bool(forward_origin) and (
        bool(s.get("forward_all_enabled", 0))
        or (bool(s.get("forward_channel_enabled", 0)) and origin_type == "channel")
        or (bool(s.get("forward_user_enabled", 0)) and origin_type in ("user", "hidden_user"))
    )
    if forward_matches:
        reason, action = "forward_status", 1
    else:
        if forward_origin is not None:
            matched_locks = [lock_key for lock_key in matched_locks if lock_key != "forward"]
        reason, action = select_message_lock_action(matched_locks, s)
    if "username" in matched_locks and not reason:
        LOG.warning(
            "Username detected but username lock is disabled in chat=%s (configured_action=%s)",
            chat.id, s.get("lock_username_action", 0),
        )
    if not reason and s.get("anti_flood",1) and len(q) >= FLOOD_LIMIT:
        reason, action = "flood", 1
    if not reason and s.get("anti_spam",1):
        # Layer 1: local text/caption signals; no network call or media download.
        if text_spam_reason(text):
            reason, action = "spam", int(s.get("anti_spam_action", 1) or 0)
        else:
            # Layer 2: inspect visible text inside supported media. Photos,
            # GIFs/animations, videos and stickers are checked by local OCR.
            # The media type itself is never considered spam.
            if message_media_types(msg) and await image_contains_profanity(
                context.bot, msg, spam_only=True
            ):
                reason, action = "media_spam", int(s.get("anti_spam_action", 1) or 0)
            # Layer 3: repeated identical text from the same sender.
            if not reason:
                repeats = REPEAT_ACTIVITY[key]
                if normalized_text:
                    repeats.append(normalized_text)
                    while len(repeats)>4: repeats.popleft()
                    delete_message_ids = repeated_burst_message_ids(spam_activity, text=normalized_text)
                    if delete_message_ids:
                        reason, action = "repeat", int(s.get("anti_spam_action", 1) or 0)
            # Layer 4: repeated identical media, including GIF/animation files.
            # Three matching messages in a short window are required.
            if not reason:
                signature = current_signature
                if signature:
                    media_repeats = MEDIA_REPEAT_ACTIVITY[key]
                    media_repeats.append((now, signature))
                    while media_repeats and now - media_repeats[0][0] > 30.0:
                        media_repeats.popleft()
                    delete_message_ids = repeated_burst_message_ids(spam_activity, signature=signature)
                    if delete_message_ids:
                        reason, action = "media_repeat", int(s.get("anti_spam_action", 1) or 0)
    # The umbrella media lock is content-based: it scans supported image/GIF/
    # sticker payloads for visible profanity, but never blocks media by type.
    # The separate profanity lock keeps its existing behavior. Scan failures
    # are fail-open, so healthy media is not deleted because a provider failed.
    media_action = int(s.get("lock_media_action", 0) or 0)
    profanity_action = int(s.get("lock_profanity_action", 0) or 0)
    if not reason and message_media_types(msg) and (media_action or profanity_action):
        if await image_contains_profanity(context.bot, msg):
            reason = "media_profanity" if media_action else "profanity"
            action = media_action or profanity_action
    # AI evaluates message content and URLs only; it never identifies a person as a hacker.
    # The dedicated hacker lock acts only on high-confidence spam/scam/phishing/malware results.
    ai_result = None
    if not reason and text.strip() and int(s.get("hacker_lock_enabled", 0) or 0):
        ai_result = await analyze_message(text)
        if ai_result and ai_result.confidence >= 0.94 and ai_result.category in ("spam", "scam", "phishing", "malware"):
            reason = "hacker_lock"
            action = int(s.get("hacker_lock_action", 0) or 0)
            LOG.info("Hacker lock matched chat=%s user=%s category=%s confidence=%.2f action=%s", chat.id, user.id, ai_result.category, ai_result.confidence, action)
    # General AI moderation remains independent and preserves its previous behavior.
    if not reason and text.strip() and s.get("ai_moderation", 1):
        if ai_result is None:
            ai_result = await analyze_message(text)
        if ai_result and ai_result.confidence >= 0.94:
            if ai_result.category in ("spam", "scam", "phishing", "malware"):
                reason, action = "ai_spam", 1
            elif ai_result.category in ("harassment", "threat", "sexual_content"):
                reason, action = "ai_content", 1
            if reason:
                LOG.info(
                    "AI moderation matched chat=%s user=%s category=%s confidence=%.2f",
                    chat.id, user.id, ai_result.category, ai_result.confidence,
                )
    if reason:
        # Record every deletion/moderation cause, not only configured content locks.
        # This makes independent paths (flood, spam, AI, and content locks)
        # distinguishable in Railway logs without storing message contents.
        LOG.info(
            "Moderation decision chat=%s reason=%s action=%s matched_locks=%s media_types=%s",
            chat.id, reason, action, matched_locks, message_media_types(msg),
        )
    if reason in ("spam", "media_spam", "repeat", "media_repeat", "ai_spam", "hacker_lock"):
        signal_reason = {"spam": "الگوی پیام تبلیغاتی/اسپم", "media_spam": "متن اسپم شناسایی‌شده در رسانه", "repeat": "تکرار پیام", "media_repeat": "تکرار رسانه", "ai_spam": "تشخیص اسپم با اطمینان بالا", "hacker_lock": "پیوند یا محتوای مشکوک با اطمینان بالا"}[reason]
        with db() as c:
            c.execute(
                "INSERT INTO tabchi_signals(chat_id,user_id,username,full_name,reason,last_seen) "
                "VALUES(?,?,?,?,?,CURRENT_TIMESTAMP) ON CONFLICT(chat_id,user_id) DO UPDATE SET "
                "username=excluded.username,full_name=excluded.full_name,reason=excluded.reason,last_seen=CURRENT_TIMESTAMP",
                (chat.id, user.id, user.username, user.full_name or "", signal_reason),
            )
            c.commit()
    if not reason:
        # Exact keyword filters are local lookups and never call AI.
        if text:
            with db() as c:
                row = c.execute("SELECT response FROM filters WHERE chat_id=? AND ? LIKE '%'||keyword||'%' LIMIT 1",
                                (chat.id,text.casefold())).fetchone()
            if row:
                try: await msg.reply_text(row["response"])
                except TelegramError: pass
        return
    if action == 1:
        try:
            # Confirmed repeat bursts are removed as a whole, including the first message.
            targets = list(dict.fromkeys(delete_message_ids or [msg.message_id]))
            deleted_count = 0
            for message_id in targets:
                try:
                    await context.bot.delete_message(chat.id, message_id)
                    deleted_count += 1
                except TelegramError as exc:
                    LOG.warning(
                        "Could not delete burst message %s for %s in %s: %s",
                        message_id, reason, chat.id, exc,
                    )
            if deleted_count:
                with db() as c:
                    c.execute("UPDATE activity SET deleted=deleted+? WHERE chat_id=?", (deleted_count, chat.id))
                    c.commit()
        except TelegramError as exc:
            LOG.warning("Could not delete message for %s in %s: %s", reason, chat.id, exc)
        # A lock configured as "delete message" must do nothing else:
        # no group notice, warning, mute, ban, or follow-up Telegram request.
        if action == 1:
            return
    try:
        if action == 2:
            await context.bot.ban_chat_member(chat.id, user.id)
            record_moderation(chat.id, user, "ban")
            await context.bot.send_message(
                chat.id, lock_action_notice(user, reason, action), parse_mode="HTML"
            )
        elif action == 3:
            count, completed, warning_action = await register_warning(chat.id,user,context.bot)
            if completed and warning_action == "mute":
                warning_text = f"{target_mention(user)} به دلیل رسیدن به حد اخطار برای {persian_digits(warning_settings(chat.id)[2])} دقیقه سکوت شد."
            else:
                warning_text = lock_warning_text(user,reason,count,kicked=completed and warning_action=="kick",kick_failed=(count>=warning_settings(chat.id)[0] and not completed))
            await context.bot.send_message(chat.id, warning_text, parse_mode="HTML")
        elif action == 4:
            minutes = FLOOD_MUTE_MINUTES if reason == "flood" else 10
            until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
            await context.bot.restrict_chat_member(
                chat.id,
                user.id,
                permissions=ChatPermissions(
                    can_send_messages=False,
                    can_send_audios=False,
                    can_send_documents=False,
                    can_send_photos=False,
                    can_send_videos=False,
                    can_send_video_notes=False,
                    can_send_voice_notes=False,
                    can_send_polls=False,
                    can_send_other_messages=False,
                    can_add_web_page_previews=False,
                ),
                until_date=until,
            )
            await context.bot.send_message(
                chat.id, lock_action_notice(user, reason, action), parse_mode="HTML"
            )
    except TelegramError as exc:
        LOG.warning(
            "Moderation action %s failed for reason=%s user=%s chat=%s: %s",
            action, reason, user.id, chat.id, exc,
        )
    # The legacy anti-flood rule still applies its short mute after deleting the message.
    if reason == "flood" and action == 1:
        try:
            until = datetime.now(timezone.utc)+timedelta(minutes=FLOOD_MUTE_MINUTES)
            await context.bot.restrict_chat_member(chat.id,user.id,
                permissions=ChatPermissions(can_send_messages=False),until_date=until)
        except TelegramError:
            pass

async def welcome_new_members(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, msg = update.effective_chat, update.effective_message
    if not chat or not msg or chat.type not in (ChatType.GROUP,ChatType.SUPERGROUP):
        return
    if not await is_group_installed(chat.id):
        return
    inviter = msg.from_user
    for member in msg.new_chat_members:
        with db() as c:
            c.execute(
                "INSERT INTO seen_members(chat_id,user_id,username,full_name) VALUES(?,?,?,?) "
                "ON CONFLICT(chat_id,user_id) DO UPDATE SET username=excluded.username,full_name=excluded.full_name",
                (chat.id,member.id,member.username,member.full_name or "کاربر")
            )
            if inviter and inviter.id != member.id:
                c.execute(
                    "INSERT OR IGNORE INTO invited_members(chat_id,inviter_id,added_user_id) VALUES(?,?,?)",
                    (chat.id, inviter.id, member.id)
                )
            c.commit()
        s = settings(chat.id)
        if member.is_bot:
            # Telegram's is_bot flag is authoritative; never affect group admins.
            limited_enabled = bool(s.get("bot_status_limited_enabled", 0))
            blocked_enabled = bool(s.get("bot_status_blocked_enabled", 0))
            if (limited_enabled or blocked_enabled) and not is_owner(member.id):
                try:
                    joined_member = await context.bot.get_chat_member(chat.id, member.id)
                    if joined_member.status not in (ChatMemberStatus.ADMINISTRATOR, "creator"):
                        if limited_enabled and not blocked_enabled:
                            await context.bot.restrict_chat_member(
                                chat.id, member.id,
                                permissions=ChatPermissions(
                                    can_send_messages=False, can_send_audios=False,
                                    can_send_documents=False, can_send_photos=False,
                                    can_send_videos=False, can_send_video_notes=False,
                                    can_send_voice_notes=False, can_send_polls=False,
                                    can_send_other_messages=False, can_add_web_page_previews=False,
                                ),
                                use_independent_chat_permissions=True,
                            )
                            LOG.info("Restricted Telegram bot %s in group %s", member.id, chat.id)
                        else:
                            await context.bot.ban_chat_member(chat.id, member.id)
                            await context.bot.unban_chat_member(chat.id, member.id, only_if_banned=True)
                            LOG.info("Removed Telegram bot %s from group %s", member.id, chat.id)
                except TelegramError as exc:
                    LOG.warning("Could not apply bot status settings (limited=%s, blocked=%s) to bot %s in group %s: %s", limited_enabled, blocked_enabled, member.id, chat.id, exc)
            continue
        if not s.get("welcome",1):
            continue
        try:
            with db() as c:
                saved = c.execute(
                    "SELECT text_templates,media_type,media_file_id,caption_templates FROM welcome_messages WHERE chat_id=?",
                    (chat.id,),
                ).fetchone()
            try:
                group_info = await context.bot.get_chat(chat.id)
                group_link = getattr(group_info, "invite_link", None) or (
                    "https://t.me/" + group_info.username if getattr(group_info, "username", None) else ""
                )
                group_rules = getattr(group_info, "description", None) or ""
            except TelegramError:
                group_link, group_rules = "", ""
            if saved and saved["media_type"] and saved["media_file_id"]:
                options = [x for x in (saved["caption_templates"] or "").split("\n") if x]
                caption_template = random.choice(options) if options else ""
                caption = _welcome_render(caption_template, chat, member, group_rules, group_link)
                media_type = saved["media_type"]
                sender = getattr(context.bot, "send_" + media_type, None)
                if sender:
                    if media_type == "sticker":
                        await sender(chat_id=chat.id, sticker=saved["media_file_id"])
                    else:
                        await sender(chat_id=chat.id, **{media_type: saved["media_file_id"]}, caption=caption or None)
            else:
                templates = [x for x in ((saved["text_templates"] if saved else "") or "").split("\n") if x]
                template = random.choice(templates) if templates else "به گروه {groupname} خوش آمدی، {username}."
                text_value = _welcome_render(template, chat, member, group_rules, group_link)
                await context.bot.send_message(chat_id=chat.id, text=text_value)
        except TelegramError as exc:
            LOG.warning("Could not send welcome message in group %s: %s", chat.id, exc)

async def post_init(app: Application) -> None:
    """Hide Latin-only slash commands; Persian plain-text aliases are the user interface.

    Telegram's Bot API restricts slash-command names to Latin lowercase letters,
    digits and underscores, so Persian commands are implemented as ordinary
    Persian text messages instead of invalid slash commands.
    """
    # Command-menu cleanup is cosmetic. A temporary Telegram API timeout here
    # must never prevent the bot from starting and entering polling.
    for scope in (BotCommandScopeDefault(), BotCommandScopeAllGroupChats()):
        try:
            await app.bot.set_my_commands([], scope=scope)
        except TelegramError as exc:
            LOG.warning(
                "Could not clear Telegram command menu for scope %s; continuing startup: %s",
                type(scope).__name__,
                exc,
            )



TAG_CATEGORIES = {
    "admins_all": "همه ادمین‌ها",
    "admins_active": "ادمین‌های فعال",
    "admins_inactive": "ادمین‌های غیرفعال",
    "users_all": "همه کاربران",
    "users_active": "کاربران فعال",
    "users_inactive": "کاربران غیرفعال",
    "users_new": "کاربران جدید",
}

def tag_category_keyboard() -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton(fancy_button_label("همه ادمین‌ها"), callback_data="tag:admins_all"),
         InlineKeyboardButton(fancy_button_label("ادمین‌های فعال"), callback_data="tag:admins_active")],
        [InlineKeyboardButton(fancy_button_label("ادمین‌های غیرفعال"), callback_data="tag:admins_inactive")],
        [InlineKeyboardButton(fancy_button_label("همه کاربران"), callback_data="tag:users_all")],
        [InlineKeyboardButton(fancy_button_label("کاربران فعال"), callback_data="tag:users_active"),
         InlineKeyboardButton(fancy_button_label("کاربران غیرفعال"), callback_data="tag:users_inactive")],
        [InlineKeyboardButton(fancy_button_label("کاربران جدید"), callback_data="tag:users_new")],
        [InlineKeyboardButton(fancy_button_label("لغو عملیات"), callback_data="tag:cancel")],
    ]
    return InlineKeyboardMarkup(rows)

async def tag_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, user, message = update.effective_chat, update.effective_user, update.effective_message
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP) or not user or not message:
        return
    if not await is_group_admin(update, context):
        return
    if not await is_group_installed(chat.id):
        await message.reply_text("ابتدا نصب ربات در گروه را فعال کن.")
        return
    if not await is_channel_member(user.id, context.bot):
        await channel_join_prompt(message)
        return
    if not await bot_feature_allowed(chat.id, user.id, "tag", context.bot):
        await message.reply_text(f"کاربر {html.escape(user.full_name or 'مدیر')}، دسترسی تگ برای شما غیرفعال است.")
        return
    await message.reply_text(
        "لطفاً نوع کاربران را برای تگ شدن انتخاب نمایید:",
        reply_markup=tag_category_keyboard(),
    )

def _tag_mentions(rows) -> list[str]:
    mentions=[]
    seen=set()
    for row in rows:
        try: uid=int(row["user_id"])
        except (KeyError,TypeError,ValueError): continue
        if uid in seen: continue
        seen.add(uid)
        name=html.escape((row["full_name"] or "کاربر").strip() or "کاربر")
        mentions.append(f'<a href="tg://user?id={uid}">{name}</a>')
    return mentions

async def _tag_category_members(chat_id: int, category: str, bot) -> list[dict]:
    # Activity means at least one message in the last 24 hours. Membership is
    # checked live so users who left/were removed are never tagged from history.
    cutoff=(datetime.now(timezone.utc)-timedelta(hours=24)).isoformat()
    with db() as c:
        known=c.execute(
            "SELECT user_id,full_name FROM seen_members WHERE chat_id=? ORDER BY full_name COLLATE NOCASE",
            (chat_id,),
        ).fetchall()
        recent_ids={int(r["user_id"]) for r in c.execute(
            "SELECT DISTINCT user_id FROM daily_user_activity WHERE chat_id=? AND last_seen>=?",
            (chat_id,cutoff),
        ).fetchall()}
        new_ids={int(r["added_user_id"]) for r in c.execute(
            "SELECT added_user_id FROM invited_members WHERE chat_id=? AND datetime(added_at)>=datetime(?)",
            (chat_id,cutoff),
        ).fetchall()}

    known_rows=[{"user_id":int(r["user_id"]),"full_name":r["full_name"] or "کاربر"} for r in known]
    if category.startswith("admins_"):
        admins=await bot.get_chat_administrators(chat_id)
        rows=[{"user_id":m.user.id,"full_name":m.user.full_name or "مدیر"} for m in admins
              if m.status in (ChatMemberStatus.ADMINISTRATOR,"creator") and not m.user.is_bot]
        if category=="admins_active":
            rows=[r for r in rows if r["user_id"] in recent_ids]
        elif category=="admins_inactive":
            rows=[r for r in rows if r["user_id"] not in recent_ids]
        return rows

    # Telegram does not provide a complete member-list endpoint. Verify every
    # known candidate with getChatMember, using bounded concurrency. On API
    # errors we fail closed (skip that user) rather than risk tagging ex-members.
    semaphore=asyncio.Semaphore(8)

    async def currently_in_group(row):
        async with semaphore:
            try:
                member=await bot.get_chat_member(chat_id,row["user_id"])
            except TelegramError as exc:
                LOG.warning(
                    "Skipping unverified tag candidate chat=%s user=%s: %s",
                    chat_id,row["user_id"],exc,
                )
                return None
            status=member.status
            is_current=(status in (
                ChatMemberStatus.MEMBER, ChatMemberStatus.ADMINISTRATOR, "creator",
            ) or (status == ChatMemberStatus.RESTRICTED and bool(getattr(member,"is_member",False))))
            return row if is_current else None

    verified=await asyncio.gather(*(currently_in_group(row) for row in known_rows))
    current_rows=[row for row in verified if row is not None]
    if category=="users_all":
        return current_rows
    if category=="users_active":
        return [r for r in current_rows if r["user_id"] in recent_ids]
    if category=="users_inactive":
        return [r for r in current_rows if r["user_id"] not in recent_ids]
    if category=="users_new":
        return [r for r in current_rows if r["user_id"] in new_ids]
    return []

async def tag_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q=update.callback_query
    chat=q.message.chat if q.message else None
    if not chat or chat.type not in (ChatType.GROUP,ChatType.SUPERGROUP):
        await q.answer("این قابلیت فقط در گروه قابل استفاده است.",show_alert=True); return
    if not await is_group_installed(chat.id):
        await q.answer("نصب ربات در این گروه فعال نیست.",show_alert=True); return
    try: member=await context.bot.get_chat_member(chat.id,q.from_user.id)
    except TelegramError:
        await q.answer("بررسی دسترسی شما ممکن نشد.",show_alert=True); return
    if member.status not in (ChatMemberStatus.ADMINISTRATOR,"creator") and not is_owner(q.from_user.id):
        await q.answer("فقط مدیران گروه می‌توانند از تگ استفاده کنند.",show_alert=True); return
    if not await is_channel_member(q.from_user.id,context.bot):
        await q.answer("ابتدا باید عضو کانال رسمی شوید.",show_alert=True); return
    if not await bot_feature_allowed(chat.id,q.from_user.id,"tag",context.bot):
        await q.answer("دسترسی تگ برای شما غیرفعال است.",show_alert=True); return
    data=(q.data or "").split(":",1)[1]
    if data=="cancel":
        await q.edit_message_text("عملیات تگ لغو شد.")
        return
    if data not in TAG_CATEGORIES:
        await q.answer("دسته‌بندی نامعتبر است.",show_alert=True); return
    try:
        rows=await _tag_category_members(chat.id,data,context.bot)
    except TelegramError as exc:
        LOG.warning("Could not build tag category %s for group %s: %s",data,chat.id,exc)
        await q.edit_message_text("دریافت فهرست اعضا از تلگرام ممکن نشد. دوباره تلاش کن.")
        return
    mentions=_tag_mentions(rows)
    if not mentions:
        await q.edit_message_text(f"در دستهٔ «{TAG_CATEGORIES[data]}» کاربری برای تگ پیدا نشد.")
        return
    await q.edit_message_text(
        f"دستهٔ «{TAG_CATEGORIES[data]}» انتخاب شد. تعداد: {persian_digits(len(mentions))}\nدر حال ارسال تگ‌ها..."
    )
    # Keep each Telegram message comfortably below the 4096-character limit.
    chunks=[]
    current=[]
    for mention in mentions:
        candidate="، ".join(current+[mention])
        if len(candidate)>3200 and current:
            chunks.append(current); current=[mention]
        else: current.append(mention)
    if current: chunks.append(current)
    for chunk in chunks:
        try:
            await context.bot.send_message(chat_id=chat.id,text="🔔 "+ "، ".join(chunk),parse_mode="HTML",disable_web_page_preview=True)
        except TelegramError as exc:
            LOG.warning("Could not send tag batch to group %s: %s",chat.id,exc)
            await q.message.reply_text("ارسال بخشی از تگ‌ها با خطا روبه‌رو شد؛ دسترسی ارسال پیام ربات را بررسی کن.")
            return

async def text_command_alias(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message = update.effective_message
    if not message or not message.text:
        return
    resolved = resolve_text_alias(message.text)
    if not resolved:
        return
    command_name, args = resolved
    context._args = args
    callbacks = {
        "start": start, "help": help_command, "ask_ai": chat_ai_request, "ping": ping, "id": show_id, "install": install_command, "nickname": nickname_command, "link_panel": link_panel_command,
        "force_join_enable": force_join_enable_command, "force_join_disable": force_join_disable_command,
        "bot_status_limited": bot_status_limited_command, "bot_status_blocked": bot_status_blocked_command,
        "forward_status_channel": forward_status_channel_command, "forward_status_user": forward_status_user_command, "forward_status_all": forward_status_all_command,
        "panel": panel, "settings": settings_command, "username": username_lock_command, "security": security_command, "anti_betrayal": anti_betrayal_command, "tag": tag_command,
        "admin_access": admin_access_command, "demote_admin": demote_admin_command, "special_member": special_member_command, "special_revoke": special_revoke_command,
        "owner": owner_command,
        "support": support_command, "warn": warn_command, "clearwarn": clearwarn_command, "mute": mute_command,
        "welcome_enable": welcome_enable_command, "welcome_disable": welcome_disable_command,
        "welcome_set": welcome_set_command, "welcome_delete": welcome_delete_command,
        "link_enable": link_lock_enable_command, "link_disable": link_lock_disable_command,
        "media_enable": media_lock_enable_command, "media_disable": media_lock_disable_command,
        "username_enable": username_lock_enable_command, "username_disable": username_lock_disable_command, "gif_enable": gif_lock_enable_command, "gif_disable": gif_lock_disable_command, "sticker_enable": sticker_lock_enable_command, "sticker_disable": sticker_lock_disable_command, "photo_enable": photo_lock_enable_command, "photo_disable": photo_lock_disable_command,
        "unmute": unmute_command, "ban": ban_command, "unban": unban_command,
        "kick": kick_command, "list_mutes": list_mutes_command, "clear_mutes": clear_mutes_command,
        "list_bans": list_bans_command, "clear_bans": clear_bans_command,
        "list_warnings": list_warnings_command, "clear_warnings": clear_warnings_list_command,
        "warning_config": warning_config_command, "welcome": welcome_command, "filter": filter_command,
        "filters": filters_command, "unfilter": unfilter_command, "lock": lock_command,
        "report": report_command, "subscription": subscription_command,
        "member_report": member_report, "suspicious_member_check": suspicious_member_check,
        "member_statistics": member_statistics, "active_members": active_members,
        "member_topics": member_topics,
        "hacker_lock_enable": hacker_lock_enable_command,
        "pin_message": pin_message_command,
        "hacker_lock_disable": hacker_lock_disable_command,
    }
    callback = callbacks.get(command_name)
    if callback:
        await callback(update, context)


def register_handlers(application: Application) -> None:
    """Attach all group-management features to the one shared Telegram application."""
    init_db()
    register_user_intelligence(application)
    application.add_handler(
        MessageHandler(filters.ALL, preinstall_gate),
        group=-3,
    )
    application.add_handler(
        MessageHandler(filters.ALL & ~filters.StatusUpdate.ALL, moderation_handler),
        group=-2,
    )
    # Automatically delete Telegram join/leave notices after installation.
    # This runs before the welcome handler, which still sends the bot's own welcome.
    application.add_handler(
        MessageHandler(
            filters.StatusUpdate.NEW_CHAT_MEMBERS | filters.StatusUpdate.LEFT_CHAT_MEMBER | filters.StatusUpdate.PINNED_MESSAGE,
            delete_join_leave_service_message,
        ),
        group=-2,
    )
    application.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome_new_members),
        group=-1,
    )
    application.add_handler(ChatMemberHandler(anti_betrayal_member_update, ChatMemberHandler.CHAT_MEMBER), group=-1)
    handlers = [
        ("start", start), ("help", help_command), ("ping", ping), ("id", show_id), ("install", install_command), ("nickname", nickname_command), ("links", link_panel_command),
        ("force_join_enable", force_join_enable_command), ("force_join_disable", force_join_disable_command),
        ("bot_status_limited", bot_status_limited_command), ("bot_status_blocked", bot_status_blocked_command),
        ("panel", panel), ("settings", settings_command), ("anti_betrayal", anti_betrayal_command), ("username", username_lock_command),
        ("link_enable", link_lock_enable_command), ("link_disable", link_lock_disable_command),
        ("media_enable", media_lock_enable_command), ("media_disable", media_lock_disable_command),
        ("username_enable", username_lock_enable_command), ("username_disable", username_lock_disable_command), ("photo_enable", photo_lock_enable_command), ("photo_disable", photo_lock_disable_command), ("gif_enable", gif_lock_enable_command), ("gif_disable", gif_lock_disable_command), ("security", security_command),
        ("admin_access", admin_access_command), ("demoteadmin", demote_admin_command), ("special_member", special_member_command), ("special_revoke", special_revoke_command),
        ("owner", owner_command), ("support", support_command), ("warn", warn_command),
        ("mute", mute_command), ("unmute", unmute_command), ("ban", ban_command),
        ("unban", unban_command), ("kick", kick_command), ("welcome", welcome_command),
        ("filter", filter_command), ("filters", filters_command), ("unfilter", unfilter_command),
        ("lock", lock_command), ("report", report_command), ("subscription", subscription_command),
        ("clearwarn", clearwarn_command), ("unwarn", clearwarn_command),
        ("grant", grant_command), ("revoke", revoke_command),
    ]
    for name, callback in handlers:
        application.add_handler(CommandHandler(name, callback))
    application.add_handler(
        MessageHandler(filters.TEXT & filters.Regex(r"(?i)^ربات$"), bot_keyword_handler),
        group=0,
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, chat_ai_mention_handler),
        group=0,
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_command_alias),
        group=1,
    )
    application.add_handler(CallbackQueryHandler(callback_handler))