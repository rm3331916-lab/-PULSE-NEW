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
        # PULSE-GUARD uses its own explicit variable name. Keep BOT_TOKEN as
        # a compatibility fallback so existing deployments can migrate safely.
        token = (
            os.getenv("PULSE_GUARD_TOKEN", "").strip()
            or os.getenv("BOT_TOKEN", "").strip()
        )
        if not token:
            raise RuntimeError(
                "PULSE_GUARD_TOKEN environment variable is required "
                "(BOT_TOKEN is accepted as a compatibility fallback)"
            )
        raw_owner = os.getenv("OWNER_ID", "").strip()
        return cls(
            bot_token=token,
            port=int(os.getenv("PORT", "8080")),
            owner_id=int(raw_owner) if raw_owner else None,
        )
