"""Application settings, read from ``SATDS_*`` environment variables."""

from __future__ import annotations

import math
import os
import re
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# About a century: anything larger is a mistake, and far larger values overflow date maths.
MAX_RETENTION_DAYS = 36500
TEXT_REGION_RE = re.compile(r"[A-Z]{2}")
TEXT_OFFICE_RE = re.compile(r"[A-Z]{3}")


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
    # Days of SatDump output to keep. Unset: nothing is ever deleted from the data directory.
    retention_days: float | None = None
    # EMWIN text bulletins (change add-emwin-text). Regions are two-letter zone-code
    # prefixes, comma separated: US states and marine areas. National products are separate.
    emwin_text_regions: str | None = None
    emwin_text_national: bool = True
    # One NWS forecast office (three letters, such as MRX) whose products lead their section
    # of the text catalog and are highlighted. Read by web only; never changes visibility.
    emwin_text_local_office: str | None = None

    @field_validator("ingest_workers", "thumb_size", "display_size", "health_stale_passes")
    @classmethod
    def _positive_int(cls, v: int) -> int:
        if v < 1:
            raise ValueError("must be >= 1")
        return v

    @field_validator("retention_days", "emwin_text_local_office", mode="before")
    @classmethod
    def _empty_is_unset(cls, v):
        """``SATDS_RETENTION_DAYS=`` in an env file means off, like leaving it out."""
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("emwin_text_national", mode="before")
    @classmethod
    def _empty_is_default(cls, v):
        """``SATDS_EMWIN_TEXT_NATIONAL=`` in an env file means the default, on."""
        if isinstance(v, str) and not v.strip():
            return True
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

    @property
    def emwin_text_region_entries(self) -> list[str]:
        """The regions setting as written, upper-cased, without spaces or empty entries."""
        raw = self.emwin_text_regions or ""
        return [e.strip().upper() for e in raw.split(",") if e.strip()]

    @property
    def emwin_text_region_set(self) -> frozenset[str]:
        return frozenset(self.emwin_text_region_entries)

    @property
    def emwin_text_enabled(self) -> bool:
        """False only with no region and national products off: ``EMWIN/Text/`` is then left alone."""
        return bool(self.emwin_text_region_set) or self.emwin_text_national

    @property
    def emwin_text_local_office_code(self) -> str | None:
        """The local office as written, upper-cased, with the ``K`` of ``KMRX`` dropped.

        Not checked here: ``validate_settings`` rejects a malformed code for web. Other
        four-letter identifiers are left whole, since they do not map by dropping a letter
        (``TJSJ`` is office ``SJU``).
        """
        code = (self.emwin_text_local_office or "").strip().upper()
        if len(code) == 4 and code.startswith("K") and code.isascii() and code.isalpha():
            code = code[1:]
        return code or None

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
    days = settings.retention_days
    if days is not None:
        # Checked here, not in a pydantic validator, so the message names the setting.
        if not math.isfinite(days) or not 1 <= days <= MAX_RETENTION_DAYS:
            raise ConfigError(
                f"SATDS_RETENTION_DAYS: retention period {days} must be a number of days "
                f"between 1 and {MAX_RETENTION_DAYS}"
            )
        if role == "ingest" and not os.access(data, os.W_OK):
            raise ConfigError(
                f"SATDS_RETENTION_DAYS: retention is enabled but the data directory {data} is "
                "not writable; mount it read-write or unset SATDS_RETENTION_DAYS"
            )
    for entry in settings.emwin_text_region_entries:
        if not TEXT_REGION_RE.fullmatch(entry):
            raise ConfigError(
                f"SATDS_EMWIN_TEXT_REGIONS: {entry!r} is not a region; use two-letter codes "
                "such as IN,OH,LM"
            )
        if entry == "US":
            raise ConfigError(
                "SATDS_EMWIN_TEXT_REGIONS: US is not a region; national products are switched "
                "with SATDS_EMWIN_TEXT_NATIONAL"
            )
    office = settings.emwin_text_local_office_code
    # Web only: ingest never reads this setting, so a typo must not stop it.
    # The raw value must be ASCII too: upper-casing turns the ligature in "ﬁx" into "FIX".
    office_ok = office is None or (
        (settings.emwin_text_local_office or "").isascii() and TEXT_OFFICE_RE.fullmatch(office)
    )
    if role == "web" and not office_ok:
        raise ConfigError(
            f"SATDS_EMWIN_TEXT_LOCAL_OFFICE: {settings.emwin_text_local_office!r} is not an "
            "office; use the three-letter code shown in the Office column of /emwin/text/, "
            "such as MRX"
        )
    if not _writable_dir(settings.cache_dir):
        raise ConfigError(f"SATDS_CACHE_DIR: cache directory {settings.cache_dir} is not writable")
    if not _writable_dir(settings.db_path.parent):
        raise ConfigError(
            f"SATDS_DB_PATH: database directory {settings.db_path.parent} is not writable"
        )
