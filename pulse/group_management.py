"""PULSE group management: panel, moderation, stats and anti-treason."""
from __future__ import annotations

import html
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup, ChatPermissions,
)
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import TelegramError, BadRequest, Forbidden
from telegram.ext import (
    Application, CallbackQueryHandler, ChatMemberHandler, CommandHandler,
    ContextTypes, MessageHandler, filters,
)

OWNER_ID = int(os.getenv("OWNER_ID") or os.getenv("BOT2_OWNER_ID") or "0")
PERMISSIONS = ("manage", "moderate", "settings", "links", "cleanup", "stats", "invite")
PERMISSION_LABELS = {
    "manage": "مدیریت", "moderate": "مدیریت کاربران", "settings": "تنظیمات",
    "links": "لینک‌ها", "cleanup": "پاکسازی", "stats": "آمار", "invite": "دعوت",
}
MODE_LABELS = {"off": "خاموش", "block": "مسدود", "silence": "سکوت", "warn": "اخطار"}
BAD_WORDS = tuple(x.strip().casefold() for x in os.getenv("BOT2_BAD_WORDS", "").split(",") if x.strip()) or (
    "بی‌شرف", "بی شرف", "حرومزاده", "جنده", "کثافت", "مادرجنده", "گوه",
)
LINK_RE = re.compile(r"(?:https?://|t\.me/|telegram\.me/|www\.)", re.I)


def normalize_group_shortcut(text: str) -> str:
    """Normalize Persian/Arabic keyboard variants, half-spaces and trailing punctuation."""
    value = (text or "").strip().translate(str.maketrans({"ي": "ی", "ك": "ک"}))
    value = re.sub(r"\s+", " ", value.replace("\u200c", " ")).strip()
    return re.sub(r"[؟?!،,.…]+$", "", value).strip()


def contains_profanity(text: str) -> bool:
    normalize = str.maketrans({"ي": "ی", "ك": "ک"})
    value = re.sub(r"\s+", " ", (text or "").casefold().translate(normalize).replace("\u200c", " "))
    for item in BAD_WORDS:
        term = re.sub(r"\s+", " ", item.casefold().translate(normalize).replace("\u200c", " ")).strip()
        if term and re.search(r"(?<!\w)" + re.escape(term) + r"(?!\w)", value):
            return True
    return False


def connect(path: str) -> sqlite3.Connection:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    c = sqlite3.connect(p, timeout=8)
    c.row_factory = sqlite3.Row
    return c


def init_management_db(path: str) -> None:
    with connect(path) as c:
        c.executescript("""
        CREATE TABLE IF NOT EXISTS bot2_group_controls(
          chat_id INTEGER PRIMARY KEY,
          link_mode TEXT NOT NULL DEFAULT 'off',
          forward_mode TEXT NOT NULL DEFAULT 'off',
          profanity_mode TEXT NOT NULL DEFAULT 'warn',
          emoji_mode TEXT NOT NULL DEFAULT 'off',
          betrayal_enabled INTEGER NOT NULL DEFAULT 0,
          betrayal_count INTEGER NOT NULL DEFAULT 3,
          betrayal_window INTEGER NOT NULL DEFAULT 2,
          betrayal_action TEXT NOT NULL DEFAULT 'demote',
          betrayal_warn_limit INTEGER NOT NULL DEFAULT 3,
          member_warn_limit INTEGER NOT NULL DEFAULT 3,
          member_warn_action TEXT NOT NULL DEFAULT 'silence',
          mute_max_minutes INTEGER NOT NULL DEFAULT 400
        );
        CREATE TABLE IF NOT EXISTS bot2_ban_events(
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          admin_id INTEGER NOT NULL, target_id INTEGER NOT NULL, created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_bot2_ban_events ON bot2_ban_events(chat_id,admin_id,created_at);
        CREATE TABLE IF NOT EXISTS bot2_admin_warnings(
          chat_id INTEGER NOT NULL, admin_id INTEGER NOT NULL, count INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(chat_id,admin_id)
        );
        CREATE TABLE IF NOT EXISTS bot2_member_warnings(
          chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, count INTEGER NOT NULL DEFAULT 0,
          PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS bot2_permissions(
          chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, permission TEXT NOT NULL,
          enabled INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(chat_id,user_id,permission)
        );
        CREATE TABLE IF NOT EXISTS bot2_known_users(
          chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, username TEXT, full_name TEXT NOT NULL,
          joined_at TEXT, last_seen TEXT, PRIMARY KEY(chat_id,user_id)
        );
        CREATE TABLE IF NOT EXISTS bot2_user_daily(
          chat_id INTEGER NOT NULL, user_id INTEGER NOT NULL, day TEXT NOT NULL,
          messages INTEGER NOT NULL DEFAULT 0, PRIMARY KEY(chat_id,user_id,day)
        );
        CREATE TABLE IF NOT EXISTS bot2_message_log(
          chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, user_id INTEGER,
          kind TEXT NOT NULL, created_at TEXT NOT NULL,
          PRIMARY KEY(chat_id,message_id)
        );
        CREATE TABLE IF NOT EXISTS bot2_action_log(
          id INTEGER PRIMARY KEY AUTOINCREMENT, chat_id INTEGER NOT NULL,
          actor_id INTEGER, action TEXT NOT NULL, target_id INTEGER, created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS bot2_panel_sessions(
          chat_id INTEGER NOT NULL, message_id INTEGER NOT NULL, owner_id INTEGER NOT NULL,
          expires_at TEXT NOT NULL, PRIMARY KEY(chat_id,message_id)
        );
        CREATE TABLE IF NOT EXISTS bot2_installed_groups(
          chat_id INTEGER PRIMARY KEY, title TEXT NOT NULL DEFAULT '',
          installed_by INTEGER NOT NULL, installed_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS subscriptions(
          chat_id INTEGER PRIMARY KEY, plan TEXT NOT NULL DEFAULT 'trial',
          expires_at TEXT, updated_by INTEGER, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        """)
        c.commit()


def now_utc() -> datetime:
    return datetime.now(timezone.utc)

def install_group(path: str, chat_id: int, title: str, owner_id: int) -> None:
    with connect(path) as c:
        c.execute(
            "INSERT INTO bot2_installed_groups(chat_id,title,installed_by,installed_at) VALUES(?,?,?,?) "
            "ON CONFLICT(chat_id) DO UPDATE SET title=excluded.title,installed_by=excluded.installed_by,installed_at=excluded.installed_at",
            (chat_id, title or "", owner_id, now_utc().isoformat()),
        )
        c.execute(
            "INSERT OR IGNORE INTO subscriptions(chat_id,plan,expires_at) VALUES(?,?,?)",
            (chat_id, "trial", (now_utc() + timedelta(days=7)).isoformat()),
        )
        c.commit()


def is_group_installed(path: str, chat_id: int) -> bool:
    with connect(path) as c:
        row = c.execute("SELECT 1 FROM bot2_installed_groups WHERE chat_id=?", (chat_id,)).fetchone()
    return row is not None


def register_panel_session(path: str, chat_id: int, message_id: int, owner_id: int) -> str:
    expires = (now_utc() + timedelta(minutes=3)).isoformat()
    with connect(path) as c:
        c.execute(
            "INSERT INTO bot2_panel_sessions(chat_id,message_id,owner_id,expires_at) VALUES(?,?,?,?) "
            "ON CONFLICT(chat_id,message_id) DO UPDATE SET owner_id=excluded.owner_id,expires_at=excluded.expires_at",
            (chat_id, message_id, owner_id, expires),
        )
        c.commit()
    return expires


def get_panel_session(path: str, chat_id: int, message_id: int):
    with connect(path) as c:
        row = c.execute(
            "SELECT owner_id,expires_at FROM bot2_panel_sessions WHERE chat_id=? AND message_id=?",
            (chat_id, message_id),
        ).fetchone()
    return dict(row) if row else None


def touch_panel_session(path: str, chat_id: int, message_id: int, owner_id: int) -> str:
    expires = (now_utc() + timedelta(minutes=3)).isoformat()
    with connect(path) as c:
        c.execute(
            "UPDATE bot2_panel_sessions SET expires_at=? WHERE chat_id=? AND message_id=? AND owner_id=?",
            (expires, chat_id, message_id, owner_id),
        )
        c.commit()
    return expires


async def expire_panel_after(application: Application, path: str, chat_id: int,
                             message_id: int, owner_id: int, expires_at: str) -> None:
    try:
        delay = max(0.0, (datetime.fromisoformat(expires_at) - now_utc()).total_seconds())
        await __import__("asyncio").sleep(delay)
        session = get_panel_session(path, chat_id, message_id)
        if not session or int(session["owner_id"]) != owner_id or session["expires_at"] != expires_at:
            return
        try:
            await application.bot.edit_message_text(
                chat_id=chat_id, message_id=message_id,
                text="این پنل پس از سه دقیقه بی‌فعالیتی بسته شد."
            )
        except TelegramError:
            pass
        with connect(path) as c:
            c.execute("DELETE FROM bot2_panel_sessions WHERE chat_id=? AND message_id=?",
                      (chat_id, message_id))
            c.commit()
    except Exception:
        return


def schedule_panel_expiry(context: ContextTypes.DEFAULT_TYPE, path: str, chat_id: int,
                           message_id: int, owner_id: int, expires_at: str) -> None:
    context.application.create_task(
        expire_panel_after(context.application, path, chat_id, message_id, owner_id, expires_at),
        name=f"panel-expiry-{chat_id}-{message_id}",
    )



def group_controls(path: str, chat_id: int) -> dict:
    with connect(path) as c:
        c.execute("INSERT OR IGNORE INTO bot2_group_controls(chat_id) VALUES(?)", (chat_id,))
        c.commit()
        row = c.execute("SELECT * FROM bot2_group_controls WHERE chat_id=?", (chat_id,)).fetchone()
        return dict(row)


def set_control(path: str, chat_id: int, key: str, value) -> None:
    allowed = {
        "link_mode", "forward_mode", "profanity_mode", "emoji_mode",
        "betrayal_enabled", "betrayal_count", "betrayal_window",
        "betrayal_action", "betrayal_warn_limit", "member_warn_limit", "member_warn_action", "mute_max_minutes",
    }
    if key not in allowed:
        return
    with connect(path) as c:
        c.execute("INSERT OR IGNORE INTO bot2_group_controls(chat_id) VALUES(?)", (chat_id,))
        c.execute(f"UPDATE bot2_group_controls SET {key}=? WHERE chat_id=?", (value, chat_id))
        c.commit()


async def member_status(context: ContextTypes.DEFAULT_TYPE, chat_id: int, user_id: int):
    return await context.bot.get_chat_member(chat_id, user_id)


async def chat_role(context: ContextTypes.DEFAULT_TYPE, chat_id: int, user_id: int) -> str:
    try:
        return (await member_status(context, chat_id, user_id)).status
    except TelegramError:
        return ""


async def is_chat_owner(context: ContextTypes.DEFAULT_TYPE, chat_id: int, user_id: int) -> bool:
    return await chat_role(context, chat_id, user_id) == ChatMemberStatus.OWNER


async def is_admin(context: ContextTypes.DEFAULT_TYPE, chat_id: int, user_id: int) -> bool:
    return await chat_role(context, chat_id, user_id) in (
        ChatMemberStatus.OWNER, ChatMemberStatus.ADMINISTRATOR
    )


async def permitted(context: ContextTypes.DEFAULT_TYPE, path: str, chat_id: int,
                    user_id: int, permission: str) -> bool:
    # The configured bot owner may open/manage the bot's group panel globally.
    if OWNER_ID > 0 and user_id == OWNER_ID:
        return True
    if await is_chat_owner(context, chat_id, user_id):
        return True
    if not await is_admin(context, chat_id, user_id):
        return False
    with connect(path) as c:
        row = c.execute(
            "SELECT enabled FROM bot2_permissions WHERE chat_id=? AND user_id=? AND permission=?",
            (chat_id, user_id, permission),
        ).fetchone()
        configured = c.execute(
            "SELECT COUNT(*) FROM bot2_permissions WHERE chat_id=? AND user_id=?",
            (chat_id, user_id),
        ).fetchone()[0]
    return bool(row["enabled"]) if configured else True


async def require_permission(update: Update, context: ContextTypes.DEFAULT_TYPE,
                             permission: str = "manage") -> bool:
    chat, user = update.effective_chat, update.effective_user
    path = context.application.bot_data["bot2_management_db"]
    if chat and user and chat.type in (ChatType.GROUP, ChatType.SUPERGROUP):
        if await permitted(context, path, chat.id, user.id, permission):
            return True
    if update.effective_message:
        await update.effective_message.reply_text("برای این بخش دسترسی کافی ندارید.")
    return False


def button(label: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(f"𓆩 {label} 𓆪", callback_data=data)


def keyboard(rows) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(rows)


def close_row():
    return [button("بستن پنل", "gm:close")]


def home_markup():
    return keyboard([
        [button("تنظیمات", "gm:settings"), button("مدیریت", "gm:management")],
        [button("دسترسی‌های اصلی", "gm:core"), button("راهنما", "gm:help")],
        [button("پشتیبانی", "gm:support")],
        close_row(),
    ])


async def send_panel(update: Update, context: ContextTypes.DEFAULT_TYPE, page: str,
                     edit: bool = False) -> None:
    chat = update.effective_chat
    if not chat:
        return
    path = context.application.bot_data["bot2_management_db"]
    gid = chat.id
    s = group_controls(path, gid) if chat.type in (ChatType.GROUP, ChatType.SUPERGROUP) else {}
    if page == "home":
        text, markup = "پنل مدیریت", home_markup()
    elif page == "settings":
        text = (
            "𓆩 تنظیمات گروه 𓆪\n"
            f"لینک: {MODE_LABELS.get(s.get('link_mode','off'))}\n"
            f"فوروارد: {MODE_LABELS.get(s.get('forward_mode','off'))}\n"
            f"پیام رکیک: {MODE_LABELS.get(s.get('profanity_mode','off'))}\n"
            f"ایموجی تکراری: {MODE_LABELS.get(s.get('emoji_mode','off'))}"
        )
        markup = keyboard([
            [button("حالت لینک", "gm:linkmode"), button("حالت فوروارد", "gm:forwardmode")],
            [button("حالت پیام رکیک", "gm:profanitymode"), button("حالت ایموجی", "gm:emojimode")],
            [button("تنظیم اخطار اعضا", "gm:warnsettings")],
            [button("اشتراک", "gm:subscription")],
            [button("بازگشت", "gm:home")], close_row(),
        ])
    elif page == "warnsettings":
        text = (f"𓆩 تنظیم اخطار اعضا 𓆪\nتعداد اخطار مجاز: {s.get('member_warn_limit',3)}\n"
                f"پس از تکمیل اخطارها: {'سکوت' if s.get('member_warn_action','silence')=='silence' else 'بن'}")
        markup = keyboard([
            [button("تعداد اخطار", "gm:warnlimit")],
            [button("برخورد نهایی", "gm:warnaction")],
            [button("بازگشت", "gm:settings")], close_row(),
        ])
    elif page == "warnlimit":
        text = "𓆩 تعداد اخطار مجاز اعضا 𓆪"
        markup = keyboard([[button(str(n),f"gm:setwarn:limit:{n}") for n in (1,2,3,4,5,6)],
                           [button("بازگشت","gm:warnsettings")],close_row()])
    elif page == "warnaction":
        text = "𓆩 برخورد پس از تکمیل اخطار 𓆪"
        markup = keyboard([[button("سکوت", "gm:setwarn:action:silence")],
                           [button("بن", "gm:setwarn:action:ban")],
                           [button("بازگشت","gm:warnsettings")],close_row()])
    elif page == "management":
        text = "𓆩 مدیریت گروه 𓆪\nمدیریت اعضا، پاکسازی پیام‌ها، لینک دعوت و آمار گروه."
        markup = keyboard([
            [button("پاکسازی", "gm:cleanup"), button("لینک گروه", "gm:invite")],
            [button("آمار کاربران", "gm:stats"), button("مدیران", "gm:admins")],
            [button("بازگشت", "gm:home")], close_row(),
        ])
    elif page == "core":
        text = "𓆩 دسترسی‌های اصلی 𓆪\nتنظیمات حساس گروه و محافظت از اختیارات مالک."
        markup = keyboard([
            [button("ضد خیانت مدیران", "gm:betrayal")],
            [button("دسترسی مدیران", "gm:permissions")],
            [button("پیکربندی", "gm:config")],
            [button("بازگشت", "gm:home")], close_row(),
        ])
    elif page in ("linkmode", "forwardmode", "profanitymode", "emojimode"):
        key = {"linkmode":"link_mode", "forwardmode":"forward_mode",
               "profanitymode":"profanity_mode", "emojimode":"emoji_mode"}[page]
        current = s.get(key, "off")
        label = {"linkmode":"لینک", "forwardmode":"فوروارد",
                 "profanitymode":"پیام رکیک", "emojimode":"ایموجی تکراری"}[page]
        text = f"𓆩 حالت {label} 𓆪\nحالت فعلی: {MODE_LABELS.get(current, current)}"
        markup = keyboard([
            [button(("★ " if current == "block" else "☆ ")+"مسدود", f"gm:setmode:{key}:block")],
            [button(("★ " if current == "silence" else "☆ ")+"سکوت", f"gm:setmode:{key}:silence")],
            [button(("★ " if current == "warn" else "☆ ")+"اخطار", f"gm:setmode:{key}:warn")],
            [button(("★ " if current == "off" else "☆ ")+"خاموش", f"gm:setmode:{key}:off")],
            [button("بازگشت", "gm:settings")], close_row(),
        ])
    elif page == "betrayal":
        action_names = {"demote":"عزل", "ban":"بن", "warn":"اخطار"}
        text = (
            "『𓆩 ★ ضد خیانت مدیران ★ 𓆪』\n"
            f"وضعیت: {'★ فعال' if s.get('betrayal_enabled') else '☆ خاموش'}\n"
            f"تعداد بن مجاز: {s.get('betrayal_count',2)}\n"
            f"بازه زمانی: {s.get('betrayal_window',2)} دقیقه\n"
            f"نوع برخورد: {action_names.get(s.get('betrayal_action','demote'))}\n"
            f"حد اخطار: {s.get('betrayal_warn_limit',3)}"
        )
        markup = keyboard([
            [button("فعال / خاموش", "gm:betrayaltoggle")],
            [button("تعداد بن مجاز", "gm:betrayalcount"),
             button("بازه زمانی", "gm:betrayalwindow")],
            [button("نوع برخورد", "gm:betrayalaction"),
             button("تعداد اخطار", "gm:betrayalwarns")],
            [button("بازگشت", "gm:core")], close_row(),
        ])
    elif page == "betrayalcount":
        text = "𓆩 تعداد بن مجاز مدیر 𓆪\nبا رسیدن به این تعداد بن در بازه تعیین‌شده، واکنش اجرا می‌شود."
        markup = keyboard([[button(str(n), f"gm:setbetrayal:count:{n}") for n in (2,3,4,5)],
                           [button(str(n), f"gm:setbetrayal:count:{n}") for n in (6,7,8,10)],
                           [button("بازگشت", "gm:betrayal")], close_row()])
    elif page == "betrayalwindow":
        text = "𓆩 بازه زمانی شمارش بن 𓆪"
        markup = keyboard([[button(f"{n} دقیقه", f"gm:setbetrayal:window:{n}") for n in (1,2,3)],
                           [button(f"{n} دقیقه", f"gm:setbetrayal:window:{n}") for n in (5,10,15)],
                           [button("بازگشت", "gm:betrayal")], close_row()])
    elif page == "betrayalaction":
        text = "𓆩 نوع برخورد با مدیر 𓆪"
        markup = keyboard([[button("خیانت عزل", "gm:setbetrayal:action:demote")],
                           [button("خیانت بن", "gm:setbetrayal:action:ban")],
                           [button("خیانت اخطار", "gm:setbetrayal:action:warn")],
                           [button("بازگشت", "gm:betrayal")], close_row()])
    elif page == "betrayalwarns":
        text = "𓆩 تعداد اخطار مجاز مدیر 𓆪"
        markup = keyboard([[button(str(n), f"gm:setbetrayal:warns:{n}") for n in (1,2,3,4,5,6)],
                           [button("بازگشت", "gm:betrayal")], close_row()])
    elif page == "cleanup":
        text = "𓆩 پاکسازی گروه 𓆪\nهر گزینه فقط پیام‌های همان نوع را از پیام‌های ثبت‌شدهٔ ربات پاک می‌کند."
        kinds = [("متن","text"),("متن بلند","long"),("استیکر","sticker"),("گیف","gif"),
                 ("لینک","link"),("شماره","phone"),("آیدی","id"),("یوزرنیم","username"),
                 ("ایموجی","emoji"),("کل گروه","all")]
        rows = [[button("پاکسازی "+label, "gm:purge:"+kind)] for label,kind in kinds]
        rows += [[button("بازگشت","gm:management")], close_row()]
        markup = keyboard(rows)
    elif page == "purgeconfirm":
        text = "⚠️ پاکسازی گسترده فقط پیام‌هایی را حذف می‌کند که ربات ثبت کرده و تلگرام اجازه حذفشان را می‌دهد. ادامه می‌دهید؟"
        markup = keyboard([[button("تأیید پاکسازی", "gm:purgeconfirm:yes")],
                           [button("انصراف", "gm:cleanup")], close_row()])
    elif page == "invite":
        text = "𓆩 لینک گروه 𓆪\nنوع لینک را انتخاب کنید:"
        markup = keyboard([
            [button("لینک معمولی", "gm:invite:normal"), button("یک‌بارمصرف", "gm:invite:once")],
            [button("تأیید عضویت", "gm:invite:approval")],
            [button("لینک عکس‌دار", "gm:invite:photo")],
            [button("بازگشت", "gm:management")], close_row(),
        ])
    elif page == "invitewhere":
        text = "𓆩 محل ارسال لینک 𓆪\nلینک در گروه ارسال شود یا به گفت‌وگوی خصوصی شما؟"
        markup = keyboard([
            [button("داخل گروه", "gm:invitewhere:group")],
            [button("گفت‌وگوی خصوصی", "gm:invitewhere:private")],
            [button("بازگشت", "gm:invite")], close_row(),
        ])
    elif page == "stats":
        text = await group_stats_text(path, gid, "today")
        markup = keyboard([[button("امروز","gm:stats:today"),button("دیروز","gm:stats:yesterday")],
                           [button("هفتگی","gm:stats:week"),button("کل","gm:stats:all")],
                           [button("ادمین‌ها","gm:stats:admins")],
                           [button("بازگشت","gm:management")], close_row()])
    elif page == "admins":
        try:
            admins = await context.bot.get_chat_administrators(gid)
            lines = ["𓆩 مدیران گروه 𓆪"]
            for m in admins[:40]:
                u=m.user
                label="@"+u.username if u.username else u.full_name
                lines.append(f"• {html.escape(label)} — {u.id}")
            text="\n".join(lines)
        except TelegramError:
            text="دریافت فهرست مدیران ممکن نشد."
        markup=keyboard([[button("بازگشت","gm:management")],close_row()])
    elif page == "permissions":
        if not await is_chat_owner(context, gid, update.effective_user.id):
            text, markup = "فقط مالک گروه می‌تواند دسترسی مدیران را تغییر دهد.", keyboard([[button("بازگشت","gm:core")]])
        else:
            try:
                admins=await context.bot.get_chat_administrators(gid)
                rows=[]
                for m in admins:
                    if m.status == ChatMemberStatus.OWNER:
                        continue
                    u=m.user
                    label=("@" + u.username) if u.username else u.full_name
                    rows.append([button(f"{label[:24]}",f"gm:permuser:{u.id}")])
                rows += [[button("بازگشت","gm:core")],close_row()]
                text="𓆩 دسترسی مدیران 𓆪\nمدیر موردنظر را انتخاب کنید."
                markup=keyboard(rows)
            except TelegramError:
                text,markup="فهرست مدیران دریافت نشد.",keyboard([[button("بازگشت","gm:core")]])
    elif page.startswith("permuser:"):
        target_id=int(page.split(":",1)[1])
        with connect(path) as c:
            configured=c.execute("SELECT COUNT(*) FROM bot2_permissions WHERE chat_id=? AND user_id=?",(gid,target_id)).fetchone()[0]
            vals={r["permission"]:r["enabled"] for r in c.execute("SELECT permission,enabled FROM bot2_permissions WHERE chat_id=? AND user_id=?",(gid,target_id)).fetchall()}
        rows=[]
        for p in PERMISSIONS:
            active=bool(vals.get(p,0)) if configured else True
            rows.append([button(("★ " if active else "☆ ")+PERMISSION_LABELS[p],f"gm:permflip:{target_id}:{p}")])
        rows += [[button("بازگشت","gm:permissions")],close_row()]
        text=f"𓆩 دسترسی‌های مدیر {target_id} 𓆪\n★ دسترسی دارد | ☆ دسترسی ندارد"
        markup=keyboard(rows)
    elif page == "config":
        with connect(path) as c:
            rows=c.execute("SELECT user_id,permission,enabled FROM bot2_permissions WHERE chat_id=? ORDER BY user_id,permission",(gid,)).fetchall()
            logs=c.execute("SELECT actor_id,action,target_id,created_at FROM bot2_action_log WHERE chat_id=? ORDER BY id DESC LIMIT 15",(gid,)).fetchall()
        lines=["𓆩 پیکربندی گروه 𓆪","دسترسی‌های ثبت‌شده:"]
        lines += [f"• {r['user_id']} — {PERMISSION_LABELS.get(r['permission'],r['permission'])}: {'★' if r['enabled'] else '☆'}" for r in rows] or ["هنوز دسترسی اختصاصی ثبت نشده است."]
        lines += ["","آخرین فعالیت‌ها:"]
        lines += [f"• {r['action']} | مدیر {r['actor_id']} | هدف {r['target_id']}" for r in logs] or ["فعالیتی ثبت نشده است."]
        text="\n".join(lines)
        markup=keyboard([[button("بازگشت","gm:core")],close_row()])
    elif page == "subscription":
        with connect(path) as c:
            row=c.execute("SELECT plan,expires_at FROM subscriptions WHERE chat_id=?",(gid,)).fetchone()
        expiry=row["expires_at"] if row else "نامشخص"
        install_state = "فعال" if is_group_installed(path, gid) else "نصب نشده"
        text=f"𓆩 اشتراک گروه 𓆪\nوضعیت نصب: {install_state}\nطرح فعلی: {row['plan'] if row else 'trial'}\nپایان: {expiry}\n\nدرخواست تمدید برای مالک ارسال می‌شود؛ پرداخت خودکار در این نسخه فعال نیست."
        markup=keyboard([[button("۳ ماهه","gm:plan:3"),button("۶ ماهه","gm:plan:6")],
                         [button("یک‌ساله","gm:plan:12")],
                         [button("بازگشت","gm:settings")],close_row()])
    elif page == "help":
        text=("𓆩 راهنمای دستورهای فارسی 𓆪\n"
              "پنل — بازکردن پنل مدیریت | تنظیمات — تنظیمات گروه | امنیت — تنظیمات امنیتی\n"
              "مدیران — فهرست مدیران | مدیریت — ابزارهای مدیریت | آمار — آمار گروه\n"
              "اخطار — با ریپلای روی پیام عضو | سکوت ۱۰ — سکوت ۱۰ دقیقه‌ای با ریپلای\n"
              "رفع سکوت — با ریپلای | بن — مسدودسازی با ریپلای | اخراج — اخراج با ریپلای\n"
              "رفع مسدودی شناسه — رفع مسدودی عضو | حذف — حذف پیامِ ریپلای‌شده\n"
              "قفل لینک / باز کردن لینک | قفل فوروارد / باز کردن فوروارد\n"
              "پاکسازی — ابزار پاکسازی | لینک — لینک دعوت | اشتراک — وضعیت اشتراک\n"
              "برای اجرای فرمان‌های مدیریتی باید مدیر گروه باشید و ربات دسترسی لازم را داشته باشد.")
        markup=keyboard([[button("بازگشت","gm:home")],close_row()])
    elif page == "support":
        text="𓆩 پشتیبانی PULSE 𓆪\nبرای درخواست اشتراک یا گزارش مشکل با مالک ربات تماس بگیرید."
        markup=keyboard([[InlineKeyboardButton("ارتباط با پشتیبانی",url=f"tg://user?id={OWNER_ID}")],
                         [button("بازگشت","gm:home")],close_row()])
    else:
        text, markup = "بخش پیدا نشد.", keyboard([[button("بازگشت","gm:home")]])
    opener = update.effective_user
    if opener:
        label = f"@{html.escape(opener.username)}" if opener.username else "بدون یوزرنیم"
        header = f'<a href="tg://user?id={opener.id}">{label}</a>'
        text = f"{header}\n\n{text}"
    if edit and update.callback_query:
        await update.callback_query.edit_message_text(text, reply_markup=markup, parse_mode="HTML")
    elif update.effective_message:
        sent = await update.effective_message.reply_text(text, reply_markup=markup, parse_mode="HTML")
        if opener:
            expires = register_panel_session(path, gid, sent.message_id, opener.id)
            schedule_panel_expiry(context, path, gid, sent.message_id, opener.id, expires)


async def group_stats_text(path: str, chat_id: int, period: str) -> str:
    today=now_utc().date()
    if period=="today": start=today
    elif period=="yesterday": start=today-timedelta(days=1)
    elif period=="week": start=today-timedelta(days=7)
    else: start=None
    with connect(path) as c:
        if start is None:
            rows=c.execute("SELECT u.user_id,u.full_name,u.username,COALESCE(SUM(d.messages),0) n FROM bot2_known_users u LEFT JOIN bot2_user_daily d ON d.chat_id=u.chat_id AND d.user_id=u.user_id WHERE u.chat_id=? GROUP BY u.user_id ORDER BY n DESC LIMIT 15",(chat_id,)).fetchall()
        else:
            end = start + timedelta(days=1) if period in ("today","yesterday") else today + timedelta(days=1)
            rows=c.execute("SELECT u.user_id,u.full_name,u.username,COALESCE(SUM(d.messages),0) n FROM bot2_known_users u LEFT JOIN bot2_user_daily d ON d.chat_id=u.chat_id AND d.user_id=u.user_id AND d.day>=? AND d.day<? WHERE u.chat_id=? GROUP BY u.user_id ORDER BY n DESC LIMIT 15",(start.isoformat(),end.isoformat(),chat_id)).fetchall()
    title={"today":"امروز","yesterday":"دیروز","week":"هفت روز اخیر","all":"کل دوره"}.get(period,period)
    lines=[f"𓆩 آمار کاربران — {title} 𓆪"]
    for i,r in enumerate(rows,1):
        label="@"+r["username"] if r["username"] else r["full_name"]
        lines.append(f"{i}. <a href=\"tg://user?id={r['user_id']}\">{html.escape(label)}</a> — {r['n']} پیام")
    return "\n".join(lines) if len(lines)>1 else "هنوز آمار ثبت نشده است."


async def admin_stats_text(path: str, chat_id: int, bot) -> str:
    try:
        admins = await bot.get_chat_administrators(chat_id)
        ids = [m.user.id for m in admins]
    except TelegramError:
        return "فهرست مدیران دریافت نشد."
    if not ids:
        return "مدیری در گروه ثبت نشده است."
    placeholders = ",".join("?" for _ in ids)
    with connect(path) as c:
        rows = c.execute(
            f"""SELECT u.user_id,u.full_name,u.username,COALESCE(SUM(d.messages),0) n
                FROM bot2_known_users u LEFT JOIN bot2_user_daily d
                ON d.chat_id=u.chat_id AND d.user_id=u.user_id
                WHERE u.chat_id=? AND u.user_id IN ({placeholders})
                GROUP BY u.user_id ORDER BY n DESC LIMIT 20""",
            [chat_id, *ids],
        ).fetchall()
    lines=["𓆩 آمار مدیران گروه 𓆪"]
    for i,r in enumerate(rows,1):
        label="@"+r["username"] if r["username"] else r["full_name"]
        lines.append(f'{i}. <a href="tg://user?id={r["user_id"]}">{html.escape(label)}</a> — {r["n"]} پیام')
    return "\n".join(lines) if len(lines)>1 else "هنوز آمار مدیران ثبت نشده است."


async def group_panel_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_permission(update, context, "manage"):
        return
    await send_panel(update, context, "home")

async def group_panel_text_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg = update.effective_message
    if not msg or normalize_group_shortcut(msg.text or "") not in ("پنل", "پنل مدیریت"):
        return
    if not await require_permission(update, context, "manage"):
        return
    await send_panel(update, context, "home")


async def settings_text_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not await require_permission(update, context, "settings"):
        return
    await send_panel(update, context, "settings")


async def record_user_message(path: str, msg, kind: str) -> None:
    chat, user = msg.chat, msg.from_user
    if not user or user.is_bot:
        return
    stamp=now_utc().isoformat()
    day=now_utc().date().isoformat()
    with connect(path) as c:
        c.execute("""INSERT INTO bot2_known_users(chat_id,user_id,username,full_name,last_seen)
          VALUES(?,?,?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
          username=excluded.username,full_name=excluded.full_name,last_seen=excluded.last_seen""",
          (chat.id,user.id,user.username,user.full_name,stamp))
        c.execute("""INSERT INTO bot2_user_daily(chat_id,user_id,day,messages) VALUES(?,?,?,1)
          ON CONFLICT(chat_id,user_id,day) DO UPDATE SET messages=messages+1""",
          (chat.id,user.id,day))
        c.execute("INSERT OR REPLACE INTO bot2_message_log(chat_id,message_id,user_id,kind,created_at) VALUES(?,?,?,?,?)",
                  (chat.id,msg.message_id,user.id,kind,stamp))
        c.commit()


def is_emoji_only(text: str) -> bool:
    chars = [ch for ch in text if not ch.isspace()]
    if not chars:
        return False
    def emoji_char(ch: str) -> bool:
        n = ord(ch)
        return (n >= 0x1F000 or 0x2600 <= n <= 0x27BF or
                n in (0x200D, 0xFE0F) or 0x1F3FB <= n <= 0x1F3FF)
    return len(chars) >= 2 and sum(emoji_char(ch) for ch in chars) / len(chars) >= 0.7


def message_kind(msg) -> str:
    if msg.sticker: return "sticker"
    if msg.animation: return "gif"
    if msg.photo: return "photo"
    if msg.document: return "document"
    if msg.video: return "video"
    text=msg.text or msg.caption or ""
    if LINK_RE.search(text): return "link"
    if re.search(r"@[A-Za-z0-9_]{5,}",text): return "username"
    if re.search(r"\+?\d[\d\s()-]{7,}\d",text): return "phone"
    if re.search(r"\b\d{7,}\b",text): return "id"
    if text and len(text)>350: return "long"
    if text and len(text.strip())<=100 and is_emoji_only(text): return "emoji"
    return "text"


async def add_member_warning(path: str, chat_id: int, user_id: int) -> int:
    with connect(path) as c:
        c.execute("""INSERT INTO bot2_member_warnings(chat_id,user_id,count) VALUES(?,?,1)
          ON CONFLICT(chat_id,user_id) DO UPDATE SET count=count+1""",(chat_id,user_id))
        count=c.execute("SELECT count FROM bot2_member_warnings WHERE chat_id=? AND user_id=?",
                        (chat_id,user_id)).fetchone()["count"]
        c.commit()
    return int(count)


async def enforce_member_warning(path: str, context: ContextTypes.DEFAULT_TYPE,
                                 chat_id: int, user_id: int, count: int) -> None:
    s=group_controls(path,chat_id)
    if count < int(s["member_warn_limit"]):
        return
    try:
        if s["member_warn_action"]=="ban":
            await context.bot.ban_chat_member(chat_id,user_id)
            result="مسدود شد"
        else:
            await context.bot.restrict_chat_member(chat_id,user_id,
                permissions=ChatPermissions(can_send_messages=False),
                until_date=now_utc()+timedelta(minutes=10))
            result="به مدت ۱۰ دقیقه سکوت شد"
        with connect(path) as c:
            c.execute("DELETE FROM bot2_member_warnings WHERE chat_id=? AND user_id=?",(chat_id,user_id))
            c.commit()
        await context.bot.send_message(chat_id,f"حد اخطار تکمیل شد؛ کاربر {user_id} {result}.")
    except TelegramError:
        pass


async def apply_mode(path: str, context: ContextTypes.DEFAULT_TYPE, msg, mode: str, reason: str) -> None:
    try:
        await msg.delete()
    except TelegramError:
        return
    if mode == "silence":
        try:
            until=now_utc()+timedelta(minutes=10)
            await context.bot.restrict_chat_member(msg.chat.id,msg.from_user.id,
                permissions=ChatPermissions(can_send_messages=False),until_date=until)
        except TelegramError:
            pass
    elif mode == "warn":
        n=await add_member_warning(path,msg.chat.id,msg.from_user.id)
        await msg.chat.send_message(f"کاربر گرامی، پیام شما به دلیل {reason} حذف شد. اخطار: {n}")
        await enforce_member_warning(path,context,msg.chat.id,msg.from_user.id,n)


BOT_CALL_RESPONSES = (
    "جانم، من اینجام 🌟",
    "جانم، بیدارم 😊",
    "جانم، چی شده؟",
    "بله؟ صدایم کردی؟",
    "جانم، گوشم با توئه!",
)

def is_bot_call(text: str) -> bool:
    """Recognize short, direct calls to the bot without matching ordinary sentences."""
    value = (text or "").strip().casefold()
    value = re.sub(r"[؟?!،,.…]+$", "", value).strip()
    value = re.sub(r"\s+", " ", value)
    return value in {
        "ربات", "ای ربات", "هی ربات", "سلام ربات", "ربات جان",
        "ربات عزیز", "ربات بیداری", "ربات هستی",
    }


def parse_mute_duration(parts: list[str], default: int = 10) -> int:
    if len(parts) < 2:
        return default
    digits = str.maketrans("۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩", "01234567890123456789")
    token = parts[1].translate(digits).strip()
    words = {
        "یک": 1, "یکی": 1, "دو": 2, "سه": 3, "چهار": 4, "پنج": 5,
        "شش": 6, "هفت": 7, "هشت": 8, "نه": 9, "ده": 10,
        "بیست": 20, "سی": 30, "چهل": 40, "پنجاه": 50, "شصت": 60,
        "صد": 100, "دویست": 200, "سیصد": 300, "چهارصد": 400,
    }
    try:
        amount = int(token)
    except ValueError:
        amount = words.get(token, 0)
    if amount <= 0:
        return 0
    unit = parts[2] if len(parts) > 2 else "دقیقه"
    if unit.startswith("ساعت"):
        amount *= 60
    return amount


async def moderation_and_text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg,chat,user=update.effective_message,update.effective_chat,update.effective_user
    if not msg or not chat or not user or chat.type not in (ChatType.GROUP,ChatType.SUPERGROUP):
        return
    if msg.text and msg.text.startswith("/"):
        return
    path=context.application.bot_data["bot2_management_db"]
    raw = normalize_group_shortcut(msg.text or "")
    if raw == "نصب":
        if user.id != OWNER_ID:
            await msg.reply_text("نصب ربات در گروه فقط توسط مالک ربات انجام می‌شود.")
            return
        install_group(path, chat.id, chat.title or "", user.id)
        group_controls(path, chat.id)
        await msg.reply_text("ربات در این گروه نصب و فعال شد. نظارت و مدیریت پیام‌ها برقرار است.")
        return
    kind=message_kind(msg)
    await record_user_message(path,msg,kind)
    if not user.is_bot and raw:
        # Friendly replies to short, direct calls addressed to the bot.
        if is_bot_call(raw):
            import random
            await msg.reply_text(random.choice(BOT_CALL_RESPONSES))
            return
        # Persian text shortcuts for PULSE (ordinary group messages).
        shortcut = raw
        if shortcut in ("پنل", "پنل مدیریت"):
            # The dedicated early handler above already processed this shortcut.
            return
        if shortcut in ("راهنما", "دستورات", "کمک"):
            if await permitted(context,path,chat.id,user.id,"manage"):
                await send_panel(update,context,"help")
            return
        if shortcut in ("تنظیمات", "تنظیمات گروه"):
            if await permitted(context,path,chat.id,user.id,"settings"):
                await send_panel(update,context,"settings")
            return
        if shortcut in ("امنیت", "امنیت گروه"):
            if await permitted(context,path,chat.id,user.id,"settings"):
                await send_panel(update,context,"core")
            return
        if shortcut in ("مدیران", "فهرست مدیران"):
            if await permitted(context,path,chat.id,user.id,"manage"):
                await send_panel(update,context,"admins")
            return
        if shortcut in ("مدیریت", "مدیریت گروه"):
            if await permitted(context,path,chat.id,user.id,"manage"):
                await send_panel(update,context,"management")
            return
        if shortcut=="پیکربندی":
            if await permitted(context,path,chat.id,user.id,"manage"):
                await send_panel(update,context,"config")
            return
        if shortcut=="لینک":
            if await permitted(context,path,chat.id,user.id,"links"):
                await send_panel(update,context,"invite")
            return
        if shortcut=="پاکسازی":
            if await permitted(context,path,chat.id,user.id,"cleanup"):
                await send_panel(update,context,"cleanup")
            return
        if shortcut=="آمار":
            if msg.reply_to_message and msg.reply_to_message.from_user:
                target=msg.reply_to_message.from_user
                await msg.reply_text(await user_stats_text(path,chat.id,target.id,target.full_name,target.username),parse_mode="HTML")
            elif await permitted(context,path,chat.id,user.id,"stats"):
                await send_panel(update,context,"stats")
            return
        if shortcut=="آیدی":
            target=msg.reply_to_message.from_user if msg.reply_to_message else user
            await msg.reply_text(await user_stats_text(path,chat.id,target.id,target.full_name,target.username),parse_mode="HTML")
            return
        if raw.startswith("اخطار"):
            if not msg.reply_to_message or not msg.reply_to_message.from_user:
                await msg.reply_text("برای اخطار، روی پیام عضو ریپلای کنید.")
                return
            if await permitted(context,path,chat.id,user.id,"moderate"):
                target=msg.reply_to_message.from_user
                if target.is_bot or target.id==OWNER_ID:
                    await msg.reply_text("این کاربر قابل اخطار نیست.")
                else:
                    count=await add_member_warning(path,chat.id,target.id)
                    await msg.reply_text(f"برای {target.full_name} اخطار ثبت شد: {count}")
                    await enforce_member_warning(path,context,chat.id,target.id,count)
            return
        if raw in ("حذف", "حذف پیام", "پاک کردن پیام"):
            if not msg.reply_to_message:
                await msg.reply_text("برای حذف پیام، روی همان پیام ریپلای کنید.")
                return
            if await permitted(context,path,chat.id,user.id,"cleanup"):
                try:
                    await msg.reply_to_message.delete()
                    await msg.delete()
                except TelegramError:
                    pass
            return
        if raw in ("قفل لینک","باز کردن لینک","قفل فوروارد","باز کردن فوروارد"):
            if not await permitted(context,path,chat.id,user.id,"settings"):
                return
            key="link_mode" if "لینک" in raw else "forward_mode"
            value="block" if raw.startswith("قفل") else "off"
            set_control(path,chat.id,key,value)
            await msg.reply_text(f"{'قفل' if value=='block' else 'بازکردن'} {'لینک' if key=='link_mode' else 'فوروارد'} انجام شد.")
            return
        if raw.startswith("سکوت"):
            if not msg.reply_to_message or not msg.reply_to_message.from_user:
                await msg.reply_text("برای سکوت، روی پیام عضو ریپلای کنید؛ نمونه: سکوت ۱۰")
                return
            if await permitted(context,path,chat.id,user.id,"moderate"):
                parts=raw.split()
                minutes=parse_mute_duration(parts,10)
                maximum=group_controls(path,chat.id)["mute_max_minutes"]
                if not 1<=minutes<=maximum:
                    await msg.reply_text(f"زمان سکوت باید بین ۱ تا {maximum} دقیقه باشد.")
                else:
                    target=msg.reply_to_message.from_user
                    try:
                        await context.bot.restrict_chat_member(chat.id,target.id,
                            permissions=ChatPermissions(can_send_messages=False),
                            until_date=now_utc()+timedelta(minutes=minutes))
                        await msg.reply_text(f"{target.full_name} به مدت {minutes} دقیقه سکوت شد.")
                    except TelegramError:
                        await msg.reply_text("اجرای سکوت ممکن نشد؛ دسترسی ربات را بررسی کنید.")
            return
        if raw in ("بن","کیک") or raw.startswith("بن ") or raw.startswith("کیک "):
            if await permitted(context,path,chat.id,user.id,"moderate"):
                target=msg.reply_to_message.from_user if msg.reply_to_message else None
                if not target:
                    query=raw.split(maxsplit=1)[1] if " " in raw else ""
                    target=await resolve_user(path,chat.id,query)
                if not target:
                    await msg.reply_text("کاربر را با ریپلای، یوزرنیم یا آیدی عددی مشخص کنید.")
                elif target.id in (user.id,OWNER_ID) or target.is_bot:
                    await msg.reply_text("این کاربر قابل مدیریت نیست.")
                else:
                    try:
                        await context.bot.ban_chat_member(chat.id,target.id)
                        if raw.startswith("کیک"):
                            await context.bot.unban_chat_member(chat.id,target.id,only_if_banned=True)
                        await msg.reply_text("کاربر اخراج شد." if raw.startswith("کیک") else "کاربر مسدود شد.")
                        log_action(path,chat.id,user.id,"kick" if raw.startswith("کیک") else "ban",target.id)
                    except TelegramError:
                        await msg.reply_text("عملیات انجام نشد؛ سطح دسترسی ربات را بررسی کنید.")
            return
        if raw=="اشتراک":
            if await permitted(context,path,chat.id,user.id,"settings"):
                await send_panel(update,context,"subscription")
            return
        if raw in ("رفع سکوت", "لغو سکوت", "آزاد کردن"):
            if not msg.reply_to_message or not msg.reply_to_message.from_user:
                await msg.reply_text("برای رفع سکوت، روی پیام همان عضو ریپلای کنید.")
                return
            if await permitted(context,path,chat.id,user.id,"moderate"):
                target=msg.reply_to_message.from_user
                try:
                    await context.bot.restrict_chat_member(chat.id,target.id,
                        permissions=ChatPermissions(can_send_messages=True,can_send_audios=True,
                            can_send_documents=True,can_send_photos=True,can_send_videos=True,
                            can_send_video_notes=True,can_send_voice_notes=True,can_send_polls=True,
                            can_send_other_messages=True,can_add_web_page_previews=True))
                    await msg.reply_text(f"محدودیت {target.full_name} برداشته شد.")
                    log_action(path,chat.id,user.id,"unmute",target.id)
                except TelegramError:
                    await msg.reply_text("رفع سکوت انجام نشد؛ دسترسی ربات را بررسی کنید.")
            return
        if raw in ("بن", "مسدود", "مسدودسازی", "اخراج", "کیک") or raw.startswith(("بن ", "مسدود ", "اخراج ", "کیک ")):
            if await permitted(context,path,chat.id,user.id,"moderate"):
                target=msg.reply_to_message.from_user if msg.reply_to_message else None
                if not target:
                    query=raw.split(maxsplit=1)[1] if " " in raw else ""
                    target=await resolve_user(path,chat.id,query)
                if not target:
                    await msg.reply_text("برای این کار روی پیام کاربر ریپلای کنید یا شناسه/نام کاربری ثبت‌شده‌اش را بنویسید.")
                elif target.id in (user.id,OWNER_ID) or target.is_bot:
                    await msg.reply_text("این کاربر قابل مدیریت نیست.")
                else:
                    try:
                        is_kick = raw.startswith(("اخراج", "کیک"))
                        await context.bot.ban_chat_member(chat.id,target.id)
                        if is_kick:
                            await context.bot.unban_chat_member(chat.id,target.id,only_if_banned=True)
                        action = "kick" if is_kick else "ban"
                        log_action(path,chat.id,user.id,action,target.id)
                        await msg.reply_text("کاربر از گروه اخراج شد." if is_kick else "کاربر مسدود شد.")
                    except TelegramError:
                        await msg.reply_text("عملیات انجام نشد؛ دسترسی مسدودکردن اعضا را بررسی کنید.")
            return
        if raw.startswith(("رفع مسدودی", "رفع بن")):
            if not await permitted(context,path,chat.id,user.id,"moderate"):
                return
            query=raw.split(maxsplit=1)[1] if " " in raw else ""
            target=await resolve_user(path,chat.id,query)
            if not target:
                await msg.reply_text("برای رفع مسدودی، شناسه عددی یا نام کاربری ثبت‌شده را بعد از دستور بنویسید.")
            else:
                try:
                    await context.bot.unban_chat_member(chat.id,target.id,only_if_banned=True)
                    log_action(path,chat.id,user.id,"unban",target.id)
                    await msg.reply_text("مسدودی کاربر برداشته شد.")
                except TelegramError:
                    await msg.reply_text("رفع مسدودی انجام نشد؛ شناسه و دسترسی ربات را بررسی کنید.")
            return
    if user.is_bot or await is_admin(context,chat.id,user.id):
        return
    s=group_controls(path,chat.id)
    text=(msg.text or msg.caption or "")
    mode=None
    reason=""
    if s["link_mode"]!="off" and LINK_RE.search(text):
        mode,reason=s["link_mode"],"ارسال لینک غیرمجاز"
    elif s["forward_mode"]!="off" and msg.forward_origin is not None:
        mode,reason=s["forward_mode"],"فوروارد غیرمجاز"
    elif s["profanity_mode"]!="off" and BAD_WORDS and contains_profanity(text):
        mode,reason=s["profanity_mode"],"استفاده از پیام رکیک"
    elif s["emoji_mode"]!="off" and kind=="emoji":
        mode,reason=s["emoji_mode"],"ارسال ایموجی تکراری"
    if mode:
        await apply_mode(path,context,msg,mode,reason)


async def user_stats_text(path: str, chat_id: int, user_id: int, name: str, username: Optional[str]) -> str:
    with connect(path) as c:
        total=c.execute("SELECT COALESCE(SUM(messages),0) FROM bot2_user_daily WHERE chat_id=? AND user_id=?",(chat_id,user_id)).fetchone()[0]
        today=c.execute("SELECT messages FROM bot2_user_daily WHERE chat_id=? AND user_id=? AND day=?",(chat_id,user_id,now_utc().date().isoformat())).fetchone()
        yesterday=c.execute("SELECT messages FROM bot2_user_daily WHERE chat_id=? AND user_id=? AND day=?",(chat_id,user_id,(now_utc().date()-timedelta(days=1)).isoformat())).fetchone()
        row=c.execute("SELECT joined_at,last_seen FROM bot2_known_users WHERE chat_id=? AND user_id=?",(chat_id,user_id)).fetchone()
    label="@"+username if username else name
    return (f"𓆩 آمار کاربر 𓆪\n"
            f"نام: <a href=\"tg://user?id={user_id}\">{html.escape(label)}</a>\n"
            f"آیدی: <code>{user_id}</code>\n"
            f"پیام امروز: {today['messages'] if today else 0}\n"
            f"پیام دیروز: {yesterday['messages'] if yesterday else 0}\n"
            f"کل پیام‌های ثبت‌شده: {total}\n"
            f"تاریخ ورود ثبت‌شده: {row['joined_at'] if row and row['joined_at'] else 'از زمان شروع ثبت آمار'}\n"
            f"آخرین فعالیت: {row['last_seen'] if row else '—'}")


async def resolve_user(path: str, chat_id: int, query: str):
    q=query.strip()
    if not q: return None
    with connect(path) as c:
        if q.lstrip("-").isdigit():
            row=c.execute("SELECT user_id,username,full_name FROM bot2_known_users WHERE chat_id=? AND user_id=?",(chat_id,int(q))).fetchone()
        else:
            key=q.lstrip("@").casefold()
            rows=c.execute("SELECT user_id,username,full_name FROM bot2_known_users WHERE chat_id=? AND (lower(username)=? OR lower(full_name)=?)",(chat_id,key,key)).fetchall()
            if len(rows)!=1: return None
            row=rows[0]
    if not row: return None
    from telegram import User
    return User(id=row["user_id"],first_name=row["full_name"],is_bot=False,username=row["username"])


def log_action(path: str, chat_id: int, actor: int, action: str, target: int) -> None:
    with connect(path) as c:
        c.execute("INSERT INTO bot2_action_log(chat_id,actor_id,action,target_id,created_at) VALUES(?,?,?,?,?)",
                  (chat_id,actor,action,target,now_utc().isoformat()))
        c.commit()


async def cleanup_messages(path: str, context: ContextTypes.DEFAULT_TYPE, chat_id: int, kind: str) -> tuple[int,int]:
    with connect(path) as c:
        if kind=="all":
            rows=c.execute("SELECT message_id FROM bot2_message_log WHERE chat_id=? ORDER BY message_id DESC LIMIT 100",(chat_id,)).fetchall()
        else:
            rows=c.execute("SELECT message_id FROM bot2_message_log WHERE chat_id=? AND kind=? ORDER BY message_id DESC LIMIT 100",(chat_id,kind)).fetchall()
    deleted=failed=0
    for row in rows:
        try:
            await context.bot.delete_message(chat_id,int(row["message_id"]))
            deleted+=1
        except TelegramError:
            failed+=1
    return deleted,failed


async def handle_chat_member(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    event=update.chat_member
    if not event: return
    chat_id=event.chat.id
    old_status=event.old_chat_member.status
    new_status=event.new_chat_member.status
    actor=event.from_user
    target=event.new_chat_member.user
    if new_status != ChatMemberStatus.BANNED or old_status == ChatMemberStatus.BANNED:
        if new_status == ChatMemberStatus.MEMBER and old_status in (ChatMemberStatus.LEFT,ChatMemberStatus.BANNED):
            path=context.application.bot_data["bot2_management_db"]
            with connect(path) as c:
                c.execute("""INSERT INTO bot2_known_users(chat_id,user_id,username,full_name,joined_at,last_seen)
                  VALUES(?,?,?,?,?,?) ON CONFLICT(chat_id,user_id) DO UPDATE SET
                  joined_at=COALESCE(bot2_known_users.joined_at,excluded.joined_at)""",
                  (chat_id,target.id,target.username,target.full_name,now_utc().isoformat(),now_utc().isoformat()))
                c.commit()
        return
    if actor.is_bot or actor.id==target.id:
        return
    path=context.application.bot_data["bot2_management_db"]
    if not await is_admin(context,chat_id,actor.id):
        return
    s=group_controls(path,chat_id)
    if not s["betrayal_enabled"] or await is_chat_owner(context,chat_id,actor.id):
        return
    stamp=now_utc()
    with connect(path) as c:
        c.execute("INSERT INTO bot2_ban_events(chat_id,admin_id,target_id,created_at) VALUES(?,?,?,?)",
                  (chat_id,actor.id,target.id,stamp.isoformat()))
        cutoff=(stamp-timedelta(minutes=int(s["betrayal_window"]))).isoformat()
        c.execute("DELETE FROM bot2_ban_events WHERE chat_id=? AND created_at<?",(chat_id,cutoff))
        count=c.execute("SELECT COUNT(*) FROM bot2_ban_events WHERE chat_id=? AND admin_id=? AND created_at>=?",
                        (chat_id,actor.id,cutoff)).fetchone()[0]
        c.commit()
    if count < int(s["betrayal_count"]):
        return
    action=s["betrayal_action"]
    warnings=0
    if action=="warn":
        with connect(path) as c:
            c.execute("""INSERT INTO bot2_admin_warnings(chat_id,admin_id,count) VALUES(?,?,1)
              ON CONFLICT(chat_id,admin_id) DO UPDATE SET count=count+1""",(chat_id,actor.id))
            warnings=c.execute("SELECT count FROM bot2_admin_warnings WHERE chat_id=? AND admin_id=?",(chat_id,actor.id)).fetchone()["count"]
            c.execute("DELETE FROM bot2_ban_events WHERE chat_id=? AND admin_id=?",(chat_id,actor.id))
            c.commit()
        if warnings < int(s["betrayal_warn_limit"]):
            await context.bot.send_message(chat_id,
                f"⚠️ مالک محترم، مدیر {html.escape(actor.full_name)} به دلیل بن‌کردن پیاپی اعضا اخطار گرفت ({warnings}/{s['betrayal_warn_limit']}).",
                parse_mode="HTML")
            return
        action="demote"
    try:
        if action=="ban":
            await context.bot.ban_chat_member(chat_id,actor.id)
            result="مسدود شد"
        else:
            await context.bot.promote_chat_member(
                chat_id,actor.id,can_manage_chat=False,can_delete_messages=False,
                can_manage_video_chats=False,can_restrict_members=False,can_promote_members=False,
                can_change_info=False,can_invite_users=False,can_pin_messages=False,
                can_manage_topics=False,can_post_messages=False,can_edit_messages=False,
            )
            result="از مدیریت عزل شد"
        log_action(path,chat_id,OWNER_ID,"anti_treason_"+action,actor.id)
        await context.bot.send_message(chat_id,
            f"『𓆩 ⚠️ مالک محترم، مدیر {html.escape(actor.full_name)} به دلیل بن‌کردن پیاپی اعضا {result}. 𓆪』",
            parse_mode="HTML")
    except TelegramError as e:
        await context.bot.send_message(chat_id,
            f"هشدار ضد خیانت برای مدیر {html.escape(actor.full_name)} فعال شد، اما ربات نتوانست او را عزل/مسدود کند. دسترسی ارتقای مدیران ربات را بررسی کنید.",
            parse_mode="HTML")


async def management_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    q=update.callback_query
    if not q or not q.data or not q.data.startswith("gm:"): return
    chat=q.message.chat if q.message else None
    if not chat: return
    path=context.application.bot_data["bot2_management_db"]
    data=q.data.split(":")
    session = get_panel_session(path, chat.id, q.message.message_id)
    if not session:
        await q.answer("این پنل دیگر فعال نیست.", show_alert=True)
        try:
            await q.edit_message_reply_markup(reply_markup=None)
        except TelegramError:
            pass
        return
    if int(session["owner_id"]) != q.from_user.id:
        await q.answer("این پنل فقط برای مدیر بازکننده قابل استفاده است.", show_alert=True)
        return
    try:
        expired = datetime.fromisoformat(session["expires_at"]) <= now_utc()
    except (TypeError, ValueError):
        expired = True
    if expired:
        with connect(path) as c:
            c.execute("DELETE FROM bot2_panel_sessions WHERE chat_id=? AND message_id=?",
                      (chat.id, q.message.message_id))
            c.commit()
        await q.answer("زمان این پنل تمام شده است. دوباره پنل را باز کنید.", show_alert=True)
        try:
            await q.edit_message_text("این پنل منقضی شده است.")
        except TelegramError:
            pass
        return
    if data[1]=="close":
        with connect(path) as c:
            c.execute("DELETE FROM bot2_panel_sessions WHERE chat_id=? AND message_id=?",
                      (chat.id, q.message.message_id))
            c.commit()
        await q.answer()
        await q.edit_message_text("پنل بسته شد.")
        return
    expires = touch_panel_session(path, chat.id, q.message.message_id, q.from_user.id)
    schedule_panel_expiry(context, path, chat.id, q.message.message_id, q.from_user.id, expires)
    owner_only=data[1] in ("betrayal","betrayaltoggle","betrayalcount","betrayalwindow","betrayalaction","betrayalwarns","setbetrayal","permissions","permuser","permflip")
    if owner_only:
        permission = "manage"
    elif data[1].startswith("purge"):
        permission = "cleanup"
    elif data[1] in ("invite", "invitewhere"):
        permission = "links"
    elif data[1] in ("stats",):
        permission = "stats"
    else:
        permission = "settings"
    if not await permitted(context,path,chat.id,q.from_user.id,permission):
        await q.answer("دسترسی کافی ندارید.",show_alert=True); return
    if data[1]=="setmode" and len(data)>=4:
        key,mode=data[2],data[3]
        if key not in ("link_mode","forward_mode","profanity_mode","emoji_mode") or mode not in MODE_LABELS:
            return
        set_control(path,chat.id,key,mode)
        page={"link_mode":"linkmode","forward_mode":"forwardmode","profanity_mode":"profanitymode","emoji_mode":"emojimode"}[key]
        await q.answer()
        await send_panel(Update(update.update_id,callback_query=q),context,page,True); return
    if data[1]=="betrayaltoggle":
        s=group_controls(path,chat.id); set_control(path,chat.id,"betrayal_enabled",0 if s["betrayal_enabled"] else 1); page="betrayal"
    elif data[1]=="setbetrayal" and len(data)>=4:
        key,val=data[2],data[3]
        mapping={"count":"betrayal_count","window":"betrayal_window","warns":"betrayal_warn_limit","action":"betrayal_action"}
        if key not in mapping: return
        if key!="action" and not val.isdigit(): return
        set_control(path,chat.id,mapping[key],val if key=="action" else int(val)); page="betrayal"
    elif data[1] in ("betrayalcount","betrayalwindow","betrayalaction","betrayalwarns"):
        page=data[1]
    elif data[1]=="permuser" and len(data)>2:
        page="permuser:"+data[2]
    elif data[1]=="permflip" and len(data)>3:
        target_id=int(data[2]); perm=data[3]
        if perm not in PERMISSIONS or not await is_chat_owner(context,chat.id,q.from_user.id):
            await q.answer("فقط مالک گروه.",show_alert=True); return
        with connect(path) as c:
            exists=c.execute("SELECT COUNT(*) FROM bot2_permissions WHERE chat_id=? AND user_id=?",(chat.id,target_id)).fetchone()[0]
            if not exists:
                c.executemany("INSERT INTO bot2_permissions(chat_id,user_id,permission,enabled) VALUES(?,?,?,0)",
                              [(chat.id,target_id,p) for p in PERMISSIONS])
            c.execute("UPDATE bot2_permissions SET enabled=1-enabled WHERE chat_id=? AND user_id=? AND permission=?",(chat.id,target_id,perm))
            c.commit()
        page="permuser:"+str(target_id)
    elif data[1]=="setwarn" and len(data)>=4:
        key,val=data[2],data[3]
        if key=="limit" and val.isdigit() and 1<=int(val)<=20:
            set_control(path,chat.id,"member_warn_limit",int(val)); page="warnsettings"
        elif key=="action" and val in ("silence","ban"):
            set_control(path,chat.id,"member_warn_action",val); page="warnsettings"
        else:
            return
    elif data[1]=="warnsettings":
        page="warnsettings"
    elif data[1] in ("warnlimit","warnaction"):
        page=data[1]
    elif data[1]=="setmode":
        return
    elif data[1]=="purge" and len(data)>2:
        if data[2]=="all":
            page="purgeconfirm"
        else:
            deleted,failed=await cleanup_messages(path,context,chat.id,data[2])
            await q.answer()
            await q.edit_message_text(f"پاکسازی انجام شد.\nحذف‌شده: {deleted}\nناموفق: {failed}",
                                      reply_markup=keyboard([[button("بازگشت","gm:cleanup")],close_row()]))
            return
    elif data[1]=="purgeconfirm" and len(data)>2 and data[2]=="yes":
        deleted,failed=await cleanup_messages(path,context,chat.id,"all")
        await q.answer()
        await q.edit_message_text(f"پاکسازی گسترده انجام شد.\nحذف‌شده: {deleted}\nناموفق: {failed}",
                                  reply_markup=keyboard([[button("بازگشت","gm:cleanup")],close_row()]))
        return
    elif data[1]=="stats" and len(data)>2:
        period=data[2]
        body=await admin_stats_text(path,chat.id,context.bot) if period=="admins" else await group_stats_text(path,chat.id,period)
        await q.answer()
        await q.edit_message_text(body,parse_mode="HTML",reply_markup=keyboard([
            [button("امروز","gm:stats:today"),button("دیروز","gm:stats:yesterday")],
            [button("هفتگی","gm:stats:week"),button("کل","gm:stats:all")],
            [button("بازگشت","gm:management")],close_row()]))
        return
    elif data[1]=="invite" and len(data)>2:
        context.user_data["gm_invite_mode"]=data[2]
        page="invitewhere"
    elif data[1]=="invitewhere" and len(data)>2:
        mode=context.user_data.get("gm_invite_mode","normal")
        destination=data[2]
        try:
            kwargs={}
            if mode=="once": kwargs["member_limit"]=1
            if mode=="approval": kwargs["creates_join_request"]=True
            invite=await context.bot.create_chat_invite_link(chat.id,**kwargs)
            if mode=="photo":
                chat_obj=await context.bot.get_chat(chat.id)
                target_chat=chat.id if destination=="group" else q.from_user.id
                if chat_obj.photo:
                    await context.bot.send_photo(target_chat,chat_obj.photo.small_file_id,caption=invite.invite_link)
                else:
                    await context.bot.send_message(target_chat,invite.invite_link)
            elif destination=="group":
                await context.bot.send_message(chat.id,f"لینک گروه: {invite.invite_link}")
            else:
                await context.bot.send_message(q.from_user.id,f"لینک گروه: {invite.invite_link}")
            await q.answer("لینک ساخته و ارسال شد.")
            await q.edit_message_text("لینک ساخته شد.",reply_markup=keyboard([[button("بازگشت","gm:invite")],close_row()]))
        except TelegramError:
            await q.answer("ساخت یا ارسال لینک ممکن نشد؛ دسترسی دعوت کاربران را بررسی کنید.",show_alert=True)
        return
    elif data[1]=="plan" and len(data)>2:
        months=int(data[2])
        with connect(path) as c:
            row=c.execute("SELECT expires_at FROM subscriptions WHERE chat_id=?",(chat.id,)).fetchone()
        if row and row["expires_at"]:
            try:
                if datetime.fromisoformat(row["expires_at"]) > now_utc():
                    await q.answer("این گروه اشتراک فعال دارد؛ تمدید دوباره در حال حاضر مجاز نیست.",show_alert=True); return
            except ValueError: pass
        try:
            await context.bot.send_message(OWNER_ID,
                f"درخواست اشتراک PULSE\nگروه: {chat.title or chat.id} ({chat.id})\nدرخواست: {months} ماه\nدرخواست‌کننده: {q.from_user.full_name} ({q.from_user.id})")
            await q.answer("درخواست اشتراک برای پشتیبانی ارسال شد.")
        except TelegramError:
            await q.answer("ارسال درخواست ممکن نشد؛ ابتدا گفت‌وگوی خصوصی ربات را شروع کنید.",show_alert=True)
        return
    else:
        page=data[1]
    await q.answer()
    fake=Update(update.update_id,callback_query=q)
    await send_panel(fake,context,page,True)


async def group_mute_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    msg=update.effective_message
    if not msg or not msg.reply_to_message or not msg.reply_to_message.from_user:
        if msg: await msg.reply_text("برای سکوت، روی پیام کاربر ریپلای کنید.")
        return
    path=context.application.bot_data["bot2_management_db"]
    if not await require_permission(update,context,"moderate"): return
    parts=msg.text.split()
    minutes=parse_mute_duration(parts,10)
    maximum=group_controls(path,update.effective_chat.id)["mute_max_minutes"]
    if not 1<=minutes<=maximum:
        await msg.reply_text(f"زمان سکوت باید بین ۱ تا {maximum} دقیقه باشد."); return
    target=msg.reply_to_message.from_user
    try:
        await context.bot.restrict_chat_member(update.effective_chat.id,target.id,
            permissions=ChatPermissions(can_send_messages=False),
            until_date=now_utc()+timedelta(minutes=minutes))
        await msg.reply_text(f"{target.full_name} به مدت {minutes} دقیقه سکوت شد.")
    except TelegramError:
        await msg.reply_text("سکوت انجام نشد؛ دسترسی محدودکردن اعضا را بررسی کنید.")


def register_management_handlers(app: Application, db_path: str) -> None:
    init_management_db(db_path)
    app.bot_data["bot2_management_db"]=db_path
    # This group runs before the older fallback handlers in bot2_app.py.
    app.add_handler(CommandHandler("panel",group_panel_command),group=-1)
    app.add_handler(CommandHandler("mute",group_mute_command),group=-1)
    # Dedicated Persian panel shortcut runs before the catch-all group message handler.
    # Same handler group ensures a panel message is processed only once.
    # Inspect group text before the catch-all handler; the callback itself
    # accepts only the exact Persian panel shortcuts.
    panel_text = filters.ChatType.GROUPS & filters.TEXT
    app.add_handler(MessageHandler(panel_text, group_panel_text_command), group=-4)
    app.add_handler(MessageHandler(filters.ChatType.GROUPS & filters.ALL & ~filters.StatusUpdate.ALL,
                                   moderation_and_text_handler),group=-3)
    app.add_handler(ChatMemberHandler(handle_chat_member,ChatMemberHandler.CHAT_MEMBER),group=-1)
    app.add_handler(CallbackQueryHandler(management_callback,pattern=r"^gm:"),group=-1)
