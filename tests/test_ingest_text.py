"""EMWIN text bulletins in the ingest pipeline (change add-emwin-text)."""

from __future__ import annotations

import logging
import os

import pytest

from sat_datasite import db, ingest, naming
from sat_datasite.ingest import PRUNE_DONE, TEXT_DIR_REL, Ingestor, InlineExecutor, walk
from tests.conftest import (
    NOW,
    OLD_MTIME,
    RETAIN_NOW,
    TEXT_OLD,
    TXT_AFD,
    TXT_BIG,
    TXT_CWF,
    TXT_ERROR,
    TXT_ESF,
    TXT_HIDDEN_IN,
    TXT_HWO,
    TXT_LINK,
    TXT_LSR,
    TXT_MCD,
    TXT_NPW_A,
    TXT_NPW_B,
    TXT_NSH,
    TXT_PMD,
    TXT_READY_IN,
    TXT_ROWS,
    TXT_SPS,
    TXT_SWODY1,
    TXT_UNWANTED,
    TXT_WSW,
    TXT_ZFP,
    add_old_data,
    add_text_bulletins,
    bulletin,
    make_settings,
    snapshot,
    text_name,
    write_bulletin,
)
from tests.test_retention import LONG_AGO, set_mtime

WANTED = TXT_READY_IN | TXT_HIDDEN_IN | TXT_ERROR


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def text_tree(tree):
    return add_text_bulletins(tree)


def cfg(tmp_path, tree, regions="IN", **kw):
    return make_settings(tmp_path, tree.root, emwin_text_regions=regions, **kw)


def ingestor(settings, clock=None):
    return Ingestor(settings, clock=clock or Clock(), executor_factory=lambda n: InlineExecutor())


def rows(settings, columns="status"):
    """``{file name: column value(s)}`` for every emwin_text row."""
    conn = db.connect(settings.db_path)
    try:
        out = {}
        for r in conn.execute(f"SELECT src_relpath, {columns} FROM emwin_text"):
            values = tuple(r)[1:]
            out[r["src_relpath"].rsplit("/", 1)[1]] = values[0] if len(values) == 1 else values
        return out
    finally:
        conn.close()


def by_status(settings, status):
    return {name for name, s in rows(settings).items() if s == status}


def index_and_read(settings, clock=None):
    ing = ingestor(settings, clock)
    ing.walk_and_index()
    while ing.read_text():
        pass
    return ing


# ------------------------------------------------------------------ walk


def test_walk_collects_only_wanted_names(text_tree):
    result = walk(text_tree.root, text=True)
    assert result.text_walked
    assert {rel.rsplit("/", 1)[1] for rel in result.text_files} == WANTED
    assert result.text_seen == set(result.text_files)
    assert TEXT_DIR_REL in result.listed_emwin_dirs
    f = result.text_files[f"{TEXT_DIR_REL}/{TXT_ZFP}"]
    assert (f.name.product_id, f.name.issued_iso, f.name.seq) == (
        "ZFPINDIN",
        "2026-12-11T11:14:53Z",
        "428726",
    )
    assert f.mtime_ns == OLD_MTIME * 10**9
    # EMWIN images in the other folders are found exactly as before.
    assert len(result.emwin_files) == len(walk(text_tree.root).emwin_files) == 10


def test_walk_without_text_ignores_bulletins(text_tree):
    result = walk(text_tree.root)
    assert not result.text_walked
    assert result.text_files == {} and result.text_seen == set()


class CountingEntry:
    """A DirEntry stand-in that records which names were stat'ed."""

    def __init__(self, entry, seen):
        self._entry, self._seen = entry, seen
        self.name, self.path = entry.name, entry.path

    def stat(self, **kw):
        self._seen.append(self.name)
        return self._entry.stat(**kw)

    def is_dir(self, **kw):
        return self._entry.is_dir(**kw)

    def is_file(self, **kw):
        return self._entry.is_file(**kw)

    def is_symlink(self):
        return self._entry.is_symlink()


def test_walk_stats_only_new_wanted_names(text_tree, monkeypatch):
    statted: list[str] = []
    real = ingest._scandir

    def scandir(path):
        entries = real(path)
        if entries is None or not str(path).endswith(TEXT_DIR_REL):
            return entries
        return [CountingEntry(e, statted) for e in entries]

    monkeypatch.setattr(ingest, "_scandir", scandir)
    known = {f"{TEXT_DIR_REL}/{TXT_ZFP}", f"{TEXT_DIR_REL}/{TXT_AFD}"}
    result = walk(text_tree.root, text=True, text_known=known)
    # No data, tabular or foreign bulletin, and not the symlink (its target is not looked at).
    assert set(statted) == WANTED - {TXT_ZFP, TXT_AFD, TXT_LINK}
    assert not set(statted) & set(TXT_UNWANTED)
    # A known name is still recorded as present, or the delete guard would see it as gone.
    assert known <= result.text_seen
    assert not known & set(result.text_files)


def test_missing_text_folder_is_not_an_error(tmp_path, tree, caplog):
    for f in (tree.emwin / "Text").iterdir():
        f.unlink()
    (tree.emwin / "Text").rmdir()
    settings = cfg(tmp_path, tree)
    with caplog.at_level(logging.WARNING):
        ing = index_and_read(settings)
        ing.walk_and_index()
    ing.close()
    assert rows(settings) == {}
    assert "EMWIN/Text" not in caplog.text


# ------------------------------------------------------------------ index and read


def test_one_pass_indexes_every_wanted_name_as_pending(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree, emwin_text_national=False)
    ing = ingestor(settings)
    stats = ing.walk_and_index()
    ing.close()
    assert stats.text_new == TXT_ROWS == 17
    found = rows(settings)
    assert set(found) == WANTED
    assert set(found.values()) == {"pending"}
    # A national product is indexed while national products are off: it must not look missing.
    assert TXT_SWODY1 in found
    identity = rows(settings, "product_id, key, type, office, suffix, issued_time, seq")
    assert identity[TXT_ZFP] == (
        "ZFPINDIN",
        "zfpindin",
        "ZFP",
        "IND",
        "IN",
        "2026-12-11T11:14:53Z",
        "428726",
    )


def test_read_decides_ready_hidden_or_error(tmp_path, text_tree, caplog):
    settings = cfg(tmp_path, text_tree)
    with caplog.at_level(logging.WARNING):
        index_and_read(settings).close()
    assert by_status(settings, "ready") == TXT_READY_IN
    assert by_status(settings, "hidden") == TXT_HIDDEN_IN
    assert by_status(settings, "error") == TXT_ERROR
    detail = rows(settings, "prefixes, headline")
    assert detail[TXT_ZFP] == ("IN", None)
    assert detail[TXT_AFD] == ("", None)  # "...New AVIATION..." is not a headline for an AFD
    assert detail[TXT_HWO] == ("KS,MO", None)  # the state changes in the middle of the line
    assert detail[TXT_ESF] == ("OK,TX", None)  # the zone line runs over two lines
    assert detail[TXT_SPS] == ("NC", None)
    assert detail[TXT_NSH][0] == "LM" and detail[TXT_CWF][0] == "GM"
    assert detail[TXT_MCD][0] == "LA"
    assert detail[TXT_WSW] == (
        "OR",
        "WINTER WEATHER ADVISORY NOW IN EFFECT UNTIL 1 PM PST THIS AFTERNOON",
    )
    assert detail[TXT_SWODY1] == ("", "NO SEVERE THUNDERSTORM AREAS FORECAST")
    assert detail[TXT_NPW_A] == ("IN", "WIND ADVISORY IN EFFECT FOR INZ047")
    assert detail[TXT_PMD] == ("", None)
    assert detail[TXT_LSR] == ("", None)  # bytes that are not UTF-8 do not stop the read
    errors = rows(settings, "last_error, attempts, headline, prefixes")
    assert "larger than" in errors[TXT_BIG][0]
    assert "outside the SatDump directory" in errors[TXT_LINK][0]
    assert errors[TXT_LINK][1:] == (1, None, "")
    # Nothing about the link's target is recorded, not even its size or mtime.
    assert rows(settings, "src_size, src_mtime_ns")[TXT_LINK] == (0, 0)


def test_escaping_symlink_content_never_reaches_the_index(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree, regions="IN,OR")
    index_and_read(settings).close()
    conn = db.connect(settings.db_path)
    dump = "\n".join(str(tuple(r)) for r in conn.execute("SELECT * FROM emwin_text"))
    conn.close()
    assert "SECRET" not in dump
    assert rows(settings)[TXT_LINK] == "error"


def test_regions_decide_what_is_shown(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree, regions="mo, nc,LM")
    index_and_read(settings).close()
    assert by_status(settings, "ready") == {TXT_HWO, TXT_SPS, TXT_NSH, TXT_SWODY1, TXT_PMD}
    assert rows(settings)[TXT_CWF] == "hidden"  # GMZ only: FL would not show it either


def test_default_settings_show_national_products_only(tmp_path, text_tree):
    settings = make_settings(tmp_path, text_tree.root)
    index_and_read(settings).close()
    assert by_status(settings, "ready") == {TXT_SWODY1, TXT_PMD}
    assert by_status(settings, "hidden") == (TXT_READY_IN | TXT_HIDDEN_IN) - {TXT_SWODY1, TXT_PMD}


def test_unsettled_bulletin_waits(tmp_path, text_tree):
    fresh = write_bulletin(text_tree, text_name("AFDIWXIN", "600001"), bulletin("AFDIWX"), NOW - 5)
    settings = cfg(tmp_path, text_tree)
    clock = Clock()
    ing = index_and_read(settings, clock)
    assert rows(settings)[fresh.name] == "pending"
    clock.now = NOW + 45  # settled now; the two error rows are not due before NOW + 60
    ing.walk_and_index()
    assert ing.read_text() == 1
    ing.close()
    assert rows(settings)[fresh.name] == "ready"


def test_bulletin_still_growing_is_read_once_it_settles(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree)
    clock = Clock()
    path = write_bulletin(text_tree, text_name("AFDIWXIN", "600001"), b"AFD", NOW - 5)
    ing = ingestor(settings, clock)
    ing.walk_and_index()
    write_bulletin(text_tree, path.name, bulletin("AFDIWX", "ILZ001-120400-"), NOW + 10)
    clock.now = NOW + 20
    stats = ing.walk_and_index()
    assert stats.text_changed == 1
    assert ing.read_text() == TXT_ROWS  # the others; this one was modified 10 s ago
    assert rows(settings)[path.name] == "pending"
    clock.now = NOW + 60
    assert ing.read_text() == 1
    ing.close()
    assert rows(settings, "status, prefixes")[path.name] == ("hidden", "IL")


def test_unreadable_bulletin_is_retried_after_backoff(tmp_path, text_tree, caplog):
    settings = cfg(tmp_path, text_tree)
    clock = Clock()
    path = text_tree.emwin / "Text" / TXT_AFD
    path.chmod(0)
    try:
        with caplog.at_level(logging.WARNING):
            ing = index_and_read(settings, clock)
        assert rows(settings, "status, attempts")[TXT_AFD] == ("error", 1)
        assert f"failed to read {TEXT_DIR_REL}/{TXT_AFD} (attempt 1)" in caplog.text
        assert rows(settings)[TXT_ZFP] == "ready"  # the others are unaffected
    finally:
        path.chmod(0o644)
    os.utime(path, (OLD_MTIME, OLD_MTIME))
    clock.now = NOW + 30
    ing.walk_and_index()
    assert ing.read_text() == 0  # not due yet: the first retry comes after 60 s
    clock.now = NOW + 61
    assert ing.read_text() == 3  # this one and the fixture's two permanent failures
    ing.close()
    assert rows(settings, "status, last_error")[TXT_AFD] == ("ready", None)
    assert by_status(settings, "error") == TXT_ERROR


def test_oversized_file_stays_hidden_while_it_stays_that_size(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree, retry_max_seconds=120)
    clock = Clock()
    ing = index_and_read(settings, clock)
    for step in range(1, 4):
        clock.now = NOW + step * 1000
        ing.walk_and_index()
        ing.read_text()
        assert rows(settings)[TXT_BIG] == "error"
    assert rows(settings, "attempts")[TXT_BIG] == 4
    ing.close()


def test_read_step_takes_the_newest_first_up_to_its_limit(tmp_path, text_tree, monkeypatch):
    monkeypatch.setattr(ingest, "TEXT_MAX_READS_PER_STEP", 3)
    settings = cfg(tmp_path, text_tree)
    ing = ingestor(settings)
    ing.walk_and_index()
    assert ing.read_text() == 3
    ing.close()
    read = {n for n, s in rows(settings).items() if s != "pending"}
    # Ordered by issue time, then sequence: the three highest sequences at 11:14:53.
    assert read == {TXT_LINK, TXT_BIG, TXT_LSR}


def test_run_forever_reads_one_step_per_pass(tmp_path, text_tree, monkeypatch):
    monkeypatch.setattr(ingest, "TEXT_MAX_READS_PER_STEP", 5)
    settings = cfg(tmp_path, text_tree)
    ing = ingestor(settings)

    def stop_after_first_pass():
        ing.stop_event.set()
        return 0

    monkeypatch.setattr(ing, "fill", stop_after_first_pass)
    monkeypatch.setattr(ing, "_install_signal_handlers", lambda: None)
    ing.run_forever()
    assert len(by_status(settings, "pending")) == TXT_ROWS - 5


def test_run_once_reads_every_settled_bulletin(tmp_path, text_tree, monkeypatch):
    monkeypatch.setattr(ingest, "TEXT_MAX_READS_PER_STEP", 5)
    settings = cfg(tmp_path, text_tree)
    ingestor(settings).run_once()
    assert by_status(settings, "pending") == set()
    assert by_status(settings, "ready") == TXT_READY_IN


def test_same_product_time_and_sequence_is_indexed_once(tmp_path, text_tree, caplog):
    twin = TXT_AFD.replace(".txt", ".TXT")
    write_bulletin(text_tree, twin, bulletin("AFDIND"))
    settings = cfg(tmp_path, text_tree)
    ing = ingestor(settings)
    with caplog.at_level(logging.WARNING):
        ing.walk_and_index()
        ing.walk_and_index()
    ing.close()
    assert len({TXT_AFD, twin} & set(rows(settings))) == 1
    assert caplog.text.count("another bulletin of the same product") == 1


def test_two_bulletins_at_one_timestamp_are_both_indexed(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree)
    index_and_read(settings).close()
    pair = rows(settings, "issued_time, seq, status")
    assert pair[TXT_NPW_A] == ("2026-12-11T08:47:06Z", "500111", "ready")
    assert pair[TXT_NPW_B] == ("2026-12-11T08:47:06Z", "500115", "ready")


# ------------------------------------------------------------------ settings changes


def test_added_region_shows_bulletins_already_read_without_reading_again(
    tmp_path, text_tree, monkeypatch, caplog
):
    index_and_read(cfg(tmp_path, text_tree)).close()

    def no_reads(*a, **kw):
        raise AssertionError("a bulletin was read again")

    monkeypatch.setattr(Ingestor, "_read_bulletin", staticmethod(no_reads))
    settings = cfg(tmp_path, text_tree, regions="IN,NC")
    with caplog.at_level(logging.INFO):
        ing = ingestor(settings)
    assert "1 now shown, 0 now hidden, 0 removed" in caplog.text
    assert by_status(settings, "ready") == TXT_READY_IN | {TXT_SPS}
    ing.walk_and_index()
    assert ing.read_text() == 0  # the two error rows are not due; nothing else is unread
    ing.close()


def test_removed_region_hides_its_bulletins(tmp_path, text_tree):
    index_and_read(cfg(tmp_path, text_tree, regions="IN,NC")).close()
    settings = cfg(tmp_path, text_tree, regions="NC")
    ingestor(settings).close()
    assert by_status(settings, "ready") == {TXT_SPS, TXT_SWODY1, TXT_PMD}


def test_national_switched_off_and_on_again(tmp_path, text_tree, caplog):
    index_and_read(cfg(tmp_path, text_tree)).close()
    off = cfg(tmp_path, text_tree, emwin_text_national=False)
    ing = ingestor(off)
    assert by_status(off, "ready") == TXT_READY_IN - {TXT_SWODY1, TXT_PMD}
    with caplog.at_level(logging.WARNING):
        for _ in range(3):
            stats = ing.walk_and_index()
            assert (stats.text_removed, stats.text_removal_skipped) == (0, 0)
    ing.close()
    assert "delete guard" not in caplog.text
    assert len(rows(off)) == TXT_ROWS
    on = cfg(tmp_path, text_tree)
    ingestor(on).close()
    assert by_status(on, "ready") == TXT_READY_IN


def test_text_indexing_off_hides_everything_and_keeps_the_rows(tmp_path, text_tree, caplog):
    index_and_read(cfg(tmp_path, text_tree)).close()
    off = cfg(tmp_path, text_tree, regions="", emwin_text_national=False)
    assert not off.emwin_text_enabled
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        ing = ingestor(off)
        for _ in range(3):
            stats = ing.walk_and_index()
            assert ing.read_text() == 0
            assert (stats.text_new, stats.text_removed, stats.text_removal_skipped) == (0, 0, 0)
        ing.close()
    assert by_status(off, "ready") == set()
    assert len(rows(off)) == TXT_ROWS
    assert "EMWIN/Text" not in caplog.text
    # Back on: shown again from the stored prefixes.
    on = cfg(tmp_path, text_tree)
    ingestor(on).close()
    assert by_status(on, "ready") == TXT_READY_IN


def test_nothing_is_indexed_when_text_indexing_starts_off(tmp_path, text_tree, monkeypatch):
    def no_reads(*a, **kw):
        raise AssertionError("a bulletin was opened")

    monkeypatch.setattr(Ingestor, "_read_bulletin", staticmethod(no_reads))
    off = cfg(tmp_path, text_tree, regions="", emwin_text_national=False)
    ingestor(off).run_once()
    assert rows(off) == {}


def test_type_removed_from_the_catalog_loses_its_rows_without_the_guard(
    tmp_path, text_tree, monkeypatch, caplog
):
    index_and_read(cfg(tmp_path, text_tree)).close()
    monkeypatch.delitem(naming.EMWIN_TEXT_TYPES, "NPW")
    settings = cfg(tmp_path, text_tree, delete_guard_fraction=0.01)
    with caplog.at_level(logging.INFO):
        ing = ingestor(settings)
        stats = ing.walk_and_index()
        ing.close()
    assert "2 removed (type no longer indexed)" in caplog.text
    assert not {TXT_NPW_A, TXT_NPW_B} & set(rows(settings))
    assert len(rows(settings)) == TXT_ROWS - 2
    assert (stats.text_new, stats.text_removal_skipped) == (0, 0)  # and not indexed again
    assert "delete guard" not in caplog.text
    assert (text_tree.emwin / "Text" / TXT_NPW_A).is_file()


def test_unknown_region_is_warned_about(tmp_path, text_tree, caplog):
    with caplog.at_level(logging.WARNING):
        ingestor(cfg(tmp_path, text_tree, regions="IN,IM")).close()
    assert "SATDS_EMWIN_TEXT_REGIONS: IM is not a known state or marine area" in caplog.text
    caplog.clear()
    with caplog.at_level(logging.WARNING):
        ingestor(cfg(tmp_path, text_tree, regions="IN,OH,LM")).close()
    assert "SATDS_EMWIN_TEXT_REGIONS" not in caplog.text


# ------------------------------------------------------------------ removal and the guard


def test_deleted_bulletin_leaves_the_index(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree)
    ing = index_and_read(settings)
    (text_tree.emwin / "Text" / TXT_AFD).unlink()
    stats = ing.walk_and_index()
    ing.close()
    assert stats.text_removed == 1
    assert TXT_AFD not in rows(settings)
    assert len(rows(settings)) == TXT_ROWS - 1


def test_unlistable_text_folder_keeps_its_bulletins(tmp_path, text_tree, caplog):
    settings = cfg(tmp_path, text_tree)
    ing = index_and_read(settings)
    folder = text_tree.emwin / "Text"
    folder.chmod(0)
    try:
        with caplog.at_level(logging.WARNING):
            stats = ing.walk_and_index()
    finally:
        folder.chmod(0o755)
    ing.close()
    assert stats.text_removed == 0
    assert len(rows(settings)) == TXT_ROWS
    assert "EMWIN/Text/ is missing or unreadable; keeping its indexed text bulletins" in caplog.text


def test_bulk_disappearance_trips_the_guard(tmp_path, text_tree, caplog):
    settings = cfg(tmp_path, text_tree)  # guard fraction 0.5 of 17 rows
    ing = index_and_read(settings)
    for name in sorted(WANTED)[:9]:
        (text_tree.emwin / "Text" / name).unlink()
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    ing.close()
    assert (stats.text_removed, stats.text_removal_skipped) == (0, 9)
    assert len(rows(settings)) == TXT_ROWS
    assert "delete guard: 9 of 17 indexed text bulletins in EMWIN/Text/" in caplog.text
    # The image folders are judged on their own and lost nothing.
    assert stats.emwin_removal_skipped == 0


# ------------------------------------------------------------------ retention


@pytest.fixture
def old_text(text_tree):
    """add_old_data() plus 12 more expired, wanted bulletins (13 with its own TEXT_OLD)."""
    add_old_data(text_tree)
    for i in range(12):
        write_bulletin(
            text_tree,
            text_name("AFDINDIN", f"1000{i:02d}", stamp=f"20261101{i:02d}0000"),
            bulletin("AFDIND"),
        )
    # A bulletin that is never indexed expires too, exactly as before.
    write_bulletin(text_tree, text_name("SAHOURLY", "100099", stamp="20261101120000"), b"METAR")
    for dirpath, _dirs, _files in os.walk(text_tree.root):
        os.utime(dirpath, (RETAIN_NOW, RETAIN_NOW))
    return text_tree


def expired(settings):
    return {n for n in rows(settings) if "_C_KWIN_202611" in n}


def test_prune_removes_expired_bulletins_and_their_rows_without_the_guard(
    tmp_path, old_text, caplog
):
    settings = cfg(tmp_path, old_text, retention_days=30, delete_guard_fraction=0.1)
    ing = index_and_read(settings, Clock(RETAIN_NOW))
    assert len(expired(settings)) == 13
    assert len(rows(settings)) == TXT_ROWS + 13  # 13 of 30: far over the 10% guard fraction
    with caplog.at_level(logging.INFO):
        assert ing.prune_if_due() == PRUNE_DONE
        stats = ing.walk_and_index()
    ing.close()
    assert expired(settings) == set()
    assert len(rows(settings)) == TXT_ROWS
    assert not [f for f in (old_text.emwin / "Text").iterdir() if "_C_KWIN_202611" in f.name]
    assert (old_text.emwin / "Text" / TXT_ZFP).is_file()
    assert "emwin_text=13" in caplog.text
    assert "delete guard" not in caplog.text
    assert (stats.text_removed, stats.text_removal_skipped) == (0, 0)


def test_a_bulletin_past_its_end_time_is_not_past_retention(tmp_path, old_text):
    """An end time never deletes anything: retention goes by the issue time alone."""
    settings = cfg(tmp_path, old_text, retention_days=30)
    ing = index_and_read(settings, Clock(RETAIN_NOW))  # 2026-12-11T12:00:00Z
    ends = rows(settings, "expires_time")
    past_end = {TXT_ESF, TXT_SPS}  # ended 2026-12-10T21:00Z and 2026-12-11T04:00Z
    assert all(ends[n] < "2026-12-11T12:00:00Z" for n in past_end)
    before = {n: v for n, v in rows(settings, "status, expires_time").items() if "202612" in n}
    assert ing.prune_if_due() == PRUNE_DONE
    ing.walk_and_index()
    ing.close()
    after = rows(settings, "status, expires_time")
    assert after == before  # only the November bulletins went
    for name in past_end:
        assert (old_text.emwin / "Text" / name).is_file()


def test_row_orphaned_by_an_interrupted_prune_is_cleaned_up(tmp_path, old_text):
    settings = cfg(tmp_path, old_text, retention_days=30)
    ing = index_and_read(settings, Clock(RETAIN_NOW))
    # The file went but its row stayed, as after a crash between the two steps.
    (old_text.emwin / "Text" / TEXT_OLD).unlink()
    assert TEXT_OLD in rows(settings)
    assert ing.prune_if_due() == PRUNE_DONE
    ing.close()
    assert expired(settings) == set()


def test_empty_text_folder_is_kept_while_rows_refer_to_it(tmp_path, old_text):
    settings = cfg(tmp_path, old_text, retention_days=30)
    ing = index_and_read(settings, Clock(RETAIN_NOW))
    folder = old_text.emwin / "Text"
    # Every file vanishes without a walk noticing, as when the guard is holding the rows.
    for f in list(folder.iterdir()):
        f.unlink()
    set_mtime(folder, LONG_AGO)
    assert ing.prune_if_due() == PRUNE_DONE
    assert folder.is_dir()
    assert len(rows(settings)) == TXT_ROWS  # the unexpired rows are still held
    ing.close()


# ------------------------------------------------------------------ logging and safety


def test_pass_and_census_logs(tmp_path, text_tree, caplog):
    settings = cfg(tmp_path, text_tree)
    ing = ingestor(settings)
    with caplog.at_level(logging.INFO):
        ing.walk_and_index()
        ing.read_text()
        ing.walk_and_index()
    ing.close()
    census = [r.getMessage() for r in caplog.records if "not indexed" in r.getMessage()]
    assert len(census) == 1  # once per start, not once per pass
    # Uncatalogued types with a US suffix: FWF, NWX, OFF, PFM (SAHOURLY and CN are not US).
    assert "4 files of 4 types" in census[0]
    for part in ("FWF=1", "NWX=1", "OFF=1", "PFM=1"):
        assert part in census[0]
    passes = [r.getMessage() for r in caplog.records if r.getMessage().startswith("pass done")]
    assert (
        "text new=17 changed=0 removed=0 removal_skipped=0 text_ready=0/17 text_pending=17"
        in passes[0]
    )
    assert (
        "text new=0 changed=0 removed=0 removal_skipped=0 text_ready=8/17 text_pending=0 text_error=2"
        in (passes[1])
    )


def test_ingest_never_changes_the_satdump_directory(tmp_path, text_tree):
    before = snapshot(text_tree.root)
    ingestor(cfg(tmp_path, text_tree)).run_once()
    assert snapshot(text_tree.root) == before


def test_walk_does_not_stat_a_symlinks_target(text_tree, monkeypatch):
    statted: list[str] = []
    real = ingest._scandir

    def scandir(path):
        entries = real(path)
        if entries is None or not str(path).endswith(TEXT_DIR_REL):
            return entries
        return [CountingEntry(e, statted) for e in entries]

    monkeypatch.setattr(ingest, "_scandir", scandir)
    result = ingest.walk(text_tree.root, text=True)
    link = result.text_files[f"{TEXT_DIR_REL}/{TXT_LINK}"]
    assert (link.size, link.mtime_ns) == (0, 0)
    assert TXT_LINK not in statted


def test_read_step_reads_before_taking_the_write_lock(tmp_path, text_tree, monkeypatch):
    """Files are read outside the transaction, so a slow SatDump mount cannot hold the lock."""
    ing = ingestor(cfg(tmp_path, text_tree))
    ing.walk_and_index()
    in_transaction: list[bool] = []
    real = Ingestor._read_bulletin

    def spy(real_root, rel):
        in_transaction.append(ing.conn.in_transaction)
        return real(real_root, rel)

    monkeypatch.setattr(Ingestor, "_read_bulletin", staticmethod(spy))
    assert ing.read_text() == TXT_ROWS
    assert in_transaction and not any(in_transaction)


# ------------------------------------------------------------------ end time, read version


def test_read_records_the_end_time_and_read_version(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree)
    index_and_read(settings).close()
    ends = rows(settings, "expires_time")
    assert ends[TXT_ZFP] == "2026-12-12T04:00:00Z"  # -120400-, issued 2026-12-11T11:14:53Z
    assert ends[TXT_ESF] == "2026-12-10T21:00:00Z"  # two-line zone line ending -102100-
    assert ends[TXT_HWO] == "2026-12-12T12:00:00Z"
    assert ends[TXT_SPS] == "2026-12-11T04:00:00Z"  # hidden rows get one too
    assert ends[TXT_NPW_A] == ends[TXT_NPW_B] == "2026-12-11T21:00:00Z"
    assert ends[TXT_AFD] is None and ends[TXT_SWODY1] is None and ends[TXT_LSR] is None
    assert ends[TXT_BIG] is None and ends[TXT_LINK] is None
    versions = rows(settings, "status, read_version")
    for name in TXT_READY_IN | TXT_HIDDEN_IN:
        assert versions[name][1] == ingest.TEXT_READ_VERSION, name
    for name in TXT_ERROR:
        assert versions[name] == ("error", 0)
    assert by_status(settings, "ready") == TXT_READY_IN
    assert by_status(settings, "hidden") == TXT_HIDDEN_IN
    assert by_status(settings, "error") == TXT_ERROR


def as_read_by_an_earlier_version(settings):
    """Put the index back to what the version before end times left: read, nothing recorded."""
    conn = db.connect(settings.db_path)
    conn.execute("UPDATE emwin_text SET read_version = 0, expires_time = NULL")
    conn.close()


def test_earlier_reads_are_read_again_newest_first_and_stay_visible(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree)
    ing = index_and_read(settings)
    as_read_by_an_earlier_version(settings)
    assert ing.read_text(3) == 3
    ing.close()
    state = rows(settings, "status, read_version")
    again = {n for n, (_, version) in state.items() if version == ingest.TEXT_READ_VERSION}
    # Ordered by issue time, then sequence, among the read rows (the error rows are not).
    assert again == {TXT_LSR, text_name("PNSINDIN", "500120"), TXT_MCD}
    # The ones still waiting are as visible as before.
    assert by_status(settings, "ready") == TXT_READY_IN
    assert by_status(settings, "hidden") == TXT_HIDDEN_IN
    assert rows(settings, "expires_time")[TXT_ZFP] is None


def test_new_bulletins_are_read_before_earlier_reads(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree)
    ing = index_and_read(settings)
    as_read_by_an_earlier_version(settings)
    new = text_name("NOWINDIN", "400000", stamp="20261210000000")  # older than every other
    write_bulletin(text_tree, new, bulletin("FPUS73 KIND 100000", "NOWIND", "INZ047-100600-"))
    ing.walk_and_index()
    assert ing.read_text(1) == 1
    ing.close()
    state = rows(settings, "status, read_version, expires_time")
    assert state[new] == ("ready", ingest.TEXT_READ_VERSION, "2026-12-10T06:00:00Z")
    assert all(version == 0 for name, (_, version, _) in state.items() if name != new)


def test_run_once_finishes_the_reread_and_the_next_run_reads_nothing(
    tmp_path, text_tree, monkeypatch, caplog
):
    monkeypatch.setattr(ingest, "TEXT_MAX_READS_PER_STEP", 4)
    settings = cfg(tmp_path, text_tree)
    index_and_read(settings).close()
    as_read_by_an_earlier_version(settings)
    before = rows(settings)

    opened: list[str] = []
    real = Ingestor._read_bulletin

    def counting(real_root, rel):
        opened.append(rel.rsplit("/", 1)[1])
        return real(real_root, rel)

    monkeypatch.setattr(Ingestor, "_read_bulletin", staticmethod(counting))
    with caplog.at_level(logging.INFO):
        ingestor(settings).run_once()
    assert caplog.text.count("text bulletin(s) again for read version 1") == 4  # 15 rows, 4 a step
    caplog.clear()
    state = rows(settings, "status, read_version, expires_time")
    for name in TXT_READY_IN | TXT_HIDDEN_IN:
        assert state[name][1] == ingest.TEXT_READ_VERSION, name
    for name in TXT_ERROR:  # could never be read: still not shown, and not counted as read
        assert state[name][:2] == ("error", 0)
    assert rows(settings) == before  # each is as visible as it was
    assert state[TXT_ZFP][2] == "2026-12-12T04:00:00Z"
    assert sorted(set(opened) - TXT_ERROR) == sorted(TXT_READY_IN | TXT_HIDDEN_IN)
    assert len(opened) == len(set(opened))  # once each

    opened.clear()
    with caplog.at_level(logging.INFO):
        ingestor(settings).run_once()
    assert set(opened) <= TXT_ERROR
    assert "again for read version" not in caplog.text


def test_reread_query_uses_the_read_version_index(tmp_path, text_tree):
    settings = cfg(tmp_path, text_tree)
    index_and_read(settings).close()
    conn = db.connect(settings.db_path)
    plan = conn.execute(f"EXPLAIN QUERY PLAN {ingest.TEXT_REREAD_SQL}", (500,)).fetchall()
    conn.close()
    assert "emwin_text_by_read_version" in " ".join(r["detail"] for r in plan)


def test_reread_of_an_unreadable_file_fails_like_any_read(tmp_path, text_tree, caplog):
    settings = cfg(tmp_path, text_tree)
    clock = Clock()
    ing = index_and_read(settings, clock)
    as_read_by_an_earlier_version(settings)
    path = text_tree.emwin / "Text" / TXT_AFD
    path.chmod(0)
    try:
        with caplog.at_level(logging.WARNING):
            while ing.read_text():
                pass
        state = rows(settings, "status, attempts, read_version")
        assert state[TXT_AFD] == ("error", 1, 0)  # not shown until a later read succeeds
        # The others were still read again in the same step.
        for name in (TXT_READY_IN | TXT_HIDDEN_IN) - {TXT_AFD}:
            assert state[name][2] == ingest.TEXT_READ_VERSION, name
        assert by_status(settings, "ready") == TXT_READY_IN - {TXT_AFD}
    finally:
        path.chmod(0o644)
    os.utime(path, (OLD_MTIME, OLD_MTIME))
    clock.now = NOW + 61
    ing.walk_and_index()
    ing.read_text()
    ing.close()
    assert rows(settings, "status, read_version")[TXT_AFD] == ("ready", ingest.TEXT_READ_VERSION)
    assert by_status(settings, "ready") == TXT_READY_IN
