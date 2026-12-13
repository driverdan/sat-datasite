from datetime import UTC, datetime

import pytest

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
