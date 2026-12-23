"""Settings from environment variables. No secrets are read here."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping

_TRUE, _FALSE = ("1", "true", "yes"), ("0", "false", "no")


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///udyamloop.db"
    secure_cookies: bool = False  # set to 1 when served over HTTPS


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    secure = env.get("UDYAMLOOP_SECURE_COOKIES", "0").strip().lower()
    if secure not in _TRUE + _FALSE:
        raise ValueError(f"UDYAMLOOP_SECURE_COOKIES must be 1 or 0, got {secure!r}")
    return Settings(
        database_url=env.get("DATABASE_URL", Settings.database_url),
        secure_cookies=secure in _TRUE,
    )
