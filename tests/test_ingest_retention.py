"""The daily prune in the ingest process. Change add-retention-prune."""

import logging
import os
import shutil
import signal

import pytest

from sat_datasite import db, ingest, retention
from sat_datasite.ingest import PRUNE_BLOCKED, PRUNE_DONE, PRUNE_MORE, Ingestor, InlineExecutor
from tests.conftest import (
    LRIT_OLD,
    LRIT_PAC24,
    MET_NEW,
    MET_OLD_A,
    MET_OLD_B,
    METEOSAT,
    OLD_FD,
    OLD_FD_EMPTY,
    OLD_L2,
    OLD_MESO2,
    RETAIN_NOW,
    TEXT_NEW,
    TEXT_OLD,
    add_old_data,
    make_settings,
    snapshot,
    write_png,
)
from tests.test_retention import LONG_AGO, set_mtime

DAY = 86400
OLD_ROOTS = (OLD_FD, OLD_FD_EMPTY, OLD_MESO2, OLD_L2)
OLD_FILES = (
    f"IMAGES/{LRIT_OLD}",
    f"{METEOSAT}/{MET_OLD_A}",
    f"{METEOSAT}/{MET_OLD_B}",
    f"EMWIN/Text/{TEXT_OLD}",
)


class Clock:
    def __init__(self, now=RETAIN_NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def old(tree):
    return add_old_data(tree)


@pytest.fixture
def cfg(tmp_path, old):
    return make_settings(tmp_path, old.root, retention_days=30)


def inline(settings, clock=None):
    return Ingestor(settings, clock=clock or Clock(), executor_factory=lambda n: InlineExecutor())


def index_all(ing):
    stats = ing.walk_and_index()
    while ing.fill():
        ing.collect(None)
    return stats


def query(settings, sql, *args):
    conn = db.connect(settings.db_path)
    try:
        return [tuple(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


def state(settings, key="last_prune_at"):
    conn = db.connect(settings.db_path)
    try:
        return db.get_state(conn, key)
    finally:
        conn.close()


def counts(settings):
    return (
        query(settings, "SELECT COUNT(*) FROM products")[0][0],
        query(settings, "SELECT COUNT(*) FROM emwin_images")[0][0],
    )


def old_sources_left(tree):
    return [r for r in OLD_ROOTS + OLD_FILES if os.path.lexists(tree.root / r)]


def old_rows(settings):
    return query(
        settings,
        "SELECT src_relpath FROM products WHERE src_relpath LIKE '%2026-11-01%' "
        "UNION ALL SELECT src_relpath FROM emwin_images WHERE issued_time < '2026-11-11'",
    )


def prune_to_end(ing, limit=40):
    results = []
    while len(results) < limit:
        results.append(ing.prune_if_due())
        if results[-1] != PRUNE_MORE:
            return results
    raise AssertionError(f"prune did not finish: {results}")


# ------------------------------------------------------------------ the basic prune


def test_prune_removes_expired_sources_rows_and_derivatives(old, cfg, caplog):
    ing = inline(cfg)
    index_all(ing)
    assert counts(cfg) == (18, 14)  # build_tree's 13 + 5, and its 10 + 3 + 1
    derivs = [
        cfg.data_dir / p
        for row in query(
            cfg,
            "SELECT thumb_relpath, display_relpath FROM products "
            "WHERE src_relpath LIKE '%2026-11-01%'",
        )
        for p in row
    ] + [
        cfg.data_dir / p
        for row in query(
            cfg,
            "SELECT thumb_relpath, display_relpath FROM emwin_images "
            "WHERE issued_time < '2026-11-11'",
        )
        for p in row
    ]
    assert len(derivs) == 16 and all(p.is_file() for p in derivs)

    with caplog.at_level(logging.INFO, logger="sat_datasite.ingest"):
        assert ing.prune_if_due() == PRUNE_DONE

    assert old_sources_left(old) == []
    assert old_rows(cfg) == []
    assert query(cfg, "SELECT 1 FROM scans WHERE start_time < '2026-11-11'") == []
    assert counts(cfg) == (13, 11)
    assert not any(p.exists() for p in derivs)
    # No empty derivatives directories are left behind either.
    assert not any(p.parent.exists() for p in derivs)
    # Everything newer is untouched and still viewable.
    assert query(cfg, "SELECT COUNT(*) FROM products WHERE status = 'ready'") == [(12,)]
    assert query(cfg, "SELECT COUNT(*) FROM emwin_images WHERE status = 'ready'") == [(10,)]
    for kept in (
        f"{METEOSAT}/{MET_NEW}",
        f"EMWIN/Text/{TEXT_NEW}",
        f"IMAGES/{LRIT_PAC24}",
        "IMAGES/GOES-19/Full Disk/2026-12-11_10-00-20/product.cbor",
        "IMAGES/GOES-19/Mesoscale 2",
        "IMAGES/Unknown",
        "IMAGES/abc.lrit.gif",
    ):
        assert os.path.lexists(old.root / kept), kept
    assert (old.outside / "old_secret.png").is_file()  # the link went, not its target
    assert float(state(cfg)) == RETAIN_NOW

    summary = [r.getMessage() for r in caplog.records if r.getMessage().startswith("prune:")]
    assert summary == [
        "prune: cutoff=2026-11-11T10:30:20Z removed scan_dirs=4 (files=8) flat_files=4 "
        "empty_dirs=0 | index products=5 emwin_images=3 emwin_text=1 derivatives=16 | failed=0 | "
        "complete"
    ]
    # The walk after a prune has nothing to remove and nothing for the guard to judge.
    stats = ing.walk_and_index()
    assert (stats.removed, stats.removal_skipped) == (0, 0)
    assert (stats.emwin_removed, stats.emwin_removal_skipped) == (0, 0)
    ing.close()


def test_retention_off_never_touches_the_satdump_directory(tmp_path, old):
    """imagery-ingest "Writable source with retention off"; retention "No period configured"."""
    settings = make_settings(tmp_path, old.root)
    for path in (old.images / "Unknown", old.root / OLD_FD):
        set_mtime(path, LONG_AGO)
    before = snapshot(old.root)
    ing = inline(settings)
    assert ing.prune_if_due() is None
    ing.run_once()
    assert snapshot(old.root) == before
    assert state(settings) is None


def test_nothing_expired_still_logs_and_completes(tmp_path, tree, caplog):
    settings = make_settings(tmp_path, tree.root, retention_days=30)
    before = snapshot(tree.root)
    ing = inline(settings)
    index_all(ing)
    with caplog.at_level(logging.INFO, logger="sat_datasite.ingest"):
        assert ing.prune_if_due() == PRUNE_DONE
    assert "prune: cutoff=2026-11-11T10:30:20Z nothing expired; nothing deleted" in caplog.text
    assert snapshot(tree.root) == before
    assert state(settings) is not None
    ing.close()


# ------------------------------------------------------------------ schedule and limits


def test_daily_schedule_survives_restarts(old, cfg):
    clock = Clock()
    ing = inline(cfg, clock)
    index_all(ing)
    assert ing.prune_if_due() == PRUNE_DONE
    clock.now += 2 * 3600
    ing.close()
    ing = inline(cfg, clock)  # restart two hours later
    assert ing.prune_if_due() is None
    clock.now = RETAIN_NOW + DAY - 1
    assert ing.prune_if_due() is None
    clock.now = RETAIN_NOW + DAY
    assert ing.prune_if_due() == PRUNE_DONE
    assert float(state(cfg)) == RETAIN_NOW + DAY
    clock.now = RETAIN_NOW - 3600  # the clock went back: do not wait for it to catch up
    assert ing.prune_if_due() == PRUNE_DONE
    ing.close()


def test_backlog_is_pruned_over_several_passes(old, cfg, monkeypatch, caplog):
    monkeypatch.setattr(ingest, "PRUNE_MAX_SCAN_DIRS_PER_PASS", 1)
    monkeypatch.setattr(ingest, "PRUNE_MAX_FILES_PER_PASS", 1)
    set_mtime(old.images / "Unknown", LONG_AGO)
    ing = inline(cfg)
    index_all(ing)
    with caplog.at_level(logging.INFO, logger="sat_datasite.ingest"):
        assert ing.prune_if_due() == PRUNE_MORE
    assert "| more remains" in caplog.text
    assert (old.images / "Unknown").is_dir()  # empty directories wait for the last step
    assert state(cfg) is None  # not completed
    assert len(old_sources_left(old)) == 7  # one scan directory went

    # A scan received meanwhile is indexed and becomes viewable between the steps.
    new = "IMAGES/GOES-19/Full Disk/2026-12-11_10-20-25/G19_13_20261211T102025Z.png"
    write_png(old.root / new)
    assert index_all(ing).new == 1
    assert query(cfg, "SELECT status FROM products WHERE src_relpath = ?", new) == [("ready",)]

    results = prune_to_end(ing)
    assert (
        results[-1] == PRUNE_DONE and len(results) == 6
    )  # 3 more scans (the last with the first file), 3 more files
    assert old_sources_left(old) == [] and old_rows(cfg) == []
    assert not (old.images / "Unknown").exists()
    assert state(cfg) is not None
    ing.close()


def test_interrupted_prune_resumes_after_restart(old, cfg, monkeypatch):
    monkeypatch.setattr(ingest, "PRUNE_MAX_SCAN_DIRS_PER_PASS", 2)
    ing = inline(cfg)
    index_all(ing)
    assert ing.prune_if_due() == PRUNE_MORE
    ing.close()  # stopped while the prune is under way
    assert state(cfg) is None and old_sources_left(old)

    ing = inline(cfg)
    assert prune_to_end(ing)[-1] == PRUNE_DONE
    assert old_sources_left(old) == [] and old_rows(cfg) == []
    ing.close()


def test_stop_signal_ends_the_step(old, cfg):
    ing = inline(cfg)
    index_all(ing)
    ing.stop_event.set()
    assert ing.prune_if_due() == PRUNE_MORE
    assert len(old_sources_left(old)) == 8 and state(cfg) is None
    ing.close()


def test_images_unlistable_blocks_the_prune(old, cfg, caplog):
    ing = inline(cfg)
    index_all(ing)
    before = snapshot(old.root)
    mode = old.images.stat().st_mode
    os.chmod(old.images, 0)
    try:
        with caplog.at_level(logging.WARNING, logger="sat_datasite.ingest"):
            assert ing.prune_if_due() == PRUNE_BLOCKED
            assert ing.prune_if_due() == PRUNE_BLOCKED
    finally:
        os.chmod(old.images, mode)
    assert caplog.text.count("not deleting anything") == 1  # said once, not every pass
    assert state(cfg) is None
    assert snapshot(old.root) == before  # the EMWIN files were not pruned either
    assert ing.prune_if_due() == PRUNE_DONE  # tried again once IMAGES/ is back
    assert old_sources_left(old) == []
    ing.close()


def test_run_forever_prunes_on_its_pass(tmp_path, old):
    settings = make_settings(tmp_path, old.root, retention_days=30, poll_seconds=0.01)
    ing = inline(settings)
    real = ing.prune_if_due

    def prune_then_stop():
        result = real()
        ing.stop_event.set()
        return result

    ing.prune_if_due = prune_then_stop
    handlers = {s: signal.getsignal(s) for s in (signal.SIGTERM, signal.SIGINT)}
    try:
        ing.run_forever()
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
    assert old_sources_left(old) == []
    assert float(state(settings)) == RETAIN_NOW
    assert old_rows(settings) == []


# ------------------------------------------------------------------ run_once


def test_run_once_prunes_to_completion(old, cfg, monkeypatch):
    monkeypatch.setattr(ingest, "PRUNE_MAX_SCAN_DIRS_PER_PASS", 1)
    monkeypatch.setattr(ingest, "PRUNE_MAX_FILES_PER_PASS", 1)
    inline(cfg).run_once()
    assert old_sources_left(old) == []
    assert float(state(cfg)) == RETAIN_NOW
    assert counts(cfg) == (13, 11)


def test_run_once_exits_when_an_entry_cannot_be_deleted(old, cfg):
    os.chmod(old.root / OLD_FD, 0o555)
    try:
        inline(cfg).run_once()
    finally:
        os.chmod(old.root / OLD_FD, 0o755)
    assert old_sources_left(old) == [OLD_FD]
    assert state(cfg) is not None  # the prune completed; the entry waits for tomorrow


def test_run_once_exits_when_blocked_or_without_scans(tmp_path, old, cfg):
    os.chmod(old.images, 0)
    try:
        inline(cfg).run_once()
    finally:
        os.chmod(old.images, 0o755)
    assert state(cfg) is None and len(old_sources_left(old)) == 8

    root = tmp_path / "fresh"
    (root / "IMAGES").mkdir(parents=True)
    met = root / METEOSAT
    met.mkdir(parents=True)
    shutil.copy(old.root / METEOSAT / MET_OLD_A, met / MET_OLD_A)
    fresh = make_settings(tmp_path / "f", root, retention_days=30)
    inline(fresh).run_once()
    assert (met / MET_OLD_A).is_file()  # nothing to measure age against
    assert state(fresh) is not None  # completed: the next prune is due a day later


# ------------------------------------------------------------------ the delete guard


def test_prune_does_not_trip_the_delete_guard(tmp_path, old, caplog):
    settings = make_settings(tmp_path, old.root, retention_days=30, delete_guard_fraction=0.1)
    ing = inline(settings)
    index_all(ing)
    # 5 of 18 products and 2 of 3 Meteosat images expire: both far above 10%.
    with caplog.at_level(logging.WARNING, logger="sat_datasite.ingest"):
        assert ing.prune_if_due() == PRUNE_DONE
        stats = ing.walk_and_index()
    assert (stats.removed, stats.removal_skipped) == (0, 0)
    assert (stats.emwin_removed, stats.emwin_removal_skipped) == (0, 0)
    assert "delete guard" not in caplog.text
    assert old_rows(settings) == []
    assert query(settings, "SELECT COUNT(*) FROM emwin_images WHERE dir_relpath = ?", METEOSAT) == [
        (1,)
    ]
    ing.close()


def test_empty_mount_still_trips_the_guard_with_retention_on(tmp_path, old, caplog):
    settings = make_settings(tmp_path, old.root, retention_days=30, delete_guard_fraction=0.1)
    ing = inline(settings)
    index_all(ing)
    indexed = counts(settings)
    os.rename(old.root, tmp_path / "real_data")
    (old.root / "IMAGES").mkdir(parents=True)  # the SatDump directory is now an empty mount
    with caplog.at_level(logging.WARNING, logger="sat_datasite.ingest"):
        stats = ing.walk_and_index()
        assert ing.prune_if_due() == PRUNE_DONE  # no scans: nothing to prune
    assert counts(settings) == indexed
    assert stats.removed == 0 and stats.emwin_removed == 0
    assert "delete guard" in caplog.text  # the LRIT charts indexed under IMAGES/
    assert "keeping its indexed products" in caplog.text
    assert snapshot(tmp_path / "real_data")  # and the real archive was never touched
    assert len([r for r in OLD_ROOTS if (tmp_path / "real_data" / r).exists()]) == 4
    ing.close()


# ------------------------------------------------------------------ failures


def test_undeletable_scan_keeps_its_rows_and_is_not_retried(old, cfg, caplog):
    clock = Clock()
    ing = inline(cfg, clock)
    index_all(ing)
    os.chmod(old.root / OLD_FD, 0o555)
    try:
        with caplog.at_level(logging.INFO, logger="sat_datasite.ingest"):
            assert ing.prune_if_due() == PRUNE_DONE
            assert ing.prune_if_due() is None  # later passes that day do not retry
        warned = [
            r.getMessage()
            for r in caplog.records
            if r.levelno == logging.WARNING and r.getMessage().startswith("prune:")
        ]
        assert warned == [f"prune: could not delete {OLD_FD} (5 entries left)"]
        assert "failed=1" in caplog.text
        # Everything else went; this scan is intact, indexed and still viewable.
        assert old_sources_left(old) == [OLD_FD]
        rows = query(cfg, "SELECT status FROM products WHERE src_relpath LIKE ?", OLD_FD + "/%")
        assert rows == [("ready",)] * 3
        clock.now += DAY  # tried again at the next daily prune
        caplog.clear()
        with caplog.at_level(logging.WARNING, logger="sat_datasite.ingest"):
            assert ing.prune_if_due() == PRUNE_DONE
        assert caplog.text.count("could not delete") == 1
    finally:
        os.chmod(old.root / OLD_FD, 0o755)
    clock.now += DAY
    assert ing.prune_if_due() == PRUNE_DONE
    assert old_sources_left(old) == [] and old_rows(cfg) == []
    ing.close()


def test_unreadable_scan_keeps_all_its_rows(old, cfg):
    """A directory that cannot even be read tells us nothing: its files count as present."""
    ing = inline(cfg)
    index_all(ing)
    scan = old.root / OLD_FD
    mode = scan.stat().st_mode
    os.chmod(scan, 0)
    try:
        assert ing.prune_if_due() == PRUNE_DONE
    finally:
        os.chmod(scan, mode)
    assert len(list(scan.iterdir())) == 5
    rows = query(
        cfg,
        "SELECT status, thumb_relpath FROM products WHERE src_relpath LIKE ?",
        OLD_FD + "/%",
    )
    assert [r[0] for r in rows] == ["ready"] * 3
    assert all((cfg.data_dir / r[1]).is_file() for r in rows)
    ing.close()


def test_row_orphaned_by_an_interrupted_prune_is_cleaned_up(tmp_path, old):
    """The file went but its row stayed (a crash between the two): a later prune drops it.

    Meteosat holds 3 images, so one missing file is over a 10% guard fraction and the
    guarded removal alone would keep the row forever.
    """
    settings = make_settings(tmp_path, old.root, retention_days=30, delete_guard_fraction=0.1)
    clock = Clock()
    ing = inline(settings, clock)
    index_all(ing)
    (old.root / METEOSAT / MET_OLD_A).unlink()
    assert ing.walk_and_index().emwin_removal_skipped == 1  # the guard holds it
    thumb = query(
        settings,
        "SELECT thumb_relpath FROM emwin_images WHERE src_relpath = ?",
        f"{METEOSAT}/{MET_OLD_A}",
    )[0][0]
    assert ing.prune_if_due() == PRUNE_DONE
    assert old_rows(settings) == []
    assert not (settings.data_dir / thumb).exists()
    assert ing.walk_and_index().emwin_removal_skipped == 0
    ing.close()


def test_orphan_cleanup_keeps_rows_of_a_missing_folder(old, cfg, tmp_path):
    ing = inline(cfg)
    index_all(ing)
    os.rename(old.root / METEOSAT, tmp_path / "meteosat_away")  # the folder is not listable
    assert ing.prune_if_due() == PRUNE_DONE
    assert query(cfg, "SELECT COUNT(*) FROM emwin_images WHERE dir_relpath = ?", METEOSAT) == [(3,)]
    ing.close()


def test_error_in_the_middle_of_a_step_still_logs_what_was_deleted(old, cfg, caplog):
    ing = inline(cfg)
    index_all(ing)

    def boom(*args, **kwargs):
        raise RuntimeError("database is locked")

    ing._prune_file = boom
    with (
        caplog.at_level(logging.INFO, logger="sat_datasite.ingest"),
        pytest.raises(RuntimeError),
    ):
        ing.prune_if_due()
    assert "removed scan_dirs=4" in caplog.text
    assert state(cfg) is None  # not completed: the next pass carries on
    assert not ing.conn.in_transaction
    ing.close()


def test_partly_deleted_scan_keeps_only_the_rows_still_present(old, cfg):
    """Rows go only for the files that went; an undeletable entry keeps the directory."""
    ing = inline(cfg)
    index_all(ing)
    locked = old.root / OLD_FD / "locked"
    locked.mkdir()
    (locked / "keep.bin").write_bytes(b"x")
    os.chmod(locked, 0o555)
    try:
        assert ing.prune_if_due() == PRUNE_DONE
    finally:
        os.chmod(locked, 0o755)
    # The three product files went, so their rows went; the directory itself remains.
    assert (old.root / OLD_FD / "locked" / "keep.bin").is_file()
    assert query(cfg, "SELECT 1 FROM products WHERE src_relpath LIKE ?", OLD_FD + "/%") == []
    assert query(cfg, "SELECT 1 FROM scans WHERE dir_relpath = ?", OLD_FD) == []
    ing.close()


def test_more_failures_than_the_limit_still_complete(old, cfg, monkeypatch, caplog):
    monkeypatch.setattr(ingest, "PRUNE_MAX_SCAN_DIRS_PER_PASS", 1)
    monkeypatch.setattr(ingest, "PRUNE_MAX_FILES_PER_PASS", 1)
    ing = inline(cfg)
    index_all(ing)
    locked = [old.root / OLD_FD, old.root / OLD_MESO2, old.root / METEOSAT]
    for d in locked:
        os.chmod(d, 0o555)
    try:
        with caplog.at_level(logging.WARNING, logger="sat_datasite.ingest"):
            results = prune_to_end(ing)
    finally:
        for d in locked:
            os.chmod(d, 0o755)
    assert results[-1] == PRUNE_DONE
    # Each failure is tried and reported exactly once in this prune.
    for rel in (OLD_FD, OLD_MESO2, f"{METEOSAT}/{MET_OLD_A}", f"{METEOSAT}/{MET_OLD_B}"):
        assert caplog.text.count(f"could not delete {rel}") == 1, rel
    assert sorted(old_sources_left(old)) == sorted(
        [OLD_FD, OLD_MESO2, f"{METEOSAT}/{MET_OLD_A}", f"{METEOSAT}/{MET_OLD_B}"]
    )
    assert state(cfg) is not None
    ing.close()


def test_warnings_are_capped(old, cfg, monkeypatch, caplog):
    monkeypatch.setattr(ingest, "PRUNE_MAX_WARNINGS", 1)
    ing = inline(cfg)
    index_all(ing)
    os.chmod(old.root / METEOSAT, 0o555)
    try:
        with caplog.at_level(logging.WARNING, logger="sat_datasite.ingest"):
            assert ing.prune_if_due() == PRUNE_DONE
    finally:
        os.chmod(old.root / METEOSAT, 0o755)
    assert caplog.text.count("could not delete") == 2
    assert "could not delete 1 more entries" in caplog.text
    ing.close()


def test_product_pruned_while_in_flight_does_not_reappear(tmp_path, old):
    settings = make_settings(tmp_path, old.root, retention_days=30, ingest_workers=20)
    ing = inline(settings)
    ing.walk_and_index()
    assert ing.fill() == 32  # every job has run inline; none of the results is recorded yet
    assert ing.prune_if_due() == PRUNE_DONE
    while ing.in_flight:
        ing.collect(None)
    assert old_rows(settings) == []
    assert counts(settings) == (13, 11)
    leftovers = [
        p for p in settings.derivatives_dir.rglob("*") if p.is_file() and ("20261101" in str(p))
    ]
    assert leftovers == []  # the workers' output was discarded
    ing.close()


# ------------------------------------------------------------------ stale empty directories


def test_stale_empty_directories_are_removed(old, cfg, caplog):
    sector = old.images / "GOES-18" / "Mesoscale 1"
    sector.mkdir()
    emwin = old.emwin / "Himawari"
    emwin.mkdir()
    recent = old.images / "GOES-19" / "Mesoscale 3"
    recent.mkdir()
    for path in (sector, emwin, old.images / "Unknown"):
        set_mtime(path, LONG_AGO)
    set_mtime(recent, RETAIN_NOW)
    ing = inline(cfg)
    index_all(ing)
    with caplog.at_level(logging.INFO, logger="sat_datasite.ingest"):
        assert ing.prune_if_due() == PRUNE_DONE
    assert "empty_dirs=3" in caplog.text
    assert not sector.exists() and not emwin.exists() and not (old.images / "Unknown").exists()
    assert recent.is_dir()
    # A sector emptied by this very prune stays. Deleting its last scan gave it the real
    # current time as mtime, which cannot be before the fixture's 2026-11-11 cutoff.
    assert (old.images / "GOES-19" / "Mesoscale 2").is_dir()
    for root in ("IMAGES", "L2", "EMWIN"):
        assert (old.root / root).is_dir()
    ing.close()


def test_empty_directory_with_index_rows_is_kept(old, cfg):
    ing = inline(cfg)
    index_all(ing)
    # The sources vanish without a walk noticing, as when the guard is holding their rows.
    sector = old.images / "GOES-18" / "Full Disk"
    shutil.rmtree(sector / "2026-12-11_09-50-21")
    met = old.root / METEOSAT
    for f in list(met.iterdir()):
        f.unlink()
    set_mtime(sector, LONG_AGO)
    set_mtime(met, LONG_AGO)
    assert ing.prune_if_due() == PRUNE_DONE
    assert sector.is_dir() and met.is_dir()
    ing.close()


def test_index_check_is_per_root(old, cfg):
    """IMAGES/ rows for a sector do not keep the same sector's empty directory under L2/."""
    l2_sector = old.root / "L2" / "GOES-18" / "Full Disk"
    l2_sector.mkdir(parents=True)
    set_mtime(l2_sector, LONG_AGO)
    ing = inline(cfg)
    index_all(ing)
    assert query(cfg, "SELECT COUNT(*) FROM scans WHERE satellite = 'GOES-18'") == [(1,)]
    assert ing.prune_if_due() == PRUNE_DONE
    assert not l2_sector.exists()
    assert (old.images / "GOES-18" / "Full Disk").is_dir()
    ing.close()


def test_satellite_directory_goes_a_period_after_its_last_sector(old, cfg):
    clock = Clock()
    sat = old.images / "GOES-17"
    (sat / "Full Disk").mkdir(parents=True)
    set_mtime(sat / "Full Disk", LONG_AGO)
    set_mtime(sat, LONG_AGO)
    ing = inline(cfg, clock)
    index_all(ing)
    assert ing.prune_if_due() == PRUNE_DONE
    assert not (sat / "Full Disk").exists() and sat.is_dir()
    set_mtime(sat, RETAIN_NOW)  # removing its sector changed it "now"
    clock.now += DAY
    assert ing.prune_if_due() == PRUNE_DONE
    assert sat.is_dir()  # still within the period
    set_mtime(sat, LONG_AGO)  # ... and a whole period later
    clock.now += DAY
    assert ing.prune_if_due() == PRUNE_DONE
    assert not sat.exists()
    ing.close()


def test_empty_directory_that_gains_a_file_is_kept_quietly(old, cfg, monkeypatch, caplog):
    unknown = old.images / "Unknown"
    set_mtime(unknown, LONG_AGO)
    real = retention.select_expired

    def select_then_write(*args, **kwargs):
        sel = real(*args, **kwargs)
        (unknown / "late.bin").write_bytes(b"x")  # SatDump writes after the listing
        return sel

    monkeypatch.setattr(retention, "select_expired", select_then_write)
    ing = inline(cfg)
    index_all(ing)
    with caplog.at_level(logging.INFO, logger="sat_datasite.ingest"):
        assert ing.prune_if_due() == PRUNE_DONE
    assert (unknown / "late.bin").is_file()
    assert "could not delete" not in caplog.text and "failed=0" in caplog.text
    ing.close()
