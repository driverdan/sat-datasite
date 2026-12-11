from datetime import datetime, timezone

from sat_datasite.naming import (
    parse_product_file,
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
    p = parse_product_file("G19_13_20261211T145020Z.png")
    assert (p.kind, p.band, p.key, p.display_name) == ("band", 13, "band-13", "Band 13")
    assert "10.3" in p.description


def test_composite():
    p = parse_product_file("abi_ABI_False_Color.png")
    assert (p.kind, p.display_name, p.key, p.band) == (
        "composite",
        "ABI False Color",
        "abi-false-color",
        None,
    )
    t = parse_product_file("abi_Clean_Longwave_IR_(Transparent).png")
    assert t.display_name == "Clean Longwave IR (Transparent)"
    assert t.key == "clean-longwave-ir-transparent"


def test_ignored_files():
    assert parse_product_file("product.cbor") is None
    assert parse_product_file("G19_7_20261210T170020Z_1.png") is None
    assert parse_product_file("abc.lrit.gif") is None


def test_slugs_and_timestamps():
    assert slugify("Mesoscale 1") == "mesoscale-1"
    assert ts_slug("2026-12-11T14:50:20Z") == "20261211T145020Z"
    assert ts_from_slug("20261211T145020Z") == "2026-12-11T14:50:20Z"
    assert ts_from_slug("20261311T145020Z") is None
    assert ts_from_slug("../x") is None
