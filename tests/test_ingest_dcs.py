"""DCS gauge messages in the ingest pipeline (change add-dcs-gauges)."""

from __future__ import annotations

import json
import logging
import shutil

import pytest

from sat_datasite import db, ingest
from sat_datasite.ingest import DCS_READ_VERSION, Ingestor, InlineExecutor
from tests.conftest import (
    DCS_CREEK,
    DCS_DIR,
    DCS_ERROR,
    DCS_FRIAR,
    DCS_KINDS,
    DCS_LINK,
    DCS_RAIN,
    DCS_READY,
    DCS_RIVER,
    DCS_RIVER_NAME,
    DCS_ROWS,
    DCS_TRUNCATED,
    NOW,
    OLD_MTIME,
    add_dcs_messages,
    dcs_doc,
    dcs_name,
    make_settings,
    write_dcs,
)


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


@pytest.fixture
def dcs_tree(tree):
    return add_dcs_messages(tree)


def cfg(tmp_path, tree, **kw):
    return make_settings(tmp_path, tree.root, **kw)


def ingestor(settings, clock=None):
    return Ingestor(settings, clock=clock or Clock(), executor_factory=lambda n: InlineExecutor())


def rows(settings, columns="status"):
    """``{file name: column value(s)}`` for every dcs_messages row."""
    conn = db.connect(settings.db_path)
    try:
        out = {}
        for r in conn.execute(f"SELECT src_relpath, {columns} FROM dcs_messages"):
            values = tuple(r)[1:]
            out[r["src_relpath"].split("/", 1)[1]] = values[0] if len(values) == 1 else values
        return out
    finally:
        conn.close()


def index_and_read(settings, clock=None):
    ing = ingestor(settings, clock)
    ing.walk_and_index()
    while ing.read_dcs():
        pass
    return ing


# ------------------------------------------------------------------ discovery


def test_fixture_gives_the_documented_rows(tmp_path, dcs_tree):
    settings = cfg(tmp_path, dcs_tree)
    ing = ingestor(settings)
    stats = ing.walk_and_index()
    assert stats.dcs_new == DCS_ROWS
    assert set(rows(settings).values()) == {"pending"}
    while ing.read_dcs():
        pass
    ing.close()
    status = rows(settings)
    assert len(status) == DCS_ROWS
    assert sum(s == "ready" for s in status.values()) == DCS_READY
    assert {n for n, s in status.items() if s == "error"} == {DCS_TRUNCATED, DCS_LINK}
    assert len(status) - DCS_READY == DCS_ERROR
    kinds = rows(settings, "kind")
    assert {k: sum(v == k for v in kinds.values()) for k in DCS_KINDS} == DCS_KINDS
    assert "notes.txt" not in status


def test_non_matching_names_are_not_opened(tmp_path, dcs_tree, monkeypatch):
    opened: list[str] = []
    real = Ingestor._read_message

    def spy(real_root, rel):
        opened.append(rel)
        return real(real_root, rel)

    monkeypatch.setattr(Ingestor, "_read_message", staticmethod(spy))
    index_and_read(cfg(tmp_path, dcs_tree)).close()
    assert len(opened) == DCS_ROWS
    assert all(rel.endswith(".dcs.json") for rel in opened)


def test_no_dcs_directory_is_not_an_error(tmp_path, tree, caplog):
    assert not (tree.root / DCS_DIR).exists()
    settings = cfg(tmp_path, tree)
    with caplog.at_level(logging.WARNING):
        ing = ingestor(settings)
        stats = ing.walk_and_index()
        assert ing.read_dcs() == 0
        ing.close()
    assert "DCS" not in caplog.text
    assert (stats.dcs_new, stats.dcs_removed, stats.dcs_removal_skipped) == (0, 0, 0)
    assert rows(settings) == {}


def test_subdirectories_and_directories_named_like_messages_are_ignored(tmp_path, tree):
    (tree.root / DCS_DIR / "sub").mkdir(parents=True)
    sent = "2026-12-11 10:09:30"
    write_dcs(tree, "sub/" + dcs_name(sent), dcs_doc(DCS_RIVER, sent))
    (tree.root / DCS_DIR / "dir.dcs.json").mkdir()
    settings = cfg(tmp_path, tree)
    index_and_read(settings).close()
    assert rows(settings) == {}


def test_pass_log_line_counts_dcs(tmp_path, dcs_tree, caplog):
    with caplog.at_level(logging.INFO):
        ing = ingestor(cfg(tmp_path, dcs_tree))
        ing.walk_and_index()
        ing.close()
    assert f"dcs new={DCS_ROWS} changed=0 removed=0 removal_skipped=0" in caplog.text
    assert f"dcs_ready=0/{DCS_ROWS} dcs_pending={DCS_ROWS} dcs_error=0" in caplog.text


# ------------------------------------------------------------------ what is stored


def test_stored_columns_of_a_data_row(tmp_path, dcs_tree):
    settings = cfg(tmp_path, dcs_tree)
    index_and_read(settings).close()
    row = rows(
        settings,
        "status, read_version, kind, address, carrier_time, station_name, measure_name, lat, "
        "lon, code, newest_time, interval_minutes, readings, last_error",
    )[dcs_name("2026-12-11 10:09:30")]
    assert row == (
        "ready",
        DCS_READ_VERSION,
        "data",
        DCS_RIVER,
        "2026-12-11T10:09:30Z",
        DCS_RIVER_NAME,
        "Height, river stage",
        35.0561,
        -85.3067,
        "HG",
        "2026-12-11T10:00:00Z",
        15,
        "[13.55, 13.53, 13.51, 13.5, 13.49, 13.48, 13.46, 13.45]",
        None,
    )


def test_stored_columns_of_missed_and_other_rows(tmp_path, dcs_tree):
    settings = cfg(tmp_path, dcs_tree)
    index_and_read(settings).close()
    stored = rows(settings, "status, kind, address, carrier_time, code, readings")
    assert stored[dcs_name("2026-12-08 22:17:50")] == (
        "ready",
        "missed",
        DCS_CREEK,
        "2026-12-08T22:17:50Z",
        None,
        None,
    )
    assert stored[dcs_name("2026-12-11 09:43:30")] == (
        "ready",
        "other",
        DCS_FRIAR,
        "2026-12-11T09:43:30Z",
        None,
        None,
    )
    # Parity errors and a missing end of transmission: counted for the station, no readings.
    for sent in ("2026-12-11 11:09:30", "2026-12-11 10:39:30"):
        assert stored[dcs_name(sent)][1:3] == ("other", DCS_RIVER)
        assert stored[dcs_name(sent)][5] is None


def test_carrier_start_an_hour_early_is_timed_by_the_message_end(tmp_path, dcs_tree):
    settings = cfg(tmp_path, dcs_tree)
    index_and_read(settings).close()
    row = rows(settings, "carrier_time, newest_time")[dcs_name("2026-12-06 15:09:33")]
    assert row == ("2026-12-06T15:09:33Z", "2026-12-06T15:00:00Z")


def test_file_with_two_blocks_logs_a_warning(tmp_path, tree, caplog):
    sent = "2026-12-11 10:09:30"
    doc = dcs_doc(DCS_RIVER, sent)
    doc["blocks"].append(dcs_doc(DCS_RAIN, sent, ":PC 1 #15 1.0")["blocks"][0])
    write_dcs(tree, dcs_name(sent), doc)
    settings = cfg(tmp_path, tree)
    with caplog.at_level(logging.WARNING):
        index_and_read(settings).close()
    assert f"{DCS_DIR}/{dcs_name(sent)} holds 2 blocks" in caplog.text
    assert rows(settings, "address") == {dcs_name(sent): DCS_RIVER}


# ------------------------------------------------------------------ settled, readable


def test_file_still_being_written_is_read_by_a_later_pass(tmp_path, tree):
    name = dcs_name("2026-12-11 10:09:30")
    write_dcs(tree, name, dcs_doc(DCS_RIVER, "2026-12-11 10:09:30"), mtime=NOW - 5)
    settings = cfg(tmp_path, tree)
    clock = Clock()
    ing = ingestor(settings, clock)
    ing.walk_and_index()
    assert ing.read_dcs() == 0
    assert rows(settings) == {name: "pending"}
    clock.now = NOW + settings.settle_seconds
    ing.walk_and_index()
    assert ing.read_dcs() == 1
    ing.close()
    assert rows(settings) == {name: "ready"}


def test_file_rewritten_before_it_is_read_is_read_once_settled(tmp_path, tree):
    """A half-written file fails, and its complete version is picked up as a change."""
    name = dcs_name("2026-12-11 10:09:30")
    whole = json.dumps(dcs_doc(DCS_RIVER, "2026-12-11 10:09:30")).encode()
    write_dcs(tree, name, whole[:100])
    settings = cfg(tmp_path, tree)
    ing = index_and_read(settings)
    assert rows(settings) == {name: "error"}
    write_dcs(tree, name, whole, mtime=OLD_MTIME + 1)
    stats = ing.walk_and_index()
    assert stats.dcs_changed == 1
    assert ing.read_dcs() == 1  # due at once: the change reset its backoff
    ing.close()
    assert rows(settings, "status, kind") == {name: ("ready", "data")}


def test_truncated_file_is_an_error_row_retried_later(tmp_path, dcs_tree, caplog):
    settings = cfg(tmp_path, dcs_tree)
    clock = Clock()
    with caplog.at_level(logging.WARNING):
        ing = index_and_read(settings, clock)
    assert f"failed to read {DCS_DIR}/{DCS_TRUNCATED} (attempt 1)" in caplog.text
    status, attempts, due, error, kind = rows(
        settings, "status, attempts, next_attempt_at, last_error, kind"
    )[DCS_TRUNCATED]
    assert (status, attempts, kind) == ("error", 1, None)
    assert due == NOW + ingest.RETRY_BASE_SECONDS
    assert "JSONDecodeError" in error
    assert ing.read_dcs() == 0  # not due yet
    clock.now = due
    assert ing.read_dcs() == 2  # the truncated file and the symlink
    ing.close()
    assert rows(settings, "attempts")[DCS_TRUNCATED] == 2


def test_symlink_target_outside_the_satdump_directory_is_never_opened(
    tmp_path, dcs_tree, monkeypatch
):
    settings = cfg(tmp_path, dcs_tree)
    opened: list[str] = []
    real_open = open

    def spy_open(path, *a, **kw):
        opened.append(str(path))
        return real_open(path, *a, **kw)

    monkeypatch.setattr("builtins.open", spy_open)
    index_and_read(settings).close()
    monkeypatch.undo()
    assert not any("secret" in p for p in opened)
    assert any(p.endswith(".dcs.json") for p in opened)
    status, error, readings = rows(settings, "status, last_error, readings")[DCS_LINK]
    assert status == "error" and readings is None
    assert "outside the SatDump directory" in error
    conn = db.connect(settings.db_path)
    count = conn.execute("SELECT COUNT(*) FROM dcs_messages WHERE readings LIKE '%77.77%'")
    assert count.fetchone()[0] == 0
    conn.close()


def test_symlink_is_not_statted_by_the_walk(dcs_tree):
    result = ingest.walk(dcs_tree.root)
    link = result.dcs_files[f"{DCS_DIR}/{DCS_LINK}"]
    assert (link.size, link.mtime_ns) == (0, 0)


def test_oversized_file_is_an_error_row(tmp_path, tree):
    name = dcs_name("2026-12-11 10:09:30")
    doc = dcs_doc(DCS_RIVER, "2026-12-11 10:09:30")
    doc["padding"] = "x" * (1024 * 1024)
    write_dcs(tree, name, doc)
    settings = cfg(tmp_path, tree)
    index_and_read(settings).close()
    status, error = rows(settings, "status, last_error")[name]
    assert status == "error" and "larger than" in error


def test_parser_failure_of_any_kind_costs_one_row_not_the_pass(tmp_path, tree, monkeypatch):
    """An exception the parser was not written to raise must not leave the batch unread."""
    good, bad = "2026-12-11 10:09:30", "2026-12-11 09:09:30"
    write_dcs(tree, dcs_name(good), dcs_doc(DCS_RIVER, good))
    doc = dcs_doc(DCS_RIVER, bad)
    doc["blocks"][0]["dcp"]["lat"] = 10**400
    write_dcs(tree, dcs_name(bad), doc)
    settings = cfg(tmp_path, tree)
    index_and_read(settings).close()
    assert rows(settings, "status, lat") == {
        dcs_name(good): ("ready", 35.0561),
        dcs_name(bad): ("ready", None),
    }
    real = ingest.dcs.parse_message

    def overflowing(raw):
        if b"09:09:30" in raw:
            raise OverflowError("date value out of range")
        return real(raw)

    monkeypatch.setattr(ingest.dcs, "parse_message", overflowing)
    conn = db.connect(settings.db_path)
    conn.execute("UPDATE dcs_messages SET status = 'pending'")
    conn.commit()
    conn.close()
    index_and_read(settings, Clock(NOW + 1)).close()
    assert rows(settings, "status") == {dcs_name(good): "ready", dcs_name(bad): "error"}
    assert "OverflowError" in rows(settings, "last_error")[dcs_name(bad)]


def test_run_once_reads_a_backlog_larger_than_one_step(tmp_path, dcs_tree, monkeypatch):
    monkeypatch.setattr(ingest, "DCS_MAX_READS_PER_STEP", 4)
    settings = cfg(tmp_path, dcs_tree)
    ingestor(settings).run_once()
    status = rows(settings)
    assert sum(s == "ready" for s in status.values()) == DCS_READY
    assert "pending" not in status.values()


def test_files_are_taken_in_descending_name_order(tmp_path, dcs_tree, monkeypatch):
    order: list[str] = []
    real = Ingestor._read_message

    def spy(real_root, rel):
        order.append(rel)
        return real(real_root, rel)

    monkeypatch.setattr(Ingestor, "_read_message", staticmethod(spy))
    ing = ingestor(cfg(tmp_path, dcs_tree))
    ing.walk_and_index()
    assert ing.read_dcs(5) == 5
    ing.close()
    every = sorted((p.name for p in (dcs_tree.root / DCS_DIR).glob("*.dcs.json")), reverse=True)
    assert order == [f"{DCS_DIR}/{name}" for name in every[:5]]


def test_read_step_reads_before_taking_the_write_lock(tmp_path, dcs_tree, monkeypatch):
    ing = ingestor(cfg(tmp_path, dcs_tree))
    ing.walk_and_index()
    in_transaction: list[bool] = []
    real = Ingestor._read_message

    def spy(real_root, rel):
        in_transaction.append(ing.conn.in_transaction)
        return real(real_root, rel)

    monkeypatch.setattr(Ingestor, "_read_message", staticmethod(spy))
    assert ing.read_dcs() == DCS_ROWS
    ing.close()
    assert in_transaction and not any(in_transaction)


def test_second_pass_does_not_stat_a_read_file(tmp_path, dcs_tree, monkeypatch):
    settings = cfg(tmp_path, dcs_tree)
    ing = index_and_read(settings)
    statted: list[str] = []

    class CountingEntry:
        def __init__(self, entry):
            self._entry = entry

        def __getattr__(self, name):
            return getattr(self._entry, name)

        def stat(self, *a, **kw):
            statted.append(self._entry.name)
            return self._entry.stat(*a, **kw)

    real_scandir = ingest._scandir

    def scandir(path):
        entries = real_scandir(path)
        if entries is None or path.name != DCS_DIR:
            return entries
        return [CountingEntry(e) for e in entries]

    monkeypatch.setattr(ingest, "_scandir", scandir)
    stats = ing.walk_and_index()
    ing.close()
    # Only the truncated file (an error row) is looked at again; the symlink never is.
    assert statted == [DCS_TRUNCATED]
    assert (stats.dcs_new, stats.dcs_changed, stats.dcs_removed) == (0, 0, 0)
    assert len(ing.last_walk.dcs_seen) == DCS_ROWS


# ------------------------------------------------------------------ re-read after an upgrade


def as_read_by_an_earlier_version(settings):
    """Make every row look as an earlier read step left it, with one row's readings wrong."""
    conn = db.connect(settings.db_path)
    conn.execute("UPDATE dcs_messages SET read_version = 0")
    conn.execute(
        "UPDATE dcs_messages SET readings = '[1.0]' WHERE src_relpath = ?",
        (f"{DCS_DIR}/{dcs_name('2026-12-11 10:09:30')}",),
    )
    conn.commit()
    conn.close()


def test_messages_read_by_an_earlier_version_are_read_again(
    tmp_path, dcs_tree, monkeypatch, caplog
):
    settings = cfg(tmp_path, dcs_tree)
    index_and_read(settings).close()
    as_read_by_an_earlier_version(settings)
    monkeypatch.setattr(ingest, "DCS_MAX_READS_PER_STEP", 6)
    ing = ingestor(settings, Clock(NOW + 1))  # the two error rows are not due
    ing.walk_and_index()
    with caplog.at_level(logging.INFO):
        assert ing.read_dcs() == 6
    assert "reading 6 DCS message(s) again for read version 1" in caplog.text
    # Between passes every row is still in use.
    stored = rows(settings, "status, read_version")
    assert sum(s == "ready" for s, _ in stored.values()) == DCS_READY
    assert sum(v == DCS_READ_VERSION for s, v in stored.values() if s == "ready") == 6
    steps = 1
    while ing.read_dcs():
        steps += 1
    ing.close()
    assert steps == 4  # 19 rows, 6 a step
    stored = rows(settings, "status, read_version, readings")
    assert all(v == DCS_READ_VERSION for s, v, _ in stored.values() if s == "ready")
    assert stored[dcs_name("2026-12-11 10:09:30")][2].startswith("[13.55, 13.53")


def test_new_message_is_read_before_the_older_ones(tmp_path, dcs_tree, monkeypatch):
    settings = cfg(tmp_path, dcs_tree)
    index_and_read(settings).close()
    as_read_by_an_earlier_version(settings)
    # Sorts before every fixture name, so the name order alone would put it last.
    new = "aa-new.dcs.json"
    write_dcs(dcs_tree, new, dcs_doc(DCS_RIVER, "2026-12-11 11:39:30", ":HG 9 #15 13.70"))
    order: list[str] = []
    real = Ingestor._read_message

    def spy(real_root, rel):
        order.append(rel)
        return real(real_root, rel)

    monkeypatch.setattr(Ingestor, "_read_message", staticmethod(spy))
    ing = ingestor(settings, Clock(NOW + 1))
    ing.walk_and_index()
    assert ing.read_dcs(3) == 3
    ing.close()
    assert order[0] == f"{DCS_DIR}/{new}"
    assert rows(settings, "status, read_version")[new] == ("ready", DCS_READ_VERSION)


def test_nothing_is_opened_when_every_row_is_current(tmp_path, dcs_tree, monkeypatch):
    settings = cfg(tmp_path, dcs_tree)
    index_and_read(settings).close()

    def no_reads(*a, **kw):
        raise AssertionError("a message was read again")

    monkeypatch.setattr(Ingestor, "_read_message", staticmethod(no_reads))
    ing = ingestor(settings, Clock(NOW + 1))
    ing.walk_and_index()
    assert ing.read_dcs() == 0
    ing.close()


def test_reread_query_uses_its_index(tmp_path, dcs_tree):
    settings = cfg(tmp_path, dcs_tree)
    ing = index_and_read(settings)
    plan = ing.conn.execute("EXPLAIN QUERY PLAN " + ingest.DCS_REREAD_SQL, (10,)).fetchall()
    ing.close()
    assert any("dcs_by_read_version" in r["detail"] for r in plan)


# ------------------------------------------------------------------ removal and delete guard


def test_one_deleted_file_is_removed_from_the_index(tmp_path, dcs_tree):
    settings = cfg(tmp_path, dcs_tree)
    ing = index_and_read(settings)
    gone = dcs_name("2026-12-11 07:09:30")
    (dcs_tree.root / DCS_DIR / gone).unlink()
    stats = ing.walk_and_index()
    ing.close()
    assert (stats.dcs_removed, stats.dcs_removal_skipped) == (1, 0)
    assert gone not in rows(settings)
    assert len(rows(settings)) == DCS_ROWS - 1


def test_unlistable_dcs_folder_keeps_its_rows(tmp_path, dcs_tree, caplog):
    settings = cfg(tmp_path, dcs_tree)
    ing = index_and_read(settings)
    folder = dcs_tree.root / DCS_DIR
    mode = folder.stat().st_mode
    folder.chmod(0)
    try:
        with caplog.at_level(logging.WARNING):
            stats = ing.walk_and_index()
    finally:
        folder.chmod(mode)
    ing.close()
    assert "DCS/ is missing or unreadable; keeping its indexed messages" in caplog.text
    assert (stats.dcs_removed, stats.dcs_removal_skipped) == (0, 0)
    assert len(rows(settings)) == DCS_ROWS


def test_dcs_folder_that_disappears_keeps_its_rows(tmp_path, dcs_tree, caplog):
    settings = cfg(tmp_path, dcs_tree)
    ing = index_and_read(settings)
    shutil.rmtree(dcs_tree.root / DCS_DIR)
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    ing.close()
    assert "DCS/ is missing or unreadable" in caplog.text
    assert stats.dcs_removed == 0
    assert len(rows(settings)) == DCS_ROWS


def test_bulk_disappearance_trips_the_guard(tmp_path, dcs_tree, caplog):
    settings = cfg(tmp_path, dcs_tree)  # guard fraction 0.5
    ing = index_and_read(settings)
    names = sorted(p.name for p in (dcs_tree.root / DCS_DIR).glob("*.dcs.json"))
    for name in names[:11]:
        (dcs_tree.root / DCS_DIR / name).unlink()
    with caplog.at_level(logging.WARNING):
        stats = ing.walk_and_index()
    ing.close()
    assert f"delete guard: 11 of {DCS_ROWS} indexed messages in DCS/ are missing" in caplog.text
    assert (stats.dcs_removed, stats.dcs_removal_skipped) == (0, 11)
    assert len(rows(settings)) == DCS_ROWS


def test_dcs_guard_is_separate_from_imagery_and_emwin(tmp_path, dcs_tree):
    """Emptying DCS/ trips only its own guard; imagery and EMWIN rows are untouched."""
    settings = cfg(tmp_path, dcs_tree)
    ing = index_and_read(settings)
    before = ing.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0]
    for p in (dcs_tree.root / DCS_DIR).glob("*.dcs.json"):
        p.unlink()
    stats = ing.walk_and_index()
    assert stats.dcs_removal_skipped == DCS_ROWS
    assert (stats.removed, stats.removal_skipped, stats.emwin_removal_skipped) == (0, 0, 0)
    assert ing.conn.execute("SELECT COUNT(*) FROM products").fetchone()[0] == before
    ing.close()
