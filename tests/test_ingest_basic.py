"""Discovery, diff and the minimal end-to-end pass (tasks 4.1, 4.3, 4.4)."""

import os
import subprocess
import sys

from sat_datasite import db
from sat_datasite.ingest import InlineExecutor, Ingestor, walk
from tests.conftest import NOW, OLD_MTIME, build_tree, write_png


def make_ingestor(settings, clock=lambda: NOW, **kw):
    return Ingestor(settings, clock=clock, executor_factory=lambda n: InlineExecutor(), **kw)


def products(conn):
    return {
        r["src_relpath"]: dict(r)
        for r in conn.execute(
            "SELECT p.*, s.satellite, s.sector, s.start_time FROM products p "
            "JOIN scans s ON s.id = p.scan_id"
        )
    }


def test_fixture_tree_builds(tmp_path):
    t = build_tree(tmp_path)
    assert (t.images / "GOES-19" / "Full Disk" / "2026-12-11_10-00-20" / "product.cbor").exists()
    assert (t.images / "abc.lrit.gif").exists()


def test_walk_finds_only_layout_conforming_products(tree):
    result = walk(tree.root)
    assert result.images_ok
    names = {os.path.basename(r) for r in result.files}
    assert "G19_7_20261211T101020Z_1.png" not in names
    assert "product.cbor" not in names
    assert not any("not-a-scan" in r for r in result.files)
    assert not any("Unknown" in r for r in result.files)
    assert ("GOES-19", "Full Disk") in result.listed_sectors
    assert len(result.files) == 10


def test_new_scan_discovered_with_utc_start(settings):
    ing = make_ingestor(settings)
    ing.walk_and_index()
    row = ing.conn.execute(
        "SELECT * FROM scans WHERE satellite='GOES-19' AND sector='Full Disk' "
        "AND start_time='2026-12-11T10:00:20Z'"
    ).fetchone()
    assert row is not None
    ing.close()


def test_late_file_added_to_existing_scan(settings, tree):
    ing = make_ingestor(settings)
    ing.walk_and_index()
    n_scans = ing.conn.execute("SELECT COUNT(*) FROM scans").fetchone()[0]
    late = tree.scan("GOES-19", "Full Disk", "2026-12-11_10-00-20") / "abi_Cloud_Top_IR.png"
    write_png(late, mode="RGB")
    stats = ing.walk_and_index()
    assert stats.new == 1
    assert ing.conn.execute("SELECT COUNT(*) FROM scans").fetchone()[0] == n_scans
    p = products(ing.conn)[str(late.relative_to(tree.root))]
    assert p["start_time"] == "2026-12-11T10:00:20Z"
    ing.close()


def test_changed_size_or_mtime_detected(settings, tree):
    ing = make_ingestor(settings)
    ing.walk_and_index()
    f = tree.scan("GOES-19", "Full Disk", "2026-12-11_10-00-20") / "G19_13_20261211T100020Z.png"
    write_png(f, size=(70, 70), mtime=OLD_MTIME + 5)
    stats = ing.walk_and_index()
    assert stats.changed == 1
    assert products(ing.conn)[str(f.relative_to(tree.root))]["src_mtime_ns"] == (OLD_MTIME + 5) * 10**9
    ing.close()


def test_fresh_file_not_visible_until_settled(settings, tree):
    now = [float(OLD_MTIME + 10)]
    f = write_png(
        tree.scan("GOES-19", "Full Disk", "2026-12-11_11-00-20") / "G19_13_20261211T110020Z.png",
        mtime=OLD_MTIME,
    )
    rel = str(f.relative_to(tree.root))
    ing = make_ingestor(settings, clock=lambda: now[0])
    ing.walk_and_index()
    while ing.fill():
        ing.collect(None)
    assert products(ing.conn)[rel]["status"] == "pending"
    now[0] = OLD_MTIME + settings.settle_seconds + 1
    while ing.fill():
        ing.collect(None)
    assert products(ing.conn)[rel]["status"] == "ready"
    ing.close()


def test_run_once_produces_ready_rows(settings):
    make_ingestor(settings).run_once()
    conn = db.connect(settings.db_path)
    by_status = dict(conn.execute("SELECT status, COUNT(*) FROM products GROUP BY status").fetchall())
    assert by_status.get("ready", 0) >= 9
    assert by_status.get("error") == 1  # the truncated PNG
    last = db.get_state(conn, "last_pass_at")
    assert last is not None


def test_cli_ingest_once(settings, tmp_path):
    env = dict(
        os.environ,
        SATDS_DATA_DIR=str(settings.data_dir),
        SATDS_CACHE_DIR=str(settings.cache_dir),
        SATDS_DB_PATH=str(settings.db_path),
        SATDS_SETTLE_SECONDS="0",
        SATDS_INGEST_WORKERS="2",
    )
    proc = subprocess.run(
        [sys.executable, "-m", "sat_datasite.cli", "ingest", "--once"],
        env=env,
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr
    assert "pass done" in proc.stderr
    assert "idle" in proc.stderr
    assert "failed to process" in proc.stderr  # truncated PNG logged
    conn = db.connect(settings.db_path)
    ready = conn.execute("SELECT COUNT(*) FROM products WHERE status='ready'").fetchone()[0]
    assert ready >= 9
