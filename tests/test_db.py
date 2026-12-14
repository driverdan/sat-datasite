import multiprocessing as mp

import pytest

from sat_datasite import db
from sat_datasite.naming import parse_image_file
from tests.dbseed import add_dcs, add_emwin, add_product, add_scan, add_text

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


def test_migration_2_upgrades_a_version_1_database(tmp_path):
    c = db.connect(tmp_path / "i.db")
    c.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for statement in db._split_sql(db.MIGRATIONS[0]):
        c.execute(statement)
    c.execute("INSERT INTO schema_version (version) VALUES (1)")
    scan = add_scan(c, *FD, "2026-12-11T00:00:00Z")
    add_product(c, scan, B13)
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 1
    cols = {r[1] for r in c.execute("PRAGMA table_info(emwin_images)")}
    assert {"source", "product_id", "key", "issued_time", "seq", "dir_relpath"} <= cols
    assert not {"subject", "display_name"} & cols
    assert [r[0] for r in c.execute("SELECT version FROM schema_version")] == list(
        range(1, len(db.MIGRATIONS) + 1)
    )


def test_migration_3_renames_composites(tmp_path):
    c = db.connect(tmp_path / "i.db")
    c.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for sql in db.MIGRATIONS[:2]:
        for statement in db._split_sql(sql):
            c.execute(statement)
    c.executemany("INSERT INTO schema_version (version) VALUES (?)", [(1,), (2,)])
    scan = add_scan(c, *FD, "2026-12-11T00:00:00Z")
    # Names as ingest stored them before composite_display_name existed.
    old_names = {
        "abi_789.png": "789",
        "abi_7_13_15.png": "7 13 15",
        "abi_ABI_False_Color.png": "ABI False Color",
        "abi_ABI_Split_Window_Difference.png": "ABI Split Window Difference",
        "abi_abi_lowercase.png": "abi lowercase",
        "abi_Cloud_Top_IR.png": "Cloud Top IR",
    }
    keys = {}
    for filename, old in old_names.items():
        pid = add_product(c, scan, filename)
        c.execute("UPDATE products SET display_name = ? WHERE id = ?", (old, pid))
        keys[filename] = c.execute("SELECT key FROM products WHERE id = ?", (pid,)).fetchone()[0]

    assert db.migrate(c) == len(db.MIGRATIONS)

    rows = {
        r["src_relpath"].rsplit("/", 1)[1]: (r["key"], r["display_name"])
        for r in c.execute("SELECT src_relpath, key, display_name FROM products")
    }
    for filename in old_names:
        assert rows[filename] == (keys[filename], parse_image_file(filename).display_name)
    assert rows["abi_789.png"][1] == "Shortwave IR + Water Vapor"
    assert rows["abi_7_13_15.png"][1] == "Shortwave + Longwave IR"
    assert rows["abi_ABI_False_Color.png"][1] == "False Color"
    assert rows["abi_abi_lowercase.png"][1] == "abi lowercase"
    assert rows["abi_Cloud_Top_IR.png"][1] == "Cloud Top IR"
    versions = [r[0] for r in c.execute("SELECT version FROM schema_version")]
    assert versions == list(range(1, len(db.MIGRATIONS) + 1))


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
    rows = {
        (r["satellite"], r["sector"]): r
        for r in db.latest_default_images(seeded, ["abi-false-color", "band-13", "band-2"])
    }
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
    rows = {
        (r["satellite"], r["sector"]): r for r in db.latest_default_images(l2, ["abi-false-color"])
    }
    assert rows[FD]["key"] == "abi-false-color"
    assert rows[FD]["start_time"] == "2026-12-11T12:00:20Z"


# ------------------------------------------------------------------ EMWIN queries

T = "2026-11-20T21:15:29Z"


@pytest.fixture
def emwin(conn):
    add_emwin(conn, "RADALLAK", T, "002141")
    add_emwin(conn, "RADALLAK", T, "002138")
    add_emwin(conn, "RADALLAK", "2026-11-20T21:30:29Z", "002200", status="pending")
    add_emwin(conn, "RADALLAK", "2026-11-20T21:00:29Z", "002000", status="error")
    add_emwin(conn, "RADALLAK", "2026-11-19T21:00:29Z", "001000")
    add_emwin(conn, "IMGFNT00", "2026-11-20T00:15:00Z", "001000")
    add_emwin(conn, "IMGFNT06", "2026-11-20T06:15:00Z", "001100")
    add_emwin(
        conn, "pac24_latestBW", "2026-11-20T12:00:00Z", "", source="lrit", mtime_ns=9_000_000_000
    )
    return conn


def test_emwin_history_orders_collision_pair_by_seq(emwin):
    rows = db.list_emwin_images(emwin, "radallak")
    assert [(r["issued_time"], r["seq"]) for r in rows] == [
        (T, "002141"),
        (T, "002138"),
        ("2026-11-19T21:00:29Z", "001000"),
    ]  # pending and error rows never appear
    day = db.list_emwin_images(emwin, "radallak", date="2026-11-19")
    assert [r["seq"] for r in day] == ["001000"]


def test_emwin_neighbor_steps_through_collision_pair(emwin):
    newer = db.emwin_neighbor(emwin, "radallak", T, "002138", "newer")
    assert (newer["issued_time"], newer["seq"]) == (T, "002141")
    assert db.emwin_neighbor(emwin, "radallak", T, "002141", "newer") is None  # pending skipped
    older = db.emwin_neighbor(emwin, "radallak", T, "002138", "older")
    assert older["seq"] == "001000"  # error row skipped


def test_emwin_merged_product_history(emwin):
    rows = db.list_emwin_images(emwin, "imgfnt")
    assert [r["product_id"] for r in rows] == ["IMGFNT06", "IMGFNT00"]


def test_emwin_index_and_lookup_visible_only(emwin):
    index = {r["key"]: (r["issued_time"], r["seq"]) for r in db.emwin_product_index(emwin)}
    assert index == {
        "radallak": (T, "002141"),
        "imgfnt": ("2026-11-20T06:15:00Z", "001100"),
        "lrit-pac24": ("2026-11-20T12:00:00Z", ""),
    }
    assert db.get_emwin_image(emwin, "radallak", T, "002138")["seq"] == "002138"
    assert db.get_emwin_image(emwin, "radallak", "2026-11-20T21:30:29Z", "002200") is None
    assert db.newest_emwin_image(emwin, "radallak")["seq"] == "002141"


def test_emwin_last_received_any_status_but_not_lrit(conn):
    assert db.emwin_last_received(conn) is None
    add_emwin(conn, "pac24_latestBW", T, "", source="lrit", mtime_ns=9_000_000_000)
    assert db.emwin_last_received(conn) is None
    add_emwin(conn, "RADALLAK", T, "002141", status="pending", mtime_ns=5_000_000_000)
    add_emwin(conn, "RADALLAK", T, "002138", mtime_ns=4_000_000_000)
    assert db.emwin_last_received(conn) == 5_000_000_000


# ------------------------------------------------------------------ loops (add-image-loops 1.x)


def _b13_series(conn, n, *, start_hour=0):
    """``n`` visible band-13 images 30 min apart, plus a false color in each scan."""
    times = []
    for i in range(n):
        minutes = start_hour * 60 + 30 * i
        t = f"2026-12-{10 + minutes // 1440:02d}T{minutes // 60 % 24:02d}:{minutes % 60:02d}:20Z"
        scan = add_scan(conn, *FD, t)
        add_product(conn, scan, B13)
        add_product(conn, scan, FC)
        times.append(t)
    return times


def test_loop_frames_newest_n(conn):
    times = _b13_series(conn, 30)
    rows = db.loop_frames(conn, *FD, "band-13", limit=24)
    assert [r["start_time"] for r in rows] == times[::-1][:24]
    assert {r["key"] for r in rows} == {"band-13"}  # other products in the scans excluded


def test_loop_frames_bounded_by_end(conn):
    times = _b13_series(conn, 30)
    end = times[-10]
    rows = db.loop_frames(conn, *FD, "band-13", end=end, limit=24)
    assert rows[0]["start_time"] == end
    assert [r["start_time"] for r in rows] == times[:-9][::-1][:24]


def test_loop_frames_visible_only_and_short(conn):
    times = _b13_series(conn, 5)
    for status, t in (("pending", "2026-12-11T00:00:20Z"), ("error", "2026-12-11T01:00:20Z")):
        add_product(conn, add_scan(conn, *FD, t), B13, status=status)
    rows = db.loop_frames(conn, *FD, "band-13", limit=24)
    assert [r["start_time"] for r in rows] == times[::-1]
    assert db.loop_frames(conn, *M1, "band-13", limit=24) == []


def test_emwin_loop_frames_same_time_pair(conn):
    add_emwin(conn, "RADALLAK", "2026-11-20T20:00:00Z", "001000")
    add_emwin(conn, "RADALLAK", T, "002138")
    add_emwin(conn, "RADALLAK", T, "002141")
    add_emwin(conn, "RADALLAK", "2026-11-20T22:00:00Z", "002300", status="error")
    live = db.emwin_loop_frames(conn, "radallak", limit=24)
    assert [r["seq"] for r in live] == ["002141", "002138", "001000"]
    anchored = db.emwin_loop_frames(conn, "radallak", end=(T, "002138"), limit=24)
    assert [r["seq"] for r in anchored] == ["002138", "001000"]
    assert [r["seq"] for r in db.emwin_loop_frames(conn, "radallak", limit=2)] == [
        "002141",
        "002138",
    ]


def test_emwin_loop_frames_lrit(conn):
    for t in ("2026-11-20T00:00:00Z", "2026-11-20T06:00:00Z", "2026-11-20T12:00:00Z"):
        add_emwin(conn, "pac24_latestBW", t, "", source="lrit")
    rows = db.emwin_loop_frames(conn, "lrit-pac24", end=("2026-11-20T06:00:00Z", ""), limit=24)
    assert [r["issued_time"] for r in rows] == ["2026-11-20T06:00:00Z", "2026-11-20T00:00:00Z"]


# ------------------------------------------------------------------ EMWIN text queries


def test_migration_4_adds_text_table_to_a_version_3_database(tmp_path):
    c = db.connect(tmp_path / "index.sqlite3")
    c.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for number, sql in enumerate(db.MIGRATIONS[:3], start=1):
        for statement in db._split_sql(sql):
            c.execute(statement)
        c.execute("INSERT INTO schema_version (version) VALUES (?)", (number,))
    add_emwin(c, "RADALLAK", T, "002141")
    assert db.migrate(c) == len(db.MIGRATIONS)
    assert c.execute("SELECT COUNT(*) FROM emwin_text").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM emwin_images").fetchone()[0] == 1  # untouched
    add_text(c, "ZFPINDIN", "2026-12-11T11:14:53Z", "428726")
    with pytest.raises(Exception, match="UNIQUE"):
        add_text(c, "ZFPINDIN", "2026-12-11T11:14:53Z", "428726")
    c.close()


def test_migration_5_adds_end_time_to_a_version_4_database(tmp_path):
    c = db.connect(tmp_path / "index.sqlite3")
    c.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for number, sql in enumerate(db.MIGRATIONS[:4], start=1):
        for statement in db._split_sql(sql):
            c.execute(statement)
        c.execute("INSERT INTO schema_version (version) VALUES (?)", (number,))
    # Rows as the earlier version left them: read, with no end time recorded.
    for seq, status in (("428726", "ready"), ("428730", "hidden"), ("428734", "error")):
        c.execute(
            "INSERT INTO emwin_text (product_id, key, type, office, suffix, issued_time, seq, "
            "src_relpath, src_size, src_mtime_ns, prefixes, status) "
            "VALUES ('ZFPINDIN', 'zfpindin', 'ZFP', 'IND', 'IN', '2026-12-11T11:14:53Z', ?, "
            "?, 1, 1, 'IN', ?)",
            (seq, f"EMWIN/Text/{seq}.txt", status),
        )
    assert db.migrate(c) == len(db.MIGRATIONS)
    rows = c.execute(
        "SELECT status, prefixes, expires_time, read_version FROM emwin_text ORDER BY seq"
    ).fetchall()
    assert [tuple(r) for r in rows] == [
        ("ready", "IN", None, 0),
        ("hidden", "IN", None, 0),
        ("error", "IN", None, 0),
    ]
    # Still visible, and read as a bulletin with no end time.
    assert db.newest_text(c, "zfpindin")["expires_time"] is None
    c.close()


def test_migrations_hold_one_statement_per_semicolon():
    # migrate() splits on ";", so one inside a comment would cut a statement in two.
    for sql in db.MIGRATIONS:
        for statement in db._split_sql(sql):
            assert statement.split(None, 1)[0].upper() in {"CREATE", "ALTER", "UPDATE", "DROP"}


W = "2026-12-11T08:47:06Z"


@pytest.fixture
def text(conn):
    add_text(conn, "WSWMFROR", W, "421240", headline="LATER")
    add_text(conn, "WSWMFROR", W, "421236", headline="EARLIER")
    add_text(conn, "WSWMFROR", "2026-12-11T10:00:00Z", "430000", status="pending")
    add_text(conn, "WSWMFROR", "2026-12-11T09:00:00Z", "425000", status="hidden")
    add_text(conn, "WSWMFROR", "2026-12-11T08:00:00Z", "420000", status="error")
    add_text(conn, "WSWMFROR", "2026-12-10T08:00:00Z", "300000")
    add_text(conn, "ZFPINDIN", "2026-12-11T11:14:53Z", "428726")
    add_text(conn, "AFDINDIN", "2026-12-11T11:00:00Z", "428000", status="hidden")
    return conn


def test_text_history_orders_same_time_pair_by_seq(text):
    rows = db.list_text(text, "wswmfror")
    assert [(r["issued_time"], r["seq"]) for r in rows] == [
        (W, "421240"),
        (W, "421236"),
        ("2026-12-10T08:00:00Z", "300000"),
    ]  # pending, hidden and error rows never appear
    assert [r["seq"] for r in db.list_text(text, "wswmfror", date="2026-12-10")] == ["300000"]
    assert [r["seq"] for r in db.list_text(text, "wswmfror", limit=1, offset=1)] == ["421236"]


def test_text_neighbor_steps_through_same_time_pair(text):
    newer = db.text_neighbor(text, "wswmfror", W, "421236", "newer")
    assert (newer["issued_time"], newer["seq"]) == (W, "421240")
    assert db.text_neighbor(text, "wswmfror", W, "421240", "newer") is None  # hidden, pending
    assert db.text_neighbor(text, "wswmfror", W, "421236", "older")["seq"] == "300000"


def test_text_index_and_lookup_visible_only(text):
    index = {
        r["key"]: (r["issued_time"], r["seq"], r["headline"]) for r in db.text_product_index(text)
    }
    assert index == {
        "wswmfror": (W, "421240", "LATER"),
        "zfpindin": ("2026-12-11T11:14:53Z", "428726", None),
    }  # afdindin has only a hidden bulletin
    assert db.get_text(text, "wswmfror", W, "421236")["headline"] == "EARLIER"
    assert db.get_text(text, "wswmfror", "2026-12-11T09:00:00Z", "425000") is None
    assert db.newest_text(text, "wswmfror")["seq"] == "421240"
    assert db.newest_text(text, "afdindin") is None
    row = db.get_text(text, "zfpindin", "2026-12-11T11:14:53Z", "428726")
    assert (row["type"], row["office"], row["suffix"]) == ("ZFP", "IND", "IN")


# ---------------------------------------------------------------- DCS gauge messages

RIVER = "244412c2"
RAIN = "244661a6"


def test_migration_6_adds_dcs_table_to_a_version_5_database(tmp_path):
    c = db.connect(tmp_path / "index.sqlite3")
    c.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for number, sql in enumerate(db.MIGRATIONS[:5], start=1):
        for statement in db._split_sql(sql):
            c.execute(statement)
        c.execute("INSERT INTO schema_version (version) VALUES (?)", (number,))
    add_text(c, "ZFPINDIN", "2026-12-11T11:14:53Z", "428726")
    add_emwin(c, "RADALLAK", T, "002141")
    assert db.migrate(c) == len(db.MIGRATIONS) == 6
    assert c.execute("SELECT COUNT(*) FROM dcs_messages").fetchone()[0] == 0
    assert c.execute("SELECT COUNT(*) FROM emwin_text").fetchone()[0] == 1  # untouched
    assert c.execute("SELECT COUNT(*) FROM emwin_images").fetchone()[0] == 1
    add_dcs(c, RIVER, "2026-12-11T10:09:30Z", [13.55])
    with pytest.raises(Exception, match="UNIQUE"):
        add_dcs(c, RIVER, "2026-12-11T10:09:30Z", [13.55])
    c.close()


def test_dcs_window_returns_read_rows_of_every_kind_in_range(conn):
    add_dcs(conn, RIVER, "2026-11-11T23:59:59Z", [1.0])  # before the window
    add_dcs(conn, RIVER, "2026-11-12T00:00:00Z", [2.0])
    add_dcs(conn, RIVER, "2026-12-11T10:09:30Z", [13.55, 13.53])
    add_dcs(conn, RAIN, "2026-12-11T10:31:03Z", kind="missed")
    add_dcs(conn, RAIN, "2026-12-11T09:31:03Z")  # other
    add_dcs(conn, RIVER, "2026-12-11T12:00:00Z", [3.0])  # exactly at the end
    add_dcs(conn, RIVER, "2026-12-11T12:00:01Z", [4.0])  # after the end
    add_dcs(conn, RIVER, "2026-12-11T11:09:30Z", [9.0], status="error")
    rows = db.dcs_window(conn, "2026-11-12T00:00:00Z", "2026-12-11T12:00:00Z")
    assert [(r["address"], r["carrier_time"], r["kind"]) for r in rows] == [
        (RIVER, "2026-11-12T00:00:00Z", "data"),
        (RAIN, "2026-12-11T09:31:03Z", "other"),
        (RIVER, "2026-12-11T10:09:30Z", "data"),
        (RAIN, "2026-12-11T10:31:03Z", "missed"),
        (RIVER, "2026-12-11T12:00:00Z", "data"),
    ]
    row = rows[2]
    assert (row["code"], row["newest_time"], row["interval_minutes"], row["readings"]) == (
        "HG",
        "2026-12-11T10:00:00Z",
        15,
        "[13.55, 13.53]",
    )
    assert row["station_name"] == "TENNESSEE RIVER AT CHATTANOOGA"
    assert row["measure_name"] == "Height, river stage"


def test_dcs_window_ignores_unread_rows(conn):
    conn.execute(
        "INSERT INTO dcs_messages (src_relpath, src_size, src_mtime_ns) VALUES ('DCS/a', 1, 1)"
    )
    assert db.dcs_window(conn, "0000", "9999") == []


def test_dcs_window_uses_the_time_index(conn):
    plan = conn.execute(
        "EXPLAIN QUERY PLAN SELECT d.kind FROM dcs_messages d INDEXED BY dcs_by_time "
        "WHERE d.carrier_time >= ? AND d.carrier_time <= ? AND d.status = 'ready'",
        ("a", "b"),
    ).fetchall()
    assert any("dcs_by_time" in r["detail"] for r in plan)
    # The query the page runs names that index.
    import inspect

    assert "INDEXED BY dcs_by_time" in inspect.getsource(db.dcs_window)


def test_dcs_baseline_is_the_newest_data_row_before_the_start(conn):
    start = "2026-11-12T00:00:00Z"
    assert db.dcs_baseline(conn, RAIN, "PC", start) is None
    add_dcs(conn, RAIN, "2026-11-09T10:31:03Z", [5.0], code="PC")
    add_dcs(conn, RAIN, "2026-11-10T10:31:03Z", [5.5], code="PC")
    add_dcs(conn, RAIN, "2026-11-11T10:31:03Z", kind="missed")
    add_dcs(conn, RAIN, "2026-11-11T11:31:03Z", [6.0], code="PC", status="error")
    add_dcs(conn, RAIN, "2026-11-12T00:00:00Z", [7.0], code="PC")  # not before the start
    add_dcs(conn, RIVER, "2026-11-11T23:09:30Z", [13.0])  # another station
    row = db.dcs_baseline(conn, RAIN, "PC", start)
    assert (row["carrier_time"], row["readings"]) == ("2026-11-10T10:31:03Z", "[5.5]")
    # A newer message with another code is passed over, and a code never sent finds nothing.
    add_dcs(conn, RAIN, "2026-11-11T22:31:03Z", [1.0], code="HG")
    assert db.dcs_baseline(conn, RAIN, "PC", start)["carrier_time"] == "2026-11-10T10:31:03Z"
    assert db.dcs_baseline(conn, RAIN, "HG", start)["readings"] == "[1.0]"
    assert db.dcs_baseline(conn, RAIN, "TW", start) is None
