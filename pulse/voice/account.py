"""Optional Telegram user-account client for group voice chats.

Credentials are read only from Railway environment variables. Never log them.
"""

from __future__ import annotations

import inspect
import logging
import os
from pathlib import Path

logger = logging.getLogger("PULSE.voice")


async def _maybe_await(value):
    if inspect.isawaitable(value):
        return await value
    return value


class VoiceAccount:
    """Owns the Telethon account and PyTgCalls voice client."""

    def __init__(self, api_id: int, api_hash: str, session_string: str) -> None:
        self.api_id = api_id
        self.api_hash = api_hash
        self.session_string = session_string
        self.client = None
        self.calls = None
        self.started = False

    @classmethod
    def from_env(cls) -> "VoiceAccount | None":
        raw_id = os.getenv("API_ID", "").strip()
        api_hash = os.getenv("API_HASH", "").strip()
        session_string = os.getenv("TG_SESSION", "").strip()
        if not (raw_id and api_hash and session_string):
            return None
        try:
            api_id = int(raw_id)
        except ValueError as exc:
            raise RuntimeError("API_ID must be a numeric Telegram API ID") from exc
        return cls(api_id, api_hash, session_string)

    async def start(self) -> None:
        if self.started:
            return

        # Imports stay lazy so PULSE BOT can run without voice dependencies/config.
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        from pytgcalls import PyTgCalls

        self.client = TelegramClient(
            StringSession(self.session_string), self.api_id, self.api_hash
        )
        await _maybe_await(self.client.start())
        self.calls = PyTgCalls(self.client)
        await _maybe_await(self.calls.start())
        self.started = True
        logger.info("PULSE ACCOUNT connected; voice client started")

    async def play_audio(self, chat_id: int, audio_path: str) -> None:
        """Play an existing local audio file in an already active group call."""
        if not self.started or self.calls is None:
            raise RuntimeError("PULSE ACCOUNT voice client is not connected")
        path = Path(audio_path)
        if not path.is_file():
            raise FileNotFoundError(f"Audio file not found: {path}")
        await _maybe_await(self.calls.play(chat_id, str(path)))

    async def stop_audio(self, chat_id: int) -> None:
        if self.calls is None:
            return
        stop = getattr(self.calls, "leave_call", None) or getattr(self.calls, "stop", None)
        if stop is not None:
            try:
                await _maybe_await(stop(chat_id))
            except TypeError:
                await _maybe_await(stop())

    async def close(self) -> None:
        if self.calls is not None:
            stop = getattr(self.calls, "stop", None)
            if stop is not None:
                try:
                    await _maybe_await(stop())
                except Exception:
                    logger.exception("Could not stop PyTgCalls cleanly")
        if self.client is not None:
            try:
                await _maybe_await(self.client.disconnect())
            except Exception:
                logger.exception("Could not disconnect Telethon cleanly")
        self.started = False
        logger.info("PULSE ACCOUNT disconnected")
