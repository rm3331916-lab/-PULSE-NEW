"""PULSE Telegram voice-account integration."""
from .account import VoiceAccount
from .bridge import play_game_audio, speak_game_text, stop_game_audio

__all__ = ["VoiceAccount", "play_game_audio", "speak_game_text", "stop_game_audio"]
