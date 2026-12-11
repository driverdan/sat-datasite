"""Application settings, read from ``SATDS_*`` environment variables."""

from __future__ import annotations

import os
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(Exception):
    """Raised when settings are invalid for the requested role."""


class Settings(BaseSettings):
    """All settings. Field names map to ``SATDS_<NAME>`` environment variables."""

    model_config = SettingsConfigDict(env_prefix="SATDS_", extra="ignore")

    data_dir: Path = Path("/data")
    cache_dir: Path = Path("/cache")
    db_path: Path = Path("/cache/index.sqlite3")
    satdump_status_url: str = "http://host.docker.internal:8080/api"
    host: str = "0.0.0.0"
    port: int = 8000
    poll_seconds: float = 15
    settle_seconds: float = 30
    retry_max_seconds: float = 3600
    ingest_workers: int = 4
    thumb_size: int = 400
    display_size: int = 2048
    default_products: str = "abi-false-color,band-13,band-2"
    delete_guard_fraction: float = 0.10
    health_stale_passes: int = 8
    stale_minutes_full_disk: float = 90
    stale_minutes_mesoscale: float = 45
    stale_minutes_goes18_full_disk: float = 240
    stale_minutes_emwin: float = 45

    @field_validator("ingest_workers", "thumb_size", "display_size", "health_stale_passes")
    @classmethod
    def _positive_int(cls, v: int) -> int:
        if v < 1:
            raise ValueError("must be >= 1")
        return v

    @field_validator("delete_guard_fraction")
    @classmethod
    def _fraction(cls, v: float) -> float:
        if not 0 <= v <= 1:
            raise ValueError("must be between 0 and 1")
        return v

    @property
    def derivatives_dir(self) -> Path:
        return self.cache_dir / "derivatives"

    @property
    def default_product_keys(self) -> list[str]:
        return [k.strip() for k in self.default_products.split(",") if k.strip()]

    def stale_minutes(self, satellite: str, sector: str) -> float:
        """Staleness threshold for a satellite/sector pair."""
        if sector.lower().startswith("mesoscale"):
            return self.stale_minutes_mesoscale
        if satellite.upper() == "GOES-18":
            return self.stale_minutes_goes18_full_disk
        return self.stale_minutes_full_disk


@lru_cache
def get_settings() -> Settings:
    return Settings()


def _writable_dir(path: Path) -> bool:
    """True if ``path`` exists (or can be created) and is writable."""
    try:
        path.mkdir(parents=True, exist_ok=True)
    except OSError:
        return False
    return os.access(path, os.W_OK | os.X_OK)


def validate_settings(settings: Settings, role: Literal["web", "ingest"]) -> None:
    """Check settings for the given process role; raise ConfigError naming the bad setting."""
    data = settings.data_dir
    if not data.is_dir():
        raise ConfigError(f"SATDS_DATA_DIR: data directory {data} does not exist")
    if not os.access(data, os.R_OK | os.X_OK):
        raise ConfigError(f"SATDS_DATA_DIR: data directory {data} is not readable")
    if role == "ingest" and not (data / "IMAGES").is_dir():
        raise ConfigError(
            f"SATDS_DATA_DIR: {data} has no IMAGES/ directory; is the SatDump output mounted?"
        )
    if not _writable_dir(settings.cache_dir):
        raise ConfigError(f"SATDS_CACHE_DIR: cache directory {settings.cache_dir} is not writable")
    if not _writable_dir(settings.db_path.parent):
        raise ConfigError(
            f"SATDS_DB_PATH: database directory {settings.db_path.parent} is not writable"
        )
