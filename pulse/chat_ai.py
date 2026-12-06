"""Opt-in conversational AI for messages explicitly addressed to PULSE.

This client is separate from moderation. It sends only the prompt and a small,
in-memory conversation window after an explicit mention/reply or command.
"""
from __future__ import annotations

import logging
import os
from collections import OrderedDict

LOG = logging.getLogger("PULSE_CHAT_AI")
_SESSIONS: OrderedDict[tuple[int, int], list[dict[str, str]]] = OrderedDict()
_MAX_SESSIONS = 300
_MAX_TURNS = 6


def chat_ai_configured() -> bool:
    """Require an explicit enable switch and dedicated credentials."""
    return (
        os.getenv("PULSE_CHAT_AI_ENABLED", "").strip().lower() == "true"
        and bool(os.getenv("PULSE_CHAT_AI_API_KEY", "").strip())
        and bool(os.getenv("PULSE_CHAT_AI_BASE_URL", "").strip())
        and bool(os.getenv("PULSE_CHAT_AI_MODEL", "").strip())
    )


def clear_chat_history(chat_id: int, user_id: int) -> None:
    _SESSIONS.pop((chat_id, user_id), None)


def _history_for(key: tuple[int, int]) -> list[dict[str, str]]:
    history = _SESSIONS.get(key, [])
    _SESSIONS.move_to_end(key) if key in _SESSIONS else None
    return list(history[-_MAX_TURNS * 2 :])


async def ask_chat_ai(chat_id: int, user_id: int, prompt: str) -> str:
    """Answer one explicit prompt; provider errors are raised to the caller."""
    if not chat_ai_configured():
        raise RuntimeError("chat AI is not configured")
    prompt = (prompt or "").strip()
    if not prompt:
        raise ValueError("empty prompt")

    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        api_key=os.environ["PULSE_CHAT_AI_API_KEY"].strip(),
        base_url=os.environ["PULSE_CHAT_AI_BASE_URL"].strip(),
        timeout=float(os.getenv("PULSE_CHAT_AI_TIMEOUT_SECONDS", "20")),
        max_retries=0,
    )
    key = (int(chat_id), int(user_id))
    history = _history_for(key)
    try:
        response = await client.chat.completions.create(
            model=os.environ["PULSE_CHAT_AI_MODEL"].strip(),
            temperature=0.4,
            max_tokens=650,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are PULSE, a helpful Persian-speaking assistant in a Telegram group. "
                        "Answer clearly and respectfully in the language used by the member. "
                        "If uncertain, say so. Do not claim to have performed actions you cannot do."
                    ),
                },
                *history,
                {"role": "user", "content": prompt[:3000]},
            ],
        )
        answer = (response.choices[0].message.content or "").strip()
        if not answer:
            raise RuntimeError("empty response from AI provider")

        updated = history + [
            {"role": "user", "content": prompt[:3000]},
            {"role": "assistant", "content": answer[:4000]},
        ]
        _SESSIONS[key] = updated[-_MAX_TURNS * 2 :]
        _SESSIONS.move_to_end(key)
        while len(_SESSIONS) > _MAX_SESSIONS:
            _SESSIONS.popitem(last=False)
        return answer[:4000]
    finally:
        await client.close()
