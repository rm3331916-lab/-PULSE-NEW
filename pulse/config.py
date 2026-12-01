"""Environment-backed application settings."""

from dataclasses import dataclass
import os


@dataclass(frozen=True, slots=True)
class Settings:
    bot_token: str
    port: int = 8080
    owner_id: int | None = None

    @classmethod
    def from_env(cls) -> "Settings":
        token = os.getenv("BOT_TOKEN", "").strip()
        if not token:
            raise RuntimeError("BOT_TOKEN environment variable is required")
        raw_owner = os.getenv("OWNER_ID", "").strip()
        return cls(
            bot_token=token,
            port=int(os.getenv("PORT", "8080")),
            owner_id=int(raw_owner) if raw_owner else None,
        )
