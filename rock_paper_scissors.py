
import random
import uuid
from html import escape

from telegram import (
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Update,
)
from telegram.ext import (
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

ACTIVE_RPS = {}
USER_RPS = {}

CHOICES = {
    "rock": "🪨 سنگ",
    "paper": "📄 کاغذ",
    "scissors": "✂️ قیچی",
}

WINNERS = {
    "rock": "scissors",
    "paper": "rock",
    "scissors": "paper",
}


def player_link(user_id, name, username=None):
    safe_name = escape(name or "بازیکن")
    if username:
        url = f"https://t.me/{username}"
    else:
        url = f"tg://user?id={user_id}"

    return f'<a href="{escape(url, quote=True)}">{safe_name}</a>'


def main_keyboard(game_id):
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("🤖 بازی با ربات", callback_data=f"rps:bot:{game_id}")],
        [InlineKeyboardButton("👥 بازی دونفره", callback_data=f"rps:two:{game_id}")],
        [InlineKeyboardButton("📖 راهنمای بازی", callback_data=f"rps:help:{game_id}")],
        [InlineKeyboardButton("❌ لغو", callback_data=f"rps:cancel:{game_id}")],
    ])


def choice_keyboard(game_id):
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🪨 سنگ", callback_data=f"rps:pick:{game_id}:rock"),
            InlineKeyboardButton("📄 کاغذ", callback_data=f"rps:pick:{game_id}:paper"),
            InlineKeyboardButton("✂️ قیچی", callback_data=f"rps:pick:{game_id}:scissors"),
        ],
        [InlineKeyboardButton("❌ لغو بازی", callback_data=f"rps:cancel:{game_id}")],
    ])


def game_text(game):
    p1 = player_link(
        game["players"][0],
        game["p1_name"],
        game.get("p1_username"),
    )

    if game["mode"] == "bot":
        p2 = "🤖 ربات"
    else:
        p2 = player_link(
            game["players"][1],
            game["p2_name"],
            game.get("p2_username"),
        )

    return (
        "🎮 <b>بازی سنگ، کاغذ، قیچی</b>\n\n"
        f"👤 {p1}: {game['score1']} امتیاز\n"
        f"👤 {p2}: {game['score2']} امتیاز\n\n"
        "🏆 هدف: رسیدن به ۳ امتیاز"
    )


def remove_game(game_id):
    game = ACTIVE_RPS.pop(game_id, None)
    if game:
        for uid in game["players"]:
            USER_RPS.pop(uid, None)


async def rps_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat = update.effective_chat
    user = update.effective_user

    if not chat or not user:
        return

    game_id = uuid.uuid4().hex[:8]

    ACTIVE_RPS[game_id] = {
        "chat_id": chat.id,
        "creator": user.id,
        "players": [user.id],
        "p1_name": user.full_name,
        "p1_username": user.username,
        "p2_name": "در انتظار بازیکن دوم",
        "p2_username": None,
        "score1": 0,
        "score2": 0,
        "moves": {},
        "mode": None,
        "status": "lobby",
    }

    USER_RPS[user.id] = game_id

    await update.effective_message.reply_text(
        "🎮 بازی سنگ، کاغذ، قیچی ساخته شد!\n\n"
        "حالت بازی را انتخاب کن:",
        reply_markup=main_keyboard(game_id),
    )


async def rps_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = (update.effective_message.text or "").strip()
    if text in ("سنگ کاغذ قیچی", "سنگ کاغذ"):
        await rps_command(update, context)


async def rps_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    data = query.data.split(":")
    if len(data) < 3:
        return

    action, game_id = data[1], data[2]
    user = query.from_user
    game = ACTIVE_RPS.get(game_id)

    if not game:
        await query.edit_message_text("این بازی دیگر فعال نیست.")
        return

    if action == "help":
        await query.message.reply_text(
            "📖 <b>راهنمای بازی</b>\n\n"
            "🪨 سنگ، قیچی را می‌برد.\n"
            "📄 کاغذ، سنگ را می‌برد.\n"
            "✂️ قیچی، کاغذ را می‌برد.\n\n"
            "هر برد یک امتیاز دارد.\n"
            "اولین بازیکنی که به ۳ امتیاز برسد برنده است.\n"
            "در حالت دونفره، انتخاب‌ها تا انتخاب هر دو نفر مخفی می‌ماند.",
            parse_mode="HTML",
        )
        return

    if action == "cancel":
        if user.id not in game["players"]:
            return
        remove_game(game_id)
        await query.edit_message_text("❌ بازی لغو شد.")
        return

    if action == "bot":
        if user.id != game["creator"] or game["status"] != "lobby":
            return

        game["mode"] = "bot"
        game["p2_name"] = "ربات"
        game["status"] = "playing"

        await query.edit_message_text(
            game_text(game) + "\n\nحرکتت را انتخاب کن:",
            parse_mode="HTML",
            reply_markup=choice_keyboard(game_id),
        )
        return

    if action == "two":
        if user.id != game["creator"] or game["status"] != "lobby":
            return

        game["mode"] = "two"
        game["status"] = "waiting"

        await query.edit_message_text(
            "👥 بازی دونفره ساخته شد!\n\n"
            "بازیکن دوم برای پیوستن، روی دکمه زیر بزند.",
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton("➕ پیوستن به بازی", callback_data=f"rps:join:{game_id}")],
                [InlineKeyboardButton("❌ لغو", callback_data=f"rps:cancel:{game_id}")],
            ]),
        )
        return

    if action == "join":
        if game["status"] != "waiting":
            return
        if user.id == game["creator"]:
            await query.answer("خودت سازنده بازی هستی!", show_alert=True)
            return
        if user.id in USER_RPS:
            await query.answer("در یک بازی دیگر عضو هستی.", show_alert=True)
            return

        game["players"].append(user.id)
        game["p2_name"] = user.full_name
        game["p2_username"] = user.username
        game["status"] = "playing"
        USER_RPS[user.id] = game_id

        await query.edit_message_text(
            game_text(game) + "\n\nهر دو بازیکن حرکت خود را انتخاب کنند.",
            parse_mode="HTML",
            reply_markup=choice_keyboard(game_id),
        )
        return

    if action == "pick":
        if len(data) != 4:
            return

        move = data[3]
        if move not in CHOICES or game["status"] != "playing":
            return

        if user.id not in game["players"]:
            await query.answer("عضو این بازی نیستی.", show_alert=True)
            return

        if user.id in game["moves"]:
            await query.answer("حرکتت را قبلاً انتخاب کرده‌ای.", show_alert=True)
            return

        game["moves"][user.id] = move

        if game["mode"] == "bot":
            bot_move = random.choice(list(CHOICES))
            result = resolve_round(game, move, bot_move)

            if game["status"] == "finished":
                await query.edit_message_text(
                    game_text(game) + "\n\n🏆 بازی تمام شد!\n" + result,
                    parse_mode="HTML",
                )
                return

            await query.edit_message_text(
                game_text(game)
                + f"\n\nتو: {CHOICES[move]}"
                + f"\nربات: {CHOICES[bot_move]}"
                + f"\n\n{result}"
                + "\n\nحرکت بعدی را انتخاب کن:",
                parse_mode="HTML",
                reply_markup=choice_keyboard(game_id),
            )
            return

        if len(game["moves"]) < 2:
            await query.answer("حرکت ثبت شد؛ منتظر بازیکن دیگر باش.")
            return

        p1, p2 = game["players"]
        move1 = game["moves"][p1]
        move2 = game["moves"][p2]

        result = resolve_round(game, move1, move2)
        game["moves"] = {}

        if game["status"] == "finished":
            await query.edit_message_text(
                game_text(game)
                + f"\n\n{CHOICES[move1]} در برابر {CHOICES[move2]}"
                + "\n🏆 بازی تمام شد!\n"
                + result,
                parse_mode="HTML",
            )
            return

        await query.edit_message_text(
            game_text(game)
            + f"\n\n{CHOICES[move1]} در برابر {CHOICES[move2]}"
            + f"\n\n{result}"
            + "\n\nدور بعدی:",
            parse_mode="HTML",
            reply_markup=choice_keyboard(game_id),
        )


def resolve_round(game, move1, move2):
    if move1 == move2:
        return "🤝 این دور مساوی شد!"

    if WINNERS[move1] == move2:
        game["score1"] += 1
        result = "🏆 بازیکن اول این دور را برد!"
    else:
        game["score2"] += 1
        result = "🏆 بازیکن دوم این دور را برد!"

    if game["score1"] >= 3 or game["score2"] >= 3:
        game["status"] = "finished"

    return result


def register_rps_handlers(application):
    application.add_handler(CommandHandler("rps", rps_command))
    application.add_handler(
        MessageHandler(filters.Regex(r"^\s*(سنگ کاغذ قیچی|سنگ کاغذ)\s*$"), rps_text)
    )
    application.add_handler(
        CallbackQueryHandler(rps_callback, pattern=r"^rps:")
    )
      
