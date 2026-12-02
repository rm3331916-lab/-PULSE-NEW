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
        self._active_chats: set[int] = set()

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

        try:
            self.client = TelegramClient(
                StringSession(self.session_string), self.api_id, self.api_hash
            )
            await self.client.connect()
            if not await self.client.is_user_authorized():
                raise RuntimeError(
                    "TG_SESSION is not authorized; generate a valid Telethon StringSession"
                )

            self.calls = PyTgCalls(self.client)
            await _await_if_needed(self.calls.start())
            self.started = True
            me = await self.client.get_me()
            log.info(
                "PULSE ACCOUNT authenticated (user_id=%s); voice engine ready",
                me.id if me else "unknown",
            )
        except Exception:
            log.exception("PULSE ACCOUNT startup failed")
            # Do not leave a half-connected MTProto client after failed startup.
            if self.client is not None:
                try:
                    await self.client.disconnect()
                except Exception:
                    log.exception("Could not disconnect Telethon after startup failure")
            self.started = False
            self.calls = None
            self.client = None
            raise

    async def play_audio(self, chat_id: int, audio_path: str) -> None:
        if not self.started or self.calls is None:
            raise RuntimeError("PULSE ACCOUNT is not connected")
        path = Path(audio_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(f"Audio file does not exist: {path}")
        # PyTgCalls joins an already-running group voice chat when playback starts.
        await _await_if_needed(self.calls.play(chat_id, str(path)))
        self._active_chats.add(chat_id)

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
            if self.calls is not None and self.started and chat_id in self._active_chats:
                await _await_if_needed(self.calls.leave_call(chat_id))
        finally:
            self._active_chats.discard(chat_id)
            path = self._media_by_chat.pop(chat_id, None)
            if path:
                Path(path).unlink(missing_ok=True)

    async def close(self) -> None:
        # PyTgCalls 3.x has leave_call(chat_id); it does not expose a global stop().
        # Leave every chat this account joined, then close the underlying MTProto client.
        for chat_id in list(self._active_chats | set(self._media_by_chat)):
            try:
                await self.stop_audio(chat_id)
            except Exception:
                log.exception("Could not leave voice chat %s during shutdown", chat_id)

        if self.client is not None:
            try:
                await self.client.disconnect()
            except Exception:
                log.exception("Could not disconnect Telethon")

        self.started = False
        self.calls = None
        self.client = None
        self._active_chats.clear()
        log.info("PULSE ACCOUNT disconnected")
