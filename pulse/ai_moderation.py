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


def _sample_frame_indexes(total_frames: int, limit: int = 5) -> list[int]:
    """Choose evenly spaced frames, including the beginning and end."""
    total_frames = max(1, int(total_frames))
    if total_frames <= limit:
        return list(range(total_frames))
    return sorted({round(i * (total_frames - 1) / (limit - 1)) for i in range(limit)})


def _decode_media_frames(raw: bytes, video_payload: bool, tgs_payload: bool = False):
    """Decode representative GIF/video/TGS frames outside the event loop."""
    from PIL import Image
    import io
    import tempfile

    frame_images = []
    if tgs_payload:
        # Telegram animated stickers are gzipped Lottie JSON; rlottie renders
        # the vector animation directly, avoiding a lossy conversion pipeline.
        from rlottie_python import LottieAnimation
        with tempfile.NamedTemporaryFile(suffix=".tgs") as media_file:
            media_file.write(raw)
            media_file.flush()
            with LottieAnimation.from_tgs(media_file.name) as animation:
                total = animation.lottie_animation_get_totalframe()
                for index in _sample_frame_indexes(total, limit=5):
                    frame = animation.render_pillow_frame(frame_num=index).convert("RGB")
                    frame.thumbnail((512, 512))
                    frame_images.append(frame.copy())
    elif video_payload:
        # Telegram GIF-style animations and video stickers are commonly MP4.
        import imageio_ffmpeg
        with tempfile.NamedTemporaryFile(suffix=".mp4") as media_file:
            media_file.write(raw)
            media_file.flush()
            reader = imageio_ffmpeg.read_frames(
                media_file.name,
                pix_fmt="rgb24",
                output_params=["-vf", "fps=1,scale=960:-1"],
            )
            try:
                metadata = next(reader)
                width, height = metadata["size"]
                for frame_bytes in reader:
                    frame = Image.frombytes("RGB", (width, height), frame_bytes)
                    frame.thumbnail((960, 960))
                    frame_images.append(frame)
                    if len(frame_images) >= 5:
                        break
            finally:
                reader.close()
    else:
        with Image.open(io.BytesIO(raw)) as source:
            frame_total = int(getattr(source, "n_frames", 1) or 1)
            for index in _sample_frame_indexes(frame_total, limit=5):
                source.seek(index)
                frame = source.convert("RGB")
                frame.thumbnail((960, 960))
                frame_images.append(frame.copy())
    return frame_images


def _image_moderation_flagged(result, threshold: float = 0.80) -> bool:
    """Flag only clearly sexual image content; ignore text-only categories."""
    categories = getattr(result, "categories", None)
    scores = getattr(result, "category_scores", None)
    if categories is None or scores is None:
        return False
    if not bool(getattr(categories, "sexual", False)):
        return False
    try:
        score = float(getattr(scores, "sexual", 0.0) or 0.0)
    except (TypeError, ValueError):
        return False
    return score >= threshold


async def image_contains_profanity(bot, message, *, sexual_only: bool = False, spam_only: bool = False) -> bool:
    """Scan supported media for profanity, spam text, or visual safety signals.

    spam_only runs local OCR and applies conservative spam-text rules to text
    embedded in images, GIFs, videos, and stickers. It does not treat a harmless
    media type or a visual safety category as spam. OCR works without an API key.
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    # The persistent sticker blocklist must be based only on visual sexual
    # moderation, never on caption/OCR profanity. Without the provider key,
    # this specialized path is deliberately fail-open.
    if sexual_only and not api_key:
        return False
    caption = getattr(message, "caption", None) or ""
    if not sexual_only and not spam_only and contains_profanity_text(caption):
        return True

    file_id = None
    video_payload = False
    tgs_payload = False
    media = getattr(message, "photo", None)
    if media:
        file_id = media[-1].file_id if media else None
    animation = getattr(message, "animation", None)
    if not file_id and animation:
        file_id, video_payload = animation.file_id, True
    # Ordinary Telegram videos and video notes are also scanned when the
    # umbrella media/profanity lock is enabled; both are MP4 payloads.
    video = getattr(message, "video", None)
    if not file_id and video:
        file_id, video_payload = video.file_id, True
    video_note = getattr(message, "video_note", None)
    if not file_id and video_note:
        file_id, video_payload = video_note.file_id, True
    if not file_id:
        sticker = getattr(message, "sticker", None)
        if sticker:
            if getattr(sticker, "is_video", False):
                file_id, video_payload = sticker.file_id, True
            elif getattr(sticker, "is_animated", False):
                file_id, tgs_payload = sticker.file_id, True
            else:
                file_id = sticker.file_id
    if not file_id:
        document = getattr(message, "document", None)
        document_mime = (getattr(document, "mime_type", "") or "").lower() if document else ""
        if document and document_mime in {
            "image/gif", "image/webp", "image/png", "image/jpeg"
        }:
            file_id = document.file_id
        elif document and document_mime == "video/mp4":
            file_id, video_payload = document.file_id, True
    if not file_id:
        return False

    try:
        import io
        import base64
        import time

        scan_started = time.perf_counter()
        download_started = time.perf_counter()
        telegram_file = await bot.get_file(file_id)
        raw = bytes(await telegram_file.download_as_bytearray())
        download_ms = (time.perf_counter() - download_started) * 1000
        if not raw or len(raw) > 8 * 1024 * 1024:
            LOG.info(
                "Media scan skipped type=%s bytes=%s download_ms=%.1f total_ms=%.1f reason=empty_or_over_limit",
                "video" if video_payload else ("tgs" if tgs_payload else "image"),
                len(raw), download_ms, (time.perf_counter() - scan_started) * 1000,
            )
            return False

        # FFmpeg/Pillow decoding and Tesseract OCR are CPU-bound. Run them in
        # worker threads so one animated media scan cannot stall Telegram polling
        # or delay moderation of other incoming messages.
        decode_started = time.perf_counter()
        frame_images = await asyncio.to_thread(_decode_media_frames, raw, video_payload, tgs_payload)
        decode_ms = (time.perf_counter() - decode_started) * 1000
        if not frame_images:
            return False

        ocr_started = time.perf_counter()
        local_text = await asyncio.to_thread(_local_ocr_text, frame_images)
        ocr_ms = (time.perf_counter() - ocr_started) * 1000
        if spam_only:
            # Detect OCR-visible spam on this very message; never wait for a
            # repeat-burst threshold. Visual sexual-content moderation continues
            # below when the moderation API is configured.
            from .spam_detection import text_spam_reason
            if text_spam_reason(local_text):
                LOG.info(
                    "Media spam scan type=%s bytes=%s frames=%s download_ms=%.1f decode_ms=%.1f ocr_ms=%.1f total_ms=%.1f decision=ocr_spam",
                    "tgs" if tgs_payload else ("video" if video_payload else "image"),
                    len(raw), len(frame_images), download_ms, decode_ms, ocr_ms,
                    (time.perf_counter() - scan_started) * 1000,
                )
                return True
            # Without the provider, retain fail-open behavior after local OCR.
            if not api_key:
                return False

        if not sexual_only and not spam_only and contains_profanity_text(local_text):
            LOG.info(
                "Media scan timing type=%s bytes=%s frames=%s download_ms=%.1f decode_ms=%.1f ocr_ms=%.1f moderation_ms=0.0 total_ms=%.1f decision=ocr",
                "tgs" if tgs_payload else ("video" if video_payload else "image"),
                len(raw), len(frame_images), download_ms, decode_ms, ocr_ms,
                (time.perf_counter() - scan_started) * 1000,
            )
            return True

        # The moderation endpoint accepts image inputs directly. It returns
        # category scores without a separate generative vision call.
        # If no key is configured, preserve the existing offline OCR behavior.
        if not api_key:
            LOG.info(
                "Media scan timing type=%s bytes=%s frames=%s download_ms=%.1f decode_ms=%.1f ocr_ms=%.1f moderation_ms=0.0 total_ms=%.1f provider=disabled",
                "tgs" if tgs_payload else ("video" if video_payload else "image"),
                len(raw), len(frame_images), download_ms, decode_ms, ocr_ms,
                (time.perf_counter() - scan_started) * 1000,
            )
            return False
        image_inputs = []
        for frame in frame_images:
            buffer = io.BytesIO()
            frame.save(buffer, format="JPEG", quality=78, optimize=True)
            encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
            image_inputs.append({
                "type": "image_url",
                "image_url": {"url": "data:image/jpeg;base64," + encoded},
            })
        client = _get_client(api_key)
        moderation_started = time.perf_counter()
        moderation_response = await client.moderations.create(
            model="omni-moderation-latest",
            input=image_inputs,
        )
        moderation_ms = (time.perf_counter() - moderation_started) * 1000
        results = getattr(moderation_response, "results", None) or []
        threshold = float(os.getenv("PULSE_IMAGE_SEXUAL_THRESHOLD", "0.80"))
        flagged = any(_image_moderation_flagged(item, threshold) for item in results)
        LOG.info(
            "Media scan timing type=%s bytes=%s frames=%s download_ms=%.1f decode_ms=%.1f ocr_ms=%.1f moderation_ms=%.1f total_ms=%.1f flagged=%s threshold=%.2f",
            "tgs" if tgs_payload else ("video" if video_payload else "image"),
            len(raw), len(frame_images), download_ms, decode_ms, ocr_ms,
            moderation_ms, (time.perf_counter() - scan_started) * 1000,
            flagged, threshold,
        )
        return flagged
    except Exception as exc:
        LOG.warning("Media scan unavailable; keeping media unchanged: %s", exc)
        return False
