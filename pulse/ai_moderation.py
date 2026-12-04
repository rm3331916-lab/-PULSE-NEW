"""Optional AI-assisted moderation for PULSE group chats.

The classifier examines message content only. Telegram does not expose a reliable
signal for unofficial Telegram clients, account age, or whether a human account
is fake, so this module never claims to authenticate an account.
"""
from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass
from typing import Optional

LOG = logging.getLogger("PULSE_AI_MODERATION")
_CLIENT = None
_CLIENT_API_KEY = None

ALLOWED_CATEGORIES = {
    "normal", "spam", "scam", "phishing", "malware",
    "harassment", "threat", "sexual_content", "other",
}


@dataclass(frozen=True, slots=True)
class AIResult:
    category: str
    confidence: float
    reason: str = ""


def ai_moderation_configured() -> bool:
    """Return whether an API key is configured; never expose its value."""
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def parse_ai_result(raw: str) -> Optional[AIResult]:
    """Parse and validate the model's JSON response."""
    try:
        payload = json.loads(raw)
        category = str(payload.get("category", "other")).strip().lower()
        confidence = float(payload.get("confidence", 0))
        reason = str(payload.get("reason", ""))[:120]
    except (TypeError, ValueError, json.JSONDecodeError):
        return None
    if category not in ALLOWED_CATEGORIES:
        return None
    if not 0 <= confidence <= 1:
        return None
    return AIResult(category=category, confidence=confidence, reason=reason)


async def analyze_message(text: str) -> Optional[AIResult]:
    """Classify a message using an actual hosted model when configured.

    Returns None when AI is not configured or the provider is unavailable;
    deterministic moderation continues to work in that case.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or not text or not text.strip():
        return None

    try:
        global _CLIENT, _CLIENT_API_KEY
        if _CLIENT is None or _CLIENT_API_KEY != api_key:
            from openai import AsyncOpenAI

            _CLIENT = AsyncOpenAI(
                api_key=api_key,
                timeout=float(os.getenv("PULSE_AI_TIMEOUT_SECONDS", "7")),
                max_retries=0,
            )
            _CLIENT_API_KEY = api_key
        response = await _CLIENT.chat.completions.create(
            model=os.getenv("PULSE_AI_MODEL", "gpt-4o-mini"),
            temperature=0,
            max_tokens=120,
            response_format={"type": "json_object"},
            messages=[
                {
                    "role": "system",
                    "content": (
                        "You are a cautious Telegram group message moderator. "
                        "Classify ONLY the supplied message content, not the sender's identity. "
                        "Do not infer that an account is fake, unofficial, automated, or malicious "
                        "from a name, username, writing style, or lack of profile details. "
                        "Use category normal for ordinary conversation, news, jokes, neutral "
                        "discussion, or benign links. Use spam only for unsolicited repetitive "
                        "promotion or bulk advertising. scam for deceptive offers or fraud; "
                        "phishing for credential theft; malware for malicious download links; "
                        "harassment for targeted abusive attacks; threat for credible threats; "
                        "sexual_content for explicit sexual solicitation/content. "
                        "Be conservative and prefer normal when uncertain. "
                        "Return JSON only with keys category, confidence (0 to 1), reason "
                        "(short neutral explanation)."
                    ),
                },
                {
                    "role": "user",
                    "content": text[:3500],
                },
            ],
        )
        raw = response.choices[0].message.content or ""
        return parse_ai_result(raw)
    except Exception as exc:
        # Keep the Telegram update loop alive if the AI provider is unavailable.
        LOG.warning("AI moderation unavailable; using local moderation only: %s", exc)
        return None
