"""Environment-backed settings for the independent group manager bot."""

from dataclasses import dataclass
import os


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    port: int = 8080

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.getenv("BOT_TOKEN", "").strip()
        if not token:
            raise RuntimeError("BOT_TOKEN environment variable is required")
        return cls(bot_token=token, port=int(os.getenv("PORT", "8080")))
