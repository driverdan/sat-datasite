"""Shared fixtures: a fake SatDump output tree that follows the real layout."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import pytest
from PIL import Image

from sat_datasite.config import Settings

# All fixture files get this mtime (well in the past, so they are settled).
OLD_MTIME = 1_765_000_000  # 2025-12-06
NOW = OLD_MTIME + 86400


@pytest.fixture(autouse=True)
def _clean_satds_env(monkeypatch):
    for key in list(os.environ):
        if key.startswith("SATDS_"):
            monkeypatch.delenv(key)


def write_png(path: Path, size=(64, 64), mode="L", mtime: float = OLD_MTIME, color=None) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    if color is None:
        color = {"L": 128, "RGB": (10, 120, 200), "RGBA": (10, 120, 200, 128)}[mode]
    Image.new(mode, size, color).save(path, format="PNG")
    os.utime(path, (mtime, mtime))
    return path


def write_truncated_png(path: Path, mtime: float = OLD_MTIME) -> Path:
    write_png(path, size=(64, 64), mode="RGB")
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])
    os.utime(path, (mtime, mtime))
    return path


def write_image(
    path: Path, fmt: str, mode: str, color, size=(64, 64), mtime: float = OLD_MTIME, **save
) -> Path:
    """Write a small image in ``fmt`` (GIF, JPEG, PNG) and set its mtime."""
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new(mode, size, color)
    if mode == "P":
        im.putpalette([0, 0, 0, 200, 30, 30, 30, 160, 60, 40, 80, 220] + [0] * (256 - 4) * 3)
        im.paste(1, (8, 8, 40, 40))  # second color, so the image is not uniform
    im.save(path, format=fmt, **save)
    os.utime(path, (mtime, mtime))
    return path


def truncate_half(path: Path, mtime: float = OLD_MTIME) -> Path:
    data = path.read_bytes()
    path.write_bytes(data[: len(data) // 2])
    os.utime(path, (mtime, mtime))
    return path


# EMWIN fixture files (design D8 of add-emwin-images), relative to the data root.
EMWIN_NWS = "EMWIN/NWS"
RADALLAK_A = "Z_QABA00KWBC200915_C_KWIN_20261120211529_002138-3-RADALLAK.GIF"
RADALLAK_B = "Z_QABA00KWBC200915_C_KWIN_20261120211529_002141-3-RADALLAK.GIF"
RADALLHI = "Z_QAFA00KWBC200915_C_KWIN_20261120211530_002150-3-RADALLHI.GIF"
RADREFUS_TRUNC = "Z_QATA00KWBC200930_C_KWIN_20261120213031_002200-3-RADREFUS.GIF"
IMGFNT00 = "Z_QPTA98KWNH200000_C_KWIN_20261120001500_001000-4-IMGFNT00.GIF"
IMGFNT06 = "Z_QPTC98KWNH200600_C_KWIN_20261120061500_001100-4-IMGFNT06.GIF"
UNKNOWN_PNG = "Z_QXXX00KWBC201200_C_KWIN_20261120120000_001200-4-ABCDEFUS.PNG"
RADALLAK_LINK = "Z_QABA00KWBC201000_C_KWIN_20261120220000_002300-3-RADALLAK.GIF"
G10FDIUS_JPG = "Z_EIPZ00KWBC201200_C_KWIN_20261120120030_001250-4-G10FDIUS.JPG"
LRIT_PAC24 = "20261120120000-pac24_latestBW.lrit.gif"


@dataclass
class DataTree:
    root: Path
    images: Path
    outside: Path

    @property
    def l2(self) -> Path:
        return self.root / "L2"

    def scan(self, sat: str, sector: str, stamp: str) -> Path:
        return self.images / sat / sector / stamp

    def l2_scan(self, sat: str, sector: str, stamp: str) -> Path:
        return self.l2 / sat / sector / stamp

    @property
    def emwin(self) -> Path:
        return self.root / "EMWIN"


def build_tree(base: Path) -> DataTree:
    """Build the reference fixture tree.

    GOES-19/Full Disk:
      2026-12-11_10-00-20: band 13 (L), False Color (RGBA), product.cbor
      2026-12-11_10-10-20: band 2, band 7 + _1 duplicate, Clean Longwave IR (Transparent) (RGB)
      2026-12-11_10-20-20: band 13 truncated (corrupt)
      2026-12-11_10-30-20: band 14 symlinked to a file outside the data root
      not-a-scan/: junk
    GOES-19/Mesoscale 1/2026-12-11_10-05-25: band 2 (500x500), Day Cloud Convection (RGBA 500x500)
    GOES-18/Full Disk/2026-12-11_09-50-21: band 13
    Unknown/ (empty), loose abc.lrit.gif in IMAGES/

    L2/GOES-19/Full Disk:
      2026-12-11_10-00-20: TPW (same start time as the band 13 scan above), product.cbor,
                           misplaced G19_13 band file (ignored: bands only count under IMAGES/)
      2026-12-11_10-40-20: ACHA and unknown XYZ (an L2-only start time)

    Totals: 13 product files; 12 become ready, 1 (the truncated band 13) errors.

    EMWIN/NWS: RADALLAK collision pair (same KWIN time, seq 002138 and 002141), RADALLHI
               (palette with transparency), RADREFUS truncated, IMGFNT00 and IMGFNT06 (one
               product, ``imgfnt``), unknown ABCDEFUS (RGBA PNG), a RADALLAK symlink that
               escapes the data root, and notes.bin (ignored)
    EMWIN/GOES: G10FDIUS (RGB JPG)
    EMWIN/Text: one bulletin (ignored)
    IMAGES/20261120120000-pac24_latestBW.lrit.gif (LRIT chart; abc.lrit.gif stays ignored)

    EMWIN totals: 10 indexed images (9 emwin, 1 lrit); 9 become ready, 1 (RADREFUS) errors.
    Visible: 6 products in 5 subjects (Radar: radallak, radallhi; Satellite: g10fdius;
    Surface analysis: imgfnt; Marine: lrit-pac24; Other: abcdefus).
    """
    root = base / "data"
    images = root / "IMAGES"
    outside = base / "outside"
    t = DataTree(root, images, outside)

    fd = "GOES-19", "Full Disk"
    s = t.scan(*fd, "2026-12-11_10-00-20")
    write_png(s / "G19_13_20261211T100020Z.png")
    write_png(s / "abi_ABI_False_Color.png", mode="RGBA")
    (s / "product.cbor").write_bytes(b"\xa1cfoo")

    s = t.scan(*fd, "2026-12-11_10-10-20")
    write_png(s / "G19_2_20261211T101020Z.png")
    write_png(s / "G19_7_20261211T101020Z.png")
    write_png(s / "G19_7_20261211T101020Z_1.png", size=(8, 8))
    write_png(s / "abi_Clean_Longwave_IR_(Transparent).png", mode="RGB")

    s = t.scan(*fd, "2026-12-11_10-20-20")
    write_truncated_png(s / "G19_13_20261211T102020Z.png")

    s = t.scan(*fd, "2026-12-11_10-30-20")
    s.mkdir(parents=True)
    secret = write_png(outside / "secret.png")
    (s / "G19_14_20261211T103020Z.png").symlink_to(secret)

    junk = images / "GOES-19" / "Full Disk" / "not-a-scan"
    junk.mkdir(parents=True)
    write_png(junk / "G19_13_20261211T100020Z.png")

    s = t.scan("GOES-19", "Mesoscale 1", "2026-12-11_10-05-25")
    write_png(s / "G19_2_20261211T100525Z.png", size=(500, 500))
    write_png(s / "abi_Day_Cloud_Convection.png", size=(500, 500), mode="RGBA")

    s = t.scan("GOES-18", "Full Disk", "2026-12-11_09-50-21")
    write_png(s / "G18_13_20261211T095021Z.png")

    (images / "Unknown").mkdir()
    (images / "abc.lrit.gif").write_bytes(b"GIF89a")

    s = t.l2_scan(*fd, "2026-12-11_10-00-20")
    write_png(s / "G19_TPW_20261211T100020Z.png")
    write_png(s / "G19_13_20261211T100020Z.png")
    (s / "product.cbor").write_bytes(b"\xa1cfoo")

    s = t.l2_scan(*fd, "2026-12-11_10-40-20")
    write_png(s / "G19_ACHA_20261211T104020Z.png")
    write_png(s / "G19_XYZ_20261211T104020Z.png")

    nws = root / EMWIN_NWS
    write_image(nws / RADALLAK_A, "GIF", "P", 0)
    write_image(nws / RADALLAK_B, "GIF", "P", 2)
    write_image(nws / RADALLHI, "GIF", "P", 0, transparency=0)
    truncate_half(write_image(nws / RADREFUS_TRUNC, "GIF", "P", 3))
    write_image(nws / IMGFNT00, "GIF", "P", 0)
    write_image(nws / IMGFNT06, "GIF", "P", 3)
    write_image(nws / UNKNOWN_PNG, "PNG", "RGBA", (10, 120, 200, 0))
    secret_gif = write_image(outside / "secret.gif", "GIF", "P", 1)
    (nws / RADALLAK_LINK).symlink_to(secret_gif)
    (nws / "notes.bin").write_bytes(b"not an image")
    write_image(t.emwin / "GOES" / G10FDIUS_JPG, "JPEG", "RGB", (40, 80, 160))
    text = t.emwin / "Text"
    text.mkdir(parents=True)
    (text / "A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT").write_text("ZFP")
    write_image(images / LRIT_PAC24, "GIF", "P", 0)
    return t


# Retention tests (change add-retention-prune). build_tree() alone cannot produce an expired
# scan: all its scans fall within one hour on 2026-12-11 and the reference time is capped at
# the newest one (10:30:20). add_old_data() adds entries from 2026-11-01; with RETAIN_NOW as
# the clock and a 30-day period the cutoff is 2026-11-11T10:30:20Z, so those expire while
# build_tree()'s own EMWIN files (2026-11-20) and scans (2026-12-11) stay.
RETAIN_NOW = 1_796_990_400  # 2026-12-11T12:00:00Z
OLD_FD = "IMAGES/GOES-19/Full Disk/2026-11-01_10-00-20"
OLD_FD_EMPTY = "IMAGES/GOES-19/Full Disk/2026-11-02_10-00-20"
OLD_MESO2 = "IMAGES/GOES-19/Mesoscale 2/2026-11-01_10-05-25"
OLD_L2 = "L2/GOES-19/Full Disk/2026-11-01_10-00-20"
METEOSAT = "EMWIN/Meteosat"
MET_OLD_A = "Z_EIDA00KWBC011200_C_KWIN_20261101120000_000100-4-METFDIUS.JPG"
MET_OLD_B = "Z_EIDA00KWBC011800_C_KWIN_20261101180000_000200-4-METFDIUS.JPG"
MET_NEW = "Z_EIDA00KWBC110900_C_KWIN_20261211090000_000300-4-METFDIUS.JPG"
TEXT_OLD = "A_FPUS53KIND011114_C_KWIN_20261101111453_128726-3-ZFPINDIN.txt"
TEXT_NEW = "A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT"
LRIT_OLD = "20261101120000-pac24_latestBW.lrit.gif"


def add_old_data(t: DataTree) -> DataTree:
    """Add entries dated 2026-11-01 to a build_tree() tree, for retention tests.

    Sets every directory's mtime to RETAIN_NOW. Adds 5 product files (4 in IMAGES/: band 13, False Color, a band 14 link that escapes
    the data root, Mesoscale 2 band 2; 1 in L2/: TPW), 3 EMWIN images in a new Meteosat
    folder (2 old, 1 new), 1 old LRIT chart and 1 old text bulletin. build_tree()'s own
    counts are unchanged.
    """
    s = t.root / OLD_FD
    write_png(s / "G19_13_20261101T100020Z.png")
    write_png(s / "abi_ABI_False_Color.png", mode="RGBA")
    write_png(s / "G19_13_20261101T100020Z_1.png", size=(8, 8))
    (s / "product.cbor").write_bytes(b"\xa1cfoo")
    (s / "G19_14_20261101T100020Z.png").symlink_to(write_png(t.outside / "old_secret.png"))
    (t.root / OLD_FD_EMPTY).mkdir()
    write_png(t.root / OLD_MESO2 / "G19_2_20261101T100525Z.png")
    write_png(t.root / OLD_L2 / "G19_TPW_20261101T100020Z.png")
    (t.root / OLD_L2 / "product.cbor").write_bytes(b"\xa1cfoo")
    met = t.root / METEOSAT
    for name in (MET_OLD_A, MET_OLD_B, MET_NEW):
        write_image(met / name, "JPEG", "RGB", (40, 80, 160))
    (t.emwin / "Text" / TEXT_OLD).write_text("ZFP")
    write_image(t.images / LRIT_OLD, "GIF", "P", 0)
    # Directory mtimes would otherwise be the wall clock at test time. Pin them all to the
    # test clock; a test that needs a stale directory sets that one explicitly.
    for dirpath, _dirs, _files in os.walk(t.root):
        os.utime(dirpath, (RETAIN_NOW, RETAIN_NOW))
    return t


# Text bulletin fixtures (change add-emwin-text). Bodies use the broadcast's CR CR LF line
# ends. Every file is dated 2026-12-11 and gets OLD_MTIME, so it is settled at NOW and inside
# any retention period the other fixtures use.
TEXT_DIR = "EMWIN/Text"


def text_name(product_id: str, seq: str, stamp: str = "20261211111453", ext: str = "txt") -> str:
    return f"A_XXUS53KXXX{stamp[6:12]}_C_KWIN_{stamp}_{seq}-3-{product_id}.{ext}"


def bulletin(*lines: str) -> bytes:
    return "".join(line + "\r\r\n" for line in lines).encode()


def write_bulletin(t: DataTree, name: str, body: bytes, mtime: float = OLD_MTIME) -> Path:
    path = t.emwin / "Text" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(body)
    os.utime(path, (mtime, mtime))
    return path


# name constants: (product ID, sequence)
TXT_ZFP = TEXT_NEW  # build_tree()'s own bulletin, rewritten with a real body
TXT_AFD = text_name("AFDINDIN", "500010")
TXT_HWO = text_name("HWOSGFMO", "500020")
TXT_ESF = text_name("ESFSJTTX", "500030")
TXT_SPS = text_name("SPSGSPSC", "500040")
TXT_NSH = text_name("NSHGRBUS", "500050")
TXT_CWF = text_name("CWFTAEFL", "500060")
TXT_WSW = text_name("WSWMFROR", "500070")
TXT_SWODY1 = text_name("SWODY1US", "500080")
TXT_PMD = text_name("PMDSPDMD", "500090")
TXT_MCD = text_name("SWOWKCUS", "500100")
TXT_NPW_A = text_name("NPWINDIN", "500111", stamp="20261211084706")
TXT_NPW_B = text_name("NPWINDIN", "500115", stamp="20261211084706")
TXT_PNS = text_name("PNSINDIN", "500120")
TXT_LSR = text_name("LSRINDIN", "500130")
TXT_BIG = text_name("RERINDIN", "500140")
TXT_LINK = text_name("WSWINDIN", "500150")
TXT_UNWANTED = [
    text_name(p, f"5002{i}0")
    for i, p in enumerate(("NWXCANUS", "OFFN01US", "SPSWXXCN", "SAHOURLY", "PFMINDIN", "FWFPHIPA"))
]
# With regions=IN and national products on:
TXT_READY_IN = {TXT_ZFP, TXT_AFD, TXT_NPW_A, TXT_NPW_B, TXT_PNS, TXT_LSR, TXT_SWODY1, TXT_PMD}
TXT_HIDDEN_IN = {TXT_HWO, TXT_ESF, TXT_SPS, TXT_NSH, TXT_CWF, TXT_WSW, TXT_MCD}
TXT_ERROR = {TXT_BIG, TXT_LINK}
TXT_ROWS = len(TXT_READY_IN | TXT_HIDDEN_IN | TXT_ERROR)  # 17


def add_text_bulletins(t: DataTree) -> DataTree:
    """Add text bulletins to a build_tree() tree. Its image and product counts are unchanged.

    17 wanted names (TXT_ROWS) and 6 that are never indexed (TXT_UNWANTED: a Canadian
    discussion with a US suffix, a NAVTEX forecast, a Canadian statement, a data bulletin,
    two tabular products). Of the wanted ones:

      ZFPINDIN  zone ``INZ047``                  AFDINDIN  no zones, ``...New AVIATION...``
      HWOSGFMO  ``KSZ...-MOZ...`` on one line    ESFSJTTX  zone line over two lines (TX, OK)
      SPSGSPSC  only ``NCZ``                     NSHGRBUS  ``LMZ`` (marine)
      CWFTAEFL  only ``GMZ``                     WSWMFROR  ``ORZ``, headline over two lines
      SWODY1US  national, with a headline        PMDSPDMD  national with a state suffix
      SWOWKCUS  ``LAZ000`` (zoned, US suffix)    NPWINDIN  two at one KWIN time (seq 500111/500115)
      PNSINDIN  ``INZ``, markup in the body      LSRINDIN  no zones, bytes that are not UTF-8
      RERINDIN  larger than 1 MiB (error)        WSWINDIN  symlink out of the data root (error)

    With regions=IN and national on: 8 ready (TXT_READY_IN), 7 hidden (TXT_HIDDEN_IN),
    2 error (TXT_ERROR).
    """
    w = lambda name, *lines: write_bulletin(t, name, bulletin(*lines))  # noqa: E731
    w(
        TXT_ZFP,
        "FPUS53 KIND 111114",
        "ZFPIND",
        "",
        "Zone Forecast Product for Indiana",
        "National Weather Service Indianapolis IN",
        "613 AM EST Fri Dec 11 2026",
        "",
        "INZ047-120400-",
        "Marion-",
        "Including the city of Indianapolis",
        "",
        ".TODAY...Sunny. Highs in the mid 40s.",
        ".TONIGHT...Clear.       Lows  35.",
        "$$",
    )
    w(
        TXT_AFD,
        "FXUS63 KIND 111114",
        "AFDIND",
        "",
        "Area Forecast Discussion",
        "National Weather Service Indianapolis IN",
        "",
        "...New AVIATION...",
        "",
        ".KEY MESSAGES...",
        "- Dry today.",
    )
    w(
        TXT_HWO,
        "FLUS43 KSGF 111114",
        "HWOSGF",
        "",
        "Hazardous Weather Outlook",
        "KSZ073-097-101-MOZ055>058-066>071-121200-",
        "Bourbon-Crawford-Cherokee-Benton-",
        "",
        "No hazardous weather is expected.",
    )
    w(
        TXT_ESF,
        "FGUS74 KSJT 111114",
        "ESFSJT",
        "TXC049-081-083-095-151-235-253-267-281-307-319-327-333-399-",
        "OKC441-451-102100-",
        "",
        "Hydrologic Outlook",
    )
    w(
        TXT_SPS,
        "WWUS82 KGSP 111114",
        "SPSGSP",
        "",
        "Special Weather Statement",
        "NCZ033-048>050-052-053-059-110400-",
        "Avery-Madison-",
        "",
        "...LIGHT SNOWFALL ACCUMULATION TONIGHT...",
    )
    w(
        TXT_NSH,
        "FZUS53 KGRB 111114",
        "NSHGRB",
        "",
        "Nearshore Marine Forecast",
        "LMZ521-522-541>543-121000-",
        ".TODAY...West wind 10 to 15 kts.",
    )
    w(
        TXT_CWF,
        "FZUS52 KTAE 111114",
        "CWFTAE",
        "",
        "Coastal Waters Forecast",
        "GMZ730-750-755-121000-",
        ".TODAY...East winds 10 knots.",
    )
    w(
        TXT_WSW,
        "WWUS46 KMFR 110847",
        "WSWMFR",
        "",
        "URGENT - WINTER WEATHER MESSAGE",
        "ORZ027-028-112100-",
        "/O.EXT.KMFR.WW.Y.0014.000000T0000Z-261211T2100Z/",
        "",
        "...WINTER WEATHER ADVISORY NOW IN EFFECT UNTIL 1 PM PST THIS",
        "AFTERNOON...",
        "",
        "* WHAT...Snow.",
    )
    w(
        TXT_SWODY1,
        "ACUS01 KWNS 111114",
        "SWODY1",
        "SPC AC 111114",
        "",
        "Day 1 Convective Outlook",
        "",
        "...NO SEVERE THUNDERSTORM AREAS FORECAST...",
        "",
        "...SUMMARY...",
        "Severe thunderstorms are not expected.",
    )
    w(TXT_PMD, "FXUS01 KWBC 111114", "PMDSPD", "", "Short Range Forecast Discussion", "Quiet.")
    w(
        TXT_MCD,
        "ACUS11 KWNS 111114",
        "SWOMCD",
        "SPC MCD 130042",
        "LAZ000-130245-",
        "",
        "Mesoscale Discussion 2301",
    )
    for name, zone in ((TXT_NPW_A, "INZ047"), (TXT_NPW_B, "INZ048")):
        w(
            name,
            "WWUS73 KIND 110847",
            "NPWIND",
            "",
            f"{zone}-112100-",
            "",
            f"...WIND ADVISORY IN EFFECT FOR {zone}...",
        )
    w(
        TXT_PNS,
        "NOUS43 KIND 111114",
        "PNSIND",
        "INZ047-120400-",
        "",
        "Public Information Statement",
        "<script>alert(1)</script> & <b>bold</b>",
    )
    write_bulletin(
        t, TXT_LSR, bulletin("NWUS53 KIND 111114", "LSRIND", "") + b"Caf\xe9 damage \xff\r\r\n"
    )
    write_bulletin(t, TXT_BIG, bulletin("SXUS73 KIND 111114", "RERIND") + b"x" * (1024 * 1024 + 10))
    secret = t.outside / "secret.txt"
    secret.parent.mkdir(parents=True, exist_ok=True)
    secret.write_bytes(bulletin("WWUS43 KIND 111114", "INZ047-120400-", "...SECRET..."))
    os.utime(secret, (OLD_MTIME, OLD_MTIME))
    (t.emwin / "Text" / TXT_LINK).symlink_to(secret)
    for name in TXT_UNWANTED:
        w(name, "XXXX00 KXXX 111114", "INZ047-120400-", "...NOT INDEXED...")
    return t


def snapshot(root: Path) -> dict[str, tuple]:
    """Every entry under ``root`` with its type, size and mtime, without following links."""
    out = {}
    for dirpath, dirnames, filenames in os.walk(root):
        for name in dirnames + filenames:
            path = os.path.join(dirpath, name)
            st = os.lstat(path)
            out[os.path.relpath(path, root)] = (st.st_mode, st.st_size, st.st_mtime_ns)
    return out


@pytest.fixture
def tree(tmp_path) -> DataTree:
    return build_tree(tmp_path)


def make_settings(tmp_path: Path, data_dir: Path, **overrides) -> Settings:
    base = dict(
        data_dir=data_dir,
        cache_dir=tmp_path / "cache",
        db_path=tmp_path / "cache" / "index.sqlite3",
        thumb_size=32,
        display_size=128,
        ingest_workers=2,
        delete_guard_fraction=0.5,
    )
    base.update(overrides)
    return Settings(**base)


@pytest.fixture
def settings(tmp_path, tree) -> Settings:
    return make_settings(tmp_path, tree.root)
