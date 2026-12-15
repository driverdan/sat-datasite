"""Application settings, read from ``SATDS_*`` environment variables."""

from __future__ import annotations

import math
import os
import re
from datetime import timedelta
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# About a century: anything larger is a mistake, and far larger values overflow date maths.
MAX_RETENTION_DAYS = 36500
TEXT_REGION_RE = re.compile(r"[A-Z]{2}")
TEXT_OFFICE_RE = re.compile(r"[A-Z]{3}")
# A whole number of hours in ASCII digits. Stricter than int(), which also takes +5, 1_000
# and digits of other scripts.
TEXT_MAX_AGE_RE = re.compile(r"[0-9]+")
DEFAULT_TEXT_MAX_AGE_HOURS = "36"
MIN_TEXT_MAX_AGE_HOURS = 1
# One year: keeps the date subtraction in range.
MAX_TEXT_MAX_AGE_HOURS = 8760


def parse_text_max_age_hours(text: str) -> int:
    """The maximum age setting as whole hours; 0 means the limit is off. ValueError says why not."""
    value = text.strip()
    # Both failures get the whole rule: the form and the range.
    accepted = (
        "write a whole number of hours, such as 36: 0 for no limit, or from "
        f"{MIN_TEXT_MAX_AGE_HOURS} to {MAX_TEXT_MAX_AGE_HOURS}"
    )
    if not TEXT_MAX_AGE_RE.fullmatch(value):
        raise ValueError(f"{text!r} is not a whole number of hours; {accepted}")
    digits = value.lstrip("0") or "0"
    # Checked on the length first: int() refuses a string of several thousand digits.
    if len(digits) > len(str(MAX_TEXT_MAX_AGE_HOURS)) or int(digits) > MAX_TEXT_MAX_AGE_HOURS:
        raise ValueError(f"{digits[:12]} hours is out of range; {accepted}")
    hours = int(digits)
    return hours


class ConfigError(Exception):
    """Raised when settings are invalid for the requested role."""


class Settings(BaseSettings):
    """All settings. Field names map to ``SATDS_<NAME>`` environment variables."""

    model_config = SettingsConfigDict(env_prefix="SATDS_", extra="ignore")

    # SatDump's live output. Only the retention prune may delete from it.
    satdump_dir: Path = Path("/satdump")
    # The app's own permanent data: the index and the derivatives.
    data_dir: Path = Path("/data")
    db_path: Path = Path("/data/index.sqlite3")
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
    # Days of SatDump output to keep. Unset: nothing is ever deleted from the SatDump directory.
    retention_days: float | None = None
    # EMWIN text bulletins (change add-emwin-text). Regions are two-letter zone-code
    # prefixes, comma separated: US states and marine areas. National products are separate.
    emwin_text_regions: str | None = None
    emwin_text_national: bool = True
    # One NWS forecast office (three letters, such as MRX) whose products lead their section
    # of the text catalog and are highlighted. Read by web only; never changes visibility.
    emwin_text_local_office: str | None = None
    # Whole hours after which a text bulletin that states no end time counts as expired; 0
    # is no limit. Read by web only, and kept as text so that a malformed value cannot stop ingest:
    # ``validate_settings`` checks it for the web role.
    emwin_text_max_age_hours: str = DEFAULT_TEXT_MAX_AGE_HOURS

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

    @field_validator("emwin_text_max_age_hours", mode="before")
    @classmethod
    def _empty_is_default_max_age(cls, v):
        """``SATDS_EMWIN_TEXT_MAX_AGE_HOURS=`` in an env file means the default."""
        if isinstance(v, str) and not v.strip():
            return DEFAULT_TEXT_MAX_AGE_HOURS
        return v

    @field_validator("delete_guard_fraction")
    @classmethod
    def _fraction(cls, v: float) -> float:
        if not 0 <= v <= 1:
            raise ValueError("must be between 0 and 1")
        return v

    @property
    def derivatives_dir(self) -> Path:
        return self.data_dir / "derivatives"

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

    @property
    def emwin_text_max_age(self) -> timedelta | None:
        """The maximum age of a text bulletin with no end time; None when the limit is off.

        Never raises: a value ``validate_settings`` would reject for web gives the default,
        so an app built without validation still works.
        """
        try:
            hours = parse_text_max_age_hours(self.emwin_text_max_age_hours)
        except ValueError:
            hours = int(DEFAULT_TEXT_MAX_AGE_HOURS)
        return timedelta(hours=hours) if hours else None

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


def _check_dirs_apart(settings: Settings) -> None:
    """Raise ConfigError if the app's own files would go into SatDump's output.

    ``SATDS_DATA_DIR`` once named the SatDump output, so an old configuration could point the
    app at the live archive. Two container mounts of one host directory have unrelated paths;
    the ``IMAGES/`` test catches those. Creates nothing.
    """
    satdump = settings.satdump_dir.resolve()
    data = settings.data_dir.resolve()
    db_dir = settings.db_path.resolve().parent
    hint = (
        "SATDS_DATA_DIR is the app's own data directory; "
        "set SATDS_SATDUMP_DIR to the SatDump output"
    )
    if (data / "IMAGES").is_dir():
        raise ConfigError(
            f"SATDS_DATA_DIR: {settings.data_dir} holds SatDump output (IMAGES/). {hint}"
        )
    if data.is_relative_to(satdump) or satdump.is_relative_to(data):
        raise ConfigError(
            f"SATDS_DATA_DIR: {settings.data_dir} and the SatDump directory "
            f"{settings.satdump_dir} must be separate, neither inside the other. {hint}"
        )
    if db_dir.is_relative_to(satdump) or (db_dir / "IMAGES").is_dir():
        raise ConfigError(
            f"SATDS_DB_PATH: {settings.db_path} is in the SatDump output; "
            "put the database in the data directory (SATDS_DATA_DIR)"
        )


def validate_settings(settings: Settings, role: Literal["web", "ingest"]) -> None:
    """Check settings for the given process role; raise ConfigError naming the bad setting."""
    _check_dirs_apart(settings)  # first: nothing may be created before it
    satdump = settings.satdump_dir
    if not satdump.is_dir():
        raise ConfigError(f"SATDS_SATDUMP_DIR: SatDump directory {satdump} does not exist")
    if not os.access(satdump, os.R_OK | os.X_OK):
        raise ConfigError(f"SATDS_SATDUMP_DIR: SatDump directory {satdump} is not readable")
    if role == "ingest" and not (satdump / "IMAGES").is_dir():
        raise ConfigError(
            f"SATDS_SATDUMP_DIR: {satdump} has no IMAGES/ directory; is the SatDump output mounted?"
        )
    days = settings.retention_days
    if days is not None:
        # Checked here, not in a pydantic validator, so the message names the setting.
        if not math.isfinite(days) or not 1 <= days <= MAX_RETENTION_DAYS:
            raise ConfigError(
                f"SATDS_RETENTION_DAYS: retention period {days} must be a number of days "
                f"between 1 and {MAX_RETENTION_DAYS}"
            )
        if role == "ingest" and not os.access(satdump, os.W_OK):
            raise ConfigError(
                f"SATDS_RETENTION_DAYS: retention is enabled but the SatDump directory {satdump} is "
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
    if role == "web":
        # Inside the role test: the parse raises, and ingest never reads this setting.
        try:
            parse_text_max_age_hours(settings.emwin_text_max_age_hours)
        except ValueError as exc:
            raise ConfigError(f"SATDS_EMWIN_TEXT_MAX_AGE_HOURS: {exc}") from None
    if not _writable_dir(settings.data_dir):
        raise ConfigError(f"SATDS_DATA_DIR: data directory {settings.data_dir} is not writable")
    if not _writable_dir(settings.db_path.parent):
        raise ConfigError(
            f"SATDS_DB_PATH: database directory {settings.db_path.parent} is not writable"
        )
