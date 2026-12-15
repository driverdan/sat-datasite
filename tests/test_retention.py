"""Retention selection and deletion helpers (no database). Change add-retention-prune."""

import os
from datetime import UTC, datetime
from pathlib import Path

import pytest

from sat_datasite import retention
from sat_datasite.retention import is_gone, remove_file, remove_tree, select_expired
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
    snapshot,
    write_png,
)

DAY = 86400
LONG_AGO = RETAIN_NOW - 60 * DAY  # a directory mtime past any cutoff used here


def ts(text: str) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp()


def set_mtime(path, when: float) -> None:
    os.utime(path, (when, when), follow_symlinks=False)


@pytest.fixture
def old(tree):
    return add_old_data(tree)


def select(tree, now=RETAIN_NOW, days=30):
    return select_expired(tree.root, now, days)


def rels(sel):
    return {f.relpath for f in sel.files}


# ------------------------------------------------------------------ what is expired


def test_selects_only_entries_older_than_the_period(old):
    before = snapshot(old.root)
    sel = select(old)
    assert sel.images_listed
    assert sel.cutoff_iso == "2026-11-11T10:30:20Z"
    assert set(sel.scans) == {OLD_FD, OLD_FD_EMPTY, OLD_MESO2, OLD_L2}
    assert sel.scans[0] == OLD_FD  # oldest first
    assert rels(sel) == {
        f"IMAGES/{LRIT_OLD}",
        f"{METEOSAT}/{MET_OLD_A}",
        f"{METEOSAT}/{MET_OLD_B}",
        f"EMWIN/Text/{TEXT_OLD}",
    }
    table = {f.relpath: f.table for f in sel.files}
    assert table[f"EMWIN/Text/{TEXT_OLD}"] == "emwin_text"  # a zone forecast: an indexed type
    assert table[f"IMAGES/{LRIT_OLD}"] == "emwin_images"
    assert table[f"{METEOSAT}/{MET_OLD_A}"] == "emwin_images"
    assert sel.empty_dirs == []  # Unknown/ is empty, but its mtime (RETAIN_NOW) is recent
    assert snapshot(old.root) == before  # selection deletes nothing


def test_nothing_expired_in_the_plain_fixture(tree):
    sel = select(tree)
    assert sel.scans == [] and sel.files == [] and sel.empty_dirs == []


def test_age_is_from_the_name_not_the_mtime(old):
    # A file written "yesterday" in an old scan does not keep the scan ...
    set_mtime(old.root / OLD_FD / "G19_13_20261101T100020Z.png", RETAIN_NOW - DAY)
    set_mtime(old.root / OLD_FD, RETAIN_NOW - DAY)
    # ... and an ancient mtime does not expire a recent scan, EMWIN image or bulletin.
    new_scan = old.scan("GOES-19", "Full Disk", "2026-12-11_10-00-20")
    for path in (
        new_scan,
        new_scan / "G19_13_20261211T100020Z.png",
        old.root / METEOSAT / MET_NEW,
        old.emwin / "Text" / TEXT_NEW,
        old.images / LRIT_PAC24,
    ):
        set_mtime(path, LONG_AGO)
    sel = select(old)
    assert OLD_FD in sel.scans
    assert not any("2026-12-11" in s for s in sel.scans)
    assert f"{METEOSAT}/{MET_NEW}" not in rels(sel)
    assert f"EMWIN/Text/{TEXT_NEW}" not in rels(sel)


def test_emwin_age_uses_the_kwin_time_not_the_wmo_field(old):
    # WMO day-hour-minute says the 28th; the KWIN stamp says 2026-11-01.
    name = "Z_EIDA00KWBC281200_C_KWIN_20261101120000_000400-4-METFDIUS.JPG"
    (old.root / METEOSAT / name).write_bytes(b"x")
    assert f"{METEOSAT}/{name}" in rels(select(old))


def test_an_entry_exactly_at_the_cutoff_is_kept(old):
    # Cutoff is 2026-11-11T10:30:20Z: only what is strictly older expires.
    at = old.scan("GOES-19", "Full Disk", "2026-11-11_10-30-20")
    before = old.scan("GOES-19", "Full Disk", "2026-11-11_10-30-19")
    at.mkdir()
    before.mkdir()
    met = old.root / METEOSAT
    name_at = "Z_EIDA00KWBC111030_C_KWIN_20261111103020_000500-4-METFDIUS.JPG"
    name_before = "Z_EIDA00KWBC111030_C_KWIN_20261111103019_000600-4-METFDIUS.JPG"
    text_at = "A_FPUS53KIND111030_C_KWIN_20261111103020_000700-3-ZFPINDIN.txt"
    text_before = "A_FPUS53KIND111030_C_KWIN_20261111103019_000800-3-ZFPINDIN.txt"
    for path in (
        met / name_at,
        met / name_before,
        old.emwin / "Text" / text_at,
        old.emwin / "Text" / text_before,
    ):
        path.write_bytes(b"x")
    sel = select(old)
    assert "IMAGES/GOES-19/Full Disk/2026-11-11_10-30-19" in sel.scans
    assert "IMAGES/GOES-19/Full Disk/2026-11-11_10-30-20" not in sel.scans
    assert f"{METEOSAT}/{name_before}" in rels(sel) and f"{METEOSAT}/{name_at}" not in rels(sel)
    assert f"EMWIN/Text/{text_before}" in rels(sel) and f"EMWIN/Text/{text_at}" not in rels(sel)


# ------------------------------------------------------------------ reference time


def test_clock_far_ahead_is_capped_by_the_newest_scan(old):
    assert select(old, now=RETAIN_NOW + 365 * DAY).cutoff_iso == "2026-11-11T10:30:20Z"


def test_receiver_down_keeps_the_period_before_the_newest_scan(old):
    # 40 days after the newest scan, nothing from its last 30 days is expired.
    sel = select(old, now=ts("2026-12-11T10:30:20") + 40 * DAY)
    assert set(sel.scans) == {OLD_FD, OLD_FD_EMPTY, OLD_MESO2, OLD_L2}


def test_future_dated_scan_is_capped_by_the_clock(old):
    write_png(
        old.scan("GOES-19", "Full Disk", "2027-12-11_10-00-20") / "G19_13_20271211T100020Z.png"
    )
    sel = select(old)
    assert sel.reference.timestamp() == RETAIN_NOW
    assert sel.cutoff_iso == "2026-11-11T12:00:00Z"


def test_only_images_scans_set_the_reference(old):
    # L2 has a later scan (10:40:20) than IMAGES (10:30:20): it does not count.
    assert select(old).reference == datetime(2026, 12, 11, 10, 30, 20, tzinfo=UTC)


def test_images_unlistable_selects_nothing(old):
    os.chmod(old.images, 0)
    try:
        sel = select(old)
    finally:
        os.chmod(old.images, 0o755)
    assert not sel.images_listed
    assert sel.scans == [] and sel.files == [] and sel.empty_dirs == []


def test_images_missing_selects_nothing(old):
    os.rename(old.images, old.root / "IMAGES.away")
    sel = select(old)
    assert not sel.images_listed and sel.files == [] and sel.scans == []


def test_archive_with_no_scans_selects_nothing(tmp_path):
    root = tmp_path / "satdump"
    (root / "IMAGES").mkdir(parents=True)
    met = root / METEOSAT
    met.mkdir(parents=True)
    (met / MET_OLD_A).write_bytes(b"x")
    sel = select_expired(root, RETAIN_NOW, 30)
    assert sel.images_listed and sel.cutoff is None
    assert sel.scans == [] and sel.files == [] and sel.empty_dirs == []


# ------------------------------------------------------------------ what is never selected


def test_unrecognized_entries_are_not_selected(old):
    junk = old.images / "GOES-19" / "Full Disk" / "not-a-scan"
    dcs = old.root / "DCS"
    admin = old.root / "Admin Messages"
    for d in (dcs, admin):
        d.mkdir()
        (d / "20261101120000-old.json").write_text("{}")
        set_mtime(d / "20261101120000-old.json", LONG_AGO)
        set_mtime(d, LONG_AGO)
    for path in (
        junk,
        junk / "G19_13_20261211T100020Z.png",
        old.images / "abc.lrit.gif",
        old.root / "EMWIN/NWS/notes.bin",
    ):
        set_mtime(path, LONG_AGO)
    sel = select(old)
    selected = set(sel.scans) | rels(sel) | {d.relpath for d in sel.empty_dirs}
    assert not any(
        s.startswith(("DCS", "Admin")) or "not-a-scan" in s or "abc.lrit" in s or "notes.bin" in s
        for s in selected
    )


def test_links_are_never_descended(old, tmp_path):
    """A linked satellite, sector, EMWIN folder or scan directory selects nothing behind it."""
    away = tmp_path / "away"
    write_png(away / "sector" / "2026-11-01_00-00-00" / "G19_13_20261101T000000Z.png")
    write_png(away / "sat" / "Full Disk" / "2026-11-01_00-00-00" / "G17_13_20261101T000000Z.png")
    write_png(away / "scan" / "G19_13_20261103T100020Z.png")
    (away / "emwin").mkdir()
    (away / "emwin" / MET_OLD_A).write_bytes(b"x")
    (away / "text").mkdir()
    (away / "text" / TEXT_OLD).write_text("x")

    (old.images / "GOES-19" / "Mesoscale 9").symlink_to(away / "sector")
    (old.images / "GOES-17").symlink_to(away / "sat")
    (old.images / "GOES-19" / "Full Disk" / "2026-11-03_10-00-20").symlink_to(away / "scan")
    (old.emwin / "Himawari").symlink_to(away / "emwin")
    os.rename(old.emwin / "Text", tmp_path / "real_text")
    (old.emwin / "Text").symlink_to(away / "text")
    before = snapshot(away)

    sel = select(old)
    selected = set(sel.scans) | rels(sel) | {d.relpath for d in sel.empty_dirs}
    assert not any(
        part in s
        for s in selected
        for part in ("Mesoscale 9", "GOES-17", "2026-11-03", "Himawari", "EMWIN/Text")
    )
    assert snapshot(away) == before


def test_linked_roots_are_not_listed(old, tmp_path):
    os.rename(old.emwin, tmp_path / "emwin_real")
    old.emwin.symlink_to(tmp_path / "emwin_real")
    assert not any(r.startswith("EMWIN/") for r in rels(select(old)))
    os.rename(old.images, tmp_path / "images_real")
    old.images.symlink_to(tmp_path / "images_real")
    assert not select(old).images_listed


# ------------------------------------------------------------------ stale empty directories


def test_stale_empty_directories(old):
    goes18_l2 = old.root / "L2" / "GOES-18" / "Full Disk"
    goes18_l2.mkdir(parents=True)  # empty sector; its satellite dir is then not empty
    recent = old.images / "GOES-19" / "Mesoscale 3"
    recent.mkdir()
    emwin_empty = old.emwin / "Himawari"
    emwin_empty.mkdir()
    junk_empty = old.images / "GOES-19" / "Full Disk" / "empty-junk"
    junk_empty.mkdir()
    for path in (
        goes18_l2,
        old.images / "Unknown",
        emwin_empty,
        junk_empty,
        old.images / "GOES-19" / "Mesoscale 1",
    ):  # old mtime but not empty
        set_mtime(path, LONG_AGO)
    set_mtime(recent, RETAIN_NOW)
    for root in (old.images, old.root / "L2", old.emwin):
        set_mtime(root, LONG_AGO)

    found = {d.relpath: d for d in select(old).empty_dirs}
    assert set(found) == {
        "L2/GOES-18/Full Disk",
        "IMAGES/Unknown",
        "EMWIN/Himawari",
        "IMAGES/GOES-19/Full Disk/empty-junk",
    }
    sector = found["L2/GOES-18/Full Disk"]
    assert (sector.kind, sector.root, sector.satellite, sector.sector) == (
        "sector",
        "L2",
        "GOES-18",
        "Full Disk",
    )
    assert found["IMAGES/Unknown"].kind == "other"
    assert found["EMWIN/Himawari"].kind == "emwin"


def test_empty_satellite_directory_and_roots(tmp_path):
    root = tmp_path / "satdump"
    write_png(root / "IMAGES/GOES-19/Full Disk/2026-12-11_10-00-20/G19_13_20261211T100020Z.png")
    (root / "IMAGES/GOES-18").mkdir()
    (root / "L2").mkdir()
    (root / "EMWIN").mkdir()
    for path in (root / "IMAGES/GOES-18", root / "L2", root / "EMWIN", root / "IMAGES"):
        set_mtime(path, LONG_AGO)
    found = select_expired(root, RETAIN_NOW, 30).empty_dirs
    assert [(d.relpath, d.kind, d.satellite) for d in found] == [
        ("IMAGES/GOES-18", "satellite", "GOES-18")
    ]  # never L2/, EMWIN/ or IMAGES/ themselves


# ------------------------------------------------------------------ deletion helpers


def test_remove_tree_removes_links_not_their_targets(old):
    secret = old.outside / "old_secret.png"
    removed, failed = remove_tree(old.root / OLD_FD)
    assert failed == [] and removed == 5
    assert not (old.root / OLD_FD).exists()
    assert secret.is_file()


def test_remove_tree_handles_nested_directories_and_linked_directories(tmp_path):
    target = tmp_path / "target"
    (target / "keep").mkdir(parents=True)
    (target / "keep" / "file").write_text("x")
    scan = tmp_path / "scan"
    (scan / "nested").mkdir(parents=True)
    (scan / "nested" / "a").write_text("a")
    (scan / "link").symlink_to(target)
    removed, failed = remove_tree(scan)
    assert failed == [] and removed == 2 and not scan.exists()
    assert (target / "keep" / "file").is_file()


def test_remove_tree_reports_what_it_could_not_delete(tmp_path):
    scan = tmp_path / "scan"
    (scan / "locked").mkdir(parents=True)
    (scan / "locked" / "a").write_text("a")
    (scan / "b").write_text("b")
    os.chmod(scan / "locked", 0o555)
    try:
        removed, failed = remove_tree(scan)
    finally:
        os.chmod(scan / "locked", 0o755)
    assert removed == 1 and not (scan / "b").exists()  # the rest still went
    assert str(scan / "locked" / "a") in failed and (scan / "locked" / "a").exists()


def test_remove_tree_refuses_a_link_and_accepts_a_vanished_directory(tmp_path):
    target = tmp_path / "target"
    target.mkdir()
    (target / "file").write_text("x")
    link = tmp_path / "link"
    link.symlink_to(target)  # a directory swapped for a link after selection
    removed, failed = remove_tree(link)
    assert removed == 0 and failed == [str(link)]
    assert (target / "file").is_file() and link.is_symlink()
    assert remove_tree(tmp_path / "vanished") == (0, [])  # already gone is not a failure


def test_is_gone_only_when_certain(tmp_path):
    assert is_gone(tmp_path / "missing")
    assert is_gone(tmp_path / "missing" / "child")
    (tmp_path / "file").write_text("x")
    assert is_gone(tmp_path / "file" / "child")  # the parent is not a directory
    dangling = tmp_path / "dangling"
    dangling.symlink_to(tmp_path / "nowhere")
    assert not is_gone(dangling)  # a link that is still there, whatever it points to
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "f").write_text("x")
    os.chmod(locked, 0)
    try:
        assert not is_gone(locked / "f")  # cannot tell: counts as still there
    finally:
        os.chmod(locked, 0o755)


def test_remove_file(tmp_path):
    target = tmp_path / "target"
    target.write_text("x")
    link = tmp_path / "link"
    link.symlink_to(target)
    assert remove_file(link) and not link.is_symlink() and target.is_file()
    assert remove_file(tmp_path / "missing")  # already gone counts as gone
    locked = tmp_path / "locked"
    locked.mkdir()
    (locked / "f").write_text("x")
    os.chmod(locked, 0o555)
    try:
        assert not remove_file(locked / "f")
    finally:
        os.chmod(locked, 0o755)


def test_module_has_no_database_access():
    assert "sqlite" not in Path(retention.__file__).read_text()
