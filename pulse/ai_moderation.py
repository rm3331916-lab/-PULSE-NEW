"""AI-assisted Telegram group moderation.

The dedicated OpenAI moderation endpoint checks message text. A separate,
conservative text classifier is used only for URL-bearing messages to flag
scams, phishing, malware and unsolicited promotion. Neither component
authenticates a user's identity or Telegram client.
"""
from __future__ import annotations

import asyncio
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


def _local_text_result(text: str) -> Optional[AIResult]:
    """Conservative offline checks; this is rules-based moderation, not a hosted AI."""
    if not text or not text.strip():
        return None
    if contains_profanity_text(text):
        return AIResult("harassment", 0.96, "Local explicit-language rule")
    try:
        from .spam_detection import text_spam_reason
        reason = text_spam_reason(text)
    except Exception:
        reason = None
    if reason:
        return AIResult("spam", 0.96, f"Local spam rule: {reason}")
    return None


async def analyze_message(text: str) -> Optional[AIResult]:
    """Use the hosted model when configured, otherwise conservative offline rules.

    Offline checks require no API key. Provider failures fall back to the same
    local checks and never interrupt Telegram message handling.
    """
    if not text or not text.strip():
        return None
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return _local_text_result(text)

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

        link_result = await _classify_suspicious_link(client, text)
        return link_result or _local_text_result(text)
    except Exception as exc:
        LOG.warning("AI moderation unavailable; using local moderation only: %s", exc)
        return _local_text_result(text)

def contains_profanity_text(text: str) -> bool:
    """Match the explicit Persian/English profanity list in OCR text."""
    return bool(re.search(
        r"(?<![\w])(?:کصکش|کص|کیر|جنده|حرومزاده)(?![\w])|"
        r"(?<![A-Za-z])(?:fuck|shit|bitch)(?![A-Za-z])",
        text or "",
        re.I,
    ))


def _local_ocr_text(images) -> str:
    """Read visible text locally with Tesseract; return empty text on any OCR failure."""
    try:
        import pytesseract
        language = os.getenv("PULSE_OCR_LANG", "fas+eng")
        min_confidence = float(os.getenv("PULSE_OCR_MIN_CONFIDENCE", "65"))
        collected = []
        for image in images:
            data = pytesseract.image_to_data(
                image,
                lang=language,
                config="--psm 11",
                output_type=pytesseract.Output.DICT,
            )
            words = data.get("text", [])
            confidences = data.get("conf", [])
            for word, confidence in zip(words, confidences):
                try:
                    score = float(confidence)
                except (TypeError, ValueError):
                    continue
                word = str(word or "").strip()
                if word and score >= min_confidence:
                    collected.append(word)
        return " ".join(collected)
    except Exception as exc:
        # OCR is optional at runtime. Missing Tesseract/model data must never
        # turn into a deletion decision.
        LOG.debug("Local OCR unavailable; media will be kept: %s", exc)
        return ""


def _decode_media_frames(raw: bytes, video_payload: bool):
    """Decode a small representative frame set without blocking the event loop."""
    from PIL import Image
    import io
    import tempfile

    frame_images = []
    if video_payload:
        # Telegram GIF-style animations and video stickers are commonly MP4.
        import imageio_ffmpeg
        with tempfile.NamedTemporaryFile(suffix=".mp4") as media_file:
            media_file.write(raw)
            media_file.flush()
            reader = imageio_ffmpeg.read_frames(
                media_file.name,
                pix_fmt="rgb24",
                output_params=["-vf", "fps=0.5,scale=1280:-1"],
            )
            try:
                metadata = next(reader)
                width, height = metadata["size"]
                for frame_bytes in reader:
                    frame = Image.frombytes("RGB", (width, height), frame_bytes)
                    frame.thumbnail((1280, 1280))
                    frame_images.append(frame)
                    if len(frame_images) >= 3:
                        break
            finally:
                reader.close()
    else:
        with Image.open(io.BytesIO(raw)) as source:
            frame_total = int(getattr(source, "n_frames", 1) or 1)
            indexes = sorted({0, frame_total // 2, frame_total - 1}) if frame_total > 1 else [0]
            for index in indexes[:3]:
                source.seek(index)
                frame = source.convert("RGB")
                frame.thumbnail((1280, 1280))
                frame_images.append(frame.copy())
    return frame_images


async def image_contains_profanity(bot, message) -> bool:
    """Conservatively scan visible text in still images, GIF frames and stickers.

    Local Tesseract OCR works without an API key. If OPENAI_API_KEY is set,
    the optional vision transcription remains an additional check. OCR/model,
    download, size or format failures are fail-open and keep the media.
    This detects written words only; it does not claim to classify visual scenes.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    caption = getattr(message, "caption", None) or ""
    if contains_profanity_text(caption):
        return True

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
        import io
        import base64
        import time

        scan_started = time.perf_counter()
        telegram_file = await bot.get_file(file_id)
        raw = bytes(await telegram_file.download_as_bytearray())
        if not raw or len(raw) > 8 * 1024 * 1024:
            return False

        # FFmpeg/Pillow decoding and Tesseract OCR are CPU-bound. Run them in
        # worker threads so one animated media scan cannot stall Telegram polling
        # or delay moderation of other incoming messages.
        decode_started = time.perf_counter()
        frame_images = await asyncio.to_thread(_decode_media_frames, raw, video_payload)
        decode_ms = (time.perf_counter() - decode_started) * 1000
        if not frame_images:
            return False

        ocr_started = time.perf_counter()
        local_text = await asyncio.to_thread(_local_ocr_text, frame_images)
        ocr_ms = (time.perf_counter() - ocr_started) * 1000
        LOG.info(
            "Media scan timing type=%s bytes=%s frames=%s decode_ms=%.1f ocr_ms=%.1f total_ms=%.1f",
            "video" if video_payload else "image",
            len(raw), len(frame_images), decode_ms, ocr_ms,
            (time.perf_counter() - scan_started) * 1000,
        )
        vision_frames = []
        if contains_profanity_text(local_text):
            return True

        # Optional hosted vision transcription is retained for installations
        # that already configure an API key; it is never required for startup.
        if not api_key:
            return False
        for frame in frame_images:
            buffer = io.BytesIO()
            frame.save(buffer, format="JPEG", quality=82)
            encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
            vision_frames.append({
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + encoded, "detail": "high"},
            })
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
                    *vision_frames,
                ]},
            ],
        )
        visible_text = response.choices[0].message.content or ""
        return contains_profanity_text(visible_text)
    except Exception as exc:
        LOG.warning("Media text scan unavailable; keeping media unchanged: %s", exc)
        return False
