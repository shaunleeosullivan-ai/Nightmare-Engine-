"""Runtime configuration, read from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass, field


@dataclass(frozen=True)
class Settings:
    env: str = "development"
    db_path: str = "nebraska.db"
    api_keys: tuple[str, ...] = field(default_factory=tuple)
    ai_provider: str = "auto"  # auto | claude | offline
    model: str = "claude-opus-5-5"
    effort: str = "high"
    cors_origins: tuple[str, ...] = ("*",)

    @property
    def auth_enabled(self) -> bool:
        return bool(self.api_keys) or self.env == "production"


def load_settings() -> Settings:
    def csv(name: str, default: str = "") -> tuple[str, ...]:
        return tuple(v.strip() for v in os.getenv(name, default).split(",") if v.strip())

    return Settings(
        env=os.getenv("NEBRASKA_ENV", "development"),
        db_path=os.getenv("NEBRASKA_DB", "nebraska.db"),
        api_keys=csv("NEBRASKA_API_KEYS"),
        ai_provider=os.getenv("NEBRASKA_AI_PROVIDER", "auto"),
        model=os.getenv("NEBRASKA_MODEL", "claude-opus-5-5"),
        effort=os.getenv("NEBRASKA_EFFORT", "high"),
        cors_origins=csv("NEBRASKA_CORS_ORIGINS", "*"),
    )
