"""Parsing of SatDump paths and filenames, plus slug and key rules.

SatDump writes ``IMAGES/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/<file>.png`` for imagery
and ``L2/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/G<NN>_<NAME>_<ts>.png`` for derived
(Level 2) products. Everything the viewer needs comes from those path components.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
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
        start = datetime(*map(int, m.groups()), tzinfo=UTC)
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


# Walk roots under the SatDump directory and the filename parser each one accepts.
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
    return dt.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)


def ts_slug(start_iso: str) -> str:
    """``2026-12-11T14:50:20Z`` -> ``20261211T145020Z`` (URL form)."""
    return parse_iso(start_iso).strftime("%Y%m%dT%H%M%SZ")


def ts_from_slug(slug: str) -> str | None:
    """``20261211T145020Z`` -> ``2026-12-11T14:50:20Z``, or None if malformed."""
    m = TS_SLUG_RE.match(slug)
    if not m:
        return None
    try:
        dt = datetime(*map(int, m.groups()), tzinfo=UTC)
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
# Most start with A_, a few with Z_. Retention expires every one of them by name with this
# loose pattern; the readable ones are indexed through EMWIN_TEXT_FILE_RE further down.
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
        "lrit-pac48per",
        "Marine",
        "Eastern Pacific 48 h wave period and direction",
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
        dt = datetime.strptime(digits, "%Y%m%d%H%M%S").replace(tzinfo=UTC)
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


# ---------------------------------------------------------------- EMWIN text bulletins
#
# EMWIN/Text/<X>_<TTAAii><CCCC><DDHHMM>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<prio>-<PRODUCTID>.txt
# The product ID is always 8 characters: type (3), issuing office (3), suffix (2). The suffix
# is the state of the issuing office or centre, ``US`` for products with no state, or a
# country-like code for foreign bulletins. Change add-emwin-text, design decisions 1 and 2.

EMWIN_TEXT_FILE_RE = re.compile(
    r"^[A-Z]_[A-Z0-9]{6}[A-Z0-9]{4}\d{6}(?:_[A-Z]{3})?_C_KWIN_(\d{14})_(\d{6})-\d-"
    r"([A-Z0-9]{3})([A-Z0-9]{3})([A-Z0-9]{2})\.(?:txt|TXT)$"
)
EMWIN_TEXT_MAX_BYTES = 1024 * 1024
EMWIN_TEXT_HEADLINE_MAX = 200

# Subjects in catalog display order.
EMWIN_TEXT_SUBJECTS = (
    "Watches, warnings & advisories",
    "Forecasts",
    "Marine",
    "Reports & statements",
    "National",
)
_WARN, _FCST, _MARINE, _REPORT, NATIONAL_SUBJECT = EMWIN_TEXT_SUBJECTS

# Product type -> (display name, subject, has a usable ``...HEADLINE...`` line).
# Tabular products (PFM, AFM, SFT, FWF, RFD, SMF, RWR, CLI, CF6) and data are left out on
# purpose. A type that is not here is never indexed.
EMWIN_TEXT_TYPES: dict[str, tuple[str, str, bool]] = {
    "TOR": ("Tornado Warning", _WARN, False),
    "SVR": ("Severe Thunderstorm Warning", _WARN, False),
    "SVS": ("Severe Weather Statement", _WARN, True),
    "FFW": ("Flash Flood Warning", _WARN, False),
    "FFS": ("Flash Flood Statement", _WARN, False),
    "FFA": ("Flood Watch", _WARN, False),
    "FLW": ("Flood Warning", _WARN, False),
    "FLS": ("Flood Statement", _WARN, True),
    "WSW": ("Winter Weather Message", _WARN, True),
    "NPW": ("Non-Precipitation Weather Message", _WARN, True),
    "SPS": ("Special Weather Statement", _WARN, False),
    "CFW": ("Coastal Hazard Message", _WARN, True),
    "RFW": ("Red Flag Warning", _WARN, False),
    "MWW": ("Marine Weather Message", _WARN, True),
    "SMW": ("Special Marine Warning", _WARN, False),
    "MWS": ("Marine Weather Statement", _WARN, False),
    "SQW": ("Snow Squall Warning", _WARN, False),
    "AWW": ("Airport Weather Warning", _WARN, False),
    "LAE": ("Local Area Emergency", _WARN, False),
    "HLS": ("Hurricane Local Statement", _WARN, False),
    "SWO": ("Mesoscale Discussion", _WARN, True),
    "ZFP": ("Zone Forecast", _FCST, False),
    "AFD": ("Area Forecast Discussion", _FCST, False),
    "HWO": ("Hazardous Weather Outlook", _FCST, False),
    "NOW": ("Short Term Forecast", _FCST, False),
    "SFP": ("State Forecast", _FCST, False),
    "AFP": ("Area Forecast", _FCST, False),
    "REC": ("Recreation Forecast", _FCST, False),
    "TVL": ("Travel Forecast", _FCST, False),
    "FWS": ("Spot Forecast", _FCST, False),
    "CWF": ("Coastal Waters Forecast", _MARINE, False),
    "NSH": ("Nearshore Marine Forecast", _MARINE, False),
    "GLF": ("Open Lake Forecast", _MARINE, False),
    "OFF": ("Offshore Waters Forecast", _MARINE, False),
    "SRF": ("Surf Zone Forecast", _MARINE, False),
    "ICE": ("Sea Ice Forecast", _MARINE, False),
    "LSR": ("Local Storm Report", _REPORT, False),
    "PNS": ("Public Information Statement", _REPORT, True),
    "RER": ("Record Event Report", _REPORT, True),
    "DGT": ("Drought Information Statement", _REPORT, False),
    "ESF": ("Hydrologic Outlook", _REPORT, False),
    "RWS": ("Regional Weather Summary", _REPORT, False),
}

# National products: full product ID -> display name. An ID here is national and nothing
# else: it never takes the regional (type and suffix) path, whatever its suffix.
EMWIN_TEXT_NATIONAL: dict[str, str] = {
    "SWODY1US": "Day 1 Convective Outlook",
    "SWODY2US": "Day 2 Convective Outlook",
    "SWODY3US": "Day 3 Convective Outlook",
    "SWOD48US": "Day 4-8 Convective Outlook",
    "FWDDY1US": "Day 1 Fire Weather Outlook",
    "FWDDY2US": "Day 2 Fire Weather Outlook",
    "FWDD38US": "Day 3-8 Fire Weather Outlook",
    "NWXQP2US": "Excessive Rainfall Discussion",
    "NWXPREUS": "Preliminary Extended Forecast Discussion",
    "NWXHSDUS": "Heavy Snow and Icing Discussion",
    "PMDSPDMD": "Short Range Forecast Discussion",
    "PMDEPDMD": "Extended Forecast Discussion",
    "DAYDISUS": "Space Weather Forecast Discussion",
    "DAYTDFUS": "Space Weather 3-Day Forecast",
    "DAYDSFUS": "Daily Space Weather Summary and Forecast",
    "HFFEP1US": "High Seas Forecast, East Pacific 1",
    "HFFEP2US": "High Seas Forecast, East Pacific 2",
    "HFFEPIUS": "High Seas Forecast, Central Pacific",
    "HFFNP1US": "High Seas Forecast, North Pacific",
    "HFFAT1US": "High Seas Forecast, Atlantic 1",
    "HFFAT2US": "High Seas Forecast, Atlantic 2",
}
# National families: every ``<type>???US`` ID. The three middle characters are shown.
EMWIN_TEXT_NATIONAL_FAMILIES: dict[str, str] = {
    "ALT": "Space Weather Alert",
    "TSU": "Tsunami Message",
    "TIB": "Tsunami Information Statement",
}

_STATES = frozenset(
    [
        "AL",
        "AK",
        "AZ",
        "AR",
        "CA",
        "CO",
        "CT",
        "DE",
        "FL",
        "GA",
        "HI",
        "ID",
        "IL",
        "IN",
        "IA",
        "KS",
        "KY",
        "LA",
        "ME",
        "MD",
        "MA",
        "MI",
        "MN",
        "MS",
        "MO",
        "MT",
        "NE",
        "NV",
        "NH",
        "NJ",
        "NM",
        "NY",
        "NC",
        "ND",
        "OH",
        "OK",
        "OR",
        "PA",
        "RI",
        "SC",
        "SD",
        "TN",
        "TX",
        "UT",
        "VT",
        "VA",
        "WA",
        "WV",
        "WI",
        "WY",
        "DC",
        "PR",
        "GU",
        "AS",
        "VI",
        "MP",
    ]
)
# Suffixes a regional bulletin may carry. Anything else is foreign and never indexed.
EMWIN_TEXT_US_SUFFIXES = _STATES | {"US"}
# Zone-code prefixes that make sense as a region: states and territories, plus marine areas
# (and the Micronesian states Guam's office writes for). Only used to warn about a typo.
EMWIN_TEXT_REGION_PREFIXES = _STATES | frozenset(
    [
        "AM",
        "AN",
        "GM",
        "LC",
        "LE",
        "LH",
        "LM",
        "LO",
        "LS",
        "PH",
        "PK",
        "PM",
        "PS",
        "PZ",
        "SL",
        "FM",
        "MH",
        "PW",
    ]
)
# NAVTEX forecasts: a catalogued type with no zone codes and no state, so never showable.
_TEXT_EXCLUDED_RE = re.compile(r"^OFFN\d\dUS$")
_HEADLINE_TYPES = frozenset(t for t, v in EMWIN_TEXT_TYPES.items() if v[2])
# Types the walk's pre-check lets through to the full name parse.
_TEXT_WANTED_TYPES = (
    frozenset(EMWIN_TEXT_TYPES)
    | frozenset(pid[:3] for pid in EMWIN_TEXT_NATIONAL)
    | frozenset(EMWIN_TEXT_NATIONAL_FAMILIES)
)

# Zone (UGC) lines: ``NCZ033-048>050-110400-``. A line starts with a code, may change state
# partway (``KSZ073-097-MOZ055>058-``) and may run over several lines, ending with DDHHMM-.
# Every line of one is unindented, made only of zone characters and ends with ``-``. That
# keeps out the advisory list at the end of a forecast discussion, whose indented lines
# (``     GAZ132>136-149-364.``) would otherwise make the discussion look zoned.
_UGC_START_RE = re.compile(r"^[A-Z]{2}[CZ](?:\d{3}|ALL)[->](?:[A-Z0-9>\-]*-)?$")
_UGC_CONT_RE = re.compile(r"^[A-Z0-9>\-]+-$")
_UGC_END_RE = re.compile(r"(\d{6})-$")
_UGC_CODE_RE = re.compile(r"([A-Z]{2})[CZ](?=\d{3}|ALL)")
# Controls (C0, C1) and the characters that reorder or hide text (bidi marks, overrides).
_CONTROL_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_HEADLINE_MAX_LINES = 8
# A zone line's end time further than this from the bulletin's own time is not believed.
# Real ones are hours to a few days ahead; a nonsense day would otherwise resolve to a
# date weeks back and hide the bulletin at once.
EMWIN_TEXT_END_MAX_DISTANCE = timedelta(days=10)


@dataclass(frozen=True)
class TextName:
    product_id: str  # 8 characters
    type: str
    office: str
    suffix: str
    issued_iso: str  # ISO UTC, from the KWIN timestamp
    seq: str  # 6 digits


@dataclass(frozen=True)
class TextProduct:
    key: str  # URL key: the product ID in lower case
    name: str  # display name
    subject: str
    office: str
    type: str
    national: bool


def parse_emwin_text_file(filename: str) -> TextName | None:
    """Parse a bulletin name of any type, or None if it does not match SatDump's form."""
    m = EMWIN_TEXT_FILE_RE.match(filename)
    if not m:
        return None
    issued = _iso_from_14(m.group(1))
    if issued is None:
        return None
    type_, office, suffix = m.group(3), m.group(4), m.group(5)
    return TextName(type_ + office + suffix, type_, office, suffix, issued, m.group(2))


def emwin_text_is_national(product_id: str) -> bool:
    return product_id in EMWIN_TEXT_NATIONAL or (
        product_id[:3] in EMWIN_TEXT_NATIONAL_FAMILIES and product_id[6:] == "US"
    )


def emwin_text_product(product_id: str) -> TextProduct | None:
    """Catalog entry of a product ID, or None when its bulletins are not indexed.

    Never depends on settings: a national product is wanted while national products are
    switched off (and stored hidden), so the delete guard never sees it as missing.
    """
    if len(product_id) != 8:
        return None
    type_, office, suffix = product_id[:3], product_id[3:6], product_id[6:]
    key = product_id.lower()
    name = EMWIN_TEXT_NATIONAL.get(product_id)
    if name is not None:
        return TextProduct(key, name, NATIONAL_SUBJECT, office, type_, True)
    if emwin_text_is_national(product_id):
        family = EMWIN_TEXT_NATIONAL_FAMILIES[type_]
        return TextProduct(key, f"{family} ({office})", NATIONAL_SUBJECT, office, type_, True)
    entry = EMWIN_TEXT_TYPES.get(type_)
    if entry is None or suffix not in EMWIN_TEXT_US_SUFFIXES:
        return None
    if _TEXT_EXCLUDED_RE.match(product_id):
        return None
    return TextProduct(key, f"{entry[0]} ({office})", entry[1], office, type_, False)


def emwin_text_wanted(filename: str) -> TextName | None:
    """The parsed name of a bulletin that is indexed, or None for every other file.

    Called for every name in ``EMWIN/Text/`` on every pass, so the type is checked with a
    slice and a set lookup before the regular expression runs.
    """
    if filename[filename.rfind("-") + 1 :][:3] not in _TEXT_WANTED_TYPES:
        return None
    name = parse_emwin_text_file(filename)
    if name is None or emwin_text_product(name.product_id) is None:
        return None
    return name


def emwin_text_census_type(filename: str) -> str | None:
    """Type of a bulletin name with a US suffix, without a full parse (for the startup log)."""
    i = filename.rfind("-")
    pid = filename[i + 1 : i + 9]
    if i < 0 or len(pid) != 8 or filename[i + 9 : i + 10] != "." or not pid.isalnum():
        return None
    return pid[:3] if pid[6:] in EMWIN_TEXT_US_SUFFIXES else None


def decode_emwin_text(raw: bytes) -> str:
    """Bulletin bytes as text: UTF-8 (Latin-1 if that fails), ``\\n`` line ends, no controls."""
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode("latin-1")
    text = text.replace("\r\r\n", "\n").replace("\r\n", "\n").replace("\r", "")
    return _CONTROL_RE.sub("", text)


def _scan_zone_lines(body: str) -> tuple[set[str], list[str]]:
    """Zone-code prefixes and end times (``DDHHMM``) found in the zone lines of a decoded body.

    Codes in running text do not count: only an unindented line of zone characters that
    starts with a code, and the lines that continue it up to the one ending in the six-digit
    end time. One scan serves the region filter and the end time, so the two cannot disagree
    about what a zone line is.
    """
    prefixes: set[str] = set()
    ends: list[str] = []
    in_zone_line = False
    for raw_line in body.split("\n"):
        line = raw_line.rstrip()
        if _UGC_START_RE.match(line) or (in_zone_line and _UGC_CONT_RE.match(line)):
            prefixes.update(_UGC_CODE_RE.findall(line))
            end = _UGC_END_RE.search(line)
            # Seven or more digits are not a DDHHMM: the line still ends, with no time.
            if end and not line[: end.start(1)][-1:].isdigit():
                ends.append(end.group(1))
            in_zone_line = end is None
        else:
            in_zone_line = False
    return prefixes, ends


def emwin_text_prefixes(body: str) -> tuple[str, ...]:
    """Sorted zone-code prefixes (``("KS", "MO")``) found in the zone lines of a decoded body."""
    return tuple(sorted(_scan_zone_lines(body)[0]))


def _resolve_end_time(ddhhmm: str, issued: datetime) -> datetime | None:
    """The date and time a zone line's ``DDHHMM`` means for a bulletin issued at ``issued``.

    The day has no month: it is the one nearest to the issue time, in that month or a
    neighbour. None for a time that is not a real day, hour and minute, or whose nearest
    date is further than ``EMWIN_TEXT_END_MAX_DISTANCE`` from the issue time.
    """
    day, hour, minute = int(ddhhmm[:2]), int(ddhhmm[2:4]), int(ddhhmm[4:])
    candidates = []
    for offset in (-1, 0, 1):
        months = issued.year * 12 + issued.month - 1 + offset
        try:
            candidates.append(
                datetime(months // 12, months % 12 + 1, day, hour, minute, tzinfo=UTC)
            )
        except ValueError:
            continue  # hour 25, or a day this month lacks
    if not candidates:
        return None
    nearest = min(candidates, key=lambda c: abs(c - issued))
    return nearest if abs(nearest - issued) <= EMWIN_TEXT_END_MAX_DISTANCE else None


def emwin_text_expires(body: str, issued_iso: str) -> str | None:
    """A bulletin's end time (ISO UTC): the latest usable time of its zone lines, or None.

    A bad time counts as no time, so a bulletin with nothing usable is one without an end
    time and stays shown (spec: Bulletin end time).
    """
    issued = parse_iso(issued_iso)
    ends = [e for e in (_resolve_end_time(d, issued) for d in _scan_zone_lines(body)[1]) if e]
    return format_iso(max(ends)) if ends else None


def emwin_text_headline(type_: str, body: str) -> str | None:
    """The bulletin's ``...HEADLINE...`` for types whose headline is usable, else None.

    The first line or run of lines that starts and ends with ``...``, joined into one line
    without the dots and cut to ``EMWIN_TEXT_HEADLINE_MAX`` characters. A run of one word is
    a section label, not a headline, and is passed over.
    """
    if type_ not in _HEADLINE_TYPES:
        return None
    lines = [ln.strip() for ln in body.split("\n")]
    for i, first in enumerate(lines):
        if not first.startswith("...") or len(first) <= 3:
            continue
        run: list[str] = []
        for line in lines[i : i + _HEADLINE_MAX_LINES]:
            if not line:
                break
            run.append(line)
            if line.endswith("...") and (len(run) > 1 or len(line) > 6):
                text = " ".join(" ".join(run).strip(". ").split())
                if " " not in text:
                    break  # one word is a section label (``...DISCUSSION...``): keep looking
                return text[:EMWIN_TEXT_HEADLINE_MAX]
    return None


def emwin_text_visible(
    product_id: str, prefixes: tuple[str, ...] | list[str], regions: frozenset[str], national: bool
) -> bool:
    """Whether a read bulletin is shown under the given settings (spec: Region filter)."""
    if emwin_text_is_national(product_id):
        return national and not prefixes
    if emwin_text_product(product_id) is None:
        return False
    if prefixes:
        return any(p in regions for p in prefixes)
    return product_id[6:] in regions


def parse_emwin_text_id(bulletin_id: str) -> tuple[str, str] | None:
    """``(issued_iso, seq)`` from a bulletin's URL ID; the sequence number is required."""
    ident = parse_emwin_image_id(bulletin_id)
    return ident if ident and ident[1] else None


# ---------------------------------------------------------------- DCS gauge messages
# SatDump writes one JSON file per DCS message of a tracked platform, flat in ``DCS/``, as
# ``pH-<YYDDDhhmmss>-A.dcs.json`` (change add-dcs-gauges). Only the suffix is matched: the
# time in the name is never used (the message header has the real one), so a stricter
# pattern could only drop files if SatDump changed the prefix.

DCS_ROOT = "DCS"
DCS_SUFFIX = ".dcs.json"
DCS_MAX_BYTES = 1024 * 1024

DCS_LEVEL = "level"
DCS_COUNTER = "counter"
# SHEF physical-element code of a message's first group -> (fallback name, unit, kind).
# The code decides the unit and the kind; the name shown comes from the platform details
# first (``dcs.parse_message``) and from here only when those name no sensor. The units are
# an assumption: the platform details say "(FT, M)" and "(IN, MM)" without choosing.
DCS_CODES: dict[str, tuple[str, str, str]] = {
    "HG": ("River stage", "ft", DCS_LEVEL),
    "HK": ("Lake level", "ft", DCS_LEVEL),
    "PC": ("Precipitation", "in", DCS_COUNTER),
}


def is_dcs_file(filename: str) -> bool:
    """True for a DCS message file name. The name is matched before any stat."""
    return filename.endswith(DCS_SUFFIX) and len(filename) > len(DCS_SUFFIX)


def dcs_measure(code: str) -> tuple[str, str, str]:
    """``(fallback name, unit, kind)`` of a code; an unknown one is a level with no unit."""
    return DCS_CODES.get(code, (code, "", DCS_LEVEL))
