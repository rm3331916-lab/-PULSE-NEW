"""Truth or Dare: every setup, roster and turn control edits one group message."""
from __future__ import annotations

import html
import logging
import random
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatType
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, ContextTypes
from telegram.error import Forbidden, BadRequest

from .panel import edit_panel, player_label, player_list
from pulse.voice.bridge import speak_game_text

log = logging.getLogger("PULSE.games.truth_dare")
MAX_PLAYERS = 10
COUNTS = (5, 10, 15, 20)
MODE_NAMES = {"ordinary": "معمولی", "positive": "مثبت", "negative": "منفی", "mixed": "ترکیبی"}
QUESTIONS = {
 "ordinary": {
  "truth": ["آخرین باری که از ته دل خندیدی کی بود؟", "یک مهارت که دوست داری یاد بگیری چیست؟", "کدام خاطره همیشه خوشحالت می‌کند؟", "یک عادت بامزه خودت را بگو.", "اگر یک روز آزاد داشتی چه می‌کردی؟"],
  "dare": ["با لحن گوینده اخبار یک جمله بگو.", "در پنج ثانیه سه خوراکی نام ببر.", "یک ضرب‌المثل را با زبان خودت توضیح بده.", "یک تعریف صادقانه از گروه بکن.", "یک جمله را مثل ربات بیان کن."]
 },
 "positive": {
  "truth": ["به کدام ویژگی خودت افتخار می‌کنی؟", "چه چیزی خیلی سریع حالت را بهتر می‌کند؟", "از کدام موفقیت کوچک خوشحالی؟", "چه کسی تأثیر خوبی روی تو گذاشته؟", "دوست داری چه کار خوبی انجام بدهی؟"],
  "dare": ["برای هر بازیکن یک ویژگی مثبت بگو.", "یک جمله انگیزشی برای گروه بساز.", "از کسی بابت یک کار خوب تشکر کن.", "یک خاطره شاد تعریف کن.", "برای بازیکن بعدی آرزوی خوب کن."]
 },
 "negative": {
  "truth": ["کدام عادتت را دوست داری بهتر کنی؟", "چه کاری را معمولاً عقب می‌اندازی؟", "از یک اشتباه بی‌ضرر چه درسی گرفتی؟", "چه چیزی زود حواست را پرت می‌کند؟", "در چه مهارتی می‌خواهی پیشرفت کنی؟"],
  "dare": ["یک اشتباه خنده‌دار و بی‌ضرر تعریف کن.", "یک جمله سخت را سه بار سریع بگو.", "با لحن جدی یک لطیفه تعریف کن.", "یک سخنرانی کوتاه درباره یک موضوع ساده بکن.", "یک کلمه را با سه لحن متفاوت بگو."]
 }
}
QUESTIONS["mixed"] = {kind: sum((QUESTIONS[m][kind] for m in ("ordinary","positive","negative")), []) for kind in ("truth","dare")}
GAMES: dict[int, dict] = {}


def fancy_button_label(text: str) -> str:
    """Apply PULSE decorative typography to Telegram inline-button labels."""
    return f"『𓆩 {text} 𓆪』"

def _setup_keyboard():
    return InlineKeyboardMarkup([
      [InlineKeyboardButton(fancy_button_label("معمولی"), callback_data="td:m:ordinary"), InlineKeyboardButton(fancy_button_label("مثبت"), callback_data="td:m:positive")],
      [InlineKeyboardButton(fancy_button_label("منفی"), callback_data="td:m:negative"), InlineKeyboardButton(fancy_button_label("ترکیبی"), callback_data="td:m:mixed")],
      [InlineKeyboardButton(fancy_button_label("لغو"), callback_data="td:cancel")]
    ])


def _count_keyboard():
    return InlineKeyboardMarkup([
      [InlineKeyboardButton(fancy_button_label("۵ سؤال"), callback_data="td:c:5"), InlineKeyboardButton(fancy_button_label("۱۰ سؤال"), callback_data="td:c:10")],
      [InlineKeyboardButton(fancy_button_label("۱۵ سؤال"), callback_data="td:c:15"), InlineKeyboardButton(fancy_button_label("۲۰ سؤال"), callback_data="td:c:20")],
      [InlineKeyboardButton(fancy_button_label("بازگشت"), callback_data="td:back:m")]
    ])


def _delivery_keyboard():
    return InlineKeyboardMarkup([
      [InlineKeyboardButton(fancy_button_label("📩 خصوصی"), callback_data="td:d:private"), InlineKeyboardButton(fancy_button_label("👥 داخل گروه"), callback_data="td:d:group")],
      [InlineKeyboardButton(fancy_button_label("بازگشت"), callback_data="td:back:c")]
    ])


def _lobby_keyboard():
    return InlineKeyboardMarkup([
      [InlineKeyboardButton(fancy_button_label("➕ پیوستن"), callback_data="td:join"), InlineKeyboardButton(fancy_button_label("➖ خروج"), callback_data="td:leave")],
      [InlineKeyboardButton(fancy_button_label("▶️ شروع بازی"), callback_data="td:start"), InlineKeyboardButton(fancy_button_label("❌ لغو بازی"), callback_data="td:cancel")]
    ])


def _turn_keyboard():
    return InlineKeyboardMarkup([
      [InlineKeyboardButton(fancy_button_label("💬 حقیقت"), callback_data="td:truth"), InlineKeyboardButton(fancy_button_label("🔥 جرأت"), callback_data="td:dare")],
      [InlineKeyboardButton(fancy_button_label("⏭ رد سؤال"), callback_data="td:skip"), InlineKeyboardButton(fancy_button_label("⏭ نفر بعدی (مدیر)"), callback_data="td:next")],
      [InlineKeyboardButton(fancy_button_label("❌ لغو بازی"), callback_data="td:cancel")]
    ])


def _question_keyboard():
    return InlineKeyboardMarkup([
      [InlineKeyboardButton(fancy_button_label("🔄 سؤال تازه"), callback_data="td:new"), InlineKeyboardButton(fancy_button_label("✅ انجام شد"), callback_data="td:done")],
      [InlineKeyboardButton(fancy_button_label("⏭ رد سؤال"), callback_data="td:skip"), InlineKeyboardButton(fancy_button_label("⏭ نفر بعدی (مدیر)"), callback_data="td:next")],
      [InlineKeyboardButton(fancy_button_label("❌ لغو بازی"), callback_data="td:cancel")]
    ])


def _lobby_text(game):
    return (
      "🎮 <b>حقیقت و جرأت PULSE</b>\n\n"
      f"حالت: <b>{MODE_NAMES[game['mode']]}</b>\n"
      f"سؤال برای هر بازیکن: <b>{game['count']}</b>\n"
      f"روش سؤال: <b>{'خصوصی' if game['delivery']=='private' else 'داخل گروه'}</b>\n"
      f"بازیکنان: <b>{len(game['players'])}/{MAX_PLAYERS}</b>\n\n"
      f"{player_list(game['players'])}\n\n"
      "برای شروع حداقل دو بازیکن لازم است. تمام کنترل‌ها در همین پنل هستند."
    )


async def _is_manager(update: Update, context: ContextTypes.DEFAULT_TYPE, game) -> bool:
    user = update.effective_user
    chat = update.effective_chat
    if not user or not chat:
        return False
    if user.id == game["owner_id"]:
        return True
    try:
        member = await context.bot.get_chat_member(chat.id, user.id)
        return member.status in ("administrator", "creator")
    except Exception:
        return False


async def truthdare_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    chat, user, message = update.effective_chat, update.effective_user, update.effective_message
    if not chat or not user or not message:
        return
    if chat.type == ChatType.PRIVATE:
        await message.reply_text("این بازی را داخل گروه اجرا کن.")
        return
    if chat.id in GAMES:
        await message.reply_text("در این گروه یک پنل بازی فعال است؛ همان پنل را ادامه دهید.")
        return
    sent = await message.reply_text("🎮 <b>حقیقت و جرأت PULSE</b>\n\nحالت بازی را انتخاب کن:", reply_markup=_setup_keyboard(), parse_mode="HTML")
    GAMES[chat.id] = {
      "phase":"setup", "owner_id":user.id, "players":[user], "mode":None, "count":None,
      "delivery":None, "panel_id":sent.message_id, "turn":0, "progress":{}, "used":set(),
      "current_type":None, "current_question":None, "started":False
    }


async def _next_turn(chat_id: int, game, context):
    players = game["players"]
    if not players:
        await edit_panel(context.bot, chat_id, game["panel_id"], "بازی بازیکنی ندارد و پایان یافت.")
        GAMES.pop(chat_id, None)
        return
    for offset in range(len(players)):
        idx = (game["turn"] + offset) % len(players)
        player = players[idx]
        if game["progress"].get(player.id, 0) < game["count"]:
            game["turn"] = idx
            game["current_user"] = player.id
            game["current_type"] = None
            game["current_question"] = None
            text = (
              f"🎯 <b>نوبت {player_label(player)} است.</b>\n"
              f"سؤال {game['progress'].get(player.id,0)+1} از {game['count']}\n"
              f"حالت: {MODE_NAMES[game['mode']]}\n\n"
              f"<b>بازیکنان:</b>\n{player_list(players)}"
            )
            await edit_panel(context.bot, chat_id, game["panel_id"], text, _turn_keyboard())
            return
    summary = ["🏁 <b>بازی تمام شد!</b>", "", "<b>نتیجه بازیکنان:</b>"]
    summary.extend(f"• {player_label(p)} — {game['progress'].get(p.id,0)}/{game['count']}" for p in players)
    await edit_panel(context.bot, chat_id, game["panel_id"], "\n".join(summary))
    GAMES.pop(chat_id, None)


async def _ask(chat_id: int, game, context):
    player = next((p for p in game["players"] if p.id == game.get("current_user")), None)
    if player is None:
        return
    kind = game["current_type"]
    question = game["current_question"]
    label = "💬 حقیقت" if kind == "truth" else "🔥 جرأت"
    body = f"{label}\n\nبازیکن: {player_label(player)}\n\n❓ {html.escape(question)}"
    if game["delivery"] == "private":
        game["private_delivery_failed"] = False
        try:
            await context.bot.send_message(chat_id=player.id, text=body, parse_mode="HTML")
            body = (
              f"📩 سؤال برای {player_label(player)} خصوصی ارسال شد.\n"
              f"نوبت {game['progress'].get(player.id,0)+1} از {game['count']}\n\n"
              "بازیکن پس از پاسخ، «انجام شد» یا «رد سؤال» را در همین پنل بزند."
            )
        except (Forbidden, BadRequest):
            log.warning("Private delivery unavailable for user_id=%s", player.id)
            game["private_delivery_failed"] = True
            body = (
              f"⚠️ ارسال خصوصی برای {player_label(player)} ممکن نشد.\n"
              "برای حفظ حریم خصوصی، سؤال در گروه نمایش داده نمی‌شود.\n"
              "بازیکن می‌تواند «رد سؤال» را بزند یا مدیر نوبت را رد کند."
            )
    await edit_panel(context.bot, chat_id, game["panel_id"], body, _question_keyboard())
    # Public questions may be spoken by PULSE ACCOUNT; private questions are never voiced in the group.
    if game["delivery"] == "group":
        account = context.application.bot_data.get("voice_account")
        if account is not None and account.started:
            try:
                await speak_game_text(context.application, chat_id, question)
            except Exception:
                log.exception("Voice playback failed; the game will continue without audio")


async def truthdare_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    if not query or not query.message or not query.from_user:
        return
    chat_id, user = query.message.chat.id, query.from_user
    game = GAMES.get(chat_id)
    if not game or game["panel_id"] != query.message.message_id:
        await query.answer("این پنل فعال نیست.", show_alert=True)
        return
    parts = (query.data or "").split(":")
    action = parts[1] if len(parts) > 1 else ""

    if action == "cancel":
        if not await _is_manager(update, context, game):
            await query.answer("فقط سازنده یا ادمین گروه می‌تواند لغو کند.", show_alert=True)
            return
        await query.answer("بازی لغو شد.")
        GAMES.pop(chat_id, None)
        await edit_panel(context.bot, chat_id, game["panel_id"], "❌ بازی لغو شد.")
        return

    # Setup is a three-stage flow. Handle each stage separately so callbacks
    # from the count and delivery keyboards are not rejected as "out of stage".
    if game["phase"] in ("setup", "count", "delivery"):
        if user.id != game["owner_id"]:
            await query.answer("فقط سازنده پنل تنظیمات را تغییر می‌دهد.", show_alert=True)
            return

        if game["phase"] == "setup":
            if action == "m" and len(parts) == 3 and parts[2] in QUESTIONS:
                game["mode"] = parts[2]
                game["phase"] = "count"
                await query.answer()
                await edit_panel(
                    context.bot, chat_id, game["panel_id"],
                    "تعداد سؤال برای هر بازیکن را انتخاب کن:", _count_keyboard()
                )
                return

        elif game["phase"] == "count":
            if action == "c" and len(parts) == 3:
                try:
                    count = int(parts[2])
                except ValueError:
                    count = 0
                if count not in COUNTS:
                    await query.answer("تعداد نامعتبر است.", show_alert=True)
                    return
                game["count"] = count
                game["phase"] = "delivery"
                await query.answer()
                await edit_panel(
                    context.bot, chat_id, game["panel_id"],
                    "سؤال‌ها کجا ارسال شوند؟", _delivery_keyboard()
                )
                return
            if action == "back" and len(parts) == 3 and parts[2] == "m":
                game["phase"] = "setup"
                await query.answer()
                await edit_panel(
                    context.bot, chat_id, game["panel_id"],
                    "حالت بازی را انتخاب کن:", _setup_keyboard()
                )
                return

        elif game["phase"] == "delivery":
            if action == "d" and len(parts) == 3 and parts[2] in ("private", "group"):
                game["delivery"] = parts[2]
                game["phase"] = "lobby"
                game["progress"] = {p.id: 0 for p in game["players"]}
                await query.answer()
                await edit_panel(
                    context.bot, chat_id, game["panel_id"],
                    _lobby_text(game), _lobby_keyboard()
                )
                return
            if action == "back" and len(parts) == 3 and parts[2] == "c":
                game["phase"] = "count"
                await query.answer()
                await edit_panel(
                    context.bot, chat_id, game["panel_id"],
                    "تعداد سؤال را انتخاب کن:", _count_keyboard()
                )
                return

        await query.answer("این انتخاب در این مرحله در دسترس نیست.", show_alert=True)
        return

    if action == "join":
        if game["started"]:
            await query.answer("بازی شروع شده است.", show_alert=True); return
        if any(p.id == user.id for p in game["players"]):
            await query.answer("از قبل عضو هستی.", show_alert=True); return
        if len(game["players"]) >= MAX_PLAYERS:
            await query.answer("ظرفیت تکمیل است.", show_alert=True); return
        game["players"].append(user); game["progress"][user.id] = 0
        await query.answer("به بازی پیوستی.")
        await edit_panel(context.bot, chat_id, game["panel_id"], _lobby_text(game), _lobby_keyboard())
        return

    if action == "leave":
        if game["started"]:
            await query.answer("بعد از شروع امکان خروج نیست.", show_alert=True); return
        if user.id == game["owner_id"]:
            await query.answer("سازنده باید بازی را لغو کند.", show_alert=True); return
        game["players"] = [p for p in game["players"] if p.id != user.id]
        await query.answer("از بازی خارج شدی.")
        game["progress"].pop(user.id, None)
        await edit_panel(context.bot, chat_id, game["panel_id"], _lobby_text(game), _lobby_keyboard())
        return

    if action == "start":
        if not await _is_manager(update, context, game):
            await query.answer("فقط سازنده یا ادمین گروه اجازه دارد.", show_alert=True); return
        if game["started"] or len(game["players"]) < 2:
            await query.answer("برای شروع حداقل دو بازیکن لازم است.", show_alert=True); return
        random.shuffle(game["players"]); game["started"] = True; game["phase"] = "playing"; game["turn"] = 0
        await query.answer("بازی شروع شد.")
        await _next_turn(chat_id, game, context); return

    if not game["started"]:
        await query.answer("ابتدا بازی را شروع کن.", show_alert=True); return

    if action == "next":
        if not await _is_manager(update, context, game):
            await query.answer("این گزینه مخصوص مدیر بازی است.", show_alert=True); return
        await query.answer("نوبت بعدی")
        await _advance(chat_id, game, context); return

    if user.id != game.get("current_user"):
        await query.answer("این نوبت متعلق به شما نیست.", show_alert=True); return

    if action in ("truth","dare"):
        game["current_type"] = action
        pool = QUESTIONS[game["mode"]][action]
        available = [q for q in pool if q not in game["used"]]
        if not available:
            game["used"].clear(); available = pool[:]
        game["current_question"] = random.choice(available); game["used"].add(game["current_question"])
        await query.answer()
        await _ask(chat_id, game, context); return

    if action == "new":
        if not game.get("current_type"):
            await query.answer("اول حقیقت یا جرأت را انتخاب کن.", show_alert=True); return
        pool = QUESTIONS[game["mode"]][game["current_type"]]
        available = [q for q in pool if q not in game["used"]]
        if not available:
            game["used"].clear(); available = pool[:]
        game["current_question"] = random.choice(available); game["used"].add(game["current_question"])
        await query.answer()
        await _ask(chat_id, game, context); return

    if action in ("done","skip"):
        if not game.get("current_question") and not (
            action == "skip" and game.get("private_delivery_failed")
        ):
            await query.answer("هنوز سؤالی انتخاب نشده.", show_alert=True); return
        await query.answer("ثبت شد." if action == "done" else "رد شد.")
        await _advance(chat_id, game, context); return

    await query.answer("دکمه نامعتبر است.", show_alert=True)


async def _advance(chat_id: int, game, context):
    current = game.get("current_user")
    if current is None: return
    game["progress"][current] = game["progress"].get(current,0) + 1
    player = next((p for p in game["players"] if p.id == current), None)
    if player:
        game["turn"] = (game["players"].index(player) + 1) % len(game["players"])
    game["current_user"] = None
    await _next_turn(chat_id, game, context)


def register_handlers(application: Application):
    application.add_handler(CommandHandler("truthdare", truthdare_command))
    application.add_handler(CallbackQueryHandler(truthdare_callback, pattern=r"^td:"))
