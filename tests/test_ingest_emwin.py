"""EMWIN images and LRIT charts in the ingest pipeline (change add-emwin-images)."""

from __future__ import annotations

import logging
import os
import shutil
from pathlib import Path

from sat_datasite import db, ingest
from sat_datasite.derivatives import Job
from sat_datasite.ingest import Ingestor, InlineExecutor
from sat_datasite.naming import EMWIN_PRODUCTS
from tests.conftest import (
    EMWIN_NWS,
    LRIT_PAC24,
    NOW,
    OLD_MTIME,
    RADALLAK_A,
    RADREFUS_TRUNC,
    write_image,
    write_png,
)
from tests.dbseed import add_product, add_scan


def inline(settings, clock=lambda: NOW, **kw):
    return Ingestor(settings, clock=clock, executor_factory=lambda n: InlineExecutor(), **kw)


def process_all(ing):
    while ing.fill():
        ing.collect(None)


def _add_emwin_row(conn, row_id: int, relpath: str, mtime_ns: int) -> None:
    conn.execute(
        "INSERT INTO emwin_images (id, source, product_id, key, issued_time, seq, dir_relpath, "
        "src_relpath, src_size, src_mtime_ns) VALUES (?, 'emwin', 'RADALLAK', 'radallak', "
        "'2026-11-20T21:15:29Z', ?, 'EMWIN/NWS', ?, 1, ?)",
        (row_id, f"{row_id:06d}", relpath, mtime_ns),
    )


def test_emwin_job_never_touches_the_same_id_product(settings, tree):
    ing = inline(settings)
    scan = add_scan(ing.conn, "GOES-19", "Full Disk", "2026-12-11T00:00:00Z")
    pid = add_product(ing.conn, scan, "G19_13_20261211T000000Z.png", status="ready")
    good = tree.root / EMWIN_NWS / RADALLAK_A
    bad = tree.root / EMWIN_NWS / RADREFUS_TRUNC
    _add_emwin_row(ing.conn, pid, f"{EMWIN_NWS}/{RADALLAK_A}", os.stat(good).st_mtime_ns)
    _add_emwin_row(ing.conn, pid + 1, f"{EMWIN_NWS}/{RADREFUS_TRUNC}", os.stat(bad).st_mtime_ns)
    pid2 = add_product(ing.conn, scan, "G19_2_20261211T000000Z.png", status="ready")
    assert pid2 == pid + 1  # both EMWIN rows share an id with a ready product

    out = settings.derivatives_dir / "emwin" / "test"
    jobs = [
        Job(
            pid,
            str(good),
            os.stat(good).st_mtime_ns,
            str(out),
            "radallak",
            32,
            128,
            table="emwin_images",
        ),
        Job(
            pid + 1,
            str(bad),
            os.stat(bad).st_mtime_ns,
            str(out),
            "radrefus",
            32,
            128,
            table="emwin_images",
        ),
    ]
    ing.due_jobs = lambda limit: jobs[:limit]
    assert ing.fill() == 2
    ing.collect(None)

    st = dict(ing.conn.execute("SELECT id, status FROM emwin_images").fetchall())
    assert st == {pid: "ready", pid + 1: "error"}
    prods = dict(ing.conn.execute("SELECT id, status FROM products").fetchall())
    assert prods == {pid: "ready", pid2: "ready"}
    ing.close()


# ------------------------------------------------------------------ indexing and processing


def statuses(conn, table):
    return dict(conn.execute(f"SELECT status, COUNT(*) FROM {table} GROUP BY status").fetchall())


def test_run_once_processes_emwin_and_imagery(settings):
    inline(settings).run_once()
    conn = db.connect(settings.db_path)
    assert statuses(conn, "emwin_images") == {"ready": 9, "error": 1}
    assert statuses(conn, "products") == {"ready": 12, "error": 1}
    bad = conn.execute("SELECT src_relpath FROM emwin_images WHERE status='error'").fetchone()[0]
    assert bad.endswith(RADREFUS_TRUNC)
    rows = {r["src_relpath"]: dict(r) for r in conn.execute("SELECT * FROM emwin_images")}
    a = rows[f"{EMWIN_NWS}/{RADALLAK_A}"]
    assert (a["source"], a["key"], a["issued_time"], a["seq"], a["dir_relpath"]) == (
        "emwin",
        "radallak",
        "2026-11-20T21:15:29Z",
        "002138",
        "EMWIN/NWS",
    )
    assert a["thumb_relpath"].startswith("derivatives/emwin/radallak/20261120T211529Z-002138/")
    lrit = rows[f"IMAGES/{LRIT_PAC24}"]
    assert (lrit["source"], lrit["key"], lrit["seq"], lrit["dir_relpath"]) == (
        "lrit",
        "lrit-pac24",
        "",
        "IMAGES",
    )
    assert {r["key"] for r in rows.values() if r["product_id"].startswith("IMGFNT")} == {"imgfnt"}
    conn.close()


def test_second_pass_finds_nothing_new(settings):
    ing = inline(settings)
    first = ing.walk_and_index()
    second = ing.walk_and_index()
    assert (first.emwin_new, second.emwin_new, second.emwin_changed) == (10, 0, 0)
    assert (first.new, second.new) == (13, 0)
    ing.close()


def test_changed_emwin_file_is_reprocessed(settings, tree):
    ing = inline(settings)
    ing.walk_and_index()
    process_all(ing)
    path = tree.root / EMWIN_NWS / RADALLAK_A
    old = ing.conn.execute(
        "SELECT thumb_relpath FROM emwin_images WHERE src_relpath = ?",
        (f"{EMWIN_NWS}/{RADALLAK_A}",),
    ).fetchone()[0]
    os.utime(path, (OLD_MTIME + 10, OLD_MTIME + 10))
    stats = ing.walk_and_index()
    assert stats.emwin_changed == 1
    assert not (settings.cache_dir / old).exists()
    process_all(ing)
    row = ing.conn.execute(
        "SELECT status, thumb_relpath FROM emwin_images WHERE src_relpath = ?",
        (f"{EMWIN_NWS}/{RADALLAK_A}",),
    ).fetchone()
    assert row["status"] == "ready" and row["thumb_relpath"] != old
    ing.close()


def test_key_conflict_skips_file_without_failing_the_pass(settings, tree, monkeypatch, caplog):
    monkeypatch.setitem(EMWIN_PRODUCTS, "foo_latest", ("lrit-foo", "Marine", "Foo"))
    monkeypatch.setitem(EMWIN_PRODUCTS, "foo_latestBW", ("lrit-foo", "Marine", "Foo BW"))
    write_image(tree.images / "20261120120000-foo_latest.lrit.gif", "GIF", "P", 0)
    write_image(tree.images / "20261120120000-foo_latestBW.lrit.gif", "GIF", "P", 0)
    write_png(
        tree.scan("GOES-19", "Full Disk", "2026-12-11_10-50-20") / "G19_13_20261211T105020Z.png"
    )
    ing = inline(settings)
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    assert stats.emwin_new == 11  # 10 fixture files + one of the two foo charts
    assert stats.new == 14  # the imagery update in the same transaction committed
    n_foo = ing.conn.execute("SELECT COUNT(*) FROM emwin_images WHERE key='lrit-foo'").fetchone()[0]
    assert n_foo == 1
    warnings = [r for r in caplog.records if "same time and sequence" in r.getMessage()]
    assert len(warnings) == 1
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        again = ing.walk_and_index()
    assert again.emwin_new == 0
    assert not [r for r in caplog.records if "same time and sequence" in r.getMessage()]
    ing.close()


def test_catalog_key_change_rekeys_at_startup(settings, monkeypatch):
    inline(settings).run_once()
    monkeypatch.setitem(EMWIN_PRODUCTS, "RADALLAK", ("akradar", "Radar", "Alaska radar"))
    ing = inline(settings)
    rows = ing.conn.execute(
        "SELECT key, status FROM emwin_images WHERE product_id = 'RADALLAK'"
    ).fetchall()
    assert {tuple(r) for r in rows} == {("akradar", "ready")}
    assert len(rows) == 3
    ing.close()


def test_catalog_key_change_that_would_collide_is_skipped(settings, tree, monkeypatch, caplog):
    # An unknown variant of a known chart at the same time gets its own fallback key...
    write_image(tree.images / "20261120120000-pac24_latest.lrit.gif", "GIF", "P", 0)
    inline(settings).run_once()
    # ...until the catalog maps it onto the known chart's key, which would collide.
    monkeypatch.setitem(EMWIN_PRODUCTS, "pac24_latest", ("lrit-pac24", "Marine", "Pac 24"))
    with caplog.at_level(logging.WARNING):
        ing = inline(settings)
    key = ing.conn.execute(
        "SELECT key FROM emwin_images WHERE product_id = 'pac24_latest'"
    ).fetchone()[0]
    assert key == "lrit-pac24-latest"
    assert any("kept their old key" in r.getMessage() for r in caplog.records)
    ing.close()


def test_due_jobs_interleave_by_time(settings, tree):
    ing = inline(settings)
    ing.walk_and_index()
    # Imagery (2026-12-11) is newer than every fixture EMWIN image (2026-11-20).
    assert ing.due_jobs(1)[0].table == "products"
    newer = "Z_QABA00KWBC120000_C_KWIN_20261212000000_009999-3-RADALLAK.GIF"
    write_image(tree.root / EMWIN_NWS / newer, "GIF", "P", 0)
    ing.walk_and_index()
    job = ing.due_jobs(1)[0]
    assert (job.table, os.path.basename(job.src_path)) == ("emwin_images", newer)
    assert job.out_dir.endswith("derivatives/emwin/radallak/20261212T000000Z-009999")
    ing.close()


def test_recover_covers_both_tables(settings):
    inline(settings).run_once()
    conn = db.connect(settings.db_path)
    kept = [
        r[0]
        for r in conn.execute(
            "SELECT thumb_relpath FROM emwin_images WHERE thumb_relpath IS NOT NULL"
        )
    ]
    conn.execute("UPDATE emwin_images SET status='processing' WHERE product_id='G10FDIUS'")
    conn.execute("UPDATE products SET status='processing' WHERE key='band-2'")
    conn.close()
    orphan = settings.derivatives_dir / "emwin" / "radallak" / "x" / "radallak.thumb.1.webp"
    orphan.parent.mkdir(parents=True)
    orphan.write_bytes(b"x")
    ing = inline(settings)
    assert not orphan.exists()
    assert all((settings.cache_dir / k).exists() for k in kept)
    assert (
        ing.conn.execute("SELECT status FROM emwin_images WHERE product_id='G10FDIUS'").fetchone()[
            0
        ]
        == "pending"
    )
    assert "processing" not in statuses(ing.conn, "products")
    ing.close()


# ------------------------------------------------------------------ removal and delete guard


def _ready(settings):
    ing = inline(settings)
    ing.walk_and_index()
    process_all(ing)
    return ing


def _count(ing, where="1"):
    return ing.conn.execute(f"SELECT COUNT(*) FROM emwin_images WHERE {where}").fetchone()[0]


def test_deleted_emwin_file_is_removed_with_derivatives(settings, tree):
    ing = _ready(settings)
    rel = f"{EMWIN_NWS}/{RADALLAK_A}"
    thumb, display = ing.conn.execute(
        "SELECT thumb_relpath, display_relpath FROM emwin_images WHERE src_relpath = ?", (rel,)
    ).fetchone()
    (tree.root / rel).unlink()
    stats = ing.walk_and_index()
    assert stats.emwin_removed == 1
    assert _count(ing, f"src_relpath = '{rel}'") == 0
    assert not (settings.cache_dir / thumb).exists()
    assert not (settings.cache_dir / display).exists()
    ing.close()


def test_unlistable_emwin_folder_keeps_its_images(settings, tree, monkeypatch, caplog):
    ing = _ready(settings)
    before = _count(ing, "dir_relpath = 'EMWIN/GOES'")
    real = ingest._scandir

    def failing(path):
        return None if Path(path).name == "GOES" else real(path)

    monkeypatch.setattr(ingest, "_scandir", failing)
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    assert stats.emwin_removed == 0
    assert _count(ing, "dir_relpath = 'EMWIN/GOES'") == before == 1
    assert "EMWIN/GOES/ is missing or unreadable" in caplog.text
    ing.close()


def test_deleted_emwin_folder_keeps_its_images(settings, tree, caplog):
    ing = _ready(settings)
    shutil.rmtree(tree.emwin / "GOES")
    shutil.rmtree(tree.emwin / "Text")  # had no indexed images: no image warning for it
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    assert stats.emwin_removed == 0
    assert _count(ing, "dir_relpath = 'EMWIN/GOES'") == 1
    assert "EMWIN/GOES/ is missing or unreadable" in caplog.text
    # Its one indexed bulletin is kept by the text guard, which says so in its own words.
    assert "EMWIN/Text/ is missing or unreadable; keeping its indexed EMWIN images" not in (
        caplog.text
    )
    assert "EMWIN/Text/ is missing or unreadable; keeping its indexed text bulletins" in caplog.text
    ing.close()


def test_bulk_deletion_guarded_per_folder(settings, tree, caplog):
    goes = tree.emwin / "GOES"
    for i in range(3):  # GOES holds 4 images, so deleting one is 25% of the folder
        name = f"Z_EIPZ00KWBC201200_C_KWIN_2026112012{i:02d}30_00126{i}-4-G10FDIUS.JPG"
        write_image(goes / name, "JPEG", "RGB", (40, 80, 160))
    ing = _ready(settings)
    nws_rows = [
        r[0]
        for r in ing.conn.execute(
            "SELECT src_relpath FROM emwin_images WHERE dir_relpath = 'EMWIN/NWS'"
        )
    ]
    assert len(nws_rows) == 8
    for rel in nws_rows:  # 7 of 8 NWS images disappear: more than the 0.5 fraction
        if not rel.endswith(RADALLAK_A):
            (tree.root / rel).unlink()
    next(goes.iterdir()).unlink()
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    assert stats.emwin_removal_skipped == 7
    assert _count(ing, "dir_relpath = 'EMWIN/NWS'") == 8
    assert stats.emwin_removed == 1
    assert _count(ing, "dir_relpath = 'EMWIN/GOES'") == 3
    assert "delete guard" in caplog.text and "EMWIN/NWS/" in caplog.text
    ing.close()


def test_emwin_and_imagery_guards_are_independent(settings, tree):
    ing = _ready(settings)
    shutil.move(tree.emwin / "NWS", tree.root / "NWS.moved")
    (tree.emwin / "NWS").mkdir()
    stats = ing.walk_and_index()
    assert (stats.removed, stats.removal_skipped) == (0, 0)
    assert stats.emwin_removal_skipped == 8
    ing.close()
    (tree.emwin / "NWS").rmdir()
    shutil.move(tree.root / "NWS.moved", tree.emwin / "NWS")

    ing = _ready(settings)
    for p in tree.images.rglob("*.png"):
        p.unlink()
    stats = ing.walk_and_index()
    assert stats.removal_skipped > 0
    assert (stats.emwin_removed, stats.emwin_removal_skipped) == (0, 0)
    ing.close()
