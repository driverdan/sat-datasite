"""Discovery, diff and the minimal end-to-end pass (tasks 4.1, 4.3, 4.4)."""

import logging
import os
import shutil
import subprocess
import sys

from sat_datasite import db
from sat_datasite.ingest import Ingestor, InlineExecutor, walk
from tests.conftest import (
    EMWIN_NWS,
    LRIT_PAC24,
    NOW,
    OLD_MTIME,
    RADALLAK_A,
    RADALLAK_B,
    RADALLAK_LINK,
    build_tree,
    write_png,
)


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
    assert ("IMAGES", "GOES-19", "Full Disk") in result.listed_sectors
    assert ("L2", "GOES-19", "Full Disk") in result.listed_sectors
    assert result.ok_roots == {"IMAGES", "L2"}
    assert "product.cbor" not in names
    assert not any(r.startswith("L2/") and "G19_13_" in r for r in result.files)
    assert len(result.files) == 13


def test_walk_finds_emwin_images_and_lrit_charts(tree):
    result = walk(tree.root)
    rels = set(result.emwin_files)
    assert len(rels) == 10
    assert f"{EMWIN_NWS}/{RADALLAK_A}" in rels and f"{EMWIN_NWS}/{RADALLAK_B}" in rels
    assert f"{EMWIN_NWS}/{RADALLAK_LINK}" in rels
    assert f"IMAGES/{LRIT_PAC24}" in rels
    assert not any("Text/" in r or r.endswith("notes.bin") or "abc.lrit" in r for r in rels)
    assert result.listed_emwin_dirs == {"EMWIN/NWS", "EMWIN/GOES", "EMWIN/Text", "IMAGES"}
    lrit = result.emwin_files[f"IMAGES/{LRIT_PAC24}"]
    assert (lrit.dir_relpath, lrit.name.source, lrit.name.seq) == ("IMAGES", "lrit", "")
    a = result.emwin_files[f"{EMWIN_NWS}/{RADALLAK_A}"]
    assert (a.dir_relpath, a.name.product_id, a.name.seq) == ("EMWIN/NWS", "RADALLAK", "002138")
    assert len(result.files) == 13  # imagery unchanged


def test_walk_without_emwin_is_silent(tree, caplog):
    shutil.rmtree(tree.emwin)
    with caplog.at_level(logging.WARNING):
        result = walk(tree.root)
    assert not caplog.records
    assert set(result.emwin_files) == {f"IMAGES/{LRIT_PAC24}"}
    assert result.listed_emwin_dirs == {"IMAGES"}


def test_new_scan_discovered_with_utc_start(settings):
    ing = make_ingestor(settings)
    ing.walk_and_index()
    row = ing.conn.execute(
        "SELECT * FROM scans WHERE satellite='GOES-19' AND sector='Full Disk' "
        "AND start_time='2026-12-11T10:00:20Z'"
    ).fetchone()
    assert row is not None
    ing.close()


def test_l2_products_indexed_under_imagery_sector(settings):
    ing = make_ingestor(settings)
    ing.walk_and_index()
    rows = {
        r["key"]: r
        for r in ing.conn.execute(
            "SELECT p.*, s.satellite, s.sector, s.start_time, s.dir_relpath FROM products p "
            "JOIN scans s ON s.id = p.scan_id WHERE p.kind = 'derived'"
        )
    }
    assert set(rows) == {"tpw", "acha", "xyz"}
    acha = rows["acha"]
    assert (acha["satellite"], acha["sector"], acha["start_time"]) == (
        "GOES-19",
        "Full Disk",
        "2026-12-11T10:40:20Z",
    )
    assert rows["tpw"]["description"] == "Total Precipitable Water"
    assert rows["xyz"]["description"] == ""
    ing.close()


def test_same_start_time_in_both_roots(settings):
    ing = make_ingestor(settings)
    ing.walk_and_index()
    scans = ing.conn.execute(
        "SELECT s.dir_relpath, p.key FROM scans s JOIN products p ON p.scan_id = s.id "
        "WHERE s.satellite = 'GOES-19' AND s.sector = 'Full Disk' "
        "AND s.start_time = '2026-12-11T10:00:20Z' ORDER BY s.dir_relpath, p.key"
    ).fetchall()
    assert [tuple(r) for r in scans] == [
        ("IMAGES/GOES-19/Full Disk/2026-12-11_10-00-20", "abi-false-color"),
        ("IMAGES/GOES-19/Full Disk/2026-12-11_10-00-20", "band-13"),
        ("L2/GOES-19/Full Disk/2026-12-11_10-00-20", "tpw"),
    ]
    ing.close()


def test_no_l2_dir_is_not_an_error(settings, tree, caplog):
    shutil.rmtree(tree.l2)
    ing = make_ingestor(settings)
    with caplog.at_level(logging.WARNING):
        ing.walk_and_index()
    assert "L2" not in caplog.text
    assert ing.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == 10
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
    assert (
        products(ing.conn)[str(f.relative_to(tree.root))]["src_mtime_ns"] == (OLD_MTIME + 5) * 10**9
    )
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
    by_status = dict(
        conn.execute("SELECT status, COUNT(*) FROM products GROUP BY status").fetchall()
    )
    assert by_status.get("ready", 0) == 12
    assert by_status.get("error") == 1  # the truncated PNG
    last = db.get_state(conn, "last_pass_at")
    assert last is not None


def test_cli_ingest_once(settings, tmp_path):
    env = dict(
        os.environ,
        SATDS_SATDUMP_DIR=str(settings.satdump_dir),
        SATDS_DATA_DIR=str(settings.data_dir),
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


def test_jobs_carry_lut_for_known_derived_products(settings):
    ing = make_ingestor(settings)
    ing.walk_and_index()
    jobs = {j.key: j for j in ing.due_jobs(100)}
    assert jobs["tpw"].lut is not None and jobs["tpw"].lut.endswith("/static/lut/tpw.png")
    assert os.path.isfile(jobs["tpw"].lut)
    assert jobs["acha"].lut.endswith("/acha.png")
    assert jobs["xyz"].lut is None
    assert jobs["band-13"].lut is None
    assert jobs["abi-false-color"].lut is None
    ing.close()
