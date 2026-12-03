"""PULSE BOT 2 - independent group management application."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import sqlite3
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, BotCommand,
    BotCommandScopeAllGroupChats, BotCommandScopeDefault, ChatPermissions,
)
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import BadRequest, Forbidden, TelegramError
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler, ContextTypes,
    MessageHandler, filters,
)

OWNER_ID = int(os.getenv("BOT2_OWNER_ID", "7361198009"))
DB_PATH = Path(os.getenv("BOT2_DB_PATH", "data/pulse_bot2.sqlite3"))
LOG = logging.getLogger("PULSE_BOT_2")
FLOOD_WINDOW = 8.0
FLOOD_LIMIT = 6
FLOOD_MUTE_MINUTES = 2
USER_ACTIVITY: dict[tuple[int, int], deque[float]] = defaultdict(deque)
ADMIN_CACHE: dict[int, tuple[float, set[int]]] = {}
REPEAT_ACTIVITY: dict[tuple[int, int], deque[str]] = defaultdict(deque)
WELCOME_DEFAULT = "به گروه خوش آمدید، {name}."

# Plain Persian text aliases are supported in groups alongside the existing /commands.
PERSIAN_COMMAND_ALIASES = {
    "شروع": "start", "راهنما": "help", "پنل": "panel",
    "تنظیمات": "settings", "امنیت": "security", "مدیران": "admins",
    "دسترسی": "permissions", "مالک": "owner", "پشتیبانی": "support",
    "اخطار": "warn", "سکوت": "mute", "رفع سکوت": "unmute",
    "مسدودسازی": "ban", "رفع مسدودی": "unban", "اخراج": "kick",
    "خوشامدگویی": "welcome", "فیلتر": "filter", "فیلترها": "filters",
    "حذف فیلتر": "unfilter", "قفل": "lock", "گزارش": "report",
    "اشتراک": "subscription", "اتصال": "ping", "شناسه": "id",
    "شناسه گروه": "id",
}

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
            updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS warnings(
            chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL,
            count INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS filters(
            chat_id INTEGER NOT NULL, keyword TEXT NOT NULL, response TEXT NOT NULL,
            PRIMARY KEY(chat_id,keyword)
        );
        CREATE TABLE IF NOT EXISTS subscriptions(
            chat_id INTEGER PRIMARY KEY, plan TEXT NOT NULL DEFAULT 'trial',
            expires_at TEXT, updated_by INTEGER, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS activity(
            chat_id INTEGER PRIMARY KEY, messages INTEGER NOT NULL DEFAULT 0,
            deleted INTEGER NOT NULL DEFAULT 0, last_seen TEXT
        );
        """)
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
            (chat_id, "trial", (datetime.now(timezone.utc)+timedelta(days=7)).isoformat()),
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

async def require_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    if await is_group_admin(update, context):
        return True
    if update.effective_message:
        await update.effective_message.reply_text("این دستور فقط برای مدیران گروه فعال است.")
    return False

def main_keyboard(owner: bool = False) -> InlineKeyboardMarkup:
    rows = [
        [InlineKeyboardButton("مدیریت گروه", callback_data="panel:group"),
         InlineKeyboardButton("تنظیمات", callback_data="panel:settings")],
        [InlineKeyboardButton("امنیت و ضداسپم", callback_data="panel:security"),
         InlineKeyboardButton("مدیران و دسترسی‌ها", callback_data="panel:admins")],
        [InlineKeyboardButton("اعضا و فیلترها", callback_data="panel:members"),
         InlineKeyboardButton("گزارش و آمار", callback_data="panel:stats")],
        [InlineKeyboardButton("اشتراک", callback_data="panel:subscription"),
         InlineKeyboardButton("پشتیبانی", callback_data="panel:support")],
    ]
    if owner:
        rows.insert(0, [InlineKeyboardButton("پنل مالک ربات", callback_data="panel:owner")])
    return InlineKeyboardMarkup(rows)

def back_keyboard() -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([[InlineKeyboardButton("بازگشت به پنل", callback_data="panel:home")]])

def toggle(v: int) -> str:
    return "فعال" if v else "غیرفعال"

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    user = update.effective_user
    if update.effective_chat and update.effective_chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        ensure_group(update.effective_chat.id, update.effective_chat.title or "")
        await update.effective_message.reply_text("PULSE BOT 2 فعال است. برای مدیریت از /panel استفاده کنید.")
        return
    owner = bool(user and is_owner(user.id))
    await update.effective_message.reply_text(
        "PULSE | مرکز مدیریت گروه\n\n"
        "برای افزودن ربات به گروه، آن را به گروه اضافه و به مدیر ارتقا دهید. "
        "برای کنترل کامل پیام‌ها، دسترسی حذف پیام و تنظیم Privacy Mode لازم است.",
        reply_markup=main_keyboard(owner),
    )

async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "راهنمای PULSE BOT 2\n"
        "/panel — پنل مدیریت\n/settings — تنظیمات گروه\n/security — امنیت گروه\n"
        "/admins — فهرست مدیران\n/permissions — راهنمای دسترسی‌ها\n"
        "/warn — اخطار به عضو (با ریپلای)\n/mute — سکوت عضو (با ریپلای)\n"
        "/unmute — رفع سکوت (با ریپلای)\n/ban — مسدودسازی (با ریپلای)\n"
        "/unban ID — رفع مسدودی با شناسه\n/kick — اخراج عضو (با ریپلای)\n"
        "/welcome on|off — خوشامدگویی\n/filter کلمه | پاسخ — افزودن فیلتر\n/filters — فهرست فیلترها\n"
        "/report — گزارش گروه\n/subscription — وضعیت اشتراک\n/support — پشتیبانی"
    )

async def ping(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text("PULSE BOT 2: اتصال برقرار است.")

async def show_id(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        f"User ID: {update.effective_user.id}\nChat ID: {update.effective_chat.id}"
    )

async def panel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        ensure_group(chat.id, chat.title or "")
        if not await require_admin(update, context):
            return
    await update.effective_message.reply_text(
        "PULSE | پنل کنترل\nبخش موردنظر را انتخاب کنید:",
        reply_markup=main_keyboard(bool(update.effective_user and is_owner(update.effective_user.id))),
    )

async def settings_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    await show_panel(update, context, "settings")

async def security_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context):
        return
    await show_panel(update, context, "security")

async def admins_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat = update.effective_chat
    if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        await update.effective_message.reply_text("این دستور را داخل گروه اجرا کنید.")
        return
    try:
        admins = await context.bot.get_chat_administrators(chat.id)
        lines = ["مدیران گروه:"]
        for m in admins[:30]:
            u = m.user
            label = ("@" + u.username) if u.username else (u.full_name or str(u.id))
            lines.append(f"• {label} — {u.id}")
        await update.effective_message.reply_text("\n".join(lines))
    except TelegramError as e:
        await update.effective_message.reply_text(f"دریافت فهرست مدیران ممکن نشد: {e}")

async def permissions_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "برای عملکرد کامل، PULSE را در گروه مدیر کنید و این دسترسی‌ها را بدهید:\n"
        "• حذف پیام‌ها\n• محدودکردن اعضا\n• دعوت کاربران (برای قابلیت‌های دعوت)\n\n"
        "مدیر گروه باید از طریق پنل تلگرام به ربات دسترسی‌های لازم را بدهد."
    )

async def owner_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not update.effective_user or not is_owner(update.effective_user.id):
        await update.effective_message.reply_text("این بخش فقط برای مالک ربات است.")
        return
    await update.effective_message.reply_text("PULSE | پنل مالک", reply_markup=main_keyboard(True))

async def support_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.effective_message.reply_text(
        "مرکز پشتیبانی PULSE\n"
        "برای ارتباط مستقیم با مالک، از دکمه زیر استفاده کنید. "
        "در صورت نیاز به پیگیری، شناسه گروه و شرح مشکل را ارسال کنید.",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton("ارتباط با مالک ربات", url=f"tg://user?id={OWNER_ID}")],
            [InlineKeyboardButton("بازگشت به پنل", callback_data="panel:home")],
        ]),
    )

async def show_panel(update: Update, context: ContextTypes.DEFAULT_TYPE, section: str) -> None:
    chat = update.effective_chat
    if not chat:
        return
    gid = chat.id
    s = settings(gid) if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) else {}
    if section == "home":
        text = "PULSE | پنل کنترل\nبخش موردنظر را انتخاب کنید:"
        markup = main_keyboard(bool(update.effective_user and is_owner(update.effective_user.id)))
    elif section == "settings":
        text = ("تنظیمات گروه\n"
                f"خوشامدگویی: {toggle(s.get('welcome',1))}\n"
                f"ضداسپم: {toggle(s.get('anti_spam',1))}\n"
                f"ضدسیل پیام: {toggle(s.get('anti_flood',1))}\n"
                f"قفل لینک: {toggle(s.get('lock_links',0))}\n"
                f"قفل فوروارد: {toggle(s.get('lock_forward',0))}")
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton(f"خوشامدگویی: {toggle(s.get('welcome',1))}", callback_data="toggle:welcome"),
             InlineKeyboardButton(f"ضداسپم: {toggle(s.get('anti_spam',1))}", callback_data="toggle:anti_spam")],
            [InlineKeyboardButton(f"ضدسیل: {toggle(s.get('anti_flood',1))}", callback_data="toggle:anti_flood"),
             InlineKeyboardButton(f"قفل لینک: {toggle(s.get('lock_links',0))}", callback_data="toggle:lock_links")],
            [InlineKeyboardButton(f"قفل فوروارد: {toggle(s.get('lock_forward',0))}", callback_data="toggle:lock_forward")],
            [InlineKeyboardButton("بازگشت", callback_data="panel:home")],
        ])
    elif section == "security":
        text = "امنیت گروه\nقابلیت‌های ضداسپم، ضدسیل، قفل لینک و قفل فوروارد از این بخش کنترل می‌شوند."
        markup = InlineKeyboardMarkup([
            [InlineKeyboardButton("ضداسپم", callback_data="toggle:anti_spam"),
             InlineKeyboardButton("ضدسیل", callback_data="toggle:anti_flood")],
            [InlineKeyboardButton("قفل لینک", callback_data="toggle:lock_links"),
             InlineKeyboardButton("قفل فوروارد", callback_data="toggle:lock_forward")],
            [InlineKeyboardButton("بازگشت", callback_data="panel:home")],
        ])
    elif section == "admins":
        text = "مدیران و دسترسی‌ها\nسطح دسترسی مدیران گروه از تنظیمات خود تلگرام کنترل می‌شود. PULSE فقط دستورات مجاز مدیران را اجرا می‌کند."
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("نمایش مدیران", callback_data="do:admins")],
                                       [InlineKeyboardButton("راهنمای دسترسی ربات", callback_data="do:permissions")],
                                       [InlineKeyboardButton("بازگشت", callback_data="panel:home")]])
    elif section == "members":
        text = "اعضا و فیلترها\nبرای مدیریت عضو، دستورهای /warn /mute /unmute /ban /unban /kick را استفاده کنید.\nفیلتر: /filter کلمه | پاسخ"
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("نمایش فیلترها", callback_data="do:filters")],
                                       [InlineKeyboardButton("بازگشت", callback_data="panel:home")]])
    elif section == "stats":
        with db() as c:
            row = c.execute("SELECT messages,deleted,last_seen FROM activity WHERE chat_id=?", (gid,)).fetchone()
        text = (f"گزارش گروه\nپیام‌های بررسی‌شده: {row['messages'] if row else 0}\n"
                f"پیام‌های حذف‌شده: {row['deleted'] if row else 0}\nآخرین فعالیت: {row['last_seen'] if row else '—'}")
        markup = back_keyboard()
    elif section == "subscription":
        with db() as c:
            row = c.execute("SELECT plan,expires_at FROM subscriptions WHERE chat_id=?", (gid,)).fetchone()
        text = f"اشتراک گروه\nطرح: {row['plan'] if row else 'trial'}\nپایان: {row['expires_at'] if row and row['expires_at'] else 'نامشخص'}\n\nبرای خرید یا تمدید با پشتیبانی تماس بگیرید."
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("درخواست اشتراک", callback_data="panel:support")],
                                       [InlineKeyboardButton("بازگشت", callback_data="panel:home")]])
    elif section == "support":
        text = "پشتیبانی PULSE\nبرای ارتباط با مالک و درخواست خرید یا تمدید اشتراک اقدام کنید."
        markup = InlineKeyboardMarkup([[InlineKeyboardButton("ارتباط با مالک", url=f"tg://user?id={OWNER_ID}")],
                                       [InlineKeyboardButton("بازگشت", callback_data="panel:home")]])
    elif section == "owner":
        if not update.effective_user or not is_owner(update.effective_user.id):
            text, markup = "دسترسی غیرمجاز.", back_keyboard()
        else:
            with db() as c:
                count = c.execute("SELECT COUNT(*) FROM group_settings").fetchone()[0]
            text = f"پنل مالک PULSE\nشناسه مالک: {OWNER_ID}\nگروه‌های ثبت‌شده: {count}\n\nدستورهای مالک:\n/grant CHAT_ID روز\n/revoke CHAT_ID"
            markup = InlineKeyboardMarkup([[InlineKeyboardButton("گزارش گروه‌ها", callback_data="do:groups")],
                                           [InlineKeyboardButton("بازگشت", callback_data="panel:home")]])
    else:
        text, markup = "بخش پیدا نشد.", back_keyboard()
    if update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=markup)
    elif update.effective_message:
        await update.effective_message.reply_text(text, reply_markup=markup)

async def callback_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q = update.callback_query
    if not q:
        return
    await q.answer()
    data = q.data or ""
    chat = q.message.chat if q.message else None
    if data.startswith("panel:"):
        section = data.split(":",1)[1]
        if chat and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
            member = await context.bot.get_chat_member(chat.id, q.from_user.id)
            if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER) and not is_owner(q.from_user.id):
                await q.answer("فقط مدیران گروه اجازه استفاده دارند.", show_alert=True)
                return
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, section)
        return
    if data.startswith("toggle:"):
        if not chat or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
            await q.answer("این تنظیم فقط داخل گروه قابل تغییر است.", show_alert=True)
            return
        member = await context.bot.get_chat_member(chat.id, q.from_user.id)
        if member.status not in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER) and not is_owner(q.from_user.id):
            await q.answer("دسترسی مدیر لازم است.", show_alert=True)
            return
        key = data.split(":",1)[1]
        s = settings(chat.id)
        set_setting(chat.id, key, 0 if s.get(key,0) else 1)
        fake = Update(update.update_id, callback_query=q)
        await show_panel(fake, context, "settings")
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
        await q.edit_message_text(body, reply_markup=back_keyboard())
        return

def replied_user(update: Update):
    msg = update.effective_message
    return msg.reply_to_message.from_user if msg and msg.reply_to_message else None

async def warn_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    target = replied_user(update)
    if not target:
        await update.effective_message.reply_text("برای اخطار، روی پیام عضو ریپلای کنید."); return
    if target.is_bot or target.id == OWNER_ID:
        await update.effective_message.reply_text("این کاربر قابل اخطار نیست."); return
    with db() as c:
        c.execute("INSERT INTO warnings(chat_id,user_id,count) VALUES(?,?,1) ON CONFLICT(chat_id,user_id) DO UPDATE SET count=count+1",
                  (update.effective_chat.id,target.id))
        count = c.execute("SELECT count FROM warnings WHERE chat_id=? AND user_id=?",
                          (update.effective_chat.id,target.id)).fetchone()["count"]
        c.commit()
    await update.effective_message.reply_text(f"اخطار برای {target.full_name} ثبت شد. تعداد اخطار: {count}")

async def mute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    target = replied_user(update)
    if not target:
        await update.effective_message.reply_text("برای سکوت، روی پیام عضو ریپلای کنید."); return
    try:
        minutes = max(1, min(int(context.args[0]), 10080)) if context.args else 10
    except ValueError:
        minutes = 10
    until = datetime.now(timezone.utc) + timedelta(minutes=minutes)
    try:
        await context.bot.restrict_chat_member(update.effective_chat.id, target.id,
            permissions=ChatPermissions(can_send_messages=False, can_send_audios=False,
                can_send_documents=False, can_send_photos=False, can_send_videos=False,
                can_send_video_notes=False, can_send_voice_notes=False, can_send_polls=False,
                can_send_other_messages=False, can_add_web_page_previews=False),
            until_date=until)
        await update.effective_message.reply_text(f"{target.full_name} به مدت {minutes} دقیقه محدود شد.")
    except TelegramError as e:
        await update.effective_message.reply_text(f"محدودسازی انجام نشد: {e}")

async def unmute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    target = replied_user(update)
    if not target:
        await update.effective_message.reply_text("برای رفع سکوت، روی پیام عضو ریپلای کنید."); return
    try:
        await context.bot.restrict_chat_member(update.effective_chat.id, target.id,
            permissions=ChatPermissions(can_send_messages=True, can_send_audios=True,
                can_send_documents=True, can_send_photos=True, can_send_videos=True,
                can_send_video_notes=True, can_send_voice_notes=True, can_send_polls=True,
                can_send_other_messages=True, can_add_web_page_previews=True))
        await update.effective_message.reply_text(f"محدودیت {target.full_name} برداشته شد.")
    except TelegramError as e:
        await update.effective_message.reply_text(f"رفع محدودیت انجام نشد: {e}")

async def ban_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    target = replied_user(update)
    if not target:
        await update.effective_message.reply_text("برای مسدودسازی، روی پیام عضو ریپلای کنید."); return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await update.effective_message.reply_text(f"{target.full_name} از گروه مسدود شد.")
    except TelegramError as e:
        await update.effective_message.reply_text(f"مسدودسازی انجام نشد: {e}")

async def unban_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    if not context.args or not context.args[0].lstrip("-").isdigit():
        await update.effective_message.reply_text("شناسه عددی کاربر را وارد کنید: /unban 123456"); return
    try:
        await context.bot.unban_chat_member(update.effective_chat.id, int(context.args[0]), only_if_banned=True)
        await update.effective_message.reply_text("مسدودی کاربر برداشته شد.")
    except TelegramError as e:
        await update.effective_message.reply_text(f"رفع مسدودی انجام نشد: {e}")

async def kick_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_admin(update, context): return
    target = replied_user(update)
    if not target:
        await update.effective_message.reply_text("برای اخراج، روی پیام عضو ریپلای کنید."); return
    try:
        await context.bot.ban_chat_member(update.effective_chat.id, target.id)
        await context.bot.unban_chat_member(update.effective_chat.id, target.id, only_if_banned=True)
        await update.effective_message.reply_text(f"{target.full_name} از گروه اخراج شد.")
    except TelegramError as e:
        await update.effective_message.reply_text(f"اخراج انجام نشد: {e}")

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

async def moderation_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg, chat, user = update.effective_message, update.effective_chat, update.effective_user
    if not msg or not chat or not user or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    if user.is_bot or is_owner(user.id):
        return
    ensure_group(chat.id, chat.title or "")
    s = settings(chat.id)
    with db() as c:
        c.execute("UPDATE activity SET messages=messages+1,last_seen=? WHERE chat_id=?",
                  (datetime.now(timezone.utc).isoformat(),chat.id)); c.commit()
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
    try:
        await msg.delete()
        with db() as c:
            c.execute("UPDATE activity SET deleted=deleted+1 WHERE chat_id=?", (chat.id,)); c.commit()
    except (Forbidden, BadRequest) as e:
        LOG.warning("Could not delete suspected %s message in %s: %s", reason, chat.id, e)
        return
    except TelegramError as e:
        LOG.warning("Delete failed: %s", e)
        return
    # Flood mute is optional and short; do not ban automatically.
    if reason == "flood":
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
    s = settings(chat.id)
    if not s.get("welcome",1):
        return
    for member in msg.new_chat_members:
        if member.is_bot:
            continue
        try:
            await msg.reply_text(WELCOME_DEFAULT.format(name=member.mention_html()), parse_mode="HTML")
        except TelegramError:
            pass

async def post_init(app: Application) -> None:
    commands = [
        BotCommand("start","شروع و معرفی PULSE"),
        BotCommand("help","راهنمای دستورها"),
        BotCommand("panel","پنل مدیریت"),
        BotCommand("settings","تنظیمات گروه"),
        BotCommand("security","امنیت و ضداسپم"),
        BotCommand("lock","قفل لینک، فوروارد یا سیل"),
        BotCommand("admins","فهرست مدیران"),
        BotCommand("permissions","راهنمای دسترسی‌ها"),
        BotCommand("warn","ثبت اخطار با ریپلای"),
        BotCommand("mute","محدودکردن عضو با ریپلای"),
        BotCommand("unmute","رفع محدودیت با ریپلای"),
        BotCommand("ban","مسدودسازی با ریپلای"),
        BotCommand("unban","رفع مسدودی با شناسه"),
        BotCommand("kick","اخراج عضو با ریپلای"),
        BotCommand("welcome","تنظیم خوشامدگویی"),
        BotCommand("filter","افزودن فیلتر کلمه"),
        BotCommand("filters","فهرست فیلترها"),
        BotCommand("unfilter","حذف فیلتر کلمه"),
        BotCommand("report","گزارش گروه"),
        BotCommand("subscription","وضعیت اشتراک"),
        BotCommand("support","ارتباط با پشتیبانی"),
        BotCommand("ping","بررسی اتصال"),
        BotCommand("id","نمایش شناسه‌ها"),
    ]
    await app.bot.set_my_commands(commands, scope=BotCommandScopeDefault())
    await app.bot.set_my_commands(commands, scope=BotCommandScopeAllGroupChats())

def build_application(token: str) -> Application:
    app = Application.builder().token(token).post_init(post_init).build()
    # Moderation is registered in an earlier handler group so it runs before ordinary commands.
    app.add_handler(MessageHandler(filters.ALL & ~filters.StatusUpdate.ALL, moderation_handler), group=-2)
    app.add_handler(MessageHandler(filters.StatusUpdate.NEW_CHAT_MEMBERS, welcome_new_members), group=-1)
    handlers = [
        ("start",start),("help",help_command),("ping",ping),("id",show_id),
        ("panel",panel),("settings",settings_command),("security",security_command),
        ("admins",admins_command),("permissions",permissions_command),("owner",owner_command),
        ("support",support_command),("warn",warn_command),("mute",mute_command),
        ("unmute",unmute_command),("ban",ban_command),("unban",unban_command),
        ("kick",kick_command),("welcome",welcome_command),("filter",filter_command),
        ("filters",filters_command),("unfilter",unfilter_command),("lock",lock_command),("report",report_command),("subscription",subscription_command),
        ("grant",grant_command),("revoke",revoke_command),
    ]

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
        "start": start, "help": help_command, "ping": ping, "id": show_id,
        "panel": panel, "settings": settings_command, "security": security_command,
        "admins": admins_command, "permissions": permissions_command, "owner": owner_command,
        "support": support_command, "warn": warn_command, "mute": mute_command,
        "unmute": unmute_command, "ban": ban_command, "unban": unban_command,
        "kick": kick_command, "welcome": welcome_command, "filter": filter_command,
        "filters": filters_command, "unfilter": unfilter_command, "lock": lock_command,
        "report": report_command, "subscription": subscription_command,
    }
    callback = callbacks.get(command_name)
    if callback:
        await callback(update, context)

    for name, callback in handlers:
        app.add_handler(CommandHandler(name,callback))
    # Non-command text is ignored unless it exactly matches a known Persian alias.
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, text_command_alias))
    app.add_handler(CallbackQueryHandler(callback_handler))
    return app

def main() -> None:
    token = os.getenv("BOT2_TOKEN") or os.getenv("BOT_TOKEN")
    if not token:
        raise RuntimeError("BOT2_TOKEN is missing. Add the second bot token in Railway Variables.")
    init_db()
    application = build_application(token)
    LOG.info("PULSE BOT 2 starting; owner=%s; database=%s", OWNER_ID, DB_PATH)
    application.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    logging.basicConfig(level=os.getenv("LOG_LEVEL","INFO"),
        format="%(asctime)s | BOT2 | %(levelname)s | %(name)s | %(message)s")
    main()
