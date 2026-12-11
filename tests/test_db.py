import multiprocessing as mp

import pytest

from sat_datasite import db
from tests.dbseed import add_product, add_scan

FD = ("GOES-19", "Full Disk")
M1 = ("GOES-19", "Mesoscale 1")
FC = "abi_ABI_False_Color.png"
B13 = "G19_13_20261211T000000Z.png"
B2 = "G19_2_20261211T000000Z.png"
B9 = "G19_9_20261211T000000Z.png"


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "index.sqlite3")
    db.migrate(c)
    yield c
    c.close()


def test_migrate_is_idempotent(tmp_path):
    c = db.connect(tmp_path / "i.db")
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert db.migrate(c) == len(db.MIGRATIONS)
    rows = c.execute("SELECT version FROM schema_version").fetchall()
    assert [r[0] for r in rows] == list(range(1, len(db.MIGRATIONS) + 1))


def _migrate_in_child(path, barrier):
    # Wait before connect: opening a brand-new database concurrently is the racy part.
    barrier.wait(timeout=30)
    c = db.connect(path)
    db.migrate(c)
    c.close()


@pytest.mark.parametrize("round_", range(5))
def test_concurrent_open_and_migrate_of_new_db(tmp_path, round_):
    """Spec: simultaneous start of web and ingest on a new volume creates the schema once."""
    path = tmp_path / "i.db"
    ctx = mp.get_context("spawn")
    n = 4
    barrier = ctx.Barrier(n)
    procs = [ctx.Process(target=_migrate_in_child, args=(path, barrier)) for _ in range(n)]
    for p in procs:
        p.start()
    for p in procs:
        p.join(timeout=60)
    assert [p.exitcode for p in procs] == [0] * n
    c = db.connect(path)
    rows = c.execute("SELECT version FROM schema_version").fetchall()
    assert [r[0] for r in rows] == list(range(1, len(db.MIGRATIONS) + 1))


def test_connect_without_create_fails_for_missing_file(tmp_path):
    import sqlite3

    with pytest.raises(sqlite3.OperationalError):
        db.connect(tmp_path / "missing.db", create=False)


@pytest.fixture
def seeded(conn):
    """FD: 10:00 (FC, 13), 11:00 (FC pending, 13 error, 2), 12:00 (2, 9 only).
    M1: 10:00 (13), 10:01 (2 only), 10:02 (13)."""
    s1 = add_scan(conn, *FD, "2026-12-11T10:00:20Z")
    add_product(conn, s1, FC)
    add_product(conn, s1, B13)
    s2 = add_scan(conn, *FD, "2026-12-11T11:00:20Z")
    add_product(conn, s2, FC, status="pending")
    add_product(conn, s2, B13, status="error")
    add_product(conn, s2, B2, mtime_ns=5_000_000_000)
    s3 = add_scan(conn, *FD, "2026-12-11T12:00:20Z")
    add_product(conn, s3, B2, mtime_ns=4_000_000_000)
    add_product(conn, s3, B9, mtime_ns=4_000_000_000)
    s4 = add_scan(conn, *FD, "2026-12-11T13:00:20Z")
    add_product(conn, s4, B13, status="pending", mtime_ns=9_000_000_000)  # invisible scan
    for t, f in [("10:00:25", B13), ("10:01:25", B2), ("10:02:25", B13)]:
        add_product(conn, add_scan(conn, *M1, f"2026-12-11T{t}Z"), f)
    return conn


def test_latest_default_skips_newest_scan_without_default(seeded):
    rows = {(r["satellite"], r["sector"]): r for r in db.latest_default_images(seeded, ["abi-false-color", "band-13", "band-2"])}
    fd = rows[FD]
    assert fd["key"] == "abi-false-color"
    assert fd["start_time"] == "2026-12-11T10:00:20Z"
    m1 = rows[M1]
    assert m1["key"] == "band-13"
    assert m1["start_time"] == "2026-12-11T10:02:25Z"


def test_product_images_visible_only_and_filtered(seeded):
    times = [r["start_time"] for r in db.list_product_images(seeded, *FD, "band-13")]
    assert times == ["2026-12-11T10:00:20Z"]  # 11:00 is error, 13:00 is pending
    b2 = [r["start_time"] for r in db.list_product_images(seeded, *FD, "band-2")]
    assert b2 == ["2026-12-11T12:00:20Z", "2026-12-11T11:00:20Z"]
    assert db.list_product_images(seeded, *FD, "band-2", date="2026-12-12") == []


def test_products_at_visible_only(seeded):
    keys = [p["key"] for p in db.products_at(seeded, *FD, "2026-12-11T11:00:20Z")]
    assert keys == ["band-2"]
    assert db.products_at(seeded, *FD, "2026-12-11T13:00:20Z") == []


def test_neighbor_image_product_aware(seeded):
    newer = db.neighbor_image(seeded, *M1, "band-13", "2026-12-11T10:00:25Z", "newer")
    assert newer["start_time"] == "2026-12-11T10:02:25Z"  # skips 10:01 (band 2 only)
    older = db.neighbor_image(seeded, *M1, "band-13", "2026-12-11T10:02:25Z", "older")
    assert older["start_time"] == "2026-12-11T10:00:25Z"
    assert db.neighbor_image(seeded, *M1, "band-13", "2026-12-11T10:00:25Z", "older") is None


def test_get_product_by_natural_key(seeded):
    p = db.get_product(seeded, "goes-19", "full-disk", "band-13", "2026-12-11T10:00:20Z")
    assert p["display_name"] == "Band 13"
    assert db.get_product(seeded, "goes-19", "full-disk", "band-13", "2026-12-11T11:00:20Z") is None


def test_last_received_uses_mtime_not_scan_time(seeded):
    lr = db.last_received(seeded)
    assert lr[FD] == 9_000_000_000



# ------------------------------------------------------------------ product-first queries

TPW = "G19_TPW_20261211T000000Z.png"
ACHA = "G19_ACHA_20261211T000000Z.png"
SST = "G19_SST_20261211T000000Z.png"


@pytest.fixture
def l2(conn):
    """FD imagery: 12:00 (13, FC), 12:30 (13), 13:00 (13).
    FD L2: 12:00 (TPW, same time as imagery), 12:10 (ACHA), 12:40 (ACHA),
           12:50 (TPW), 14:00 (SST), 18:00 (SST)."""
    for t, files in [("12:00:20", [B13, FC]), ("12:30:20", [B13]), ("13:00:20", [B13])]:
        sid = add_scan(conn, *FD, f"2026-12-11T{t}Z")
        for f in files:
            add_product(conn, sid, f)
    for t, f in [
        ("12:00:20", TPW),
        ("12:10:20", ACHA),
        ("12:40:20", ACHA),
        ("12:50:20", TPW),
        ("14:00:20", SST),
        ("18:00:20", SST),
    ]:
        add_product(conn, add_scan(conn, *FD, f"2026-12-11T{t}Z", root="L2"), f)
    return conn


def test_product_history_crosses_scan_dirs(l2):
    rows = db.list_product_images(l2, *FD, "tpw")
    assert [r["start_time"] for r in rows] == ["2026-12-11T12:50:20Z", "2026-12-11T12:00:20Z"]
    assert {r["key"] for r in rows} == {"tpw"}
    assert db.list_product_images(l2, *FD, "tpw", date="2026-12-10") == []
    page2 = db.list_product_images(l2, *FD, "tpw", limit=1, offset=1)
    assert [r["start_time"] for r in page2] == ["2026-12-11T12:00:20Z"]


def test_neighbor_image_skips_other_products(l2):
    older = db.neighbor_image(l2, *FD, "tpw", "2026-12-11T12:50:20Z", "older")
    assert older["start_time"] == "2026-12-11T12:00:20Z"  # skips the ACHA-only 12:10 and 12:40
    assert db.neighbor_image(l2, *FD, "tpw", "2026-12-11T12:00:20Z", "older") is None
    newer = db.neighbor_image(l2, *FD, "band-13", "2026-12-11T12:00:20Z", "newer")
    assert newer["start_time"] == "2026-12-11T12:30:20Z"


def test_nearest_images(l2):
    near = {r["key"]: r["start_time"] for r in db.nearest_images(l2, *FD, "2026-12-11T12:30:20Z")}
    assert near["band-13"] == "2026-12-11T12:30:20Z"
    assert near["abi-false-color"] == "2026-12-11T12:00:20Z"
    assert near["acha"] == "2026-12-11T12:40:20Z"  # 10 min after beats 20 min before
    assert near["tpw"] == "2026-12-11T12:50:20Z"  # 20 min after beats 30 min before
    assert near["sst"] == "2026-12-11T14:00:20Z"
    order = [r["key"] for r in db.nearest_images(l2, *FD, "2026-12-11T12:30:20Z")]
    assert order == ["band-13", "abi-false-color", "acha", "sst", "tpw"]


def test_nearest_images_tie_goes_older(l2):
    # 16:00:20 is exactly 2 h from both SST images.
    near = {r["key"]: r["start_time"] for r in db.nearest_images(l2, *FD, "2026-12-11T16:00:20Z")}
    assert near["sst"] == "2026-12-11T14:00:20Z"


def test_sector_product_index_newest_per_product(l2):
    rows = db.sector_product_index(l2, *FD)
    assert [(r["key"], r["start_time"]) for r in rows] == [
        ("band-13", "2026-12-11T13:00:20Z"),
        ("abi-false-color", "2026-12-11T12:00:20Z"),
        ("acha", "2026-12-11T12:40:20Z"),
        ("sst", "2026-12-11T18:00:20Z"),
        ("tpw", "2026-12-11T12:50:20Z"),
    ]


def test_products_at_unions_roots(l2):
    keys = [r["key"] for r in db.products_at(l2, *FD, "2026-12-11T12:00:20Z")]
    assert keys == ["band-13", "abi-false-color", "tpw"]
    assert db.products_at(l2, *FD, "2026-12-11T11:00:20Z") == []


def test_overview_fallback_prefers_imagery_over_derived(conn):
    """With no default product present, a derived product at the same time doesn't win."""
    sid = add_scan(conn, *FD, "2026-12-11T12:00:20Z")
    add_product(conn, sid, B2)
    add_product(conn, add_scan(conn, *FD, "2026-12-11T12:00:20Z", root="L2"), ACHA)
    rows = db.latest_default_images(conn, ["band-13"])
    assert [r["key"] for r in rows] == ["band-2"]


def test_overview_newest_derived_time_does_not_displace_default(l2):
    rows = {(r["satellite"], r["sector"]): r for r in db.latest_default_images(l2, ["abi-false-color"])}
    assert rows[FD]["key"] == "abi-false-color"
    assert rows[FD]["start_time"] == "2026-12-11T12:00:20Z"
