"""AI-assisted Telegram group moderation.

The dedicated OpenAI moderation endpoint checks message text. A separate,
conservative text classifier is used only for URL-bearing messages to flag
scams, phishing, malware and unsolicited promotion. Neither component
authenticates a user's identity or Telegram client.
"""
from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass
from typing import Optional

LOG = logging.getLogger("PULSE_AI_MODERATION")
_CLIENT = None
_CLIENT_API_KEY = None

ALLOWED_CATEGORIES = {
    "normal", "spam", "scam", "phishing", "malware",
    "harassment", "threat", "sexual_content", "other",
}
URL_PATTERN = re.compile(r"(?:https?://|www\.|t\.me/|telegram\.me/)", re.I)


@dataclass(frozen=True, slots=True)
class AIResult:
    category: str
    confidence: float
    reason: str = ""


def ai_moderation_configured() -> bool:
    """Return whether an API key is configured; never expose its value."""
    return bool(os.getenv("OPENAI_API_KEY", "").strip())


def parse_ai_result(raw: str) -> Optional[AIResult]:
    """Parse and validate the optional URL-risk classifier's JSON response."""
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


def _get_client(api_key: str):
    global _CLIENT, _CLIENT_API_KEY
    if _CLIENT is None or _CLIENT_API_KEY != api_key:
        from openai import AsyncOpenAI

        _CLIENT = AsyncOpenAI(
            api_key=api_key,
            timeout=float(os.getenv("PULSE_AI_TIMEOUT_SECONDS", "7")),
            max_retries=0,
        )
        _CLIENT_API_KEY = api_key
    return _CLIENT


def _moderation_result_to_ai(result) -> Optional[AIResult]:
    """Convert the dedicated moderation endpoint's flagged categories."""
    if not getattr(result, "flagged", False):
        return None

    scores = getattr(result, "category_scores", None)
    categories = getattr(result, "categories", None)
    if scores is None or categories is None:
        return AIResult("other", 0.95, "Moderation model flagged message")

    mappings = (
        ("harassment_threatening", "threat"),
        ("hate_threatening", "harassment"),
        ("harassment", "harassment"),
        ("hate", "harassment"),
        ("sexual_minors", "sexual_content"),
        ("sexual", "sexual_content"),
        ("violence", "threat"),
        ("violence_graphic", "threat"),
        ("illicit_violent", "other"),
        ("illicit", "other"),
    )
    for source, target in mappings:
        if bool(getattr(categories, source, False)):
            score = float(getattr(scores, source, 0.0) or 0.0)
            return AIResult(target, max(score, 0.95), f"Moderation category: {source}")
    return AIResult("other", 0.95, "Moderation model flagged message")


async def _classify_suspicious_link(client, text: str) -> Optional[AIResult]:
    """Use a language model for URL-bearing text only, not every chat message."""
    if not URL_PATTERN.search(text):
        return None
    response = await client.chat.completions.create(
        model=os.getenv("PULSE_AI_MODEL", "gpt-4o-mini"),
        temperature=0,
        max_tokens=120,
        response_format={"type": "json_object"},
        messages=[
            {
                "role": "system",
                "content": (
                    "Assess this Telegram message containing a URL. Classify only clear "
                    "unsolicited bulk advertising as spam, deceptive fraud as scam, credential "
                    "theft as phishing, or malicious downloads as malware. Ordinary links, "
                    "news, public channels and benign promotion are normal. Do not infer a "
                    "sender's identity or intent from their profile. Be conservative and use "
                    "normal when uncertain. Return JSON: category, confidence from 0 to 1, "
                    "and a short neutral reason."
                ),
            },
            {"role": "user", "content": text[:3500]},
        ],
    )
    raw = response.choices[0].message.content or ""
    result = parse_ai_result(raw)
    if result and result.category not in {"spam", "scam", "phishing", "malware"}:
        return None
    return result


async def analyze_message(text: str) -> Optional[AIResult]:
    """Run dedicated safety moderation, then URL-specific scam/spam analysis.

    Returns None when AI is not configured or the provider is unavailable;
    deterministic moderation continues to work in that case.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key or not text or not text.strip():
        return None

    try:
        client = _get_client(api_key)
        response = await client.moderations.create(
            model="omni-moderation-latest",
            input=text[:3500],
        )
        results = getattr(response, "results", None) or []
        if results:
            moderation_result = _moderation_result_to_ai(results[0])
            if moderation_result:
                return moderation_result

        return await _classify_suspicious_link(client, text)
    except Exception as exc:
        # Keep the Telegram update loop alive if the AI provider is unavailable.
        LOG.warning("AI moderation unavailable; using local moderation only: %s", exc)
        return None

def contains_profanity_text(text: str) -> bool:
    """Match the explicit Persian/English profanity list in OCR text."""
    return bool(re.search(
        r"(?<![\w])(?:کصکش|کص|کیر|جنده|حرومزاده)(?![\w])|"
        r"(?<![A-Za-z])(?:fuck|shit|bitch)(?![A-Za-z])",
        text or "",
        re.I,
    ))


async def image_contains_profanity(bot, message) -> bool:
    """OCR visible text in supported still images, GIF frames, and static stickers.

    Optional: requires OPENAI_API_KEY and Pillow. Video-based animations are
    sampled when ffmpeg support is available. Any provider/download/format
    failure is fail-open so ordinary media is never removed because scanning failed.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return False

    file_id = None
    video_payload = False
    media = getattr(message, "photo", None)
    if media:
        file_id = media[-1].file_id if media else None
    animation = getattr(message, "animation", None)
    if not file_id and animation:
        file_id, video_payload = animation.file_id, True
    if not file_id:
        sticker = getattr(message, "sticker", None)
        if sticker:
            if getattr(sticker, "is_video", False):
                file_id, video_payload = sticker.file_id, True
            elif not getattr(sticker, "is_animated", False):
                file_id = sticker.file_id
    if not file_id:
        document = getattr(message, "document", None)
        if document and (getattr(document, "mime_type", "") or "").lower() in {
            "image/gif", "image/webp", "image/png", "image/jpeg"
        }:
            file_id = document.file_id
    if not file_id:
        return False

    try:
        from PIL import Image
        import io
        import base64
        import tempfile

        telegram_file = await bot.get_file(file_id)
        raw = bytes(await telegram_file.download_as_bytearray())
        if not raw or len(raw) > 8 * 1024 * 1024:
            return False

        frames = []
        if video_payload:
            # Telegram normally sends GIF animations as MP4; sample up to three frames.
            import imageio_ffmpeg
            with tempfile.NamedTemporaryFile(suffix=".mp4") as media_file:
                media_file.write(raw)
                media_file.flush()
                reader = imageio_ffmpeg.read_frames(
                    media_file.name,
                    pix_fmt="rgb24",
                    output_params=["-vf", "fps=0.5,scale=1280:-1"],
                )
                metadata = next(reader)
                width, height = metadata["size"]
                for frame_bytes in reader:
                    frame = Image.frombytes("RGB", (width, height), frame_bytes)
                    buffer = io.BytesIO()
                    frame.save(buffer, format="JPEG", quality=82)
                    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
                    frames.append({
                        "type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + encoded, "detail": "high"},
                    })
                    if len(frames) >= 3:
                        break
                reader.close()
        else:
            with Image.open(io.BytesIO(raw)) as source:
                frame_total = int(getattr(source, "n_frames", 1) or 1)
                indexes = sorted({0, frame_total // 2, frame_total - 1}) if frame_total > 1 else [0]
                for index in indexes[:3]:
                    source.seek(index)
                    frame = source.convert("RGB")
                    frame.thumbnail((1280, 1280))
                    buffer = io.BytesIO()
                    frame.save(buffer, format="JPEG", quality=82)
                    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
                    frames.append({
                        "type": "image_url",
                        "image_url": {"url": "data:image/jpeg;base64," + encoded, "detail": "high"},
                    })
        if not frames:
            return False

        client = _get_client(api_key)
        response = await client.chat.completions.create(
            model=os.getenv("PULSE_VISION_MODEL", "gpt-4o-mini"),
            temperature=0,
            max_tokens=250,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Transcribe only text that is visibly written in the supplied image(s). "
                        "Do not infer, translate, or invent text. Return only the visible text, "
                        "or an empty response if no readable text is present."
                    ),
                },
                {"role": "user", "content": [
                    {"type": "text", "text": "Read visible written text in these image frames."},
                    *frames,
                ]},
            ],
        )
        visible_text = response.choices[0].message.content or ""
        return contains_profanity_text(visible_text)
    except Exception as exc:
        LOG.warning("Image text scan unavailable; keeping media unchanged: %s", exc)
        return False
