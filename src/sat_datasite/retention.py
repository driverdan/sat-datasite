"""Retention: decide which SatDump output is past the retention period, and delete it.

Selection (``select_expired``) is a pure listing of the SatDump directory: no database, no
deletion. The ingest process applies the result (``Ingestor.prune_if_due``), because only it
may write to the index. See openspec change add-retention-prune, design D3-D6 and D11.

Rules that keep this safe:
- Age comes from the time in a scan directory's or file's name, never from its mtime. The one
  exception is an *empty* directory without a time in its name (satellite, sector, EMWIN
  folder, ``Unknown/``): it is stale when its mtime is past the cutoff.
- The reference time is the earlier of the clock and the newest ``IMAGES/`` scan, so neither
  a clock that jumped ahead nor a receiver outage can expire the archive.
- A symbolic link is never descended, at any level. Links are only ever removed as links.
"""

from __future__ import annotations

import logging
import os
import stat
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

from .naming import (
    EMWIN_ROOT,
    EMWIN_TEXT_DIR,
    ROOT_PARSERS,
    emwin_text_stamp,
    emwin_text_wanted,
    format_iso,
    is_satellite_dir,
    is_sector_dir,
    iso_from_stamp,
    parse_emwin_file,
    parse_lrit_file,
    parse_scan_dir,
)

log = logging.getLogger("sat_datasite.retention")

IMAGES_ROOT = "IMAGES"


@dataclass(frozen=True)
class ExpiredFile:
    relpath: str
    # Index table that may hold a row for it: ``emwin_images`` (EMWIN images, LRIT charts),
    # ``emwin_text`` (bulletins whose name is indexed) or None. Decided from the name alone.
    table: str | None


@dataclass(frozen=True)
class EmptyDir:
    """An empty directory with no time in its name whose mtime is past the cutoff."""

    relpath: str
    kind: str  # "satellite" | "sector" | "emwin" | "other"
    root: str  # IMAGES | L2 | EMWIN
    satellite: str = ""
    sector: str = ""


@dataclass
class Selection:
    # False when IMAGES/ is missing or unreadable: nothing may be pruned (a mount problem).
    images_listed: bool = False
    # None when IMAGES/ holds no scan: there is nothing to measure age against.
    reference: datetime | None = None
    cutoff: datetime | None = None
    scans: list[str] = field(default_factory=list)  # expired scan dirs, oldest first
    files: list[ExpiredFile] = field(default_factory=list)  # expired flat files, oldest first
    empty_dirs: list[EmptyDir] = field(default_factory=list)

    @property
    def cutoff_iso(self) -> str:
        return format_iso(self.cutoff) if self.cutoff else ""


def _list(path: str) -> list[os.DirEntry] | None:
    try:
        with os.scandir(path) as it:
            return list(it)
    except OSError as exc:
        log.warning("prune: cannot list %s: %s", path, exc)
        return None


def _real_dir(path: Path) -> bool:
    return path.is_dir() and not path.is_symlink()


def _is_real_dir(entry: os.DirEntry) -> bool:
    return entry.is_dir(follow_symlinks=False)


def select_expired(satdump_dir: Path, now: float, retention_days: float) -> Selection:
    """List what is older than ``retention_days``, measured as the module docstring says."""
    sel = Selection()
    scans: list[tuple[datetime, str]] = []  # every scan dir of every root
    newest_images: datetime | None = None
    lrit: list[tuple[str, str]] = []  # (iso time, relpath)
    empties: list[EmptyDir] = []  # empty, mtime not checked yet

    def other_dir(entry: os.DirEntry, rel: str, root_name: str) -> None:
        entries = _list(entry.path)
        if entries is not None and not entries:
            empties.append(EmptyDir(rel, "other", root_name))

    for root_name in ROOT_PARSERS:
        root = satdump_dir / root_name
        if not _real_dir(root):
            continue
        sats = _list(str(root))
        if sats is None:
            continue
        if root_name == IMAGES_ROOT:
            sel.images_listed = True
        for sat in sats:
            sat_rel = f"{root_name}/{sat.name}"
            if not _is_real_dir(sat):
                if root_name == IMAGES_ROOT:
                    name = parse_lrit_file(sat.name)
                    if name is not None:
                        lrit.append((name.issued_iso, sat_rel))
                continue
            if not is_satellite_dir(sat.name):
                other_dir(sat, sat_rel, root_name)
                continue
            sectors = _list(sat.path)
            if sectors is None:
                continue
            if not sectors:
                empties.append(EmptyDir(sat_rel, "satellite", root_name, sat.name))
            for sector in sectors:
                sector_rel = f"{sat_rel}/{sector.name}"
                if not _is_real_dir(sector):
                    continue
                if not is_sector_dir(sector.name):
                    other_dir(sector, sector_rel, root_name)
                    continue
                entries = _list(sector.path)
                if entries is None:
                    continue
                if not entries:
                    empties.append(EmptyDir(sector_rel, "sector", root_name, sat.name, sector.name))
                for entry in entries:
                    if not _is_real_dir(entry):
                        continue
                    rel = f"{sector_rel}/{entry.name}"
                    scan = parse_scan_dir(sat.name, sector.name, entry.name)
                    if scan is None:
                        other_dir(entry, rel, root_name)
                        continue
                    scans.append((scan.start, rel))
                    if root_name == IMAGES_ROOT and (
                        newest_images is None or scan.start > newest_images
                    ):
                        newest_images = scan.start

    if not sel.images_listed or newest_images is None:
        return sel

    sel.reference = min(datetime.fromtimestamp(now, tz=UTC), newest_images)
    sel.cutoff = sel.reference - timedelta(days=retention_days)
    cutoff_iso = format_iso(sel.cutoff)  # ISO UTC strings of one format order by time
    cutoff_stamp = sel.cutoff.strftime("%Y%m%d%H%M%S")

    sel.scans = [rel for start, rel in sorted(scans) if start < sel.cutoff]
    files: list[tuple[str, str, str | None]] = [
        (iso, rel, "emwin_images") for iso, rel in lrit if iso < cutoff_iso
    ]

    emwin = satdump_dir / EMWIN_ROOT
    folders = _list(str(emwin)) if _real_dir(emwin) else None
    for folder in folders or []:
        if not _is_real_dir(folder):
            continue
        entries = _list(folder.path)
        if entries is None:
            continue
        dir_rel = f"{EMWIN_ROOT}/{folder.name}"
        if not entries:
            empties.append(EmptyDir(dir_rel, "emwin", EMWIN_ROOT))
        text = folder.name == EMWIN_TEXT_DIR
        for entry in entries:
            if text:
                # Compare the raw stamp first: only the expired minority is validated.
                stamp = emwin_text_stamp(entry.name)
                if stamp is None or stamp >= cutoff_stamp:
                    continue
                iso = iso_from_stamp(stamp)
            else:
                name = parse_emwin_file(entry.name)
                iso = name.issued_iso if name is not None else None
            if iso is None or iso >= cutoff_iso or _is_real_dir(entry):
                continue
            if not text:
                table = "emwin_images"
            else:
                # Only the expired minority gets here, so the full name parse is affordable.
                table = "emwin_text" if emwin_text_wanted(entry.name) else None
            files.append((iso, f"{dir_rel}/{entry.name}", table))
    sel.files = [ExpiredFile(rel, table) for _iso, rel, table in sorted(files, key=lambda f: f[:2])]

    cutoff_ts = sel.cutoff.timestamp()
    for d in empties:
        try:
            mtime = os.stat(satdump_dir / d.relpath, follow_symlinks=False).st_mtime
        except OSError:
            continue
        if mtime < cutoff_ts:
            sel.empty_dirs.append(d)
    return sel


# ------------------------------------------------------------------ deletion


def remove_tree(path: Path) -> tuple[int, list[str]]:
    """Delete a directory and everything in it without following links.

    Returns ``(entries removed, paths that could not be removed)``. A link inside is
    unlinked as a link; its target is never touched.
    """
    try:
        if stat.S_ISLNK(os.lstat(path).st_mode):
            return 0, [str(path)]  # never empty a directory through a link
        with os.scandir(path) as it:
            entries = list(it)
    except FileNotFoundError:
        return 0, []  # already gone
    except OSError:
        return 0, [str(path)]
    removed = 0
    failed: list[str] = []
    for entry in entries:
        if entry.is_dir(follow_symlinks=False):
            n, f = remove_tree(Path(entry.path))
            removed += n
            failed += f
            continue
        try:
            os.unlink(entry.path)
            removed += 1
        except FileNotFoundError:
            pass
        except OSError:
            failed.append(entry.path)
    if not failed:
        try:
            os.rmdir(path)
        except OSError:
            failed.append(str(path))
    return removed, failed


def is_gone(path: Path) -> bool:
    """True only when ``path`` certainly does not exist (a dangling link still exists).

    Any other failure, such as an unreadable parent directory, counts as "still there":
    an index row is dropped only for a source that is known to be gone.
    """
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return True
    except OSError:
        return False
    return False


def remove_file(path: Path) -> bool:
    """Unlink one file or link; True when it is gone afterwards."""
    try:
        os.unlink(path)
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True
