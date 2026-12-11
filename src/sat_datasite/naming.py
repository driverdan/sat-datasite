"""Parsing of SatDump paths and filenames, plus slug and key rules.

SatDump writes ``IMAGES/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/<file>.png`` for imagery
and ``L2/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/G<NN>_<NAME>_<ts>.png`` for derived
(Level 2) products. Everything the viewer needs comes from those path components.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

SATELLITE_RE = re.compile(r"^GOES-\d+$")
SECTOR_RE = re.compile(r"^[A-Za-z][A-Za-z0-9 ]*$")
SCAN_DIR_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})_(\d{2})-(\d{2})-(\d{2})$")
# Duplicates such as G19_7_20261210T170020Z_1.png deliberately do not match.
BAND_FILE_RE = re.compile(r"^G\d{2}_(\d{1,2})_\d{8}T\d{6}Z\.png$")
COMPOSITE_FILE_RE = re.compile(r"^abi_(.+)\.png$")
# L2 products are letters only, so they can never be confused with a band number.
L2_FILE_RE = re.compile(r"^G\d{2}_([A-Z]+)_\d{8}T\d{6}Z\.png$")
TS_SLUG_RE = re.compile(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})Z$")

ABI_BANDS: dict[int, str] = {
    1: "Blue (0.47 µm)",
    2: "Red (0.64 µm)",
    3: "Veggie (0.86 µm)",
    4: "Cirrus (1.37 µm)",
    5: "Snow/Ice (1.6 µm)",
    6: "Cloud Particle Size (2.2 µm)",
    7: "Shortwave Window (3.9 µm)",
    8: "Upper-Level Water Vapor (6.2 µm)",
    9: "Mid-Level Water Vapor (6.9 µm)",
    10: "Lower-Level Water Vapor (7.3 µm)",
    11: "Cloud-Top Phase (8.4 µm)",
    12: "Ozone (9.6 µm)",
    13: "Clean IR Longwave (10.3 µm)",
    14: "IR Longwave (11.2 µm)",
    15: "Dirty IR Longwave (12.3 µm)",
    16: "CO2 Longwave (13.3 µm)",
}


# SatDump L2 product code -> (description, LUT file under web/static/lut/).
DERIVED_PRODUCTS: dict[str, tuple[str, str]] = {
    "ACHA": ("Cloud Top Height", "acha.png"),
    "ACHT": ("Cloud Top Temperature", "acht.png"),
    "DSI": ("Derived Stability Index (CAPE)", "dsi-cape.png"),
    "TPW": ("Total Precipitable Water", "tpw.png"),
    "LST": ("Land Surface Temperature", "lst.png"),
    "SST": ("Sea Surface Temperature", "sst.png"),
    "RRQPE": ("Rainfall Rate", "rrqpe.png"),
}

LUT_DIR = Path(__file__).parent / "web" / "static" / "lut"

# Product kinds in display order.
KINDS = ("band", "composite", "derived")


def slugify(text: str) -> str:
    """Lowercase URL-safe slug: runs of non-alphanumerics become single hyphens."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


@dataclass(frozen=True)
class ScanDir:
    satellite: str
    sector: str
    start: datetime  # timezone-aware UTC

    @property
    def start_iso(self) -> str:
        return format_iso(self.start)

    @property
    def sat_slug(self) -> str:
        return slugify(self.satellite)

    @property
    def sector_slug(self) -> str:
        return slugify(self.sector)


@dataclass(frozen=True)
class ProductName:
    kind: str  # "band" | "composite" | "derived"
    key: str
    display_name: str
    band: int | None
    description: str


def is_satellite_dir(name: str) -> bool:
    return bool(SATELLITE_RE.match(name))


def is_sector_dir(name: str) -> bool:
    return bool(SECTOR_RE.match(name))


def parse_scan_dir(satellite: str, sector: str, name: str) -> ScanDir | None:
    """Parse one scan directory's path components, or None if it does not match the layout."""
    if not (is_satellite_dir(satellite) and is_sector_dir(sector)):
        return None
    m = SCAN_DIR_RE.match(name)
    if not m:
        return None
    try:
        start = datetime(*map(int, m.groups()), tzinfo=timezone.utc)
    except ValueError:
        return None
    return ScanDir(satellite, sector, start)


def parse_image_file(filename: str) -> ProductName | None:
    """Identify an ``IMAGES/`` product from its filename, or None if the file is not a product."""
    m = BAND_FILE_RE.match(filename)
    if m:
        band = int(m.group(1))
        return ProductName(
            kind="band",
            key=f"band-{band}",
            display_name=f"Band {band}",
            band=band,
            description=ABI_BANDS.get(band, ""),
        )
    m = COMPOSITE_FILE_RE.match(filename)
    if m:
        name = m.group(1).replace("_", " ").strip()
        key = slugify(name)
        if not key:
            return None
        return ProductName(kind="composite", key=key, display_name=name, band=None, description="")
    return None


def parse_l2_file(filename: str) -> ProductName | None:
    """Identify an ``L2/`` (derived) product from its filename, or None if it is not one."""
    m = L2_FILE_RE.match(filename)
    if not m:
        return None
    code = m.group(1)
    description = DERIVED_PRODUCTS.get(code, ("", ""))[0]
    return ProductName(
        kind="derived", key=code.lower(), display_name=code, band=None, description=description
    )


# Walk roots under the data directory and the filename parser each one accepts.
ROOT_PARSERS = {"IMAGES": parse_image_file, "L2": parse_l2_file}


def lut_file(key: str) -> str | None:
    """LUT filename (under ``LUT_DIR`` and ``/static/lut/``) for a derived product key, if known."""
    entry = DERIVED_PRODUCTS.get(key.upper())
    return entry[1] if entry else None


def lut_path(key: str) -> Path | None:
    """Absolute path of the LUT for a derived product key, or None if it has none."""
    name = lut_file(key)
    return LUT_DIR / name if name else None


def format_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def ts_slug(start_iso: str) -> str:
    """``2026-12-11T14:50:20Z`` -> ``20261211T145020Z`` (URL form)."""
    return parse_iso(start_iso).strftime("%Y%m%dT%H%M%SZ")


def ts_from_slug(slug: str) -> str | None:
    """``20261211T145020Z`` -> ``2026-12-11T14:50:20Z``, or None if malformed."""
    m = TS_SLUG_RE.match(slug)
    if not m:
        return None
    try:
        dt = datetime(*map(int, m.groups()), tzinfo=timezone.utc)
    except ValueError:
        return None
    return format_iso(dt)
