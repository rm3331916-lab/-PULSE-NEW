"""Fast, local, layered spam signals for Telegram group messages.

No network calls and no heavyweight ML dependency are used in the hot path.
The caller decides the action; this module only returns conservative signals.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Optional

# Strong phrases are deliberately specific to reduce false positives.
_STRONG_PATTERNS = tuple(re.compile(p, re.I) for p in (
    r"\b(?:double|triple)\s+(?:your\s+)?(?:money|income|profit)\b",
    r"\b(?:guaranteed\s+)?(?:crypto|bitcoin)\s+(?:profit|investment|signals?)\b",
    r"\b(?:claim|รับ)\s+(?:your\s+)?(?:free\s+)?(?:prize|reward|airdrop)\b",
    r"\b(?:casino|sportsbook|betting)\s+(?:bonus|offer|link)\b",
    r"\b(?:dm|message)\s+me\s+(?:to\s+)?(?:earn|invest|claim)\b",
    r"(?:درآمد|سود)\s+(?:تضمینی|روزانه)",
    r"(?:سرمایه.?گذاری|واریز)\s+(?:تضمینی|بدون\s+ریسک)",
    r"(?:جایزه|ایردراپ)\s+(?:رایگان|دریافت)",
    r"(?:کسب\s+درآمد|پولدار\s+شدن)\s+(?:سریع|تضمینی)",
))
_PROMO_TERMS = re.compile(
    r"\b(?:airdrop|giveaway|casino|betting|bonus|invest|investment|"
    r"earn\s+money|free\s+money|crypto|wallet|profit|prize)\b|"
    r"(?:ایردراپ|جایزه|درآمد|سود\s+تضمینی|سرمایه.?گذاری|واریز)",
    re.I,
)
_URL_RE = re.compile(r"https?://[^\s<>]+|(?:t\.me|bit\.ly|tinyurl\.com|cutt\.ly)/[^\s<>]+", re.I)
_SHORTENER_RE = re.compile(r"(?:bit\.ly|tinyurl\.com|cutt\.ly|rb\.gy|is\.gd|t\.co)/", re.I)


def normalize_for_detection(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "")
    value = value.replace("ي", "ی").replace("ك", "ک")
    value = re.sub(r"[\u200b-\u200f\ufeff]", "", value)
    return re.sub(r"\s+", " ", value).strip().casefold()


def text_spam_reason(value: str) -> Optional[str]:
    """Return a conservative reason label, or None for ordinary text."""
    text = normalize_for_detection(value)
    if not text:
        return None
    if any(pattern.search(text) for pattern in _STRONG_PATTERNS):
        return "spam_phrase"

    urls = _URL_RE.findall(text)
    promo = bool(_PROMO_TERMS.search(text))
    # A shortened link plus a solicitation is a stronger signal than either alone.
    if urls and promo and (_SHORTENER_RE.search(text) or len(urls) >= 2):
        return "spam_link_offer"
    # Repeated promotional language with a link is also suspicious.
    if urls and promo and len(text) < 500:
        return "spam_link_offer"
    return None


def media_signature(message) -> Optional[str]:
    """Stable Telegram unique media identifier; never downloads media."""
    # Repeated GIFs/animations are common normal group content. Do not classify
    # them as repeated-media spam merely because the same animation was shared.
    # GIF profanity is handled separately by the optional sampled-frame OCR.
    for field in ("sticker", "video", "document", "audio", "voice", "video_note"):
        item = getattr(message, field, None)
        if field == "document" and (getattr(item, "mime_type", "") or "").lower() == "image/gif":
            continue
        unique = getattr(item, "file_unique_id", None) if item else None
        if unique:
            return f"{field}:{unique}"
    photos = getattr(message, "photo", None)
    if photos:
        unique = getattr(photos[-1], "file_unique_id", None)
        if unique:
            return f"photo:{unique}"
    return None
