
import asyncio
import html
import logging
import random
import time
import uuid

from telegram import (
    Update,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
)
from telegram.ext import (
    Application,
    CommandHandler,
    CallbackQueryHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

logger = logging.getLogger("PULSE.FAST")

ACTIVE_GAMES = {}

MIN_WAIT = 3
MAX_WAIT = 7
GAME_TIMEOUT = 30


def make_game_id():
    return uuid.uuid4().hex[:12]


def waiting_keyboard(game_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "❌ لغو بازی",
                callback_data=f"fast_cancel:{game_id}",
            )
        ]
    ])


def playing_keyboard(game_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "⚡ زدم!",
                callback_data=f"fast_hit:{game_id}",
            )
        ],
        [
            InlineKeyboardButton(
                "❌ لغو بازی",
                callback_data=f"fast_cancel:{game_id}",
            )
        ],
    ])


def replay_keyboard(game_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "🔄 بازی دوباره",
                callback_data=f"fast_again:{game_id}",
            )
        ]
    ])


async def create_game(
    chat_id,
    user,
    context,
    reply_to_message=None,
):
    if chat_id in ACTIVE_GAMES:
        return None

    game_id = make_game_id()

    text = (
        "⚡ <b>بازی سرعت عمل PULSE</b>\n\n"
        f"👤 برگزارکننده: {user.mention_html()}\n\n"
        "همه آماده باشید!\n"
        "بعد از ظاهر شدن دکمه، سریع‌ترین نفر برنده می‌شود.\n\n"
        "⏳ منتظر علامت شروع بمانید..."
    )

    if reply_to_message:
        sent = await reply_to_message.reply_text(
            text,
            parse_mode="HTML",
            reply_markup=waiting_keyboard(game_id),
        )
    else:
        sent = await context.bot.send_message(
            chat_id=chat_id,
            text=text,
            parse_mode="HTML",
            reply_markup=waiting_keyboard(game_id),
        )

    game = {
        "id": game_id,
        "message_id": sent.message_id,
        "creator_id": user.id,
        "creator_name": user.full_name,
        "started": False,
        "finished": False,
        "start_time": None,
        "winner": None,
        "task": None,
    }

    ACTIVE_GAMES[chat_id] = game

    task = asyncio.create_task(
        run_game(context, chat_id, game_id)
    )
    game["task"] = task

    return game


async def fast_command(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    message = update.effective_message
    chat = update.effective_chat
    user = update.effective_user

    if not message or not chat or not user:
        return

    if chat.type == "private":
        await message.reply_text(
            "⚡ بازی سرعت عمل برای گروه‌ها طراحی شده است.\n\n"
            "من را به یک گروه اضافه کن و دستور /fast را بفرست."
        )
        return

    if chat.id in ACTIVE_GAMES:
        await message.reply_text(
            "⚠️ در این گروه یک بازی سرعت عمل فعال است."
        )
        return

    await create_game(
        chat_id=chat.id,
        user=user,
        context=context,
        reply_to_message=message,
    )


async def fast_text_entry(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    message = update.effective_message

    if message and (message.text or "").strip() == "سرعت عمل":
        await fast_command(update, context)


async def run_game(context, chat_id, game_id):
    try:
        await asyncio.sleep(random.randint(MIN_WAIT, MAX_WAIT))

        game = ACTIVE_GAMES.get(chat_id)

        if not game or game["id"] != game_id or game["finished"]:
            return

        game["started"] = True
        game["start_time"] = time.perf_counter()

        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=game["message_id"],
            text=(
                "🚀 <b>همین الان!</b>\n\n"
                "سریع روی دکمه بزنید!"
            ),
            reply_markup=playing_keyboard(game_id),
            parse_mode="HTML",
        )

        await asyncio.sleep(GAME_TIMEOUT)

        game = ACTIVE_GAMES.get(chat_id)

        if game and game["id"] == game_id and not game["finished"]:
            await finish_game(
                context,
                chat_id,
                game_id,
                reason="timeout",
            )

    except asyncio.CancelledError:
        return

    except Exception:
        logger.exception("Error while running reaction game")


async def finish_game(
    context,
    chat_id,
    game_id,
    winner=None,
    reason=None,
):
    game = ACTIVE_GAMES.get(chat_id)

    if not game or game["id"] != game_id or game["finished"]:
        return

    # قبل از هر عملیات غیرهمزمان، بازی تمام‌شده علامت‌گذاری می‌شود.
    game["finished"] = True
    game["winner"] = winner

    task = game.get("task")
    current_task = asyncio.current_task()

    if task and task is not current_task and not task.done():
        task.cancel()

    if winner:
        elapsed = winner["time"] - game["start_time"]
        safe_name = html.escape(winner["name"])

        text = (
            "🏆 <b>برنده بازی سرعت عمل!</b>\n\n"
            f"🥇 <b>{safe_name}</b>\n"
            f"⚡ زمان واکنش: <b>{elapsed:.3f} ثانیه</b>\n\n"
            "آفرین! سریع‌ترین بازیکن این دور بود."
        )
        keyboard = replay_keyboard(game_id)

    elif reason == "timeout":
        text = (
            "⏰ <b>زمان بازی تمام شد!</b>\n\n"
            "هیچ‌کس در زمان تعیین‌شده واکنش نشان نداد."
        )
        keyboard = replay_keyboard(game_id)

    else:
        text = "❌ بازی سرعت عمل لغو شد."
        keyboard = None

    try:
        await context.bot.edit_message_text(
            chat_id=chat_id,
            message_id=game["message_id"],
            text=text,
            reply_markup=keyboard,
            parse_mode="HTML",
        )
    except Exception:
        logger.exception("Could not edit finished game message")

    if reason == "cancel":
        if ACTIVE_GAMES.get(chat_id) is game:
            ACTIVE_GAMES.pop(chat_id, None)


async def fast_callback(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
):
    query = update.callback_query

    if not query or not query.message:
        return

    data = query.data or ""
    user = query.from_user
    chat_id = query.message.chat.id

    try:
        action, game_id = data.split(":", 1)
    except ValueError:
        await query.answer("درخواست نامعتبر است.")
        return

    game = ACTIVE_GAMES.get(chat_id)

    if not game or game["id"] != game_id:
        await query.answer(
            "این بازی دیگر فعال نیست.",
            show_alert=True,
        )
        return

    if action == "fast_hit":
        if game["finished"]:
            await query.answer(
                "این بازی تمام شده است.",
                show_alert=True,
            )
            return

        if not game["started"]:
            await query.answer(
                "هنوز علامت شروع ظاهر نشده!",
                show_alert=True,
            )
            return

        # ثبت برنده قبل از اولین await برای جلوگیری از ثبت دو برنده
        reaction_time = time.perf_counter()

        winner = {
            "id": user.id,
            "name": user.full_name,
            "time": reaction_time,
        }

        game["finished"] = True
        game["winner"] = winner

        task = game.get("task")
        if task and task is not asyncio.current_task() and not task.done():
            task.cancel()

        elapsed = reaction_time - game["start_time"]
        safe_name = html.escape(user.full_name)

        text = (
            "🏆 <b>برنده بازی سرعت عمل!</b>\n\n"
            f"🥇 <b>{safe_name}</b>\n"
            f"⚡ زمان واکنش: <b>{elapsed:.3f} ثانیه</b>\n\n"
            "آفرین! سریع‌ترین بازیکن این دور بود."
        )

        await query.answer("⚡ واکنش تو ثبت شد!")

        try:
            await query.edit_message_text(
                text,
                reply_markup=replay_keyboard(game_id),
                parse_mode="HTML",
            )
        except Exception:
            logger.exception("Could not show winner")

    elif action == "fast_cancel":
        if user.id != game["creator_id"]:
            await query.answer(
                "فقط برگزارکننده می‌تواند بازی را لغو کند.",
                show_alert=True,
            )
            return

        await query.answer("بازی لغو شد.")

        await finish_game(
            context,
            chat_id,
            game_id,
            reason="cancel",
        )

    elif action == "fast_again":
        if not game["finished"]:
            await query.answer(
                "این بازی هنوز تمام نشده است.",
                show_alert=True,
            )
            return

        # بازی قبلی پیش از ساخت بازی جدید آزاد می‌شود.
        if ACTIVE_GAMES.get(chat_id) is game:
            ACTIVE_GAMES.pop(chat_id, None)

        await query.answer("بازی جدید آماده می‌شود!")

        await create_game(
            chat_id=chat_id,
            user=user,
            context=context,
            reply_to_message=query.message,
        )


def register_fast_reaction_handlers(application: Application):
    application.add_handler(
        CommandHandler("fast", fast_command)
    )

    application.add_handler(
        MessageHandler(
            filters.Regex(r"^\s*سرعت عمل\s*$"),
            fast_text_entry,
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            fast_callback,
            pattern=r"^fast_(hit|cancel|again):",
        )
    )

    logger.info("Fast Reaction game registered.")
