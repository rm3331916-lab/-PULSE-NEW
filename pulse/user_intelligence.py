"""PULSE member intelligence: privacy-conscious, local group activity analytics.

Only aggregate, observable message signals are stored. Raw message text is never
persisted, and risk indicators are advisory rather than identity/personality claims.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from telegram import Update
from telegram.constants import ChatMemberStatus, ChatType
from telegram.error import TelegramError
from telegram.ext import Application, ContextTypes, MessageHandler, filters

LOG = logging.getLogger("PULSE_USER_INTELLIGENCE")
DB_PATH = Path(os.getenv("BOT2_DB_PATH", "data/pulse_bot2.sqlite3"))
URL_RE = re.compile(r"(?:https?://|www\.|t\.me/|telegram\.me/)", re.I)
PERSIAN_RE = re.compile(r"[\u0600-\u06FF]")
LATIN_RE = re.compile(r"[A-Za-z]")
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
PROMO_TERMS = ("تبلیغ", "فروش ویژه", "تخفیف", "کسب درآمد", "عضویت در کانال")
TOPIC_TERMS = {
    "فناوری": ("موبایل", "کامپیوتر", "برنامه", "هوش مصنوعی", "اینترنت"),
    "بازی": ("بازی", "گیم", "گیمر", "مرحله"),
    "خرید و فروش": ("خرید", "فروش", "قیمت", "تخفیف"),
    "گفت‌وگوی روزمره": ("سلام", "خوبی", "ممنون", "مرسی"),
}


def _connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH, timeout=5)
    conn.row_factory = sqlite3.Row
    return conn


def init_user_intelligence_db() -> None:
    with _connect() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ui_member_stats (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                username TEXT,
                full_name TEXT NOT NULL DEFAULT '',
                is_bot INTEGER NOT NULL DEFAULT 0,
                first_seen TEXT NOT NULL,
                last_seen TEXT NOT NULL,
                message_count INTEGER NOT NULL DEFAULT 0,
                today_date TEXT NOT NULL,
                today_count INTEGER NOT NULL DEFAULT 0,
                link_count INTEGER NOT NULL DEFAULT 0,
                repeat_count INTEGER NOT NULL DEFAULT 0,
                emoji_count INTEGER NOT NULL DEFAULT 0,
                text_chars INTEGER NOT NULL DEFAULT 0,
                persian_chars INTEGER NOT NULL DEFAULT 0,
                latin_chars INTEGER NOT NULL DEFAULT 0,
                promo_signals INTEGER NOT NULL DEFAULT 0,
                last_text_hash TEXT,
                last_text_length INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(chat_id, user_id)
            )
        """)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ui_activity "
            "ON ui_member_stats(chat_id, message_count DESC)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_ui_username "
            "ON ui_member_stats(chat_id, username)"
        )
        conn.execute("""
            CREATE TABLE IF NOT EXISTS ui_topic_counts (
                chat_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                topic TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY(chat_id,user_id,topic)
            )
        """)


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _topic_labels(text: str) -> list[str]:
    lowered = text.casefold()
    return [name for name, words in TOPIC_TERMS.items()
            if any(word in lowered for word in words)]


def _risk(row: sqlite3.Row) -> tuple[int, list[str]]:
    """A transparent heuristic score for review, never a fake-account verdict."""
    total = max(int(row["message_count"]), 1)
    links = int(row["link_count"])
    repeats = int(row["repeat_count"])
    promos = int(row["promo_signals"])
    score = 0
    reasons: list[str] = []
    if total >= 5 and links / total >= 0.65:
        score += 25
        reasons.append("سهم بالای پیام‌های دارای پیوند")
    if repeats >= 4:
        score += 30
        reasons.append("تکرار چندباره متن یکسان")
    if promos >= 3:
        score += 25
        reasons.append("تکرار عبارت‌های تبلیغاتی")
    today_count = int(row["today_count"]) if row["today_date"] == _today() else 0
    if total >= 8 and today_count >= 8:
        score += 10
        reasons.append("فعالیت پرتعداد در بازه امروز")
    return min(score, 100), reasons


async def observe_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Collect aggregate statistics without retaining raw message contents."""
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user
    if not message or not chat or not user or chat.type not in (ChatType.GROUP, ChatType.SUPERGROUP):
        return
    # Only collect data for groups that have an active PULSE installation.
    try:
        with _connect() as conn:
            installation = conn.execute(
                "SELECT expires_at FROM group_installations WHERE chat_id=?", (chat.id,)
            ).fetchone()
        if not installation or datetime.fromisoformat(installation["expires_at"]) <= datetime.now(timezone.utc):
            return
    except (sqlite3.Error, TypeError, ValueError):
        return

    if message.new_chat_members or message.left_chat_member or user.is_bot:
        if message.new_chat_members:
            for joined in message.new_chat_members:
                _upsert_profile(chat.id, joined.id, joined.username, joined.full_name, joined.is_bot)
        elif user.is_bot:
            _upsert_profile(chat.id, user.id, user.username, user.full_name, True)
        return
    text = message.text or message.caption or ""
    if not text and not any((message.photo, message.video, message.document, message.voice, message.audio, message.sticker)):
        return

    now, today = _now(), _today()
    digest = hashlib.sha256(text.strip().casefold().encode("utf-8")).hexdigest() if text.strip() else None
    with _connect() as conn:
        row = conn.execute(
            "SELECT last_text_hash FROM ui_member_stats WHERE chat_id=? AND user_id=?",
            (chat.id, user.id),
        ).fetchone()
        repeated = bool(digest and row and row["last_text_hash"] == digest)
        promo = int(any(term in text.casefold() for term in PROMO_TERMS))
        conn.execute("""
            INSERT INTO ui_member_stats(
                chat_id,user_id,username,full_name,is_bot,first_seen,last_seen,
                message_count,today_date,today_count,link_count,repeat_count,
                emoji_count,text_chars,persian_chars,latin_chars,promo_signals,
                last_text_hash,last_text_length
            ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(chat_id,user_id) DO UPDATE SET
                username=excluded.username, full_name=excluded.full_name,
                is_bot=excluded.is_bot, last_seen=excluded.last_seen,
                message_count=message_count+1,
                today_count=CASE WHEN today_date=excluded.today_date
                                 THEN today_count+1 ELSE 1 END,
                today_date=excluded.today_date,
                link_count=link_count+excluded.link_count,
                repeat_count=repeat_count+excluded.repeat_count,
                emoji_count=emoji_count+excluded.emoji_count,
                text_chars=text_chars+excluded.text_chars,
                persian_chars=persian_chars+excluded.persian_chars,
                latin_chars=latin_chars+excluded.latin_chars,
                promo_signals=promo_signals+excluded.promo_signals,
                last_text_hash=excluded.last_text_hash,
                last_text_length=excluded.last_text_length
        """, (
            chat.id, user.id, user.username, user.full_name, int(user.is_bot),
            now, now, 1, today, 1, int(bool(URL_RE.search(text))),
            int(repeated), len(EMOJI_RE.findall(text)), len(text),
            len(PERSIAN_RE.findall(text)), len(LATIN_RE.findall(text)), promo,
            digest, len(text),
        ))
        for topic in _topic_labels(text):
            conn.execute("""
                INSERT INTO ui_topic_counts(chat_id,user_id,topic,count)
                VALUES(?,?,?,1)
                ON CONFLICT(chat_id,user_id,topic) DO UPDATE SET count=count+1
            """, (chat.id, user.id, topic))
        conn.commit()


def _upsert_profile(chat_id: int, user_id: int, username: Optional[str],
                    full_name: str, is_bot: bool) -> None:
    now, today = _now(), _today()
    with _connect() as conn:
        conn.execute("""
            INSERT INTO ui_member_stats(
                chat_id,user_id,username,full_name,is_bot,first_seen,last_seen,today_date
            ) VALUES(?,?,?,?,?,?,?,?)
            ON CONFLICT(chat_id,user_id) DO UPDATE SET
                username=excluded.username,full_name=excluded.full_name,is_bot=excluded.is_bot
        """, (chat_id, user_id, username, full_name, int(is_bot), now, now, today))
        conn.commit()


async def _is_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    chat, actor = update.effective_chat, update.effective_user
    if not chat or not actor:
        return False
    if actor.id == int(os.getenv("BOT2_OWNER_ID") or os.getenv("OWNER_ID") or "7361198009"):
        return True
    try:
        member = await context.bot.get_chat_member(chat.id, actor.id)
        return member.status in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.OWNER)
    except TelegramError:
        return False


async def _target(update: Update, context: ContextTypes.DEFAULT_TYPE) -> tuple[Optional[int], Optional[str]]:
    message, chat = update.effective_message, update.effective_chat
    if message and message.reply_to_message and message.reply_to_message.from_user:
        target = message.reply_to_message.from_user
        _upsert_profile(chat.id, target.id, target.username, target.full_name, target.is_bot)
        return target.id, None
    args = getattr(context, "args", []) or []
    if not args:
        return None, "برای انتخاب عضو، روی پیام او پاسخ بده یا شناسه/نام کاربری‌اش را بنویس."
    raw = args[0].strip().lstrip("@")
    if raw.isdigit():
        return int(raw), None
    with _connect() as conn:
        row = conn.execute(
            "SELECT user_id FROM ui_member_stats WHERE chat_id=? AND lower(username)=lower(?)",
            (chat.id, raw),
        ).fetchone()
    if row:
        return int(row["user_id"]), None
    return None, "این عضو هنوز در آمار ثبت نشده است؛ روی یکی از پیام‌هایش پاسخ بده."


def _topic_summary(text: str) -> str:
    found = [name for name, words in TOPIC_TERMS.items()
             if any(word in text.casefold() for word in words)]
    return "، ".join(found) if found else "داده کافی برای دسته‌بندی موضوعی وجود ندارد"


async def member_report(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, chat = update.effective_message, update.effective_chat
    if not message or not chat:
        return
    if not await _is_admin(update, context):
        return
    target_id, error = await _target(update, context)
    if error:
        await message.reply_text(error)
        return
    try:
        member = await context.bot.get_chat_member(chat.id, target_id)
        user = member.user
    except TelegramError:
        user = None
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM ui_member_stats WHERE chat_id=? AND user_id=?",
            (chat.id, target_id),
        ).fetchone()
        added = conn.execute(
            "SELECT COUNT(*) AS n FROM invited_members WHERE chat_id=? AND inviter_id=?",
            (chat.id, target_id),
        ).fetchone()["n"]
        warning_row = conn.execute(
            "SELECT count FROM warnings WHERE chat_id=? AND user_id=?",
            (chat.id, target_id),
        ).fetchone()
        warning_count = int(warning_row["count"]) if warning_row else 0
        rank = conn.execute(
            "SELECT COUNT(*)+1 AS rank FROM ui_member_stats "
            "WHERE chat_id=? AND message_count>(SELECT COALESCE(message_count,0) "
            "FROM ui_member_stats WHERE chat_id=? AND user_id=?)",
            (chat.id, chat.id, target_id),
        ).fetchone()["rank"]
    if not row:
        await message.reply_text("هنوز فعالیتی از این عضو در آمار ثبت نشده است.")
        return
    score, reasons = _risk(row)
    role = member.status if member else "نامشخص"
    role_fa = {
        ChatMemberStatus.OWNER: "مالک گروه",
        ChatMemberStatus.ADMINISTRATOR: "مدیر",
        ChatMemberStatus.MEMBER: "عضو",
        ChatMemberStatus.RESTRICTED: "محدودشده",
        ChatMemberStatus.LEFT: "خارج‌شده",
        ChatMemberStatus.BANNED: "مسدود",
    }.get(role, "نامشخص")
    bot_label = "حساب ربات تلگرام" if row["is_bot"] else "حساب کاربری عادی"
    risk_label = "نیازمند بررسی مدیر" if score >= 50 else "نشانه محدود یا ثبت‌نشده"
    reasons_text = "؛ ".join(reasons) if reasons else "نشانه پرریسک مشخصی ثبت نشده است"
    username = f"@{row['username']}" if row["username"] else "ندارد"
    name = user.full_name if user else row["full_name"]
    await message.reply_text(
        f"پرونده عضو\nنام: {name}\nشناسه: {target_id}\nنام کاربری: {username}"
        f"\nنوع حساب: {bot_label}\nنقش گروه: {role_fa}"
        f"\nپیام‌های امروز: {row['today_count'] if row['today_date'] == _today() else 0}\nکل پیام‌ها: {row['message_count']}"
        f"\nرتبه فعالیت: {rank}\nپیام‌های دارای پیوند: {row['link_count']}"
        f"\nتکرار متن یکسان: {row['repeat_count']}\nاستفاده از ایموجی: {row['emoji_count']}"
        f"\nحروف فارسی ثبت‌شده: {row['persian_chars']}\nحروف لاتین ثبت‌شده: {row['latin_chars']}"
        f"\nمیانگین طول پیام: {int(row['text_chars'] / max(row['message_count'], 1))} نویسه"
        f"\nتعداد اعضای اضافه‌شده: {added}"
        f"\nتعداد اخطارها: {warning_count}"
        f"\nنشانه‌های تبلیغاتی: {row['promo_signals']}"
        f"\nامتیاز نشانه‌های ریسک: {score}/100 ({risk_label})"
        f"\nدلایل قابل مشاهده: {reasons_text}"
        "\n\nاین گزارش تشخیص هویت واقعی یا فیک‌بودن حساب نیست."
    )


async def suspicious_member_check(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await member_report(update, context)


async def active_members(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, chat = update.effective_message, update.effective_chat
    if not message or not chat or not await _is_admin(update, context):
        return
    with _connect() as conn:
        rows = conn.execute(
            "SELECT full_name,message_count,CASE WHEN today_date=? THEN today_count ELSE 0 END AS today_count "
            "FROM ui_member_stats WHERE chat_id=? "
            "ORDER BY today_count DESC,message_count DESC LIMIT 20",
            (_today(), chat.id),
        ).fetchall()
    if not rows:
        await message.reply_text("هنوز آمار فعالیتی ثبت نشده است.")
        return
    lines = ["اعضای فعال گروه"]
    for index, row in enumerate(rows, 1):
        lines.append(f"{index}. {row['full_name'] or 'بدون نام'} — امروز {row['today_count']}، کل {row['message_count']}")
    await message.reply_text("\n".join(lines))


async def member_statistics(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, chat = update.effective_message, update.effective_chat
    if not message or not chat or not await _is_admin(update, context):
        return
    with _connect() as conn:
        row = conn.execute(
            "SELECT COUNT(*) AS members,COALESCE(SUM(message_count),0) AS messages,"
            "COALESCE(SUM(CASE WHEN today_date=? THEN today_count ELSE 0 END),0) AS today "
            "FROM ui_member_stats WHERE chat_id=?",
            (_today(), chat.id),
        ).fetchone()
    await message.reply_text(
        f"آمار اعضا\nاعضای ثبت‌شده: {row['members']}\n"
        f"پیام‌های امروز: {row['today']}\nکل پیام‌های ثبت‌شده: {row['messages']}"
    )


async def member_topics(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    message, chat = update.effective_message, update.effective_chat
    if not message or not chat or not await _is_admin(update, context):
        return
    target_id, error = await _target(update, context)
    if error:
        await message.reply_text(error)
        return
    replied = message.reply_to_message
    sample = (replied.text or replied.caption or "") if replied else ""
    if sample:
        labels = _topic_labels(sample)
        result = "، ".join(labels) if labels else "موضوع مشخصی در این پیام پیدا نشد"
        await message.reply_text(
            f"دسته‌بندی موضوعی همین پیام: {result}\n"
            "این دسته‌بندی درباره متن است، نه شخصیت یا ویژگی واقعی نویسنده."
        )
        return
    with _connect() as conn:
        rows = conn.execute(
            "SELECT topic,count FROM ui_topic_counts WHERE chat_id=? AND user_id=? "
            "ORDER BY count DESC LIMIT 5",
            (chat.id, target_id),
        ).fetchall()
    if not rows:
        await message.reply_text("برای این عضو هنوز پیام کافی جهت دسته‌بندی موضوعی ثبت نشده است.")
        return
    lines = [f"موضوعات پرتکرار پیام‌های ثبت‌شده برای شناسه {target_id}:"]
    lines.extend(f"• {row['topic']}: {row['count']} پیام" for row in rows)
    lines.append("این آمار فقط موضوعات متنیِ قابل مشاهده را نشان می‌دهد، نه شخصیت فرد را.")
    await message.reply_text("\n".join(lines))


def register_user_intelligence(application: Application) -> None:
    init_user_intelligence_db()
    application.add_handler(
        MessageHandler(filters.ALL & ~filters.StatusUpdate.ALL, observe_message),
        group=-4,
    )
