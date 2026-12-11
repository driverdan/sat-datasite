"""Receiver status: SatDump HTTP API proxy and per-sector data freshness."""

from __future__ import annotations

import asyncio
import logging
import sqlite3
import time
from dataclasses import asdict, dataclass

import httpx

from . import db
from .config import Settings

log = logging.getLogger("sat_datasite.status")

REQUEST_TIMEOUT = 2.0
STATUS_CACHE_SECONDS = 5.0
FRESHNESS_CACHE_SECONDS = 30.0


@dataclass(frozen=True)
class ReceiverStatus:
    available: bool
    locked: bool = False
    deframer_state: str | None = None
    viterbi_state: str | None = None
    snr_db: float | None = None
    peak_snr_db: float | None = None
    viterbi_ber: float | None = None
    freq_offset_hz: float | None = None

    def to_dict(self) -> dict:
        return asdict(self)


UNAVAILABLE = ReceiverStatus(available=False)


def parse_status(data: object) -> ReceiverStatus:
    """Map SatDump's ``/api`` JSON to a stable shape; anything malformed means unavailable."""
    if not isinstance(data, dict):
        return UNAVAILABLE
    dec = data.get("ccsds_conv_concat_decoder")
    psk = data.get("psk_demod")
    if not isinstance(dec, dict) or not isinstance(psk, dict):
        return UNAVAILABLE
    deframer = dec.get("deframer_state")
    viterbi = dec.get("viterbi_state")
    if not isinstance(deframer, str) or not isinstance(viterbi, str):
        return UNAVAILABLE
    try:
        snr = float(psk["snr"])
        peak = float(psk["peak_snr"])
        ber = float(dec["viterbi_ber"])
        freq = float(psk["freq"])
    except (KeyError, TypeError, ValueError):
        return UNAVAILABLE
    return ReceiverStatus(
        available=True,
        locked=deframer == "SYNCED" and viterbi == "SYNCED",
        deframer_state=deframer,
        viterbi_state=viterbi,
        snr_db=snr,
        peak_snr_db=peak,
        viterbi_ber=ber,
        freq_offset_hz=freq,
    )


class StatusClient:
    """Fetches SatDump status with a short timeout and caches it briefly."""

    def __init__(
        self,
        url: str,
        *,
        timeout: float = REQUEST_TIMEOUT,
        cache_seconds: float = STATUS_CACHE_SECONDS,
        clock=time.monotonic,
    ) -> None:
        self.url = url
        self.timeout = timeout
        self.cache_seconds = cache_seconds
        self.clock = clock
        self._cached: ReceiverStatus | None = None
        self._cached_at = float("-inf")
        self._lock = asyncio.Lock()

    async def get(self) -> ReceiverStatus:
        async with self._lock:
            if self._cached is not None and self.clock() - self._cached_at < self.cache_seconds:
                return self._cached
            self._cached = await self._fetch()
            self._cached_at = self.clock()
            return self._cached

    async def _fetch(self) -> ReceiverStatus:
        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                resp = await client.get(self.url)
                resp.raise_for_status()
                return parse_status(resp.json())
        except (httpx.HTTPError, ValueError) as exc:
            log.debug("SatDump status unavailable: %s", exc)
            return UNAVAILABLE


@dataclass(frozen=True)
class Feed:
    satellite: str
    sector: str
    sat_slug: str
    sector_slug: str
    last_received: float | None  # unix seconds
    age_seconds: float | None
    stale: bool
    threshold_minutes: float


@dataclass(frozen=True)
class EmwinFeed:
    last_received: float  # unix seconds
    age_seconds: float
    stale: bool
    threshold_minutes: float


class FreshnessCache:
    """Per satellite/sector time since the last file was received, cached for 30 s."""

    def __init__(self, settings: Settings, *, cache_seconds: float = FRESHNESS_CACHE_SECONDS):
        self.settings = settings
        self.cache_seconds = cache_seconds
        self._rows: list[tuple[str, str, str, str, int]] | None = None
        self._at = float("-inf")
        self._emwin_mtime_ns: int | None = None
        self._emwin_at = float("-inf")

    def invalidate(self) -> None:
        self._rows = None
        self._emwin_at = float("-inf")

    def emwin(self, conn: sqlite3.Connection | None, now: float | None = None) -> EmwinFeed | None:
        """Time since the last EMWIN file arrived (any status; LRIT excluded), or None."""
        now = time.time() if now is None else now
        if conn is None:
            return None
        if time.monotonic() - self._emwin_at >= self.cache_seconds:
            self._emwin_mtime_ns = db.emwin_last_received(conn)
            self._emwin_at = time.monotonic()
        if not self._emwin_mtime_ns:
            return None
        threshold = self.settings.stale_minutes_emwin
        last = self._emwin_mtime_ns / 1e9
        age = now - last
        return EmwinFeed(last, age, age > threshold * 60, threshold)

    def feeds(self, conn: sqlite3.Connection | None, now: float | None = None) -> list[Feed]:
        now = time.time() if now is None else now
        if conn is None:
            return []
        if self._rows is None or time.monotonic() - self._at >= self.cache_seconds:
            lr = db.last_received(conn)
            slugs = {
                (r[0], r[1]): (r[2], r[3])
                for r in conn.execute(
                    "SELECT DISTINCT satellite, sector, sat_slug, sector_slug FROM scans"
                )
            }
            self._rows = sorted(
                (sat, sector, *slugs.get((sat, sector), ("", "")), mtime_ns)
                for (sat, sector), mtime_ns in lr.items()
            )
            self._at = time.monotonic()
        feeds = []
        for sat, sector, sat_slug, sector_slug, mtime_ns in sorted(
            self._rows, key=lambda r: (r[0] != "GOES-19", r[0], r[1])
        ):
            threshold = self.settings.stale_minutes(sat, sector)
            last = mtime_ns / 1e9 if mtime_ns else None
            age = now - last if last is not None else None
            feeds.append(
                Feed(
                    sat,
                    sector,
                    sat_slug,
                    sector_slug,
                    last,
                    age,
                    age is None or age > threshold * 60,
                    threshold,
                )
            )
        return feeds
