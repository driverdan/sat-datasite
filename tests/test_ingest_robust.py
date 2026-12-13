"""Ingest robustness: derivatives, errors, replacement, removal guard, pool, recovery, health."""

import hashlib
import logging
import os
import shutil
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path

import pytest
from PIL import Image

from sat_datasite import db
from sat_datasite.derivatives import Job, _lut_palette, _resized, colorize, make_derivatives
from sat_datasite.ingest import (
    MAX_WORKER_DEATHS,
    Ingestor,
    InlineExecutor,
    ingest_health,
    process_pool_factory,
)
from sat_datasite.naming import lut_path
from tests.conftest import NOW, OLD_MTIME, make_settings, write_png

FD10 = ("GOES-19", "Full Disk", "2026-12-11_10-00-20")
FD11 = ("GOES-19", "Full Disk", "2026-12-11_10-10-20")
CORRUPT = "IMAGES/GOES-19/Full Disk/2026-12-11_10-20-20/G19_13_20261211T102020Z.png"


def inline(settings, clock=lambda: NOW, **kw):
    return Ingestor(settings, clock=clock, executor_factory=lambda n: InlineExecutor(), **kw)


def row(settings, relpath):
    conn = db.connect(settings.db_path)
    r = conn.execute("SELECT * FROM products WHERE src_relpath = ?", (relpath,)).fetchone()
    conn.close()
    return dict(r) if r else None


def process_all(ing):
    while ing.fill():
        ing.collect(None)


# ------------------------------------------------------------------ 5.1 derivatives


def _job(tmp_path, src, thumb=400, display=2048, lut=None):
    return Job(
        1, str(src), os.stat(src).st_mtime_ns, str(tmp_path / "out"), "k", thumb, display, lut
    )


def test_large_source_downscaled_and_untouched(tmp_path):
    src = write_png(tmp_path / "big.png", size=(5424, 5424), mode="L")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    res = make_derivatives(_job(tmp_path, src))
    assert (res.width, res.height) == (5424, 5424)
    assert Image.open(res.paths["thumb"]).size == (400, 400)
    assert Image.open(res.paths["display"]).size == (2048, 2048)
    assert hashlib.sha256(src.read_bytes()).hexdigest() == digest
    assert not list((tmp_path / "out").glob("*.tmp"))


def test_small_source_not_upscaled(tmp_path):
    src = write_png(tmp_path / "meso.png", size=(500, 500), mode="RGB")
    res = make_derivatives(_job(tmp_path, src))
    assert Image.open(res.paths["thumb"]).size == (400, 400)
    assert Image.open(res.paths["display"]).size == (500, 500)


def test_rgba_alpha_preserved(tmp_path):
    src = write_png(tmp_path / "t.png", size=(600, 300), mode="RGBA")
    res = make_derivatives(_job(tmp_path, src))
    for p in res.paths.values():
        assert Image.open(p).mode == "RGBA"
    assert Image.open(res.paths["thumb"]).size == (400, 200)


def test_derivative_paths_are_versioned(tmp_path):
    src = write_png(tmp_path / "v.png")
    job = _job(tmp_path, src)
    res = make_derivatives(job)
    assert str(job.src_mtime_ns) in Path(res.paths["thumb"]).name


TPW_LUT = str(lut_path("tpw"))


def _data_field(path, size=(3000, 3000), value=200, box=(1000, 500, 2500, 2500)):
    """An L image that is 0 (no data) everywhere except a block of ``value``."""
    im = Image.new("L", size, 0)
    im.paste(value, box)
    im.save(path, format="PNG")
    return path


def _max_dev(im, color, min_alpha=128):
    return max(
        (
            max(abs(px[k] - color[k]) for k in range(3))
            for px in im.get_flattened_data()
            if px[3] >= min_alpha
        ),
        default=0,
    )


def test_derived_product_colorized_rgba(tmp_path):
    src = _data_field(tmp_path / "tpw.png")
    digest = hashlib.sha256(src.read_bytes()).hexdigest()
    res = make_derivatives(_job(tmp_path, src, lut=TPW_LUT))
    c200 = tuple(_lut_palette(TPW_LUT)[800:803])
    for variant in ("thumb", "display"):
        im = Image.open(res.paths[variant])
        assert im.mode == "RGBA"
        im = im.convert("RGBA")
        assert im.getpixel((0, 0))[3] == 0  # source 0 -> fully transparent
        cx, cy = im.width * 6 // 10, im.height // 2
        assert im.getpixel((cx, cy))[3] == 255
        assert _max_dev(Image.new("RGBA", (1, 1), im.getpixel((cx, cy))), c200) <= 16  # lossy WebP
    assert hashlib.sha256(src.read_bytes()).hexdigest() == digest


def test_colorize_before_resize_never_blends_values(tmp_path):
    """The resampled (pre-encoding) image only holds the LUT color for 200, within rounding."""
    src = Image.open(_data_field(tmp_path / "tpw.png"))
    palette = _lut_palette(TPW_LUT)
    c200, c100 = tuple(palette[800:803]), tuple(palette[400:403])
    for size in (400, 2048):
        im = _resized(colorize(src, TPW_LUT), size, Image.Resampling.BOX)
        assert _max_dev(im, c200) <= 3
        assert im.getpixel((0, 0))[3] == 0
        assert not any(
            px[3] >= 128 and max(abs(px[k] - c100[k]) for k in range(3)) <= 3
            for px in im.get_flattened_data()
        )


def test_written_derivatives_have_no_intermediate_colors(tmp_path):
    src = _data_field(tmp_path / "tpw.png")
    res = make_derivatives(_job(tmp_path, src, lut=TPW_LUT))
    c100 = tuple(_lut_palette(TPW_LUT)[400:403])
    for p in res.paths.values():
        im = Image.open(p).convert("RGBA")
        nearest = min(
            max(abs(px[k] - c100[k]) for k in range(3))
            for px in im.get_flattened_data()
            if px[3] >= 128
        )
        assert nearest > 50  # no half-opaque pixel anywhere near the color for value 100


def test_derived_without_lut_is_grayscale(tmp_path):
    src = _data_field(tmp_path / "xyz.png", size=(600, 600), box=(100, 100, 400, 400))
    res = make_derivatives(_job(tmp_path, src))
    for p in res.paths.values():
        im = Image.open(p).convert("RGB")
        assert all(r == g == b for r, g, b in im.get_flattened_data())


# ------------------------------------------------------------------ 5.2 decode errors


def test_corrupt_file_backoff_and_cap(settings):
    now = [float(NOW)]
    ing = inline(settings, clock=lambda: now[0])
    ing.walk_and_index()
    process_all(ing)
    r = row(settings, CORRUPT)
    assert (r["status"], r["attempts"]) == ("error", 1)
    assert r["next_attempt_at"] == pytest.approx(NOW + 60)
    ready = ing.conn.execute("SELECT COUNT(*) FROM products WHERE status='ready'").fetchone()[0]
    assert ready == 12  # everything else ingested normally

    now[0] = NOW + 30
    assert ing.fill() == 0  # not retried before backoff expires

    now[0] = NOW + 61
    process_all(ing)
    r = row(settings, CORRUPT)
    assert r["attempts"] == 2
    assert r["next_attempt_at"] == pytest.approx(NOW + 61 + 120)

    assert ing.backoff(30) == settings.retry_max_seconds
    assert all(ing.backoff(n) <= settings.retry_max_seconds for n in range(1, 40))
    ing.close()


def test_error_attempts_reset_when_file_changes(settings, tree):
    ing = inline(settings)
    ing.walk_and_index()
    process_all(ing)
    write_png(tree.root / CORRUPT, mtime=OLD_MTIME + 100)
    ing.walk_and_index()
    r = row(settings, CORRUPT)
    assert (r["status"], r["attempts"]) == ("pending", 0)
    process_all(ing)
    assert row(settings, CORRUPT)["status"] == "ready"
    ing.close()


# ------------------------------------------------------------------ 5.3 replaced source


def test_replaced_source_regenerates(settings, tree):
    rel = "IMAGES/GOES-19/Full Disk/2026-12-11_10-00-20/G19_13_20261211T100020Z.png"
    ing = inline(settings)
    ing.walk_and_index()
    process_all(ing)
    old = row(settings, rel)
    old_thumb = settings.cache_dir / old["thumb_relpath"]
    assert old_thumb.exists()
    write_png(tree.root / rel, size=(80, 80), mtime=OLD_MTIME + 7)
    ing.walk_and_index()
    process_all(ing)
    new = row(settings, rel)
    assert new["status"] == "ready"
    assert new["thumb_relpath"] != old["thumb_relpath"]
    assert str((OLD_MTIME + 7) * 10**9) in new["thumb_relpath"]
    assert (settings.cache_dir / new["thumb_relpath"]).exists()
    assert not old_thumb.exists()
    ing.close()


# ------------------------------------------------------------------ 5.4 removal + guard


def _ready_all(settings):
    ing = inline(settings)
    ing.walk_and_index()
    process_all(ing)
    return ing


def test_deleted_scan_dir_removed_with_derivatives(settings, tree):
    ing = _ready_all(settings)
    victim = tree.scan(*FD11)
    thumbs = [
        settings.cache_dir / r[0]
        for r in ing.conn.execute(
            "SELECT thumb_relpath FROM products WHERE src_relpath LIKE ?", (f"%{FD11[2]}%",)
        )
    ]
    assert thumbs and all(t.exists() for t in thumbs)
    shutil.rmtree(victim)
    stats = ing.walk_and_index()
    assert stats.removed == 3
    assert not any(t.exists() for t in thumbs)
    assert (
        ing.conn.execute(
            "SELECT COUNT(*) FROM scans WHERE dir_relpath LIKE ?", (f"%{FD11[2]}",)
        ).fetchone()[0]
        == 0
    )
    ing.close()


def test_empty_images_dir_removes_nothing(settings, tree, caplog):
    ing = _ready_all(settings)
    before = ing.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    lrit = "SELECT COUNT(*) FROM emwin_images WHERE dir_relpath = 'IMAGES'"
    lrit_before = ing.conn.execute(lrit).fetchone()[0]
    assert lrit_before == 1
    shutil.move(tree.images, tree.root / "IMAGES.moved")
    tree.images.mkdir()
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    assert stats.removed == 0
    assert ing.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == before
    assert "missing or unreadable" in caplog.text
    # The LRIT charts live directly in IMAGES/, which *was* listed: the per-directory
    # fraction is what keeps them.
    assert (stats.emwin_removed, stats.emwin_removal_skipped) == (0, 1)
    assert ing.conn.execute(lrit).fetchone()[0] == lrit_before
    assert "delete guard" in caplog.text and "IMAGES/" in caplog.text
    ing.close()


def test_missing_images_dir_removes_nothing_and_warns(settings, tree, caplog):
    ing = _ready_all(settings)
    before = ing.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    shutil.move(tree.images, tree.root / "IMAGES.moved")
    with caplog.at_level(logging.WARNING):
        ing.walk_and_index()
    assert ing.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == before
    assert "IMAGES" in caplog.text
    ing.close()


def test_missing_sector_dir_keeps_rows(settings, tree):
    ing = _ready_all(settings)
    shutil.rmtree(tree.images / "GOES-19" / "Mesoscale 1")
    stats = ing.walk_and_index()
    assert stats.removed == 0
    n = ing.conn.execute(
        "SELECT COUNT(*) FROM products p JOIN scans s ON s.id=p.scan_id WHERE s.sector='Mesoscale 1'"
    ).fetchone()[0]
    assert n == 2
    ing.close()


def test_missing_l2_root_keeps_derived_rows(settings, tree, caplog):
    ing = _ready_all(settings)
    derived_files = [
        r[0]
        for r in ing.conn.execute(
            "SELECT thumb_relpath FROM products WHERE kind = 'derived' AND thumb_relpath IS NOT NULL"
        )
    ]
    assert len(derived_files) == 3
    shutil.rmtree(tree.l2)
    (
        tree.scan("GOES-18", "Full Disk", "2026-12-11_09-50-21") / "G18_13_20261211T095021Z.png"
    ).unlink()
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    assert stats.removed == 1  # the imagery file
    keys = {r[0] for r in ing.conn.execute("SELECT key FROM products WHERE kind = 'derived'")}
    assert keys == {"tpw", "acha", "xyz"}
    assert all((settings.cache_dir / f).exists() for f in derived_files)
    assert "L2/ is missing or unreadable" in caplog.text
    ing.close()


def test_delete_guard_blocks_large_removal(tmp_path, tree, caplog):
    settings = make_settings(tmp_path, tree.root, delete_guard_fraction=0.1)
    ing = _ready_all(settings)
    shutil.rmtree(tree.scan(*FD11))  # 3 of 13 products = 23% > 10%
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    assert stats.removed == 0 and stats.removal_skipped == 3
    assert "SATDS_DELETE_GUARD_FRACTION" in caplog.text
    ing.close()


# ------------------------------------------------------------------ 5.5 pool + ordering


def test_newest_scan_processed_first(settings):
    """Imagery and EMWIN work is interleaved by time: scan start or EMWIN issue time."""
    order = []

    def recording(job):
        order.append(job)
        return make_derivatives(job)

    ing = inline(settings, job_fn=recording)
    ing.walk_and_index()
    process_all(ing)
    times = []
    for job in order:
        rel = str(Path(job.src_path).relative_to(settings.data_dir))
        if job.table == "products":
            sql = (
                "SELECT s.start_time FROM products p JOIN scans s ON s.id=p.scan_id "
                "WHERE src_relpath=?"
            )
        else:
            sql = "SELECT issued_time FROM emwin_images WHERE src_relpath=?"
        times.append(ing.conn.execute(sql, (rel,)).fetchone()[0])
    assert {j.table for j in order} == {"products", "emwin_images"}
    assert times == sorted(times, reverse=True)
    ing.close()


def test_in_flight_bounded_by_capacity(settings):
    ing = inline(settings)
    ing.walk_and_index()
    jobs = ing.due_jobs(ing.capacity)
    assert len(jobs) == 2 * settings.ingest_workers
    ing.close()


def test_real_process_pool(settings):
    ing = Ingestor(settings, clock=lambda: NOW, executor_factory=process_pool_factory)
    ing.run_once()
    conn = db.connect(settings.db_path)
    assert conn.execute("SELECT COUNT(*) FROM products WHERE status='ready'").fetchone()[0] == 12


# ------------------------------------------------------------------ 5.6 crash + shutdown


def crash_once_job(job):
    marker = Path(job.src_path + ".crashonce")
    if marker.exists():
        marker.unlink()
        os._exit(1)
    return make_derivatives(job)


def always_crash_job(job):
    os._exit(1)


def test_worker_crash_recovers(settings, tree):
    rel = "IMAGES/GOES-19/Full Disk/2026-12-11_10-00-20/G19_13_20261211T100020Z.png"
    (tree.root / (rel + ".crashonce")).write_text("x")
    ing = Ingestor(
        settings, clock=lambda: NOW, executor_factory=process_pool_factory, job_fn=crash_once_job
    )
    ing.run_once()
    r = row(settings, rel)
    assert r["status"] == "ready"
    assert r["worker_deaths"] >= 1
    Image.open(settings.cache_dir / r["thumb_relpath"]).verify()


class _BrokenOnFirstSubmit(InlineExecutor):
    """Like a pool whose crash is only noticed when the next job is submitted."""

    broke = False

    def submit(self, fn, /, *args, **kwargs):  # type: ignore[override]
        if not _BrokenOnFirstSubmit.broke:
            _BrokenOnFirstSubmit.broke = True
            raise BrokenProcessPool("worker died")
        return super().submit(fn, *args, **kwargs)


def test_pool_broken_at_submit_requeues_batch_and_finishes(settings):
    _BrokenOnFirstSubmit.broke = False
    ing = Ingestor(settings, clock=lambda: NOW, executor_factory=lambda n: _BrokenOnFirstSubmit())
    ing.run_once()
    conn = db.connect(settings.db_path)
    statuses = dict(conn.execute("SELECT status, COUNT(*) FROM products GROUP BY status"))
    assert statuses == {"ready": 12, "error": 1}  # nothing stuck in processing or pending
    conn.close()


def test_repeated_worker_death_marks_error(tmp_path, tree):
    settings = make_settings(tmp_path, tree.root, ingest_workers=1)
    # Only one product, so every death is attributable to it.
    for p in list(tree.images.rglob("*.png")):
        if p.name != "G18_13_20261211T095021Z.png":
            p.unlink()
    ing = Ingestor(
        settings, clock=lambda: NOW, executor_factory=process_pool_factory, job_fn=always_crash_job
    )
    ing.run_once()
    r = row(settings, "IMAGES/GOES-18/Full Disk/2026-12-11_09-50-21/G18_13_20261211T095021Z.png")
    assert r["status"] == "error"
    assert r["worker_deaths"] == MAX_WORKER_DEATHS


def test_startup_cleans_tmp_and_resets_processing(settings):
    ing = _ready_all(settings)
    rel = "IMAGES/GOES-19/Full Disk/2026-12-11_10-00-20/G19_13_20261211T100020Z.png"
    r = row(settings, rel)
    # Simulate a crash mid-encode: row left 'processing', a partial .tmp on disk.
    ing.conn.execute(
        "UPDATE products SET status='processing', thumb_relpath=NULL, display_relpath=NULL "
        "WHERE src_relpath=?",
        (rel,),
    )
    tmp = settings.cache_dir / (r["thumb_relpath"] + ".tmp")
    tmp.write_bytes(b"partial")
    ing.close()
    assert row(settings, rel)["status"] != "ready"  # not visible while incomplete

    ing2 = inline(settings)
    assert not tmp.exists()
    assert row(settings, rel)["status"] == "pending"
    # orphaned derivative from the reset row is cleaned up too
    assert not (settings.cache_dir / r["thumb_relpath"]).exists()
    ing2.run_once()
    r2 = row(settings, rel)
    assert r2["status"] == "ready"
    Image.open(settings.cache_dir / r2["thumb_relpath"]).verify()


def test_drain_requeues_unfinished(settings):
    ing = inline(settings)
    ing.walk_and_index()
    job = ing.due_jobs(1)[0]
    ing.conn.execute("UPDATE products SET status='processing' WHERE id=?", (job.product_id,))
    ing.in_flight[Future()] = job  # never completes
    ing.stop_event.set()
    assert ing.fill() == 0  # no new submissions after stop
    ing.drain(grace=0.1)
    status = ing.conn.execute(
        "SELECT status FROM products WHERE id=?", (job.product_id,)
    ).fetchone()[0]
    assert status == "pending"
    ing.close()


# ------------------------------------------------------------------ 5.7 restart


def test_restart_does_not_regenerate(settings):
    inline(settings).run_once()
    conn = db.connect(settings.db_path)
    paths = [
        settings.cache_dir / r[0]
        for r in conn.execute("SELECT thumb_relpath FROM products WHERE status='ready'")
    ]
    mtimes = {p: p.stat().st_mtime_ns for p in paths}
    calls = []

    def counting(job):
        calls.append(job)
        return make_derivatives(job)

    inline(settings, job_fn=counting).run_once()
    assert calls == []
    assert {p: p.stat().st_mtime_ns for p in paths} == mtimes


# ------------------------------------------------------------------ 5.8 health


def test_ingest_health(settings):
    ok, msg = ingest_health(settings)
    assert not ok and "not found" in msg
    ing = inline(settings)
    ing.walk_and_index()
    ing.close()
    ok, _ = ingest_health(settings, now=NOW + 10)
    assert ok
    limit = settings.health_stale_passes * settings.poll_seconds
    ok, msg = ingest_health(settings, now=NOW + limit + 1)
    assert not ok and "unhealthy" in msg


# ------------------------------------------------------------------ EMWIN derivative modes


def _is_lossless_webp(path) -> bool:
    data = Path(path).read_bytes()
    return b"VP8L" in data[:64]  # lossy WebP uses a "VP8 " chunk instead


def _palette(path, transparency=None, size=(300, 200), fmt="GIF"):
    im = Image.new("P", size, 0)
    im.putpalette([255, 255, 255, 200, 30, 30, 30, 160, 60] + [0] * (256 - 3) * 3)
    im.paste(1, (20, 20, 120, 120))
    im.paste(2, (150, 40, 280, 180))
    save = {"transparency": transparency} if transparency is not None else {}
    im.save(path, format=fmt, **save)
    return path


def test_palette_with_transparency_and_rgba_keep_alpha(tmp_path):
    gif = _palette(tmp_path / "radar.GIF", transparency=0)
    res = make_derivatives(_job(tmp_path, gif, thumb=100))
    for p in res.paths.values():
        out = Image.open(p)
        assert out.mode == "RGBA"
        assert out.getpixel((0, 0))[3] == 0  # palette index 0 was transparent
    png = write_png(tmp_path / "x.PNG", size=(64, 64), mode="RGBA", color=(1, 2, 3, 0))
    res = make_derivatives(_job(tmp_path, png))
    assert Image.open(res.paths["display"]).getpixel((5, 5))[3] == 0
    jpg = tmp_path / "sat.JPG"
    Image.new("RGB", (64, 64), (40, 80, 160)).save(jpg, format="JPEG")
    res = make_derivatives(_job(tmp_path, jpg))
    assert {Image.open(p).mode for p in res.paths.values()} == {"RGB"}


def test_palette_display_is_lossless_thumb_is_not(tmp_path):
    gif = _palette(tmp_path / "chart.GIF")
    res = make_derivatives(_job(tmp_path, gif, thumb=100))
    assert _is_lossless_webp(res.paths["display"])
    assert not _is_lossless_webp(res.paths["thumb"])
    expected = Image.open(gif).convert("RGB")
    assert Image.open(res.paths["display"]).convert("RGB").tobytes() == expected.tobytes()


@pytest.mark.parametrize("mode", ["L", "RGB", "RGBA"])
def test_imagery_derivatives_stay_lossy(tmp_path, mode):
    src = write_png(tmp_path / "b.png", size=(300, 200), mode=mode)
    res = make_derivatives(_job(tmp_path, src))
    assert not any(_is_lossless_webp(p) for p in res.paths.values())
