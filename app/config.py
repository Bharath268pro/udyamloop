"""Settings from environment variables. No secrets are read here yet."""

from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True)
class Settings:
    database_url: str = "sqlite:///udyamloop.db"
    seed_sample: bool = True  # start with the invented sample stall when the database is empty


def load_settings(env: Mapping[str, str] = os.environ) -> Settings:
    seed = env.get("UDYAMLOOP_SEED_SAMPLE", "1").strip().lower()
    if seed not in ("0", "1", "true", "false", "yes", "no"):
        raise ValueError(f"UDYAMLOOP_SEED_SAMPLE must be 1 or 0, got {seed!r}")
    return Settings(
        database_url=env.get("DATABASE_URL", Settings.database_url),
        seed_sample=seed in ("1", "true", "yes"),
    )
