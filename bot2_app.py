"""PULSE BOT 2 - independent group management application."""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import json
import html
import logging
import os
import re
import sqlite3
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional
from zoneinfo import ZoneInfo

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand, MessageEntity,
    BotCommandScopeAllGroupChats, BotCommandScopeDefault, ChatPermissions,
)
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import (
    Application, ApplicationHandlerStop, CallbackQueryHandler, CommandHandler, ContextTypes,
    MessageHandler, filters,
)

OWNER_ID = int(os.getenv("BOT2_OWNER_ID") or os.getenv("OWNER_ID") or "7361198009")
CHANNEL_ID = int(os.getenv("PULSE_CHANNEL_ID", "-1003471377338"))
CHANNEL_JOIN_URL = os.getenv("PULSE_CHANNEL_URL", "https://t.me/+p5ks00gxMmEO")
DB_PATH = Path(os.getenv("BOT2_DB_PATH", "data/pulse_bot2.sqlite3"))
LOG = logging.getLogger("PULSE_BOT_2")
FLOOD_WINDOW = 8.0
FLOOD_LIMIT = 6
FLOOD_MUTE_MINUTES = 2
USER_ACTIVITY: dict[tuple[int, int], deque[float]] = defaultdict(deque)
ADMIN_CACHE: dict[int, tuple[float, set[int]]] = {}
REPEAT_ACTIVITY: dict[tuple[int, int], deque[str]] = defaultdict(deque)
WELCOME_DEFAULT = "به گروه خوش آمدید، {name}."
STATS_TIMEZONE_NAME = os.getenv("BOT_STATS_TIMEZONE", "Asia/Tehran")
try:
    STATS_TIMEZONE = ZoneInfo(STATS_TIMEZONE_NAME)
except Exception:
    STATS_TIMEZONE = timezone.utc
WEEKDAY_FA = ["دوشنبه", "سه‌شنبه", "چهارشنبه", "پنجشنبه", "جمعه", "شنبه", "یکشنبه"]

# Plain Persian text aliases are supported in groups alongside the existing /commands.
PERSIAN_COMMAND_ALIASES = {
    "شروع": "start", "راهنما": "help", "پنل": "panel", "نصب": "install", "لقب ربات": "nickname",
    "تنظیمات": "settings", "امنیت": "security", "مدیران": "admins",
    "دسترسی": "permissions", "مالک": "owner", "پشتیبانی": "support",
    "اخطار": "warn", "سکوت": "mute", "رفع سکوت": "unmute",
    "بن": "ban", "مسدود": "ban", "مسدودسازی": "ban", "رفع مسدودی": "unban", "سیک": "kick", "اخراج": "kick",
    "خوشامدگویی": "welcome", "فیلتر": "filter", "فیلترها": "filters",
    "حذف فیلتر": "unfilter", "قفل": "lock", "گزارش": "report",
    "اشتراک": "subscription", "اتصال": "ping", "شناسه": "id",
    "شناسه گروه": "id", "آیدی": "id", "آمار کاربر": "id", "حذف اخطار": "clearwarn", "لغو اخطار": "clearwarn", "پاک کردن اخطار": "clearwarn",
    "آمار": "report", "آمار گروه": "report",
}

# Only group-management commands require channel membership. Game, voice, help,
# and basic information commands remain usable without joining the channel.
CHANNEL_GATED_COMMANDS = frozenset(set(PERSIAN_COMMAND_ALIASES.values()) - {"start", "help", "ping", "id"})

def requires_channel_membership(text: str) -> bool:
    """Whether a group message invokes a channel-gated management command."""
    value = text.strip()
    if value.startswith("/"):
        command = value.split(maxsplit=1)[0][1:].split("@", 1)[0].casefold()
        return command in CHANNEL_GATED_COMMANDS
    resolved = resolve_text_alias(value)
    return bool(resolved and resolved[0] in CHANNEL_GATED_COMMANDS)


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
@contextmanager
def db():
    """Open one SQLite connection per operation and always close it."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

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
            bot_nickname TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS warnings(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS seen_members(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            username TEXT, full_name TEXT NOT NULL DEFAULT '',
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE INDEX IF NOT EXISTS idx_seen_members_username ON seen_members(chat_id, username);
        CREATE TABLE IF NOT EXISTS filters(
            chat_id INTEGER NOT NULL, keyword TEXT NOT NULL, response TEXT NOT NULL,
            PRIMARY KEY(chat_id,keyword)
        );
        CREATE TABLE IF NOT EXISTS panel_flags(
            chat_id INTEGER NOT NULL, flag_key TEXT NOT NULL,
            enabled INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY(chat_id,flag_key)
        );
        CREATE TABLE IF NOT EXISTS group_lock_state(
            chat_id INTEGER PRIMARY KEY,
            locked INTEGER NOT NULL DEFAULT 0,
            original_permissions TEXT NOT NULL DEFAULT '{}',
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS subscriptions(
            chat_id INTEGER PRIMARY KEY, plan TEXT NOT NULL DEFAULT 'uninstalled',
            expires_at TEXT, updated_by INTEGER, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS group_installations(
            chat_id INTEGER PRIMARY KEY, plan TEXT NOT NULL,
            installed_at TEXT NOT NULL, expires_at TEXT NOT NULL, installed_by INTEGER NOT NULL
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
        CREATE INDEX IF NOT EXISTS idx_daily_activity_date
            ON daily_user_activity(chat_id,activity_date);
        """)
        try:
            c.execute("ALTER TABLE group_settings ADD COLUMN bot_nickname TEXT NOT NULL DEFAULT ''")
        except sqlite3.OperationalError:
            pass
        c.commit()

def ensure_group(chat_id: int, title: str = "") -> None:
    with db() as c:
        c.execute(
            "INSERT INTO group_settings(chat_id,title) VALUES(?,?) "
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
    allowed = {"welcome", "lock_links", "lock_forward", "anti_flood", "anti_spam"}
    if key not in allowed:
        return
    ensure_group(chat_id)
    with db() as c:
        c.execute(f"UPDATE group_settings SET {key}=?,updated_at=CURRENT_TIMESTAMP WHERE chat_id=?",
                  (int(value), chat_id))
        c.commit()

def is_owner(user_id: int) -> bool:
    return user_id == OWNER_ID

def get_panel_flags(chat_id: int) -> dict:
    with db() as conn:
        rows = conn.execute(
            "SELECT flag_key,enabled FROM panel_flags WHERE chat_id=?", (chat_id,)
        ).fetchall()
    return {row["flag_key"]: int(row["enabled"]) for row in rows}

def set_panel_flag(chat_id: int, key: str, enabled: int) -> None:
    set_panel_value(chat_id, key, int(bool(enabled)))

def set_panel_value(chat_id: int, key: str, value: int) -> None:
    ensure_group(chat_id)
    with db() as conn:
        conn.execute(
            "INSERT INTO panel_flags(chat_id,flag_key,enabled) VALUES(?,?,?) "
            "ON CONFLICT(chat_id,flag_key) DO UPDATE SET enabled=excluded.enabled,updated_at=CURRENT_TIMESTAMP",
            (chat_id, key, int(value)),
        )
        conn.commit()

CHAT_PERMISSION_FIELDS = (
    "can_send_messages", "can_send_audios", "can_send_documents",
    "can_send_photos", "can_send_videos", "can_send_video_notes",
    "can_send_voice_notes", "can_send_polls", "can_send_other_messages",
    "can_add_web_page_previews", "can_change_info", "can_invite_users",
    "can_pin_messages", "can_manage_topics",
)

def get_group_lock_state(chat_id: int) -> tuple[bool, dict]:
    with db() as conn:
        row = conn.execute(
            "SELECT locked,original_permissions FROM group_lock_state WHERE chat_id=?",
            (chat_id,),
        ).fetchone()
    if not row:
        return False, {}
    try:
        saved = json.loads(row["original_permissions"] or "{}")
    except (TypeError, ValueError):
        saved = {}
    return bool(row["locked"]), saved if isinstance(saved, dict) else {}

def save_group_lock_state(chat_id: int, locked: bool, permissions: dict) -> None:
    with db() as conn:
        conn.execute(
            "INSERT INTO group_lock_state(chat_id,locked,original_permissions) VALUES(?,?,?) "
            "ON CONFLICT(chat_id) DO UPDATE SET locked=excluded.locked,"
            "original_permissions=excluded.original_permissions,updated_at=CURRENT_TIMESTAMP",
            (chat_id, int(locked), json.dumps(permissions, ensure_ascii=False)),
        )
        conn.commit()

async def toggle_group_lock(chat_id: int, bot) -> bool:
    """Lock/unlock ordinary members while preserving the group's original default permissions."""
    locked, original = get_group_lock_state(chat_id)
    if not locked:
        group = await bot.get_chat(chat_id)
        current = getattr(group, "permissions", None)
        if current is None:
            raise ValueError("تنظیمات فعلی دسترسی گروه از تلگرام دریافت نشد.")
        snapshot = {field: getattr(current, field, None) for field in CHAT_PERMISSION_FIELDS}
        if all(value is None for value in snapshot.values()):
            raise ValueError("تنظیمات فعلی دسترسی گروه قابل ذخیره‌سازی نیست.")
        await bot.set_chat_permissions(
            chat_id=chat_id,
            permissions=ChatPermissions(can_send_messages=False),
        )
        save_group_lock_state(chat_id, True, snapshot)
        return True

    if not original:
        raise ValueError("تنظیمات قبلی گروه موجود نیست؛ برای جلوگیری از تغییر ناخواسته، بازکردن خودکار انجام نشد.")
    restored = ChatPermissions(**{
        field: original[field] for field in CHAT_PERMISSION_FIELDS if field in original
    })
    await bot.set_chat_permissions(chat_id=chat_id, permissions=restored)
    save_group_lock_state(chat_id, False, {})
    return False

def group_lock_button(chat_id: int) -> InlineKeyboardButton:
    locked, _ = get_group_lock_state(chat_id)
    label = "باز کردن گروه" if locked else "قفل گروه"
    return InlineKeyboardButton(fancy_button_label(label), callback_data="group_lock:toggle")

def action_mode_button(chat_id: int, key: str, label: str) -> InlineKeyboardButton:
    names = ("حذف پیام", "سکوت ۵ دقیقه", "بن")
    mode = get_panel_flags(chat_id).get("action_" + key, 0)
    return InlineKeyboardButton(
        fancy_button_label(f"{label}: {names[mode] if 0 <= mode < len(names) else names[0]}"),
        callback_data=f"mode:{key}",
    )

def panel_flag_button(label: str, key: str, flags: dict) -> InlineKeyboardButton:
    return InlineKeyboardButton(
        fancy_button_label(f"『𓆩{toggle(flags.get(key, 0))}{label}𓆪』"),
        callback_data=f"flag:{key}",
    )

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
        return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except TelegramError:
        return False

async def is_group_installed(chat_id: int) -> bool:
    """Return whether either an installation or an owner-granted subscription is active."""
    with db() as conn:
        row = conn.execute(
            "SELECT expires_at FROM group_installations WHERE chat_id=?", (chat_id,)
        ).fetchone()
        if row is None:
            row = conn.execute(
                "SELECT expires_at FROM subscriptions WHERE chat_id=? "
                "AND plan NOT IN ('uninstalled', 'free')",
                (chat_id,),
            ).fetchone()
    if not row or not row["expires_at"]:
        return False
    try:
        expires_at = datetime.fromisoformat(row["expires_at"])
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        return expires_at > datetime.now(timezone.utc)
    except (TypeError, ValueError):
        return False

async def is_channel_member(user_id: int, bot) -> bool:
    try:
        member = await bot.get_chat_member(CHANNEL_ID, user_id)
        return member.status not in (ChatMemberStatus.LEFT, ChatMemberStatus.BANNED)
    except TelegramError as exc:
        LOG.warning("Could not verify channel membership for %s: %s", user_id, exc)
        return False

async def channel_join_prompt(message) -> None:
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton("عضویت در کانال PULSE", url=CHANNEL_JOIN_URL)]])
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
def main_keyboard(owner: bool = False) -> InlineKeyboardMarkup:
    # Main menu rebuilt around the requested Persian sections.
    rows = [
        [InlineKeyboardButton(fancy_button_label("لیست ها"), callback_data="panel:lists:1")],
        [InlineKeyboardButton(fancy_button_label("تنظیمات"), callback_data="panel:settings"),
         InlineKeyboardButton(fancy_button_label("راهنما"), callback_data="panel:help")],
        [InlineKeyboardButton(fancy_button_label("پشتیبانی"), callback_data="panel:support"),
         InlineKeyboardButton(fancy_button_label("سخنگو و فان"), callback_data="panel:speaker")],
        [InlineKeyboardButton(fancy_button_label("تایید و بستن"), callback_data="panel:close")],
    ]
    if owner:
        rows.insert(0, [InlineKeyboardButton(fancy_button_label("پنل مالک ربات"), callback_data="panel:owner")])
    return InlineKeyboardMarkup(rows)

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
    await update.effective_message.reply_text(panel_header("مرکز مدیریت PULSE", update, "بخش موردنظر را انتخاب کن."), reply_markup=main_keyboard(bool(user and is_owner(user.id))), parse_mode="HTML")

HELP_PAGES = [
    ("شروع و راه‌اندازی", "ربات را به گروه اضافه کن و از بخش مدیران تلگرام، آن را مدیر کن. برای حذف پیام‌ها و محدودکردن اعضا، مجوزهای مربوط را فعال کن.\n\nبعد از نصب، در گروه «پنل» را بفرست و بخش موردنظرت را با دکمه‌ها باز کن."),
    ("مدیریت اعضا", "برای اخطار، سکوت، رفع سکوت، مسدودسازی یا اخراج، روی پیام همان عضو ریپلای کن و دستور مربوط را بفرست.\n\nنمونه‌ها:\n• /warn — ثبت اخطار\n• /mute 10 — محدودیت ۱۰ دقیقه‌ای\n• /unmute — برداشتن محدودیت\n• /ban — مسدودسازی\n• /kick — اخراج\n• /unban 123456 — رفع مسدودی با شناسه عددی"),
    ("خوشامدگویی و فیلتر", "برای روشن‌کردن خوشامدگویی /welcome on و برای خاموش‌کردن /welcome off را بفرست.\n\nساخت پاسخ خودکار:\n/filter کلمه | پاسخ\nمثال: /filter سلام | سلام، خوش اومدی!\nبرای دیدن فیلترها /filters و برای حذف /unfilter کلمه را بفرست."),
    ("امنیت، بازی و صدا", "در پنل امنیت، دکمه‌های ضداسپم، ضدسیل، قفل لینک و قفل فوروارد را روشن یا خاموش کن؛ وضعیت روی خود دکمه دیده می‌شود.\n\nبرای بازی /truthdare را بفرست و مراحل را در همان پیام دنبال کن.\n\nبرای صدای PULSE ACCOUNT، ویس‌چت را فعال و حساب صوتی را عضو گروه کن؛ سپس /voicetest را بفرست. برای توقف /voicestop را اجرا کن.")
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
    try:
        bot_member = await context.bot.get_chat_member(chat.id, context.bot.id)
        channel_bot_member = await context.bot.get_chat_member(CHANNEL_ID, context.bot.id)
        if bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            await message.reply_text("برای نصب، ابتدا ربات را در گروه مدیر کن.")
            return
        if channel_bot_member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            await message.reply_text("ربات باید در کانال رسمی PULSE ادمین باشد تا عضویت کاربران را بررسی کند.")
            return
    except TelegramError as exc:
        LOG.warning("Install preflight failed in chat %s: %s", chat.id, exc)
        await message.reply_text("بررسی دسترسی نصب انجام نشد. ادمین‌بودن ربات در گروه و کانال را بررسی کن.")
        return
    ensure_group(chat.id, chat.title or "")
    rows = [
        [InlineKeyboardButton(fancy_button_label("اشتراک سه‌ماهه"), callback_data="install:plan:3")],
        [InlineKeyboardButton(fancy_button_label("اشتراک شش‌ماهه"), callback_data="install:plan:6")],
        [InlineKeyboardButton(fancy_button_label("اشتراک یک‌ساله"), callback_data="install:plan:12")],
    ]
    await message.reply_text(panel_header("نصب و فعال‌سازی PULSE", update, "مدت اشتراک این گروه را انتخاب کن."), reply_markup=InlineKeyboardMarkup(rows), parse_mode="HTML")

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
    if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        # Ping is a basic status check, not a management action; it does not
        # require channel membership, but remains limited to installed groups/admins.
        if not await is_group_installed(chat.id) or not await is_group_admin(update, context):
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
        ChatMemberStatus.OWNER: "مالک گروه",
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
async def security_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await require_admin(update, context): await show_panel(update, context, "security")
async def admins_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await require_admin(update, context): await show_panel(update, context, "admins")
async def permissions_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if await require_admin(update, context):
        await show_panel(update, context, "admins")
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


async def show_panel(update: Update, context: ContextTypes.DEFAULT_TYPE, section: str) -> None:
    chat = update.effective_chat
    if not chat: return
    gid = chat.id
    s = settings(gid) if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) else {}
    flags = get_panel_flags(gid) if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) else {}
    owner = bool(update.effective_user and is_owner(update.effective_user.id))
    if section == "home":
        text = panel_header("پنل مدیریت PULSE", update, "بخش موردنظر را انتخاب کن.")
        markup = main_keyboard(owner)
    elif section.startswith("lists"):
        page = 2 if section.endswith("2") else 1
        if page == 1:
            entries = [
                ("پیکربندی", "do:config"),
                ("22:50", "do:night_mode"),
                ("مالكين 1", "do:owners"),
                ("مدیران", "do:admins"),
                ("اعضای ویژه", "do:special_members"),
                ("لیست اخطار", "do:warnings"),
                ("بن شده ها", "do:banned"),
                ("سکوت شده ها", "do:muted"),
                ("فعالیت مدیران", "stats:view:admins"),
            ]
        else:
            entries = [
                ("اشتراک لینک", "do:invite"),
                ("قوانین گروه", "do:rules"),
                ("اعضا معاف از جوين", "do:join_exempt"),
                ("اطلاعات تکمیلی", "do:group_info"),
                ("آمار چت", "stats:home"),
                ("آمار ادد", "do:add_stats"),
                ("لیست تک", "do:single_list"),
                ("اعضا معاف از ادد", "do:add_exempt"),
                ("ورود ممنوع", "do:blocked_join"),
                ("فیلتر کلمات", "do:filters"),
            ]
        rows = [[InlineKeyboardButton(fancy_button_label(label), callback_data=callback)]
                for label, callback in entries]
        rows.append([InlineKeyboardButton(fancy_button_label("صفحه قبل" if page == 2 else "صفحه بعد"),
                                          callback_data=f"panel:lists:{1 if page == 2 else 2}")])
        text = panel_header("لیست ها | صفحه " + str(page), update)
        markup = panel_footer(rows)
    elif section == "speaker":
        flags = get_panel_flags(gid) if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) else {}
        nickname = s.get("bot_nickname") or "ثبت نشده"
        hint = (f"لقب ربات: {nickname}\n"
                f"چت خودکار: {'فعال' if flags.get('speaker_auto_chat') else 'غیرفعال'}\n"
                f"حالت خودکار: {'ثابت' if flags.get('speaker_auto_mode') else 'متغیر'}\n"
                f"کلمات خودکار: از ربات\nزمان خودکار: 3 دقیقه\n"
                f"چت واکنشی: {'فعال' if flags.get('speaker_reactive') else 'غیرفعال'}\n"
                "کلمات واکنشی: از ربات\nزمان واکنشی: 20 ثانیه\n\n"
                "چت خودکار و واکنشی تا اتصال موتور پاسخ‌گو غیرفعال‌اند و دکمه‌هایشان فقط وضعیت عدم آمادگی را اعلام می‌کنند. "
                "پخش صوتی نیز تا اتصال PULSE ACCOUNT و ویس‌چت در دسترس نیست.")
        rows = [
            [panel_flag_button("چت خودکار", "speaker_auto_chat", flags)],
            [panel_flag_button("حالت خودکار ثابت/متغیر", "speaker_auto_mode", flags)],
            [panel_flag_button("چت واکنشی", "speaker_reactive", flags)],
            [InlineKeyboardButton(fancy_button_label("راهنمای تنظیم سخنگو"), callback_data="panel:speaker_help")],
        ]
        text = panel_header("سخنگو و فان", update, hint)
        markup = panel_footer(rows)
    elif section == "speaker_help":
        text = panel_header("راهنمای سخنگو", update,
            "برای پخش صدا باید حساب PULSE ACCOUNT به ویس‌چت گروه متصل باشد و سرویس صوتی سالم پاسخ دهد. "
            "در وضعیت فعلی این اتصال تأیید نشده است؛ بنابراین دکمه آزمایشی یا پخش ساختگی ارائه نمی‌شود.")
        markup = panel_footer([])
    elif section == "help":
        text = panel_header("راهنما", update,
            "متن نهایی راهنما هنوز طبق درخواست مالک تنظیم نشده است. راهنمای فعلی از دستور /help در دسترس است.")
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("بازکردن راهنمای فعلی"), callback_data="help:0")]])
    elif section == "group":
        text = panel_header("مدیریت گروه", update)
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("تنظیمات گروه"), callback_data="panel:settings"), InlineKeyboardButton(fancy_button_label("امنیت و ضداسپم"), callback_data="panel:security")], [InlineKeyboardButton(fancy_button_label("مدیران و دسترسی‌ها"), callback_data="panel:admins"), InlineKeyboardButton(fancy_button_label("اعضا و فیلترها"), callback_data="panel:members")], [InlineKeyboardButton(fancy_button_label("گزارش و آمار"), callback_data="panel:stats")]])
    elif section == "settings":
        text = panel_header("تنظیمات پیشرفته | صفحه ۱", update,
            "گزینه‌های مشخص‌شده از تنظیمات ذخیره‌شده گروه خوانده می‌شوند.")
        rows = [
            [InlineKeyboardButton(fancy_button_label("صفحه ۱ · قفل سراسری"), callback_data="panel:settings:1")],
            [panel_flag_button("وضعیت قفل خودکار", "auto_lock", flags)],
            [panel_flag_button("پاکسازی خودکار", "auto_cleanup", flags)],
            [panel_flag_button("سخت‌گیری اصلی", "strict_primary", flags),
             panel_flag_button("سخت‌گیری فرعی", "strict_secondary", flags)],
            [panel_flag_button("خوشامدگویی", "welcome", {**flags, "welcome": s.get("welcome", 1)}),
             panel_flag_button("ضداسپم", "anti_spam", {**flags, "anti_spam": s.get("anti_spam", 1)})],
            [panel_flag_button("ضدسیل", "anti_flood", {**flags, "anti_flood": s.get("anti_flood", 1)})],
            [InlineKeyboardButton(fancy_button_label("صفحات تنظیمات ۲ و ۳"), callback_data="panel:settings:2")],
            [InlineKeyboardButton(fancy_button_label("صفحه تنظیمات ۳"), callback_data="panel:settings:3")],
            [InlineKeyboardButton(fancy_button_label("قفل‌ها و رسانه‌ها"), callback_data="panel:locks:1")],
            [InlineKeyboardButton(fancy_button_label("قفل‌های گروه"), callback_data="panel:grouplocks:1")],
        ]
        markup = panel_footer(rows)
    elif section.startswith("settings:"):
        page = section.split(":")[-1]
        flags = get_panel_flags(gid) if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) else {}
        known_pages = {
            "1": [
                ("قفل سراسری", "global_lock"),
                ("وضعیت قفل خودکار", "auto_lock"),
                ("سخت‌گیری اصلی", "strict_primary"),
                ("سخت‌گیری فرعی", "strict_secondary"),
            ],
            "2": [
                ("قفل ویرایش رسانه", "media_edit_lock"),
                ("مقام‌ها با خروج پاک بشه", "clear_rank_on_leave"),
                ("پیام‌ها با اخراج پاک بشه", "delete_on_kick"),
                ("ارسال با عنوان", "send_as_title"),
            ],
            "3": [
                ("وضعیت نظرسنجی", "poll_status"),
                ("ویرایش نظرسنجی: حذف شود", "delete_poll_edits"),
                ("خوشامدگویی گروه", "welcome"),
                ("دعوت به بازگشت", "return_invite"),
                ("حذف پیام ربات", "delete_bot_messages"),
                ("وضعیت هرزنامه", "anti_spam"),
            ],
        }
        entries = known_pages.get(page)
        if not entries:
            text = panel_header("تنظیمات پیشرفته", update,
                "جزئیات صفحات ۴ تا ۷ در مشخصات تأییدشده موجود نیست؛ برای جلوگیری از ساخت گزینه‌های حدسی، این صفحات هنوز ساخته نشده‌اند.")
            markup = panel_footer([[InlineKeyboardButton(fancy_button_label("صفحه ۱"), callback_data="panel:settings:1")]])
        else:
            rows = [
                [group_lock_button(gid)] if key == "global_lock"
                else [panel_flag_button(label, key, {**flags, **s})]
                for label, key in entries
            ]
            nav = []
            if page != "1": nav.append(InlineKeyboardButton(fancy_button_label("صفحه قبل"), callback_data=f"panel:settings:{int(page)-1}"))
            if page != "3": nav.append(InlineKeyboardButton(fancy_button_label("صفحه بعد"), callback_data=f"panel:settings:{int(page)+1}"))
            if nav: rows.append(nav)
            text = panel_header(f"تنظیمات پیشرفته | صفحه {page}", update,
                "فقط گزینه‌های متصل به رفتار واقعی ذخیره و اجرا می‌شوند؛ گزینه‌های تکمیل‌نشده هنگام لمس، پیام عدم پشتیبانی نشان می‌دهند.")
            markup = panel_footer(rows)
    elif section.startswith("locks:"):
        page = int(section.split(":")[-1]) if section.split(":")[-1].isdigit() else 1
        flags = get_panel_flags(gid) if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) else {}
        pages = {
            1: [("یوزرنیم", "lock_username"), ("هشتگ", "lock_hashtag")],
            2: [("فارسی", "lock_persian"), ("انگلیسی", "lock_english"),
                ("فحش", "lock_profanity"), ("موقعیت", "lock_location"), ("ایموجی", "lock_emoji")],
            3: [("متن", "lock_text"), ("گیف", "lock_animation"),
                ("مخاطب", "lock_contact"), ("عکس", "lock_photo")],
            4: [("فیلم", "lock_video"), ("صدا", "lock_audio"),
                ("موزیک", "lock_music"), ("بازی", "lock_game")],
            5: [("استیکر", "lock_sticker"), ("فایل", "lock_document"),
                ("اینلاین", "lock_inline"), ("سلفی/ویدئوی گرد", "lock_selfie")],
        }
        entries = pages.get(page, pages[1])
        rows = [[panel_flag_button(label, key, {**flags, **s}) for label, key in entries[i:i+2]]
                for i in range(0, len(entries), 2)]
        if page == 4:
            rows.extend([
                [panel_flag_button("قفل لینک", "lock_links", {**flags, **s}),
                 action_mode_button(gid, "link", "حالت لینک")],
                [panel_flag_button("قفل فوروارد", "lock_forward", {**flags, **s}),
                 action_mode_button(gid, "forward", "حالت فوروارد")],
            ])
        nav = []
        if page > 1: nav.append(InlineKeyboardButton(fancy_button_label("صفحه قبل"), callback_data=f"panel:locks:{page-1}"))
        if page < 5: nav.append(InlineKeyboardButton(fancy_button_label("صفحه بعد"), callback_data=f"panel:locks:{page+1}"))
        if nav: rows.append(nav)
        text = panel_header(f"قفل‌ها | صفحه {page}", update,
            "قفل‌های رسانه‌ای، متن، زبان، یوزرنیم، هشتگ و موقعیت به بررسی پیام‌ها متصل‌اند. "
            "حالت لینک و فوروارد بین حذف پیام، سکوت ۵ دقیقه‌ای و بن جابه‌جا می‌شود. "
            "«سلفی/ویدئوی گرد» از نوع Video Note تلگرام استفاده می‌کند.")
        markup = panel_footer(rows)
    elif section.startswith("grouplocks:"):
        page = int(section.split(":")[-1]) if section.split(":")[-1].isdigit() else 1
        groups = {
            1: ["دستورات", "اکو", "ربات", "خدمات", "دعوت", "ورودی", "استوری", "نظرسنجی", "تبچی", "تکرار"],
            2: ["چک لیست", "ایمیل", "قالب بندی", "میهمان", "لا يوفوتو"],
            3: ["پیام کانال", "پیام عنوان", "کامند", "ریپلای", "اسپویلر", "ویرایش"],
        }
        labels = groups.get(page, groups[1])
        rows = [[InlineKeyboardButton(fancy_button_label(label), callback_data="unsupported:grouplock")]
                for label in labels]
        nav = []
        if page > 1: nav.append(InlineKeyboardButton(fancy_button_label("صفحه قبل"), callback_data=f"panel:grouplocks:{page-1}"))
        if page < 3: nav.append(InlineKeyboardButton(fancy_button_label("صفحه بعد"), callback_data=f"panel:grouplocks:{page+1}"))
        if nav: rows.append(nav)
        text = panel_header(f"قفل‌های گروه | صفحه {page}", update,
            "این موارد هنوز موتور اجرایی و ذخیره‌سازی اختصاصی ندارند؛ با لمس هر مورد، وضعیت عدم پشتیبانی اعلام می‌شود.")
        markup = panel_footer(rows)
    elif section == "admins":
        text = panel_header("مدیران و دسترسی‌ها", update)
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("نمایش مدیران"), callback_data="do:admins")], [InlineKeyboardButton(fancy_button_label("راهنمای دسترسی ربات"), callback_data="do:permissions")]])
    elif section == "members":
        text = panel_header("اعضا و فیلترها", update)
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("نمایش فیلترها"), callback_data="do:filters")], [InlineKeyboardButton(fancy_button_label("راهنمای مدیریت اعضا"), callback_data="help:1")]])
    elif section == "stats":
        text, markup, _ = await render_stats(gid, update.effective_user, context, "home")
    elif section == "subscription":
        with db() as c: row = c.execute("SELECT plan,expires_at FROM subscriptions WHERE chat_id=?", (gid,)).fetchone()
        text = panel_header("اشتراک گروه", update) + f"\n\nطرح: {html.escape(row['plan'] if row else 'trial')}\nپایان: {html.escape(row['expires_at'] if row and row['expires_at'] else 'نامشخص')}"
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("درخواست اشتراک"), callback_data="panel:support")]])
    elif section == "support":
        text = panel_header("پشتیبانی PULSE", update, "برای پیگیری، شناسه گروه و شرح مشکل را برای مالک ارسال کن.")
        markup = panel_footer([[InlineKeyboardButton(fancy_button_label("ارتباط با مالک ربات"), url=f"tg://user?id={OWNER_ID}")]])
    elif section == "owner":
        if not owner: text, markup = panel_header("دسترسی غیرمجاز", update), panel_footer([])
        else:
            with db() as c: count = c.execute("SELECT COUNT(*) FROM group_settings").fetchone()[0]
            text = panel_header("پنل مالک PULSE", update) + f"\n\nگروه‌های ثبت‌شده: {count}"
            markup = panel_footer([[InlineKeyboardButton(fancy_button_label("گزارش گروه‌ها"), callback_data="do:groups")]])
    else: text, markup = panel_header("بخش پیدا نشد", update), panel_footer([])
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
    elif update.effective_message:
        await update.effective_message.reply_text(text, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if not q:
        return
    data = q.data or ""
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
        await q.answer("اشتراک فعال شد.")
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
            if photo:
                await q.message.reply_photo(photo=photo.big_file_id, caption=details, parse_mode="HTML")
                await q.message.delete()
            else:
                await q.edit_message_text(details, parse_mode="HTML", disable_web_page_preview=True)
        except TelegramError as exc:
            LOG.warning("Installed group %s but could not display full group report: %s", chat.id, exc)
            await q.edit_message_text(f"اشتراک {plan} برای گروه ثبت شد و نصب فعال است. شناسه گروه: <code>{chat.id}</code>\nتاریخ پایان: {expiry.isoformat()}", parse_mode="HTML")
        return
    if data in ("panel:close", "help:close"):
        await q.answer()
        if q.message: await q.message.delete()
        return
    if data.startswith("help:"):
        try: page = int(data.split(":", 1)[1])
        except ValueError: page = 0
        page = max(0, min(page, len(HELP_PAGES) - 1))
        await q.answer()
        await q.edit_message_text(help_page_text(page, q.from_user), reply_markup=help_keyboard(page), parse_mode="HTML", disable_web_page_preview=True)
        return
    chat = q.message.chat if q.message else None
    if data.startswith(("panel:", "toggle:", "flag:", "mode:", "unsupported:", "stats:", "do:", "group_lock:")) and chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        if not await is_group_installed(chat.id):
            await q.answer("ابتدا سازنده باید دستور نصب را اجرا و اشتراک را فعال کند.", show_alert=True)
            return
        try:
            member = await context.bot.get_chat_member(chat.id, q.from_user.id)
            is_admin = member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER) or is_owner(q.from_user.id)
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
    if data == "stats:home" or data.startswith("stats:view:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            return
        member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER) and not is_owner(q.from_user.id):
            await q.answer("فقط مدیران گروه اجازه دیدن آمار را دارند.", show_alert=True)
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
        await q.answer()
        body, markup, _ = await render_stats(chat.id, q.from_user, context, view, page)
        await q.edit_message_text(body, reply_markup=markup, parse_mode="HTML", disable_web_page_preview=True)
        return
    if data.startswith("panel:"):
        section = data.split(":",1)[1]
        if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
            member = await context.bot.get_chat_member(chat.id, q.from_user.id)
            if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER) and not is_owner(q.from_user.id):
                await q.answer("فقط مدیران گروه اجازه استفاده از پنل را دارند.", show_alert=True)
                return
        await q.answer()
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, section)
        return
    if data.startswith("toggle:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل تغییر است.", show_alert=True)
            return
        member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER) and not is_owner(q.from_user.id):
            await q.answer("فقط مدیران گروه اجازه تغییر تنظیمات را دارند.", show_alert=True)
            return
        parts = data.split(":")
        key = parts[1]
        return_to = parts[2] if len(parts) > 2 and parts[2] in ("settings", "security") else "settings"
        s = settings(chat.id)
        set_setting(chat.id, key, 0 if s.get(key,0) else 1)
        await q.answer()
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, return_to)
        return
    if data in ("group_lock:toggle", "flag:global_lock"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("قفل گروه فقط داخل گروه قابل تغییر است.", show_alert=True)
            return
        try:
            now_locked = await toggle_group_lock(chat.id, context.bot)
        except (TelegramError, ValueError, TypeError) as exc:
            LOG.warning("Could not change group lock for chat_id=%s: %s", chat.id, exc)
            await q.answer(str(exc) if isinstance(exc, ValueError) else "تغییر وضعیت قفل گروه از طرف تلگرام انجام نشد.", show_alert=True)
            return
        await q.answer("گروه قفل شد؛ اعضای عادی نمی‌توانند پیام بفرستند." if now_locked
                       else "گروه باز شد؛ دسترسی‌های قبلی اعضا برگشت.")
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, "settings:1")
        return
    if data.startswith("flag:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل تغییر است.", show_alert=True)
            return
        key = data.split(":", 1)[1]
        allowed_flags = {
            "media_edit_lock", "delete_on_kick", "delete_poll_edits",
            "lock_text", "lock_photo", "lock_animation", "lock_contact", "lock_video",
            "lock_audio", "lock_music", "lock_game", "lock_sticker", "lock_document",
            "lock_location", "lock_username", "lock_hashtag", "lock_emoji", "lock_inline",
            "lock_persian", "lock_english", "lock_profanity", "lock_selfie",
        }
        if key in ("welcome", "anti_spam", "anti_flood", "lock_links", "lock_forward"):
            current = settings(chat.id).get(key, 0)
            set_setting(chat.id, key, 0 if current else 1)
        elif key in allowed_flags:
            current = get_panel_flags(chat.id).get(key, 0)
            set_panel_flag(chat.id, key, 0 if current else 1)
        elif key in {
            "auto_lock", "auto_cleanup", "strict_primary", "strict_secondary",
            "clear_rank_on_leave", "send_as_title", "poll_status",
            "return_invite", "delete_bot_messages", "speaker_auto_chat",
            "speaker_auto_mode", "speaker_reactive",
        }:
            await q.answer("این گزینه هنوز به عملکرد واقعی متصل نشده و فعال نشده است.", show_alert=True)
            return
        else:
            await q.answer("این گزینه شناخته‌شده نیست.", show_alert=True)
            return
        await q.answer("وضعیت ذخیره شد.")
        lock_page = {
            "lock_username": 1, "lock_hashtag": 1,
            "lock_persian": 2, "lock_english": 2, "lock_profanity": 2,
            "lock_location": 2, "lock_emoji": 2,
            "lock_text": 3, "lock_animation": 3, "lock_contact": 3, "lock_photo": 3,
            "lock_video": 4, "lock_audio": 4, "lock_music": 4, "lock_game": 4,
            "lock_sticker": 5, "lock_document": 5, "lock_inline": 5, "lock_selfie": 5,
            "lock_links": 4, "lock_forward": 4,
        }
        target = ("speaker" if key.startswith("speaker_") else
                  f"locks:{lock_page[key]}" if key in lock_page else
                  f"settings:{2 if key in ('media_edit_lock','clear_rank_on_leave','delete_on_kick','send_as_title') else 3 if key in ('poll_status','delete_poll_edits','return_invite','delete_bot_messages','welcome','anti_spam') else 1}")
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, target)
        return
    if data.startswith("mode:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این گزینه فقط داخل گروه قابل تغییر است.", show_alert=True)
            return
        key = data.split(":", 1)[1]
        if key not in ("link", "forward"):
            await q.answer("حالت نامعتبر است.", show_alert=True)
            return
        current = get_panel_flags(chat.id).get("action_" + key, 0)
        set_panel_value(chat.id, "action_" + key, (current + 1) % 3)
        await q.answer("حالت اقدام ذخیره شد.")
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, "locks:4")
        return
    if data == "unsupported:grouplock":
        await q.answer("این قفل هنوز موتور اجرایی ندارد و فعال نشده است.", show_alert=True)
        return
    if data.startswith("do:"):
        action = data.split(":",1)[1]
        if action == "admins":
            if chat:
                admins = await context.bot.get_chat_administrators(chat.id)
                body = "مدیران گروه:\n" + "\n".join(
                    f"• {m.user.full_name} — {m.user.id}" for m in admins[:30])
            else:
                body = "این گزینه را داخل گروه اجرا کنید."
        elif action == "warnings":
            if chat:
                with db() as c:
                    rows = c.execute(
                        "SELECT w.user_id,w.count,s.full_name,s.username FROM warnings w "
                        "LEFT JOIN seen_members s ON s.chat_id=w.chat_id AND s.user_id=w.user_id "
                        "WHERE w.chat_id=? AND w.count>0 ORDER BY w.count DESC LIMIT 40",
                        (chat.id,),
                    ).fetchall()
                body = "لیست اخطار\n" + ("\n".join(
                    f"• {r['full_name'] or r['username'] or r['user_id']} — {r['count']} اخطار"
                    for r in rows) or "اخطاری ثبت نشده است.")
            else:
                body = "این گزینه را داخل گروه اجرا کنید."
        elif action == "invite":
            if chat:
                try:
                    group = await context.bot.get_chat(chat.id)
                    invite_link = getattr(group, "invite_link", None) or await context.bot.export_chat_invite_link(chat.id)
                    body = "لینک دعوت گروه:\n" + invite_link
                except TelegramError:
                    body = "ساخت لینک دعوت ممکن نشد؛ دسترسی مدیریت لینک‌ها را بررسی کن."
            else:
                body = "این گزینه را داخل گروه اجرا کنید."
        elif action == "group_info":
            if chat:
                try:
                    group = await context.bot.get_chat(chat.id)
                    count = await context.bot.get_chat_member_count(chat.id)
                    body = (f"نام گروه: {group.title or '---'}\nشناسه گروه: {chat.id}\n"
                            f"نوع گروه: {chat.type}\nتعداد اعضا: {count}")
                except TelegramError:
                    body = "دریافت اطلاعات گروه ممکن نشد."
            else:
                body = "این گزینه را داخل گروه اجرا کنید."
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
        elif action in ("banned", "muted"):
            body = ("فهرست کامل اعضای مسدودشده از Bot API فعلی تلگرام قابل دریافت نیست؛ "
                    "این ربات هنوز فهرست محلی قابل اتکایی از این عملیات نگه نمی‌دارد.")
        elif action == "add_stats":
            if chat:
                with db() as c:
                    row = c.execute("SELECT COUNT(*) AS total FROM invited_members WHERE chat_id=?", (chat.id,)).fetchone()
                    top = c.execute(
                        "SELECT inviter_id,COUNT(*) AS total FROM invited_members WHERE chat_id=? "
                        "GROUP BY inviter_id ORDER BY total DESC LIMIT 10", (chat.id,)
                    ).fetchall()
                body = "آمار ادد ثبت‌شده توسط ربات\nمجموع اعضای ثبت‌شده: " + str(row["total"])
                for item in top:
                    body += f"\n• شناسه {item['inviter_id']}: {item['total']} عضو"
                if not top:
                    body += "\nهنوز داده‌ای ثبت نشده است."
            else:
                body = "این گزینه را داخل گروه اجرا کنید."
        elif action in ("config", "night_mode", "owners", "special_members",
                        "rules", "join_exempt", "single_list", "add_exempt", "blocked_join"):
            explanations = {
                "config": "فهرست پیکربندی پیشرفته هنوز به تنظیمات واقعی متصل نشده است.",
                "night_mode": "گزینه 22:50 در حال حاضر در کد، زمان‌بندی یا وضعیت ذخیره‌شده‌ای ندارد.",
                "owners": "اطلاعات «مالكين 1» در ساختار فعلی پایگاه داده تعریف نشده است.",
                "special_members": "فهرست اعضای ویژه هنوز در پایگاه داده ثبت نمی‌شود.",
                "rules": "قوانین گروه هنوز در پایگاه داده این نسخه ذخیره نشده است.",
                "join_exempt": "فهرست معافیت جوین هنوز پیاده‌سازی نشده است.",
                "single_list": "لیست تک هنوز تعریف و ذخیره‌سازی نشده است.",
                "add_exempt": "فهرست معافیت ادد هنوز پیاده‌سازی نشده است.",
                "blocked_join": "فهرست ورود ممنوع هنوز در پایگاه داده ثبت نمی‌شود.",
            }
            body = explanations[action]
        else:
            body = "درخواست ناشناخته."
        await q.answer()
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


async def resolve_target(update: Update, context: ContextTypes.DEFAULT_TYPE):
    message, chat = update.effective_message, update.effective_chat
    if not message or not chat: return None
    if message.reply_to_message and message.reply_to_message.from_user:
        return message.reply_to_message.from_user
    for entity in (message.entities or []):
        if entity.type == MessageEntity.TEXT_MENTION and entity.user: return entity.user
    if not context.args: return None
    raw = context.args[0].strip()
    if raw.startswith("@"):
        with db() as c:
            row = c.execute("SELECT user_id FROM seen_members WHERE chat_id=? AND lower(username)=?",
                            (chat.id, raw[1:].casefold())).fetchone()
        if not row: return None
        user_id = int(row["user_id"])
    else:
        if not raw.lstrip("-").isdigit(): return None
        user_id = int(raw)
    try:
        return (await context.bot.get_chat_member(chat.id, user_id)).user
    except TelegramError:
        with db() as c:
            row = c.execute("SELECT user_id,username,full_name FROM seen_members WHERE chat_id=? AND user_id=?",
                            (chat.id,user_id)).fetchone()
        if not row: return None
        from telegram import User
        return User(id=row["user_id"], first_name=row["full_name"] or str(user_id),
                    is_bot=False, username=row["username"])


async def target_or_silent(update: Update, context: ContextTypes.DEFAULT_TYPE, protect_group_admins: bool = False):
    if not await require_admin(update, context): return None
    target = await resolve_target(update, context)
    if not target and update.effective_message:
        await update.effective_message.reply_text("کاربر را با ریپلای، شناسه عددی یا @username مشخص کن.")
    if target and (target.is_bot or target.id == OWNER_ID):
        await update.effective_message.reply_text("این کاربر قابل مدیریت نیست.")
        return None
    if target and protect_group_admins:
        try:
            member = await context.bot.get_chat_member(update.effective_chat.id, target.id)
        except TelegramError:
            await update.effective_message.reply_text("مقام کاربر در گروه قابل بررسی نیست؛ اقدامی انجام نشد.")
            return None
        if member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER):
            await update.effective_message.reply_text(
                f"{target_mention(target)} در ربات مقام دارد. این دستور امکان‌پذیر نیست.",
                parse_mode="HTML",
            )
            return None
    return target


async def warn_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context)
    if not target: return
    with db() as c:
        c.execute("INSERT INTO warnings(chat_id,user_id,count) VALUES(?,?,1) ON CONFLICT(chat_id,user_id) DO UPDATE SET count=count+1",
                  (update.effective_chat.id,target.id))
        count = c.execute("SELECT count FROM warnings WHERE chat_id=? AND user_id=?",
                          (update.effective_chat.id,target.id)).fetchone()["count"]
        c.commit()
    await update.effective_message.reply_text(f"اخطار برای {target_mention(target)} ثبت شد. تعداد: {count}", parse_mode="HTML")


async def clearwarn_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context)
    if not target: return
    with db() as c:
        c.execute("DELETE FROM warnings WHERE chat_id=? AND user_id=?", (update.effective_chat.id,target.id))
        c.commit()
    await update.effective_message.reply_text(f"اخطارهای {target_mention(target)} پاک شد.", parse_mode="HTML")


async def mute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context)
    if not target: return
    nums = [x for x in context.args if x.isdigit()]
    minutes = max(1,min(int(nums[-1]),10080)) if nums else 10
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    try:
        await context.bot.restrict_chat_member(update.effective_chat.id,target.id,
            permissions=ChatPermissions(can_send_messages=False,can_send_audios=False,can_send_documents=False,
                can_send_photos=False,can_send_videos=False,can_send_video_notes=False,can_send_voice_notes=False,
                can_send_polls=False,can_send_other_messages=False,can_add_web_page_previews=False),until_date=until)
        await update.effective_message.reply_text(f"کاربر {target_mention(target)} محدود شد.",parse_mode="HTML")
    except TelegramError:
        await update.effective_message.reply_text("محدودسازی انجام نشد.")


async def unmute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context)
    if not target: return
    try:
        await context.bot.restrict_chat_member(update.effective_chat.id,target.id,
            permissions=ChatPermissions(can_send_messages=True,can_send_audios=True,can_send_documents=True,
                can_send_photos=True,can_send_videos=True,can_send_video_notes=True,can_send_voice_notes=True,
                can_send_polls=True,can_send_other_messages=True,can_add_web_page_previews=True))
        await update.effective_message.reply_text(f"محدودیت {target_mention(target)} برداشته شد.",parse_mode="HTML")
    except TelegramError:
        await update.effective_message.reply_text("رفع محدودیت انجام نشد.")


async def ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context, protect_group_admins=True)
    if not target: return
    try:
        await context.bot.ban_chat_member(
            update.effective_chat.id, target.id,
            revoke_messages=bool(get_panel_flags(update.effective_chat.id).get("delete_on_kick", 0)),
        )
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
        await update.effective_message.reply_text(f"مسدودی {target_mention(target)} برداشته شد.",parse_mode="HTML")
    except TelegramError:
        await update.effective_message.reply_text("رفع مسدودی انجام نشد.")


async def kick_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    target = await target_or_silent(update, context, protect_group_admins=True)
    if not target: return
    try:
        await context.bot.ban_chat_member(
            update.effective_chat.id, target.id,
            revoke_messages=bool(settings(update.effective_chat.id).get("delete_on_kick", 0)),
        )
        await context.bot.unban_chat_member(update.effective_chat.id,target.id,only_if_banned=True)
        await update.effective_message.reply_text(f"کاربر {target_mention(target)} از گروه اخراج شد.",parse_mode="HTML")
    except TelegramError:
        await update.effective_message.reply_text("اخراج انجام نشد.")

async def welcome_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    val = 0 if context.args and context.args[0].lower() in ("off","خاموش","0") else 1
    set_setting(update.effective_chat.id, "welcome", val)
    await update.effective_message.reply_text(f"خوشامدگویی {toggle(val)} شد.")

async def filter_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    raw = " ".join(context.args)
    if "|" not in raw:
        await update.effective_message.reply_text("فرمت: /filter کلمه | پاسخ"); return
    keyword, response = [x.strip() for x in raw.split("|",1)]
    if not keyword or not response:
        await update.effective_message.reply_text("کلمه و پاسخ نباید خالی باشند."); return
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
    if len(context.args) < 2:
        await update.effective_message.reply_text("فرمت: /lock links|forward|flood on|off")
        return
    target, mode = context.args[0].lower(), context.args[1].lower()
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
    now = datetime.now(timezone.utc)
    expiry = (now + timedelta(days=days)).isoformat()
    with db() as c:
        c.execute(
            "INSERT INTO subscriptions(chat_id,plan,expires_at,updated_by) VALUES(?,?,?,?) "
            "ON CONFLICT(chat_id) DO UPDATE SET plan='premium',expires_at=excluded.expires_at,"
            "updated_by=excluded.updated_by,updated_at=CURRENT_TIMESTAMP",
            (chat_id, "premium", expiry, OWNER_ID),
        )
        c.execute(
            "INSERT INTO group_installations(chat_id,plan,installed_at,expires_at,installed_by) "
            "VALUES(?,?,?,?,?) ON CONFLICT(chat_id) DO UPDATE SET plan=excluded.plan,"
            "installed_at=excluded.installed_at,expires_at=excluded.expires_at,installed_by=excluded.installed_by",
            (chat_id, "premium", now.isoformat(), expiry, OWNER_ID),
        )
        c.commit()
    await update.effective_message.reply_text(f"اشتراک گروه {chat_id} برای {days} روز ثبت شد.")

async def revoke_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("فقط مالک ربات اجازه دارد."); return
    if not context.args or not context.args[0].lstrip("-").isdigit():
        await update.effective_message.reply_text("فرمت: /revoke CHAT_ID"); return
    gid = int(context.args[0])
    with db() as c:
        c.execute(
            "UPDATE subscriptions SET plan='free',expires_at=NULL,updated_by=?,"
            "updated_at=CURRENT_TIMESTAMP WHERE chat_id=?",
            (OWNER_ID, gid),
        )
        c.execute("DELETE FROM group_installations WHERE chat_id=?", (gid,))
        c.commit()
    await update.effective_message.reply_text(f"اشتراک ویژه گروه {gid} لغو شد.")

SPAM_PATTERNS = (
    re.compile(r"(?:crypto|casino|betting|giveaway|airdrop|double your money|free prize)", re.I),
)

# A small conservative Persian profanity matcher; administrators can expand this list in code.
PERSIAN_PROFANITY = ("کص", "کسکش", "کیر", "جنده", "حرومزاده", "گوه")
def contains_persian_profanity(value: str) -> bool:
    normalized = re.sub(r"\s+", "", value.casefold())
    return any(term in normalized for term in PERSIAN_PROFANITY)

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
        if user and message and message.text and requires_channel_membership(message.text):
            try:
                member = await context.bot.get_chat_member(chat.id, user.id)
                admin_sender = member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER) or is_owner(user.id)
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

async def moderation_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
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
        if user.id in await cached_admin_ids(chat.id, context.bot):
            return
    except TelegramError:
        return
    text = msg.text or msg.caption or ""
    key = (chat.id,user.id)
    now = time.monotonic()
    q = USER_ACTIVITY[key]
    q.append(now)
    while q and now-q[0] > FLOOD_WINDOW:
        q.popleft()
    reason: Optional[str] = None
    if s.get("anti_flood",1) and len(q) >= FLOOD_LIMIT:
        reason = "flood"
    if not reason and s.get("lock_links",0) and re.search(r"(?:https?://|t\.me/|www\.)", text, re.I):
        reason = "link"
    if not reason and s.get("lock_forward",0) and (msg.forward_origin is not None):
        reason = "forward"
    flags = get_panel_flags(chat.id)
    if not reason and flags.get("media_edit_lock", 0) and msg.edit_date and (
        msg.photo or msg.video or msg.animation or msg.audio or msg.voice or msg.document or msg.video_note
    ):
        reason = "media_edit"
    if not reason and flags.get("delete_poll_edits", 0) and msg.edit_date and msg.poll:
        reason = "poll_edit"
    if not reason and flags.get("lock_text", 0) and text and not (msg.text or "").startswith("/"):
        reason = "text"
    if not reason and flags.get("lock_photo", 0) and msg.photo:
        reason = "photo"
    if not reason and flags.get("lock_video", 0) and msg.video:
        reason = "video"
    if not reason and flags.get("lock_animation", 0) and msg.animation:
        reason = "animation"
    if not reason and flags.get("lock_contact", 0) and msg.contact:
        reason = "contact"
    if not reason and flags.get("lock_audio", 0) and (msg.audio or msg.voice):
        reason = "audio"
    if not reason and flags.get("lock_music", 0) and msg.audio and (msg.audio.title or msg.audio.performer):
        reason = "music"
    if not reason and flags.get("lock_game", 0) and msg.game:
        reason = "game"
    if not reason and flags.get("lock_sticker", 0) and msg.sticker:
        reason = "sticker"
    if not reason and flags.get("lock_document", 0) and msg.document:
        reason = "document"
    if not reason and flags.get("lock_inline", 0) and msg.via_bot:
        reason = "inline"
    if not reason and flags.get("lock_selfie", 0) and msg.video_note:
        reason = "selfie"
    if not reason and flags.get("lock_location", 0) and (msg.location or msg.venue):
        reason = "location"
    if not reason and text and flags.get("lock_persian", 0) and re.search(r"[\u0600-\u06FF]", text):
        reason = "persian"
    if not reason and text and flags.get("lock_english", 0) and re.search(r"[A-Za-z]", text):
        reason = "english"
    if not reason and text and flags.get("lock_profanity", 0) and contains_persian_profanity(text):
        reason = "profanity"
    if not reason and text and flags.get("lock_username", 0) and re.search(r"(?<!\w)@[A-Za-z0-9_]{5,}", text):
        reason = "username"
    if not reason and text and flags.get("lock_hashtag", 0) and re.search(r"(?<!\w)#[\w]+", text):
        reason = "hashtag"
    if not reason and text and flags.get("lock_emoji", 0) and re.search(r"[\U0001F300-\U0001FAFF]", text):
        reason = "emoji"
    if not reason and s.get("anti_spam",1):
        lowered = text.casefold()
        if any(p.search(lowered) for p in SPAM_PATTERNS):
            reason = "spam"
        else:
            repeats = REPEAT_ACTIVITY[key]
            if text.strip():
                repeats.append(re.sub(r"\s+"," ",lowered)[:180])
                while len(repeats)>4: repeats.popleft()
                if len(repeats)>=4 and len(set(repeats))==1:
                    reason = "repeat"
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
    action_mode = flags.get("action_" + reason, 0) if reason in ("link", "forward") else 0
    try:
        await msg.delete()
        with db() as c:
            c.execute("UPDATE activity SET deleted=deleted+1 WHERE chat_id=?", (chat.id,)); c.commit()
    except (Forbidden, BadRequest) as e:
        LOG.warning("Could not delete suspected %s message in %s: %s", reason, chat.id, e)
        if action_mode == 0:
            return
    except TelegramError as e:
        LOG.warning("Delete failed: %s", e)
        if action_mode == 0:
            return
    if reason == "flood":
        try:
            until = datetime.now(timezone.utc)+timedelta(minutes=FLOOD_MUTE_MINUTES)
            await context.bot.restrict_chat_member(chat.id,user.id,
                permissions=ChatPermissions(can_send_messages=False),until_date=until)
        except TelegramError:
            pass
    elif reason in ("link", "forward") and action_mode == 1:
        try:
            until = datetime.now(timezone.utc) + timedelta(minutes=5)
            await context.bot.restrict_chat_member(chat.id, user.id,
                permissions=ChatPermissions(can_send_messages=False), until_date=until)
        except TelegramError as exc:
            LOG.warning("Could not mute user for %s in %s: %s", reason, chat.id, exc)
    elif reason in ("link", "forward") and action_mode == 2:
        try:
            await context.bot.ban_chat_member(chat.id, user.id)
        except TelegramError as exc:
            LOG.warning("Could not ban user for %s in %s: %s", reason, chat.id, exc)

async def welcome_new_members(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat, msg = update.effective_chat, update.effective_message
    if not chat or not msg or chat.type not in (ChatType.GROUP,ChatType.SUPERGROUP):
        return
    if not await is_group_installed(chat.id):
        return
    inviter = msg.from_user
    for member in msg.new_chat_members:
        if member.is_bot:
            continue
        if inviter and inviter.id != member.id:
            with db() as c:
                c.execute(
                    "INSERT OR IGNORE INTO invited_members(chat_id,inviter_id,added_user_id) VALUES(?,?,?)",
                    (chat.id, inviter.id, member.id)
                )
                c.commit()
        s = settings(chat.id)
        if not s.get("welcome",1):
            continue
        try:
            await msg.reply_text(WELCOME_DEFAULT.format(name=member.mention_html()), parse_mode="HTML")
        except TelegramError:
            pass

async def post_init(app: Application) -> None:
    """Publish the unified command list for the single PULSE bot."""
    commands = [
        BotCommand("start", "شروع و معرفی PULSE"),
        BotCommand("help", "راهنمای دستورها"),
        BotCommand("panel", "پنل مدیریت گروه"),
        BotCommand("install", "نصب گروه توسط سازنده"),
        BotCommand("nickname", "تنظیم لقب پاسخ آزمایشی ربات"),
        BotCommand("settings", "تنظیمات گروه"),
        BotCommand("security", "امنیت و ضداسپم"),
        BotCommand("lock", "قفل لینک، فوروارد یا سیل"),
        BotCommand("admins", "فهرست مدیران"),
        BotCommand("permissions", "راهنمای دسترسی‌ها"),
        BotCommand("warn", "ثبت اخطار با ریپلای، شناسه یا نام کاربری"),
        BotCommand("clearwarn", "پاک‌کردن اخطارهای عضو"),
        BotCommand("mute", "محدودکردن عضو با ریپلای"),
        BotCommand("unmute", "رفع محدودیت با ریپلای"),
        BotCommand("ban", "مسدودسازی با ریپلای"),
        BotCommand("unban", "رفع مسدودی با شناسه"),
        BotCommand("kick", "اخراج عضو با ریپلای"),
        BotCommand("welcome", "تنظیم خوشامدگویی"),
        BotCommand("filter", "افزودن فیلتر کلمه"),
        BotCommand("filters", "فهرست فیلترها"),
        BotCommand("unfilter", "حذف فیلتر کلمه"),
        BotCommand("report", "گزارش گروه"),
        BotCommand("subscription", "وضعیت اشتراک"),
        BotCommand("support", "ارتباط با پشتیبانی"),
        BotCommand("ping", "بررسی اتصال"),
        BotCommand("id", "نمایش شناسه‌ها"),
        BotCommand("groupid", "شناسه گروه"),
        BotCommand("truthdare", "بازی حقیقت و جرأت"),
        BotCommand("voicetest", "آزمایش صدای PULSE ACCOUNT"),
        BotCommand("voicestop", "توقف پخش صدا"),
    ]
    await app.bot.set_my_commands(commands, scope=BotCommandScopeDefault())
    await app.bot.set_my_commands(commands, scope=BotCommandScopeAllGroupChats())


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
        "start": start, "help": help_command, "ping": ping, "id": show_id, "install": install_command, "nickname": nickname_command,
        "panel": panel, "settings": settings_command, "security": security_command,
        "admins": admins_command, "permissions": permissions_command, "owner": owner_command,
        "support": support_command, "warn": warn_command, "clearwarn": clearwarn_command, "mute": mute_command,
        "unmute": unmute_command, "ban": ban_command, "unban": unban_command,
        "kick": kick_command, "welcome": welcome_command, "filter": filter_command,
        "filters": filters_command, "unfilter": unfilter_command, "lock": lock_command,
        "report": report_command, "subscription": subscription_command,
    }
    callback = callbacks.get(command_name)
    if callback:
        await callback(update, context)


def register_handlers(application: Application) -> None:
    """Attach all group-management features to the one shared Telegram application."""
    init_db()
    application.add_handler(
        MessageHandler(filters.ALL, preinstall_gate),
        group=-3,
    )
    application.add_handler(
        MessageHandler(filters.ALL & ~filters.StatusUpdate.ALL, moderation_handler),
        group=-2,
    )
    application.add_handler(
        MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome_new_members),
        group=-1,
    )
    handlers = [
        ("start", start), ("help", help_command), ("ping", ping), ("id", show_id), ("install", install_command), ("nickname", nickname_command),
        ("panel", panel), ("settings", settings_command), ("security", security_command),
        ("admins", admins_command), ("permissions", permissions_command),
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
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_command_alias),
        group=1,
    )
    application.add_handler(CallbackQueryHandler(callback_handler))