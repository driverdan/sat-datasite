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


# SatDump composite presets named only by their bands (raw name after ``abi_`` -> shown name).
# 789 is bands 7, 8, 9 as R, G, B; 7_13_15 is bands 7, 13, 15. Both are equalized per channel.
COMPOSITE_NAMES: dict[str, str] = {
    "789": "Shortwave IR + Water Vapor",
    "7_13_15": "Shortwave + Longwave IR",
}

# Every composite is an ABI one, so this prefix on some SatDump preset names is dropped.
ABI_PREFIX = "ABI "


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
KINDS = ("composite", "derived", "band")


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
        raw = m.group(1)
        name = raw.replace("_", " ").strip()
        # The key comes from the raw SatDump name so renames never move a URL.
        key = slugify(name)
        if not key:
            return None
        return ProductName(
            kind="composite",
            key=key,
            display_name=composite_display_name(raw),
            band=None,
            description="",
        )
    return None


def composite_display_name(raw: str) -> str:
    """Shown name of the composite in ``abi_<raw>.png``.

    Migration 3 in ``db.MIGRATIONS`` applies the same renames to rows indexed before them.
    """
    if raw in COMPOSITE_NAMES:
        return COMPOSITE_NAMES[raw]
    name = raw.replace("_", " ").strip()
    if name.startswith(ABI_PREFIX) and name[len(ABI_PREFIX) :].strip():
        name = name[len(ABI_PREFIX) :].strip()
    return name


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


# ---------------------------------------------------------------- EMWIN and LRIT images
#
# EMWIN: EMWIN/<folder>/Z_<TTAAii><CCCC><DDHHMM>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<prio>-<ID>.<EXT>
#   The WMO DDHHMM field repeats every 12 hours; the KWIN timestamp is the image time.
#   Two files can share an ID and KWIN time and still be different images: only the
#   6-digit sequence number (which wraps at 10^6) tells them apart.
# LRIT:  IMAGES/<YYYYMMDDhhmmss>-<name>.lrit.gif (loose files next to the satellite dirs).

EMWIN_ROOT = "EMWIN"
EMWIN_FILE_RE = re.compile(
    r"^Z_[A-Z0-9]{6}[A-Z]{4}\d{6}_C_KWIN_(\d{14})_(\d{6})-\d-([A-Z0-9]+)\.(GIF|JPG|PNG)$"
)
# Text bulletins: EMWIN/Text/<X>_<...>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<prio>-<ID>.txt or .TXT.
# Most start with A_, a few with Z_. They are never indexed; retention expires them by name.
EMWIN_TEXT_DIR = "Text"
EMWIN_TEXT_RE = re.compile(r"^.+_C_KWIN_(\d{14})_.+\.(?:txt|TXT)$")
LRIT_FILE_RE = re.compile(r"^(\d{14})-([A-Za-z0-9][A-Za-z0-9_]*)\.lrit\.gif$")
EMWIN_IMAGE_ID_RE = re.compile(r"^(\d{8}T\d{6}Z)(?:-(\d{6}))?$")

# Subjects in catalog display order; unknown products go to the last one.
EMWIN_SUBJECTS = (
    "Radar",
    "Satellite",
    "Surface analysis",
    "Marine",
    "Hazards & outlooks",
    "Precipitation forecasts",
    "Other",
)
OTHER_SUBJECT = "Other"

# Raw EMWIN product ID or LRIT chart name -> (URL key, subject, display name).
EMWIN_PRODUCTS: dict[str, tuple[str, str, str]] = {
    # Radar mosaics, every 15 min
    "RADREFUS": ("radrefus", "Radar", "CONUS radar"),
    "RADALLAK": ("radallak", "Radar", "Alaska radar"),
    "RADALLHI": ("radallhi", "Radar", "Hawaii radar"),
    "RADALLPR": ("radallpr", "Radar", "Puerto Rico radar"),
    "RADALLGU": ("radallgu", "Radar", "Guam radar"),
    "RADNTHES": ("radnthes", "Radar", "Northeast radar"),
    "RADSTHES": ("radsthes", "Radar", "Southeast radar"),
    "RADGRTLK": ("radgrtlk", "Radar", "Great Lakes radar"),
    "RADUMSVY": ("radumsvy", "Radar", "Upper Mississippi Valley radar"),
    "RADSMSVY": ("radsmsvy", "Radar", "Southern Mississippi Valley radar"),
    "RADSTHPL": ("radsthpl", "Radar", "Southern Plains radar"),
    "RADRCKNT": ("radrcknt", "Radar", "Northern Rockies radar"),
    "RADRCKST": ("radrckst", "Radar", "Southern Rockies radar"),
    "RADPACNW": ("radpacnw", "Radar", "Pacific Northwest radar"),
    "RADPACSW": ("radpacsw", "Radar", "Pacific Southwest radar"),
    # Satellite imagery
    "G10FDIUS": ("g10fdius", "Satellite", "GOES-West full disk IR"),
    "G10CIRUS": ("g10cirus", "Satellite", "GOES-West western US IR"),
    "G16CIRUS": ("g16cirus", "Satellite", "GOES-East CONUS IR"),
    "G02HURUS": ("g02hurus", "Satellite", "GOES-East tropical Atlantic IR"),
    "IMGSJUPR": ("imgsjupr", "Satellite", "Puerto Rico IR"),
    "GMS008JA": ("gms008ja", "Satellite", "Himawari full disk IR"),
    "INDCIRUS": ("indcirus", "Satellite", "Meteosat Indian Ocean IR"),
    # Surface analysis; the four WPC issue times are one product
    "IMGFNT00": ("imgfnt", "Surface analysis", "WPC North America surface analysis"),
    "IMGFNT06": ("imgfnt", "Surface analysis", "WPC North America surface analysis"),
    "IMGFNT12": ("imgfnt", "Surface analysis", "WPC North America surface analysis"),
    "IMGFNT18": ("imgfnt", "Surface analysis", "WPC North America surface analysis"),
    "CSA001US": ("csa001us", "Surface analysis", "NHC Caribbean surface analysis"),
    "NPSA01US": ("npsa01us", "Surface analysis", "OPC Pacific surface analysis"),
    "USA_latest": ("lrit-usa", "Surface analysis", "Unified surface analysis"),
    "CAR_latest": ("lrit-car", "Surface analysis", "Caribbean surface analysis"),
    "EPAC_latest": ("lrit-epac", "Surface analysis", "Eastern Pacific surface analysis"),
    "GULF_latest": ("lrit-gulf", "Surface analysis", "Gulf surface analysis"),
    "WATL_latest": ("lrit-watl", "Surface analysis", "Southwest North Atlantic surface analysis"),
    # Marine (TAFB charts over LRIT, plus sea ice)
    "atl48_latestBW": ("lrit-atl48", "Marine", "Atlantic 48 h wind and wave forecast"),
    "atl72_latestBW": ("lrit-atl72", "Marine", "Atlantic 72 h wind and wave forecast"),
    "atl48per_latest": ("lrit-atl48per", "Marine", "Atlantic 48 h wave period and direction"),
    "atl72per_latestBW": ("lrit-atl72per", "Marine", "Atlantic 72 h wave period and direction"),
    "atlsea_latestBW": ("lrit-atlsea", "Marine", "Atlantic sea state analysis"),
    "atlsfc24_latestBW": ("lrit-atlsfc24", "Marine", "Atlantic 24 h surface forecast"),
    "atlsfc48_latestBW": ("lrit-atlsfc48", "Marine", "Atlantic 48 h surface forecast"),
    "atlsfc72_latestBW": ("lrit-atlsfc72", "Marine", "Atlantic 72 h surface forecast"),
    "pac24_latestBW": ("lrit-pac24", "Marine", "Eastern Pacific 24 h wind and wave forecast"),
    "pac48_latestBW": ("lrit-pac48", "Marine", "Eastern Pacific 48 h wind and wave forecast"),
    "pac48per_latestBW": (
        "lrit-pac48per", "Marine", "Eastern Pacific 48 h wave period and direction"
    ),
    "pacsfc24_latestBW": ("lrit-pacsfc24", "Marine", "Eastern Pacific 24 h surface forecast"),
    "pacsfc48_latestBW": ("lrit-pacsfc48", "Marine", "Eastern Pacific 48 h surface forecast"),
    "pacsfc72_latestBW": ("lrit-pacsfc72", "Marine", "Eastern Pacific 72 h surface forecast"),
    "NPIC01US": ("npic01us", "Marine", "Alaska sea ice concentration"),
    # Hazards and outlooks
    "IMGWWAUS": ("imgwwaus", "Hazards & outlooks", "Watches, warnings and advisories"),
    "MODDY1US": ("moddy1us", "Hazards & outlooks", "SPC day 1 convective outlook"),
    "MODDY2US": ("moddy2us", "Hazards & outlooks", "SPC day 2 convective outlook"),
    "MOD94SUS": ("mod94sus", "Hazards & outlooks", "WPC day 1 excessive rainfall outlook"),
    "USHZTHRT": ("ushzthrt", "Hazards & outlooks", "WPC 3–7 day hazards outlook"),
    "GPHJ88US": ("gphj88us", "Hazards & outlooks", "Significant river flood outlook"),
    # Precipitation forecasts
    "MODQP1US": ("modqp1us", "Precipitation forecasts", "WPC day 1 QPF"),
    "MODQP2US": ("modqp2us", "Precipitation forecasts", "WPC day 2 QPF"),
    "MOD91EUS": ("mod91eus", "Precipitation forecasts", "WPC 6-hour QPF, first period"),
    "MOD93SUS": ("mod93sus", "Precipitation forecasts", "WPC 6-hour QPF, later period"),
    "MOD96FBW": ("mod96fbw", "Precipitation forecasts", "WPC fronts and weather type forecast"),
}


@dataclass(frozen=True)
class EmwinName:
    source: str  # "emwin" | "lrit"
    product_id: str  # raw EMWIN ID or LRIT chart name
    issued_iso: str  # ISO UTC
    seq: str  # 6 digits for EMWIN, "" for LRIT
    ext: str  # lowercase source extension: gif | jpg | png


def _iso_from_14(digits: str) -> str | None:
    try:
        dt = datetime.strptime(digits, "%Y%m%d%H%M%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None
    return format_iso(dt)


def parse_emwin_file(filename: str) -> EmwinName | None:
    """Identify an EMWIN image file, or None if the name does not match SatDump's form."""
    m = EMWIN_FILE_RE.match(filename)
    if not m:
        return None
    issued = _iso_from_14(m.group(1))
    if issued is None:
        return None
    return EmwinName("emwin", m.group(3), issued, m.group(2), m.group(4).lower())


def iso_from_stamp(digits: str) -> str | None:
    """ISO UTC time of a 14-digit ``YYYYMMDDhhmmss`` stamp, or None if it is not a real time."""
    return _iso_from_14(digits)


def emwin_text_stamp(filename: str) -> str | None:
    """The 14-digit KWIN stamp of an ``EMWIN/Text/`` bulletin name, not validated as a date.

    Cheap enough for the hundreds of thousands of bulletins a listing returns; digits of
    equal length order like the times they spell.
    """
    m = EMWIN_TEXT_RE.match(filename)
    return m.group(1) if m else None


def parse_emwin_text(filename: str) -> str | None:
    """ISO UTC time of an ``EMWIN/Text/`` bulletin, or None if the name carries no valid time."""
    stamp = emwin_text_stamp(filename)
    return _iso_from_14(stamp) if stamp else None


def parse_lrit_file(filename: str) -> EmwinName | None:
    """Identify a loose ``IMAGES/*.lrit.gif`` chart, or None."""
    m = LRIT_FILE_RE.match(filename)
    if not m:
        return None
    issued = _iso_from_14(m.group(1))
    if issued is None:
        return None
    return EmwinName("lrit", m.group(2), issued, "", "gif")


def emwin_product(product_id: str) -> tuple[str, str, str]:
    """(key, subject, display name) for a raw EMWIN ID or LRIT chart name.

    Unknown EMWIN IDs ([A-Z0-9]) get their lowercased ID as key; unknown LRIT names get
    ``lrit-`` plus a slug of the full name (suffix kept, so ``foo_latest`` and
    ``foo_latestBW`` stay apart). Both go to subject Other with the raw ID as name.
    """
    known = EMWIN_PRODUCTS.get(product_id)
    if known:
        return known
    if re.fullmatch(r"[A-Z0-9]+", product_id):
        return product_id.lower(), OTHER_SUBJECT, product_id
    return f"lrit-{slugify(product_id)}", OTHER_SUBJECT, product_id


def emwin_image_id(issued_iso: str, seq: str) -> str:
    """URL ID of an image: ``20261120T211529Z-002141`` (EMWIN) or ``20261114T230000Z`` (LRIT)."""
    ts = ts_slug(issued_iso)
    return f"{ts}-{seq}" if seq else ts


def parse_emwin_image_id(image_id: str) -> tuple[str, str] | None:
    """``(issued_iso, seq)`` from a URL image ID, or None if malformed."""
    m = EMWIN_IMAGE_ID_RE.match(image_id)
    if not m:
        return None
    issued = ts_from_slug(m.group(1))
    if issued is None:
        return None
    return issued, m.group(2) or ""
