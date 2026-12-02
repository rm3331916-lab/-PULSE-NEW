"""PULSE ACCOUNT: authenticated Telethon client and PyTgCalls media playback."""
from __future__ import annotations

import inspect
import logging
import os
import re
import tempfile
from pathlib import Path

log = logging.getLogger("PULSE.voice")


async def _await_if_needed(value):
    return await value if inspect.isawaitable(value) else value


class VoiceAccount:
    def __init__(self, api_id: int, api_hash: str, session_string: str):
        self.api_id = api_id
        self.api_hash = api_hash
        self.session_string = session_string
        self.client = None
        self.calls = None
        self.started = False
        self._media_by_chat: dict[int, str] = {}

    @classmethod
    def from_env(cls) -> "VoiceAccount | None":
        raw_id = os.getenv("API_ID", "").strip()
        api_hash = os.getenv("API_HASH", "").strip()
        session = os.getenv("TG_SESSION", "").strip()
        if not (raw_id and api_hash and session):
            return None
        try:
            api_id = int(raw_id)
        except ValueError as exc:
            raise RuntimeError("API_ID must be numeric") from exc
        if api_id <= 0 or not re.fullmatch(r"[0-9a-fA-F]{32}", api_hash):
            raise RuntimeError("API_ID or API_HASH format is invalid")
        return cls(api_id, api_hash, session)

    async def start(self) -> None:
        if self.started:
            return
        from telethon import TelegramClient
        from telethon.sessions import StringSession
        from pytgcalls import PyTgCalls

        self.client = TelegramClient(StringSession(self.session_string), self.api_id, self.api_hash)
        await self.client.connect()
        if not await self.client.is_user_authorized():
            await self.client.disconnect()
            self.client = None
            raise RuntimeError("TG_SESSION is not authorized; generate a valid Telethon StringSession")
        self.calls = PyTgCalls(self.client)
        await _await_if_needed(self.calls.start())
        self.started = True
        me = await self.client.get_me()
        log.info("PULSE ACCOUNT authenticated (user_id=%s); voice engine ready", me.id if me else "unknown")

    async def play_audio(self, chat_id: int, audio_path: str) -> None:
        if not self.started or self.calls is None:
            raise RuntimeError("PULSE ACCOUNT is not connected")
        path = Path(audio_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Audio file does not exist: {path}")
        # PyTgCalls joins an already-running group voice chat when playback starts.
        await _await_if_needed(self.calls.play(chat_id, str(path)))

    async def speak_text(self, chat_id: int, text: str, voice: str = "fa-IR-DilaraNeural") -> None:
        if not text.strip():
            raise ValueError("Text to speak cannot be empty")
        import edge_tts

        previous = self._media_by_chat.get(chat_id)
        if previous:
            try:
                await self.stop_audio(chat_id)
            except Exception:
                log.exception("Could not stop previous playback")
        handle = tempfile.NamedTemporaryFile(prefix="pulse-voice-", suffix=".mp3", delete=False)
        path = handle.name
        handle.close()
        try:
            await edge_tts.Communicate(text=text, voice=voice).save(path)
            await self.play_audio(chat_id, path)
            # Keep the media file available until playback is stopped or replaced.
            self._media_by_chat[chat_id] = path
        except Exception:
            Path(path).unlink(missing_ok=True)
            raise

    async def stop_audio(self, chat_id: int) -> None:
        try:
            if self.calls is not None and self.started:
                await _await_if_needed(self.calls.leave_call(chat_id))
        finally:
            path = self._media_by_chat.pop(chat_id, None)
            if path:
                Path(path).unlink(missing_ok=True)

    async def close(self) -> None:
        if self.calls is not None:
            for chat_id in list(self._media_by_chat):
                try:
                    await self.stop_audio(chat_id)
                except Exception:
                    log.exception("Could not stop voice playback for chat %s", chat_id)
            try:
                await _await_if_needed(self.calls.stop())
            except Exception:
                log.exception("Could not stop PyTgCalls")
        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:
                log.exception("Could not disconnect Telethon")
        self.started = False
        self.calls = None
        self.client = None
        log.info("PULSE ACCOUNT disconnected")
