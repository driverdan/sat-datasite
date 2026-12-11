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


def test_scans_newest_first(conn):
    for t in ["2026-12-11T10:00:20Z", "2026-12-11T12:00:20Z", "2026-12-11T11:00:20Z"]:
        add_product(conn, add_scan(conn, *FD, t), B13)
    rows = db.list_scans(conn, *FD)
    assert [r["start_time"] for r in rows] == [
        "2026-12-11T12:00:20Z",
        "2026-12-11T11:00:20Z",
        "2026-12-11T10:00:20Z",
    ]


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


def test_list_scans_excludes_invisible_and_filters(seeded):
    times = [r["start_time"] for r in db.list_scans(seeded, *FD)]
    assert "2026-12-11T13:00:20Z" not in times  # only a pending product
    assert len(times) == 3
    only13 = [r["start_time"] for r in db.list_scans(seeded, *FD, product="band-13")]
    assert only13 == ["2026-12-11T10:00:20Z"]  # 11:00 band 13 is error
    by_date = db.list_scans(seeded, *FD, date="2026-12-12")
    assert by_date == []
    page = db.list_scans(seeded, *FD, limit=1, offset=1)
    assert [r["start_time"] for r in page] == ["2026-12-11T11:00:20Z"]


def test_scan_products_visible_only(seeded):
    scan = db.get_scan(seeded, "goes-19", "full-disk", "2026-12-11T11:00:20Z")
    keys = [p["key"] for p in db.scan_products(seeded, scan["scan_id"])]
    assert keys == ["band-2"]
    assert db.get_scan(seeded, "goes-19", "full-disk", "2026-12-11T13:00:20Z") is None


def test_neighbor_scan_product_aware(seeded):
    newer = db.neighbor_scan(seeded, *M1, "2026-12-11T10:00:25Z", "band-13", "newer")
    assert newer["start_time"] == "2026-12-11T10:02:25Z"  # skips 10:01 (band 2 only)
    older = db.neighbor_scan(seeded, *M1, "2026-12-11T10:02:25Z", "band-13", "older")
    assert older["start_time"] == "2026-12-11T10:00:25Z"
    assert db.neighbor_scan(seeded, *M1, "2026-12-11T10:00:25Z", "band-13", "older") is None


def test_get_product_by_natural_key(seeded):
    p = db.get_product(seeded, "goes-19", "full-disk", "2026-12-11T10:00:20Z", "band-13")
    assert p["display_name"] == "Band 13"
    assert db.get_product(seeded, "goes-19", "full-disk", "2026-12-11T11:00:20Z", "band-13") is None


def test_last_received_uses_mtime_not_scan_time(seeded):
    lr = db.last_received(seeded)
    assert lr[FD] == 9_000_000_000
