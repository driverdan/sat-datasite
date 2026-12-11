from datetime import datetime, timezone

from sat_datasite.naming import (
    DERIVED_PRODUCTS,
    lut_path,
    parse_image_file,
    parse_l2_file,
    parse_scan_dir,
    slugify,
    ts_from_slug,
    ts_slug,
)


def test_full_disk_scan_dir():
    scan = parse_scan_dir("GOES-19", "Full Disk", "2026-12-11_14-50-20")
    assert scan.satellite == "GOES-19"
    assert scan.sector == "Full Disk"
    assert scan.start == datetime(2026, 12, 11, 14, 50, 20, tzinfo=timezone.utc)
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
        "ABI False Color",
        "abi-false-color",
        None,
    )
    t = parse_image_file("abi_Clean_Longwave_IR_(Transparent).png")
    assert t.display_name == "Clean Longwave IR (Transparent)"
    assert t.key == "clean-longwave-ir-transparent"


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


def test_derived_keys_never_collide_with_imagery_keys():
    imagery = {parse_image_file(f).key for f in REAL_COMPOSITES}
    imagery |= {parse_image_file(f"G19_{b}_20261211T140020Z.png").key for b in range(1, 17)}
    derived = {parse_l2_file(f"G19_{c}_20261211T140020Z.png").key for c in DERIVED_PRODUCTS}
    assert not imagery & derived
