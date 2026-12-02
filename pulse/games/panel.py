"""Shared helpers for one-message Telegram game panels and clickable players."""
from __future__ import annotations

import html
from telegram import InlineKeyboardMarkup, User
from telegram.error import BadRequest


def player_label(user: User, include_username: bool = True) -> str:
    """Return a safe clickable profile label, with @username when available."""
    name = html.escape(user.full_name or user.first_name or "بازیکن")
    username = f" <code>@{html.escape(user.username)}</code>" if include_username and user.username else ""
    return f'<a href="tg://user?id={user.id}">{name}</a>{username}'


def player_list(users: list[User]) -> str:
    if not users:
        return "هنوز بازیکنی ثبت‌نام نکرده است."
    return "\n".join(f"{i}. {player_label(user)}" for i, user in enumerate(users, 1))


async def edit_panel(
    bot,
    chat_id: int,
    message_id: int,
    text: str,
    keyboard: InlineKeyboardMarkup | None = None,
) -> bool:
    """Edit the existing game message; never create a replacement panel."""
    try:
        await bot.edit_message_text(
            chat_id=chat_id,
            message_id=message_id,
            text=text,
            reply_markup=keyboard,
            parse_mode="HTML",
            disable_web_page_preview=True,
        )
        return True
    except BadRequest as exc:
        if "Message is not modified" in str(exc):
            return True
        raise
