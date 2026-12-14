from datetime import UTC, datetime

import pytest

from sat_datasite import naming
from sat_datasite.naming import (
    DERIVED_PRODUCTS,
    EMWIN_PRODUCTS,
    EMWIN_SUBJECTS,
    emwin_image_id,
    emwin_product,
    lut_path,
    parse_emwin_file,
    parse_emwin_image_id,
    parse_image_file,
    parse_l2_file,
    parse_lrit_file,
    parse_scan_dir,
    slugify,
    ts_from_slug,
    ts_slug,
)


def test_full_disk_scan_dir():
    scan = parse_scan_dir("GOES-19", "Full Disk", "2026-12-11_14-50-20")
    assert scan.satellite == "GOES-19"
    assert scan.sector == "Full Disk"
    assert scan.start == datetime(2026, 12, 11, 14, 50, 20, tzinfo=UTC)
    assert scan.start_iso == "2026-12-11T14:50:20Z"
    assert (scan.sat_slug, scan.sector_slug) == ("goes-19", "full-disk")


def test_non_conforming_dirs_ignored():
    assert parse_scan_dir("GOES-19", "Full Disk", "not-a-scan") is None
    assert parse_scan_dir("Unknown", "Full Disk", "2026-12-11_14-50-20") is None
    assert parse_scan_dir("GOES-19", "Full Disk", "2026-13-11_14-50-20") is None
    assert parse_scan_dir("GOES-19", "../etc", "2026-12-11_14-50-20") is None


def test_raw_band():
    p = parse_image_file("G19_13_20261211T145020Z.png")
    assert (p.kind, p.band, p.key, p.display_name) == ("band", 13, "band-13", "Band 13")
    assert "10.3" in p.description


def test_composite():
    p = parse_image_file("abi_ABI_False_Color.png")
    assert (p.kind, p.display_name, p.key, p.band) == (
        "composite",
        "False Color",
        "abi-false-color",
        None,
    )
    s = parse_image_file("abi_ABI_Split_Window_Difference.png")
    assert (s.display_name, s.key) == ("Split Window Difference", "abi-split-window-difference")
    assert parse_image_file("abi_ABI.png").display_name == "ABI"
    t = parse_image_file("abi_Clean_Longwave_IR_(Transparent).png")
    assert t.display_name == "Clean Longwave IR (Transparent)"
    assert t.key == "clean-longwave-ir-transparent"


def test_numeric_composites_named():
    for filename, expected in [
        ("abi_789.png", ("composite", "Shortwave IR + Water Vapor", "789", "")),
        ("abi_7_13_15.png", ("composite", "Shortwave + Longwave IR", "7-13-15", "")),
    ]:
        p = parse_image_file(filename)
        assert (p.kind, p.display_name, p.key, p.description) == expected


def test_ignored_files():
    assert parse_image_file("product.cbor") is None
    assert parse_image_file("G19_7_20261210T170020Z_1.png") is None
    assert parse_image_file("abc.lrit.gif") is None


def test_slugs_and_timestamps():
    assert slugify("Mesoscale 1") == "mesoscale-1"
    assert ts_slug("2026-12-11T14:50:20Z") == "20261211T145020Z"
    assert ts_from_slug("20261211T145020Z") == "2026-12-11T14:50:20Z"
    assert ts_from_slug("20261311T145020Z") is None
    assert ts_from_slug("../x") is None


def test_derived_product():
    p = parse_l2_file("G19_TPW_20261211T140020Z.png")
    assert (p.kind, p.key, p.display_name, p.band, p.description) == (
        "derived",
        "tpw",
        "TPW",
        None,
        "Total Precipitable Water",
    )


def test_unknown_derived_product():
    p = parse_l2_file("G19_XYZ_20261211T140020Z.png")
    assert (p.kind, p.key, p.display_name, p.description) == ("derived", "xyz", "XYZ", "")
    assert lut_path("xyz") is None


def test_kinds_confined_to_their_root():
    assert parse_l2_file("G19_13_20261211T140020Z.png") is None
    assert parse_l2_file("abi_ABI_False_Color.png") is None
    assert parse_image_file("G19_TPW_20261211T140020Z.png") is None


def test_l2_ignored_files():
    assert parse_l2_file("product.cbor") is None
    assert parse_l2_file("G19_TPW_20261211T140020Z_1.png") is None
    assert parse_l2_file("g19_tpw_20261211T140020Z.png") is None


def test_every_known_derived_product_has_a_lut():
    for code in DERIVED_PRODUCTS:
        path = lut_path(code.lower())
        assert path is not None and path.is_file(), code


# Composite names seen in real SatDump output (2026-12) plus the fixture tree.
REAL_COMPOSITES = [
    "abi_7_13_15.png",
    "abi_789.png",
    "abi_ABI_False_Color.png",
    "abi_ABI_Split_Window_Difference.png",
    "abi_Clean_Longwave_IR_(Transparent).png",
    "abi_Cloud_Top_IR.png",
    "abi_Day_Cloud_Convection.png",
    "abi_Day_Rocket_Plume_Detection.png",
    "abi_Dirty_Longwave_IR_(Transparent).png",
    "abi_Infrared_Longwave_(Transparent).png",
    "abi_Mid-level_Tropospheric_Water_Vapor.png",
    "abi_Nighttime_Microphysics.png",
    "abi_Shortwave_Window_Band.png",
    "abi_Upper-Level_Tropospheric_Water_Vapor.png",
]


def test_composite_keys_come_from_raw_names():
    # Display renames must never move a URL: the key is the slug of the raw SatDump name.
    for f in REAL_COMPOSITES:
        raw = f.removeprefix("abi_").removesuffix(".png")
        assert parse_image_file(f).key == slugify(raw.replace("_", " "))


def test_derived_keys_never_collide_with_imagery_keys():
    imagery = {parse_image_file(f).key for f in REAL_COMPOSITES}
    imagery |= {parse_image_file(f"G19_{b}_20261211T140020Z.png").key for b in range(1, 17)}
    derived = {parse_l2_file(f"G19_{c}_20261211T140020Z.png").key for c in DERIVED_PRODUCTS}
    assert not imagery & derived


# ---------------------------------------------------------------- EMWIN and LRIT

REAL_LRIT_NAMES = {
    "USA_latest", "CAR_latest", "EPAC_latest", "GULF_latest", "WATL_latest",
    "atl48_latestBW", "atl72_latestBW", "atl48per_latest", "atl72per_latestBW",
    "atlsea_latestBW", "atlsfc24_latestBW", "atlsfc48_latestBW", "atlsfc72_latestBW",
    "pac24_latestBW", "pac48_latestBW", "pac48per_latestBW",
    "pacsfc24_latestBW", "pacsfc48_latestBW", "pacsfc72_latestBW",
}  # fmt: skip


def test_emwin_time_comes_from_kwin_not_wmo_header():
    n = parse_emwin_file("Z_EIPQ00KWBC010700_C_KWIN_20261201190033_751553-4-GMS008JA.GIF")
    assert n.source == "emwin"
    assert n.product_id == "GMS008JA"
    assert n.issued_iso == "2026-12-01T19:00:33Z"  # not 07:00 from DDHHMM
    assert (n.seq, n.ext) == ("751553", "gif")


def test_emwin_collision_pair_has_distinct_seqs():
    a = parse_emwin_file("Z_QABA00KWBC200915_C_KWIN_20261120211529_002138-3-RADALLAK.GIF")
    b = parse_emwin_file("Z_QABA00KWBC200915_C_KWIN_20261120211529_002141-3-RADALLAK.GIF")
    assert a.issued_iso == b.issued_iso == "2026-11-20T21:15:29Z"
    assert (a.seq, b.seq) == ("002138", "002141")


def test_lrit_chart_parsed():
    n = parse_lrit_file("20261114230000-pac24_latestBW.lrit.gif")
    assert (n.source, n.product_id, n.issued_iso, n.seq, n.ext) == (
        "lrit",
        "pac24_latestBW",
        "2026-11-14T23:00:00Z",
        "",
        "gif",
    )


@pytest.mark.parametrize(
    "name",
    [
        "A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT",
        "A_SPUS80KWBC110814_C_KWIN_20261211081401_419646-2-MISS80US.txt",
        "Z_QABA00KWBC200915_C_KWIN_20261120211529_002141-3-RADALLAK.gif",  # lowercase ext
        "Z_QABA00KWBC200915_C_KWIN_20261320211529_002141-3-RADALLAK.GIF",  # month 13
        "notes.bin",
    ],
)
def test_non_emwin_files_rejected(name):
    assert parse_emwin_file(name) is None


@pytest.mark.parametrize(
    "name",
    [
        "abc.lrit.gif",
        "20261120120000-_x.lrit.gif",
        "20261120120000-a-b.lrit.gif",
        "20261120120000-pac24.gif",
    ],
)
def test_non_lrit_files_rejected(name):
    assert parse_lrit_file(name) is None


def test_image_ids_round_trip():
    assert emwin_image_id("2026-11-20T21:15:29Z", "002141") == "20261120T211529Z-002141"
    assert emwin_image_id("2026-11-14T23:00:00Z", "") == "20261114T230000Z"
    assert parse_emwin_image_id("20261120T211529Z-002141") == ("2026-11-20T21:15:29Z", "002141")
    assert parse_emwin_image_id("20261114T230000Z") == ("2026-11-14T23:00:00Z", "")


@pytest.mark.parametrize(
    "image_id", ["20261340T000000Z", "x-123", "20261120T211529Z-12", "not-a-time", ""]
)
def test_bad_image_ids_rejected(image_id):
    assert parse_emwin_image_id(image_id) is None


def test_catalog_covers_all_real_products():
    emwin_ids = [k for k in EMWIN_PRODUCTS if k not in REAL_LRIT_NAMES]
    assert len(emwin_ids) == 40
    assert set(EMWIN_PRODUCTS) >= REAL_LRIT_NAMES


def test_catalog_subjects_and_key_shapes():
    for raw, (key, subject, name) in EMWIN_PRODUCTS.items():
        assert subject in EMWIN_SUBJECTS and subject != "Other", raw
        assert name, raw
        if raw in REAL_LRIT_NAMES:
            assert key.startswith("lrit-"), raw
        else:
            assert "-" not in key, raw


def test_catalog_keys_unique_except_imgfnt_group():
    by_key: dict[str, set[str]] = {}
    for raw, (key, _s, _n) in EMWIN_PRODUCTS.items():
        by_key.setdefault(key, set()).add(raw)
    shared = {k: v for k, v in by_key.items() if len(v) > 1}
    assert shared == {"imgfnt": {"IMGFNT00", "IMGFNT06", "IMGFNT12", "IMGFNT18"}}
    lrit_keys = [EMWIN_PRODUCTS[n][0] for n in REAL_LRIT_NAMES]
    assert len(lrit_keys) == len(set(lrit_keys))


def test_unknown_products_fall_back_to_other():
    assert emwin_product("ABCDEFUS") == ("abcdefus", "Other", "ABCDEFUS")
    a, b = emwin_product("foo_latest"), emwin_product("foo_latestBW")
    assert a[0] != b[0]
    assert a[0].startswith("lrit-") and b[0].startswith("lrit-")
    assert a[1] == b[1] == "Other"


# ------------------------------------------------------------------ EMWIN text bulletins


def test_parse_emwin_text():
    from sat_datasite.naming import emwin_text_stamp, parse_emwin_file, parse_emwin_text

    a = "A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.txt"
    z = "Z_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT"
    assert parse_emwin_text(a) == "2026-12-11T11:14:53Z"
    assert parse_emwin_text(z) == "2026-12-11T11:14:53Z"
    assert emwin_text_stamp(a) == "20261211111453"
    assert parse_emwin_file(a) is None  # a bulletin is never an image
    # An image name, a name without a stamp, and a stamp that is not a real time.
    image = "Z_QABA00KWBC200915_C_KWIN_20261120211529_002138-3-RADALLAK.GIF"
    assert parse_emwin_text(image) is None
    assert parse_emwin_text("notes.txt") is None
    assert parse_emwin_text("A_X_C_KWIN_2026121111145_1-3-ZFPINDIN.txt") is None
    assert parse_emwin_text("A_X_C_KWIN_20261311111453_1-3-ZFPINDIN.txt") is None


# ---------------------------------------------------------------- EMWIN text bulletins

ZFP_NAME = "A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT"


def test_parse_text_file():
    n = naming.parse_emwin_text_file(ZFP_NAME)
    assert n == naming.TextName("ZFPINDIN", "ZFP", "IND", "IN", "2026-12-11T11:14:53Z", "428726")
    lower = naming.parse_emwin_text_file(ZFP_NAME.replace(".TXT", ".txt"))
    assert lower == n
    z = naming.parse_emwin_text_file(ZFP_NAME.replace("A_", "Z_", 1))
    assert z == n
    rra = "A_FPUS53KIND111114_RRA_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT"
    assert naming.parse_emwin_text_file(rra) == n


@pytest.mark.parametrize(
    "filename",
    [
        "notes.txt",
        "A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDI.TXT",  # 7-character ID
        "A_FPUS53KIND111114_C_KWIN_20261311111453_428726-3-ZFPINDIN.TXT",  # month 13
        "A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.GIF",
    ],
)
def test_parse_text_file_rejects(filename):
    assert naming.parse_emwin_text_file(filename) is None


def test_text_product_catalog():
    p = naming.emwin_text_product("ZFPINDIN")
    assert (p.key, p.subject, p.office, p.national) == ("zfpindin", "Forecasts", "IND", False)
    assert "Zone Forecast" in p.name and "IND" in p.name
    p = naming.emwin_text_product("SWODY1US")
    assert (p.name, p.subject, p.national) == ("Day 1 Convective Outlook", "National", True)
    p = naming.emwin_text_product("PMDSPDMD")
    assert (p.name, p.subject) == ("Short Range Forecast Discussion", "National")
    p = naming.emwin_text_product("ALTEF3US")
    assert p.subject == "National" and "EF3" in p.name
    assert naming.emwin_text_product("NSHGRBUS").subject == "Marine"
    assert naming.emwin_text_product("SWOWKCUS").national is False


@pytest.mark.parametrize(
    "product_id",
    [
        "NWXCANUS",
        "QQQINDIN",
        "SPSWXXCN",
        "OFFN01US",
        "ZFP",
        # tabular forecasts and reports: left out on purpose
        "PFMINDIN",
        "AFMINDIN",
        "SFTINDIN",
        "RWRINDIN",
        "CLIINDIN",
        "CF6INDIN",
        "FWFPHIPA",
        "RFDSJUPR",
        "SMFINDIN",
    ],
)
def test_text_product_not_wanted(product_id):
    assert naming.emwin_text_product(product_id) is None


def test_every_catalog_subject_is_known():
    subjects = {v[1] for v in naming.EMWIN_TEXT_TYPES.values()}
    assert subjects == set(naming.EMWIN_TEXT_SUBJECTS) - {"National"}
    for product_id in naming.EMWIN_TEXT_NATIONAL:
        assert len(product_id) == 8


def _name(product_id: str) -> str:
    return f"A_XXUS53KXXX111114_C_KWIN_20261211111453_428726-3-{product_id}.txt"


def test_text_wanted():
    for product_id in ("ZFPINDIN", "SWODY1US", "PMDSPDMD", "ALTEF3US", "NSHGRBUS"):
        assert naming.emwin_text_wanted(_name(product_id)).product_id == product_id
    for product_id in ("SAHOURLY", "NWXCANUS", "QQQINDIN", "PFMINDIN", "FWFPHIPA", "SPSWXXCN"):
        assert naming.emwin_text_wanted(_name(product_id)) is None
    assert naming.emwin_text_wanted(_name("OFFN01US")) is None
    assert naming.emwin_text_wanted("notes.txt") is None
    assert naming.emwin_text_wanted("") is None


def test_text_census_type():
    assert naming.emwin_text_census_type(_name("RWRTAEFL")) == "RWR"
    assert naming.emwin_text_census_type(_name("SAHOURLY")) is None  # LY is not a US suffix
    assert naming.emwin_text_census_type(_name("SPSWXXCN")) is None
    assert naming.emwin_text_census_type("notes.txt") is None


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("KSZ073-097-101-MOZ055>058-066>071-121200-\n", ("KS", "MO")),
        (
            "TXC049-081-083-095-151-235-253-267-281-307-319-327-333-399-\nOKC441-451-102100-\n",
            ("OK", "TX"),
        ),
        ("LAZ000-130245-\n", ("LA",)),
        ("GMZALL-130245-\n", ("GM",)),
        ("MIC087-092048-\n", ("MI",)),
        ("The forecast for INZ047 is unchanged.\n", ()),
        ("INZ047-120400-\nMarion-\n.TODAY...Sunny.\n$$\n\nKYZ001>003-120400-\nx\n", ("IN", "KY")),
        ("NCZ033-048>050-052-053-059-110400-\nAvery-Madison-\n", ("NC",)),
        ("no codes at all\n", ()),
    ],
)
def test_text_prefixes(body, expected):
    assert naming.emwin_text_prefixes(body) == expected


def test_text_prefixes_continuation_stops_at_prose():
    # The zone line ended (no trailing time on line 1, then prose): the later code is prose.
    body = "TXC049-081-\nSome words about OKC441-451-102100-\n"
    assert naming.emwin_text_prefixes(body) == ("TX",)


def test_text_headline():
    body = (
        "x\n\n...WINTER WEATHER ADVISORY NOW IN EFFECT UNTIL 1 PM PST THIS\nAFTERNOON...\n\nmore\n"
    )
    assert (
        naming.emwin_text_headline("WSW", body)
        == "WINTER WEATHER ADVISORY NOW IN EFFECT UNTIL 1 PM PST THIS AFTERNOON"
    )
    assert naming.emwin_text_headline("NPW", "...WIND ADVISORY IN EFFECT...\n") == (
        "WIND ADVISORY IN EFFECT"
    )
    assert naming.emwin_text_headline("AFD", "...New AVIATION...\n") is None  # type has none
    assert naming.emwin_text_headline("PNS", "Public Information Statement\nno dots\n") is None
    assert naming.emwin_text_headline("PNS", "...\n......\n") is None
    # A run that never closes before a blank line is not a headline; the next one is.
    assert (
        naming.emwin_text_headline("PNS", "...OPEN\nstill open\n\n...REAL ONE...\n") == "REAL ONE"
    )
    words = " ".join(["WIND"] * 80)
    assert naming.emwin_text_headline("PNS", f"...{words}...\n") == words[:200]


def test_decode_text():
    assert naming.decode_emwin_text(b"a\r\r\nb\r\nc\n") == "a\nb\nc\n"
    assert naming.decode_emwin_text(b"caf\xc3\xa9\r\r\n") == "café\n"
    assert naming.decode_emwin_text(b"caf\xe9 \xff\r\r\n") == "café ÿ\n"  # not UTF-8: Latin-1
    assert naming.decode_emwin_text(b"\x01a\x03\tb\n") == "a\tb\n"


@pytest.mark.parametrize(
    ("product_id", "prefixes", "regions", "national", "shown"),
    [
        # Region filter scenarios
        ("SPSGSPSC", ("NC",), {"NC"}, True, True),
        ("SPSGSPSC", ("NC",), {"SC"}, True, False),
        ("HWOSGFMO", ("KS", "MO"), {"MO"}, True, True),
        ("AFDINDIN", (), {"IN"}, True, True),
        ("AFDINDIN", (), {"OH"}, True, False),
        ("NSHGRBUS", ("LM",), {"LM"}, True, True),
        ("CWFTAEFL", ("GM",), {"FL"}, True, False),
        ("ZFPILNOH", ("IN", "KY"), {"KY"}, True, True),
        # National products scenarios
        ("SWODY1US", (), set(), True, True),
        ("SWODY1US", (), {"IN"}, True, True),
        ("PMDSPDMD", (), set(), True, True),
        ("SWODY1US", (), {"IN"}, False, False),
        ("PMDSPDMD", (), {"MD"}, False, False),
        ("SWOWKCUS", ("LA",), {"IN"}, True, False),
        ("SWOWKCUS", ("LA",), {"LA"}, False, True),
        ("NWXCANUS", (), {"IN"}, True, False),
        ("SWODY1US", ("LA",), {"LA"}, True, False),  # national IDs never take the regional path
        ("ALTEF3US", (), set(), True, True),
    ],
)
def test_text_visible(product_id, prefixes, regions, national, shown):
    assert naming.emwin_text_visible(product_id, prefixes, frozenset(regions), national) is shown


def test_text_prefixes_ignore_discussion_advisory_list():
    # The end of a real AFDJAXFL: indented lists of zones under advisory, not a zone line.
    body = "\n".join(
        [
            ".JAX WATCHES/WARNINGS/ADVISORIES...",
            "FL...Flood Watch from this evening through late Monday night for ",
            "     FLZ021-023-024-030-031-035-038-120-124-125-132-136>138-",
            "     140-220-225-232-233-236-237-240-322-325-333-340-422-425-",
            "     433-522-533-633.",
            "GA...Flood Watch from this evening through late Monday night for ",
            "     GAZ132>136-149-151>154-162-163-165-166-250-264-350-364.",
            "MARINE...Small Craft Advisory until 10 PM EST this evening for AMZ470-",
            "     472-474.",
            "GAZ132>136-149-364.",
        ]
    )
    assert naming.emwin_text_prefixes(body) == ()
    assert naming.emwin_text_prefixes("GAZ132>136-\n149-131200-  \nText") == ("GA",)


def test_text_headline_skips_one_word_section_labels():
    # The Day 4-8 outlook has no headline, only section labels.
    d48 = "Day 4-8 Convective Outlook\n\n...DISCUSSION...\nGulf moisture stays offshore.\n"
    assert naming.emwin_text_headline("SWO", d48) is None
    later = d48 + "\n...SEVERE STORMS POSSIBLE FRIDAY...\n"
    assert naming.emwin_text_headline("SWO", later) == "SEVERE STORMS POSSIBLE FRIDAY"


def test_decode_text_drops_controls_and_bidi_marks():
    raw = "...WIND \u202eYROSIVDA\u202c IN\u200f EFFECT...\x85\n".encode()
    assert naming.decode_emwin_text(raw) == "...WIND YROSIVDA IN EFFECT...\n"


@pytest.mark.parametrize(
    ("issued", "body", "expected"),
    [
        # Later the same day.
        ("2026-12-10T09:01:04Z", "TNZ012>017-035>038-101200-\n", "2026-12-10T12:00:00Z"),
        # The day is in the next month, and the next year.
        ("2026-12-31T22:00:00Z", "TNZ012-010600-\n", "2027-01-01T06:00:00Z"),
        # Just before the bulletin's own time: yesterday, not the 10th of next month.
        ("2026-12-11T00:05:00Z", "TNZ012-102359-\n", "2026-12-10T23:59:00Z"),
        # Several segments: the latest.
        (
            "2026-12-11T11:14:53Z",
            "INZ047-112100-\nMarion-\n$$\n\nKYZ001>003-121200-\nx\n",
            "2026-12-12T12:00:00Z",
        ),
        # A zone line over two lines: the time is on the last.
        (
            "2026-12-11T11:14:53Z",
            "TXC049-081-083-095-151-235-253-267-281-307-319-327-333-399-\nOKC441-451-112100-\n",
            "2026-12-11T21:00:00Z",
        ),
        # No zone line.
        ("2026-12-11T11:14:53Z", "Area Forecast Discussion\n...New AVIATION...\n", None),
        # Not a day, hour and minute.
        ("2026-12-11T11:14:53Z", "INZ047-322500-\n", None),
        ("2026-12-11T11:14:53Z", "INZ047-002400-\n", None),
        ("2026-12-11T11:14:53Z", "INZ047-111260-\n", None),
        # A longer run of digits: its last six are not a time.
        ("2026-12-11T11:14:53Z", "INZ047-1121000-\n", None),
        (
            "2026-12-11T11:14:53Z",
            "INZ047-1121000-\nMarion-\n$$\nKYZ001-121200-\n",
            "2026-12-12T12:00:00Z",
        ),
        # A day the nearest months lack: the nearest 30th is in January, too far away.
        ("2027-02-27T10:00:00Z", "INZ047-301200-\n", None),
        # Far from the bulletin's time, in either direction.
        ("2026-12-01T10:00:00Z", "INZ047-201200-\n", None),
        ("2026-12-01T10:00:00Z", "INZ047-081200-\n", "2026-12-08T12:00:00Z"),
        # Each side of the 10-day limit.
        ("2026-12-01T10:00:00Z", "INZ047-111000-\n", "2026-12-11T10:00:00Z"),
        ("2026-12-01T10:00:00Z", "INZ047-111001-\n", None),
        ("2026-12-11T10:00:00Z", "INZ047-011000-\n", "2026-12-01T10:00:00Z"),
        ("2026-12-11T10:00:00Z", "INZ047-010959-\n", None),
        # One bad time among several segments: the good one is used.
        (
            "2026-12-11T11:14:53Z",
            "INZ047-322500-\nMarion-\n$$\n\nKYZ001>003-121200-\nx\n",
            "2026-12-12T12:00:00Z",
        ),
        # A leap day.
        ("2028-02-28T20:00:00Z", "INZ047-290600-\n", "2028-02-29T06:00:00Z"),
    ],
)
def test_text_expires(issued, body, expected):
    assert naming.emwin_text_expires(body, issued) == expected


def test_text_expires_bad_time_keeps_zone_codes():
    body = "INZ047-322500-\n"
    assert naming.emwin_text_expires(body, "2026-12-11T11:14:53Z") is None
    assert naming.emwin_text_prefixes(body) == ("IN",)
    # A run of seven digits still ends the zone line: the next line is not part of it.
    assert naming.emwin_text_prefixes("INZ047-1121000-\nKYZ001-\n") == ("IN", "KY")
    assert naming.emwin_text_prefixes("INZ047-1121000-\nKY-\n") == ("IN",)


def test_text_expires_ignores_discussion_advisory_list():
    body = "\n".join(
        [
            "GA...Flood Watch from this evening through late Monday night for ",
            "     GAZ132>136-149-151>154-162-163-165-166-250-264-350-364.",
            "MARINE...Small Craft Advisory until 10 PM EST this evening for AMZ470-",
            "     472-474.",
            "     GAZ132-121200-",
        ]
    )
    assert naming.emwin_text_expires(body, "2026-12-11T11:14:53Z") is None


# ---------------------------------------------------------------- DCS gauge messages


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("pH-26345100943-A.dcs.json", True),
        ("notes.txt", False),
        ("x.json", False),
        ("pH-26345100943-A.dcs.json.tmp", False),
        (".dcs.json", False),
    ],
)
def test_dcs_file_names(name, expected):
    assert naming.is_dcs_file(name) is expected


def test_dcs_measures():
    assert naming.dcs_measure("HG") == ("River stage", "ft", "level")
    assert naming.dcs_measure("HK") == ("Lake level", "ft", "level")
    assert naming.dcs_measure("PC") == ("Precipitation", "in", "counter")
    assert naming.dcs_measure("TW") == ("TW", "", "level")
