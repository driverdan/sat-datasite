"""Ingest worker: walk SatDump output, diff against the index, produce derivatives.

Design notes (see openspec design D3-D7):
- Every pass walks the whole ``IMAGES/`` and ``L2/`` trees and diffs ``(relpath, size, mtime_ns)``
  against the ``products`` table. There is no open/closed scan state.
- The same pass walks ``EMWIN/<folder>/`` and the loose ``IMAGES/*.lrit.gif`` charts into the
  separate ``emwin_images`` table (change add-emwin-images).
- A file is eligible once its mtime is older than ``settle_seconds``.
- Decoding/encoding runs in a process pool; only this process writes to the database.
- Removals are guarded against a missing/empty mount (D5), per walk root.
- ``EMWIN/Text/`` bulletins of catalogued types go into ``emwin_text`` (change add-emwin-text).
  They have no derivatives and no worker job: this process reads each one once, records the
  zone-code prefixes it found and decides ``ready`` or ``hidden`` from the region settings.
- ``DCS/*.dcs.json`` gauge messages go into ``dcs_messages``, one row per file (change
  add-dcs-gauges). Like bulletins they have no worker job: this process reads each one once
  and records the station, the message time and the first group of readings.
- With a retention period set, a daily prune deletes expired SatDump output and removes its
  own index rows and derivatives, so the guard never sees those deletions (change
  add-retention-prune). It is the only code that deletes from the SatDump directory.
"""

from __future__ import annotations

import contextlib
import errno
import json
import logging
import os
import signal
import sqlite3
import threading
import time
from collections import Counter
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Executor, Future, ProcessPoolExecutor, wait
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from multiprocessing import get_context
from pathlib import Path

from . import db, dcs, retention
from .config import Settings
from .derivatives import Job, JobResult, make_derivatives
from .naming import (
    DCS_MAX_BYTES,
    DCS_ROOT,
    EMWIN_ROOT,
    EMWIN_TEXT_DIR,
    EMWIN_TEXT_MAX_BYTES,
    EMWIN_TEXT_REGION_PREFIXES,
    ROOT_PARSERS,
    EmwinName,
    ProductName,
    ScanDir,
    TextName,
    decode_emwin_text,
    emwin_image_id,
    emwin_product,
    emwin_text_census_type,
    emwin_text_expires,
    emwin_text_headline,
    emwin_text_prefixes,
    emwin_text_product,
    emwin_text_visible,
    emwin_text_wanted,
    is_dcs_file,
    is_satellite_dir,
    is_sector_dir,
    lut_path,
    parse_emwin_file,
    parse_lrit_file,
    parse_scan_dir,
    ts_slug,
)

log = logging.getLogger("sat_datasite.ingest")

MAX_WORKER_DEATHS = 3
# Tables that hold processable rows. Table names are only ever taken from here, never from
# input, so they are safe to put into SQL text.
JOB_TABLES = ("products", "emwin_images")
RETRY_BASE_SECONDS = 60
SHUTDOWN_GRACE_SECONDS = 20
# Retention prune (change add-retention-prune, design D7). The two limits bound what one pass
# deletes: a Full Disk scan directory averages about 174 MB, a text bulletin a few kB.
PRUNE_INTERVAL_SECONDS = 86400
PRUNE_MAX_SCAN_DIRS_PER_PASS = 50
PRUNE_MAX_FILES_PER_PASS = 20_000
PRUNE_MAX_WARNINGS = 20
PRUNE_DONE, PRUNE_MORE, PRUNE_BLOCKED = "done", "more", "blocked"
# Text bulletins (change add-emwin-text, design decision 4): the delete-guard unit, and how
# many one read step takes, so a backlog never holds up imagery for more than a moment.
TEXT_DIR_REL = f"{EMWIN_ROOT}/{EMWIN_TEXT_DIR}"
TEXT_MAX_READS_PER_STEP = 500
# Version of the read step (what ``read_text`` records from a bulletin). Read bulletins
# with a lower ``read_version`` are read again, once. Raise it when the step starts to
# record something new. 1: the end time (change add-emwin-text-expiry).
TEXT_READ_VERSION = 1
# Read bulletins to read again, newest first. The index is named because SQLite would
# otherwise take ``emwin_text_by_status`` and visit every read row on every pass. With it,
# this is a seek that finds nothing once every row is current.
TEXT_REREAD_SQL = (
    "SELECT id, product_id, type, issued_time, src_relpath, attempts "
    "FROM emwin_text INDEXED BY emwin_text_by_read_version "
    f"WHERE read_version < {TEXT_READ_VERSION} AND status IN ('ready', 'hidden') "
    "ORDER BY issued_time DESC, seq DESC, id LIMIT ?"
)
TEXT_CENSUS_TYPES_LOGGED = 30

# DCS gauge messages (change add-dcs-gauges): how many one read step takes.
DCS_MAX_READS_PER_STEP = 500
# Version of the read step (what ``dcs.parse_message`` records, and how it decides). Read
# messages with a lower ``read_version`` are read again, once. Raise it when the parser
# starts to record something new or decides something differently.
DCS_READ_VERSION = 1
# Read messages to read again. The index is named for the same reason as in
# ``TEXT_REREAD_SQL``. By name, descending, which is newest first: names sort by time.
DCS_REREAD_SQL = (
    "SELECT id, src_relpath, attempts FROM dcs_messages INDEXED BY dcs_by_read_version "
    f"WHERE read_version < {DCS_READ_VERSION} AND status = 'ready' "
    "ORDER BY src_relpath DESC LIMIT ?"
)


# ------------------------------------------------------------------ walking


@dataclass(frozen=True)
class SourceFile:
    relpath: str
    size: int
    mtime_ns: int
    scan: ScanDir
    scan_relpath: str
    name: ProductName


@dataclass(frozen=True)
class EmwinFile:
    relpath: str
    size: int
    mtime_ns: int
    dir_relpath: str  # delete-guard unit: EMWIN/<folder> or IMAGES
    name: EmwinName


@dataclass(frozen=True)
class TextFile:
    relpath: str
    size: int
    mtime_ns: int
    name: TextName


@dataclass(frozen=True)
class DcsFile:
    relpath: str
    size: int
    mtime_ns: int


@dataclass
class WalkResult:
    # walk roots (``IMAGES``, ``L2``) whose top directory was listed successfully
    ok_roots: set[str] = field(default_factory=set)
    files: dict[str, SourceFile] = field(default_factory=dict)
    # (root, satellite, sector) triples whose sector directory was listed successfully
    listed_sectors: set[tuple[str, str, str]] = field(default_factory=set)
    # scan dirs (relpath) that exist but could not be listed
    failed_scans: set[str] = field(default_factory=set)
    # EMWIN images and LRIT charts, and the directories (guard units) listed successfully
    emwin_files: dict[str, EmwinFile] = field(default_factory=dict)
    listed_emwin_dirs: set[str] = field(default_factory=set)
    # Text bulletins. ``text_walked`` is False when the walk was not asked to look at them;
    # the index update then leaves ``emwin_text`` alone. ``text_seen`` holds every wanted
    # name present; ``text_files`` only those that were stat'ed (new or not yet read).
    text_walked: bool = False
    text_files: dict[str, TextFile] = field(default_factory=dict)
    text_seen: set[str] = field(default_factory=set)
    # DCS gauge messages. ``dcs_listed`` is True when ``DCS/`` was listed in this walk.
    # ``dcs_seen`` holds every message name present; ``dcs_files`` only those that were
    # stat'ed (new or not yet read).
    dcs_listed: bool = False
    dcs_files: dict[str, DcsFile] = field(default_factory=dict)
    dcs_seen: set[str] = field(default_factory=set)

    @property
    def images_ok(self) -> bool:
        return "IMAGES" in self.ok_roots


def _scandir(path: Path) -> list[os.DirEntry] | None:
    try:
        with os.scandir(path) as it:
            return list(it)
    except OSError as exc:
        log.warning("cannot list %s: %s", path, exc)
        return None


def walk(
    satdump_dir: Path,
    *,
    text: bool = False,
    text_known: frozenset[str] | set[str] = frozenset(),
    text_census: Counter | None = None,
    dcs_known: frozenset[str] | set[str] = frozenset(),
) -> WalkResult:
    """List every scan directory of every root and stat every product PNG.

    ``L2/`` is optional: when it does not exist it is skipped silently. So are ``EMWIN/``
    and ``DCS/``. Relpaths in ``dcs_known`` (messages already read) are recorded as present
    without a stat, like ``text_known``.

    With ``text``, wanted ``EMWIN/Text/`` bulletins are collected too. Relpaths in
    ``text_known`` (already read) are recorded as present without a stat. ``text_census``,
    when given, counts the names that are not wanted, by type.
    """
    result = WalkResult(text_walked=text)
    for root_name, parse in ROOT_PARSERS.items():
        root = satdump_dir / root_name
        if not root.is_dir():
            continue  # a missing IMAGES/ is reported by walk_and_index
        _walk_root(root, root_name, parse, result)
    emwin = satdump_dir / EMWIN_ROOT
    if emwin.is_dir():  # optional, like L2/
        _walk_emwin(emwin, result, text, text_known, text_census)
    dcs_dir = satdump_dir / DCS_ROOT
    if dcs_dir.is_dir():  # optional too
        _walk_dcs(dcs_dir, result, dcs_known)
    return result


def _walk_dcs(root: Path, result: WalkResult, known: frozenset[str] | set[str]) -> None:
    """List ``DCS/``; names are matched before any stat, and read messages are not stat'ed."""
    entries = _scandir(root)
    if entries is None:
        return
    result.dcs_listed = True
    for entry in entries:
        if not is_dcs_file(entry.name):
            continue
        rel = f"{DCS_ROOT}/{entry.name}"
        result.dcs_seen.add(rel)
        if rel in known:
            continue  # read already: messages arrive whole
        if entry.is_symlink():
            # As for bulletins: the target is not stat'ed, and the read step checks
            # containment before opening it.
            result.dcs_files[rel] = DcsFile(rel, 0, 0)
            continue
        try:
            st = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        if entry.is_file(follow_symlinks=False):
            result.dcs_files[rel] = DcsFile(rel, st.st_size, st.st_mtime_ns)


def _add_emwin_file(entry: os.DirEntry, dir_rel: str, name: EmwinName, result: WalkResult) -> None:
    try:
        st = entry.stat()  # follows symlinks; containment is checked when serving
    except OSError:
        return
    if not os.path.isfile(entry.path):
        return
    rel = f"{dir_rel}/{entry.name}"
    result.emwin_files[rel] = EmwinFile(rel, st.st_size, st.st_mtime_ns, dir_rel, name)


def _add_text_file(
    entry: os.DirEntry, known: frozenset[str] | set[str], census: Counter | None, result: WalkResult
) -> None:
    name = emwin_text_wanted(entry.name)
    if name is None:
        if census is not None:
            type_ = emwin_text_census_type(entry.name)
            if type_ is not None:
                census[type_] += 1
        return
    rel = f"{TEXT_DIR_REL}/{entry.name}"
    result.text_seen.add(rel)
    if rel in known:
        return  # read already: bulletins arrive whole, so it is not stat'ed again
    if entry.is_symlink():
        # The target is not stat'ed: it may be outside the SatDump directory, and nothing about
        # it belongs in the index. The read step checks containment before opening it.
        result.text_files[rel] = TextFile(rel, 0, 0, name)
        return
    try:
        st = entry.stat(follow_symlinks=False)
    except OSError:
        return
    if not entry.is_file(follow_symlinks=False):
        return
    result.text_files[rel] = TextFile(rel, st.st_size, st.st_mtime_ns, name)


def _walk_emwin(
    root: Path,
    result: WalkResult,
    text: bool = False,
    text_known: frozenset[str] | set[str] = frozenset(),
    text_census: Counter | None = None,
) -> None:
    """List each ``EMWIN/<folder>/``; names are matched before any stat (``Text/`` is 100k+)."""
    folders = _scandir(root)
    if folders is None:
        return
    for folder in folders:
        if not folder.is_dir(follow_symlinks=False):
            continue
        entries = _scandir(Path(folder.path))
        if entries is None:
            continue
        dir_rel = f"{EMWIN_ROOT}/{folder.name}"
        result.listed_emwin_dirs.add(dir_rel)
        bulletins = text and dir_rel == TEXT_DIR_REL
        for entry in entries:
            if bulletins and entry.name.endswith(("txt", "TXT")):
                _add_text_file(entry, text_known, text_census, result)
                continue
            name = parse_emwin_file(entry.name)
            if name is not None:
                _add_emwin_file(entry, dir_rel, name, result)


def _walk_root(root: Path, root_name: str, parse, result: WalkResult) -> None:
    sats = _scandir(root)
    if sats is None:
        return
    result.ok_roots.add(root_name)
    if root_name == "IMAGES":
        # Loose LRIT charts sit next to the satellite directories; they are already listed.
        result.listed_emwin_dirs.add(root_name)
        for entry in sats:
            name = parse_lrit_file(entry.name)
            if name is not None:
                _add_emwin_file(entry, root_name, name, result)
    for sat in sats:
        if not sat.is_dir(follow_symlinks=False) or not is_satellite_dir(sat.name):
            continue
        sectors = _scandir(Path(sat.path))
        if sectors is None:
            continue
        for sector in sectors:
            if not sector.is_dir(follow_symlinks=False) or not is_sector_dir(sector.name):
                continue
            scans = _scandir(Path(sector.path))
            if scans is None:
                continue
            result.listed_sectors.add((root_name, sat.name, sector.name))
            for scan_entry in scans:
                if not scan_entry.is_dir(follow_symlinks=False):
                    continue
                scan = parse_scan_dir(sat.name, sector.name, scan_entry.name)
                if scan is None:
                    continue
                scan_rel = f"{root_name}/{sat.name}/{sector.name}/{scan_entry.name}"
                entries = _scandir(Path(scan_entry.path))
                if entries is None:
                    result.failed_scans.add(scan_rel)
                    continue
                for entry in entries:
                    name = parse(entry.name)
                    if name is None:
                        continue
                    try:
                        st = entry.stat()  # follows symlinks; containment is checked when serving
                    except OSError:
                        continue
                    if not os.path.isfile(entry.path):
                        continue
                    rel = f"{scan_rel}/{entry.name}"
                    result.files[rel] = SourceFile(
                        rel, st.st_size, st.st_mtime_ns, scan, scan_rel, name
                    )


def _lut_for(kind: str, key: str) -> str | None:
    """LUT path a worker should colorize with: only derived products with a known table."""
    if kind != "derived":
        return None
    path = lut_path(key)
    return str(path) if path else None


# ------------------------------------------------------------------ executor helpers


class InlineExecutor(Executor):
    """Runs jobs synchronously in-process. Used by tests and as a fallback."""

    def submit(self, fn, /, *args, **kwargs):  # type: ignore[override]
        fut: Future = Future()
        try:
            fut.set_result(fn(*args, **kwargs))
        except BaseException as exc:  # noqa: BLE001 - propagate via the future
            fut.set_exception(exc)
        return fut


def process_pool_factory(workers: int) -> Executor:
    return ProcessPoolExecutor(max_workers=workers, mp_context=get_context("forkserver"))


# ------------------------------------------------------------------ ingestor


def read_contained(real_root: str, rel: str, max_bytes: int) -> bytes:
    """A source file's bytes, for the read steps of this process.

    Raises for a path that resolves outside the SatDump directory, without opening it, and
    for a file larger than ``max_bytes``.
    """
    real = os.path.realpath(os.path.join(real_root, rel))
    if not real.startswith(real_root + os.sep):
        raise ValueError("resolves outside the SatDump directory")
    with open(real, "rb") as fh:
        raw = fh.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise ValueError(f"larger than {max_bytes} bytes")
    return raw


def _table(name: str) -> str:
    if name not in JOB_TABLES:
        raise ValueError(f"not a job table: {name!r}")
    return name


@dataclass
class PassStats:
    new: int = 0
    changed: int = 0
    removed: int = 0
    removal_skipped: int = 0
    # EMWIN images and LRIT charts (emwin_images), counted separately from imagery
    emwin_new: int = 0
    emwin_changed: int = 0
    emwin_removed: int = 0
    emwin_removal_skipped: int = 0
    # Text bulletins (emwin_text)
    text_new: int = 0
    text_changed: int = 0
    text_removed: int = 0
    text_removal_skipped: int = 0
    # DCS gauge messages (dcs_messages)
    dcs_new: int = 0
    dcs_changed: int = 0
    dcs_removed: int = 0
    dcs_removal_skipped: int = 0
    seconds: float = 0.0


@dataclass
class PruneStats:
    scan_dirs: int = 0
    scan_files: int = 0  # entries removed inside those scan directories
    files: int = 0  # flat files: EMWIN images, LRIT charts, text bulletins
    empty_dirs: int = 0
    products: int = 0
    emwin_images: int = 0
    emwin_text: int = 0
    derivatives: int = 0
    failed: int = 0

    @property
    def any(self) -> bool:
        return any(vars(self).values())


class Ingestor:
    def __init__(
        self,
        settings: Settings,
        *,
        clock: Callable[[], float] = time.time,
        executor_factory: Callable[[int], Executor] | None = None,
        job_fn: Callable[[Job], JobResult] = make_derivatives,
    ) -> None:
        self.settings = settings
        self.clock = clock
        self.executor_factory = executor_factory or process_pool_factory
        self.job_fn = job_fn
        self.satdump_dir = settings.satdump_dir
        self.data_dir = settings.data_dir
        self.conn = db.connect(settings.db_path)
        db.migrate(self.conn)
        self.executor: Executor | None = None
        self.in_flight: dict[Future, Job] = {}
        # Set by fill() when submitting found the pool broken; run_once() then keeps going.
        self.pool_restarted = False
        self.stop_event = threading.Event()
        self.last_walk: WalkResult | None = None
        # EMWIN files skipped by UNIQUE(key, issued_time, seq), warned about once per process
        self._emwin_conflicts: set[str] = set()
        self._text_census_logged = False
        # Retention: paths that could not be deleted in the prune under way (not retried until
        # the next daily prune), and whether that prune has deleted or failed anything yet.
        self._prune_failed: set[str] = set()
        self._prune_active = False
        self._prune_blocked_logged = False
        self.recover()
        self.refresh_emwin_keys()
        self.warn_unknown_text_regions()
        self.refresh_text_visibility()

    # ---------------------------------------------------------- startup recovery

    def recover(self) -> None:
        """Reset interrupted work and remove leftover temp and orphaned derivative files."""
        n = 0
        for table in JOB_TABLES:
            n += self.conn.execute(
                f"UPDATE {table} SET status = 'pending' WHERE status = 'processing'"
            ).rowcount
        if n:
            log.info("reset %d interrupted products to pending", n)
        deriv = self.settings.derivatives_dir
        if not deriv.is_dir():
            return
        known = {
            r[0]
            for table in JOB_TABLES
            for r in self.conn.execute(
                f"SELECT thumb_relpath FROM {table} WHERE thumb_relpath IS NOT NULL "
                f"UNION SELECT display_relpath FROM {table} WHERE display_relpath IS NOT NULL"
            )
        }
        removed_tmp = removed_orphans = 0
        for root, _dirs, files in os.walk(deriv):
            for f in files:
                path = Path(root) / f
                if f.endswith(".tmp"):
                    path.unlink(missing_ok=True)
                    removed_tmp += 1
                elif str(path.relative_to(self.data_dir)) not in known:
                    path.unlink(missing_ok=True)
                    removed_orphans += 1
        if removed_tmp or removed_orphans:
            log.info(
                "removed %d temp and %d orphaned derivative files", removed_tmp, removed_orphans
            )

    def refresh_emwin_keys(self) -> None:
        """Re-key EMWIN rows whose catalog key changed since they were indexed.

        Runs once at startup: the catalog only changes with a deploy. Rows that would collide
        with an existing image (``UNIQUE(key, issued_time, seq)``) keep their old key.
        """
        stale = [
            (r["source"], r["product_id"], r["key"], r["n"])
            for r in self.conn.execute(
                "SELECT source, product_id, key, COUNT(*) AS n FROM emwin_images "
                "GROUP BY source, product_id, key"
            )
            if emwin_product(r["product_id"])[0] != r["key"]
        ]
        if not stale:
            return
        moved = blocked = 0
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for source, product_id, old_key, n in stale:
                new_key = emwin_product(product_id)[0]
                done = self.conn.execute(
                    "UPDATE OR IGNORE emwin_images SET key = ? "
                    "WHERE source = ? AND product_id = ? AND key = ?",
                    (new_key, source, product_id, old_key),
                ).rowcount
                moved += done
                blocked += n - done
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        log.info("re-keyed %d EMWIN images after a catalog change", moved)
        if blocked:
            log.warning(
                "%d EMWIN images kept their old key: the new key would collide with existing "
                "images at the same time and sequence",
                blocked,
            )

    def warn_unknown_text_regions(self) -> None:
        for region in sorted(self.settings.emwin_text_region_set - EMWIN_TEXT_REGION_PREFIXES):
            log.warning(
                "SATDS_EMWIN_TEXT_REGIONS: %s is not a known state or marine area; "
                "no bulletin may match it",
                region,
            )

    def refresh_text_visibility(self) -> None:
        """Re-decide ``ready``/``hidden`` for every read bulletin from the current settings.

        Runs once at startup, since settings and the catalog only change with a restart. It
        uses the zone prefixes stored when each bulletin was read, so no file is opened.

        Rows whose name is no longer wanted (a type left the catalog) are deleted here.
        That is a removal outside the delete guard, on purpose: the guard protects against
        files that vanish, and these files are still there.
        """
        regions = self.settings.emwin_text_region_set
        national = self.settings.emwin_text_national
        show: list[int] = []
        hide: list[int] = []
        drop: list[int] = []
        for r in self.conn.execute("SELECT id, product_id, prefixes, status FROM emwin_text"):
            if emwin_text_product(r["product_id"]) is None:
                drop.append(r["id"])
            elif r["status"] in ("ready", "hidden"):
                prefixes = tuple(p for p in r["prefixes"].split(",") if p)
                visible = emwin_text_visible(r["product_id"], prefixes, regions, national)
                if visible and r["status"] == "hidden":
                    show.append(r["id"])
                elif not visible and r["status"] == "ready":
                    hide.append(r["id"])
        if not (show or hide or drop):
            return
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for status, ids in (("ready", show), ("hidden", hide)):
                self.conn.executemany(
                    "UPDATE emwin_text SET status = ? WHERE id = ?", [(status, i) for i in ids]
                )
            self.conn.executemany("DELETE FROM emwin_text WHERE id = ?", [(i,) for i in drop])
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        log.info(
            "text bulletins after a settings or catalog change: %d now shown, %d now hidden, "
            "%d removed (type no longer indexed)",
            len(show),
            len(hide),
            len(drop),
        )

    # ---------------------------------------------------------- index update

    def update_index(
        self, result: WalkResult, text_rows: dict | None = None, dcs_rows: dict | None = None
    ) -> PassStats:
        """Apply a walk to the index: add new, reset changed, remove missing (guarded).

        ``text_rows`` is ``load_text_rows()`` when the caller already has it (one read of
        the table per pass serves both the walk and this update). ``dcs_rows`` likewise.
        """
        stats = PassStats()
        if result.text_walked and text_rows is None:
            text_rows = self.load_text_rows()
        if dcs_rows is None:
            dcs_rows = self.load_dcs_rows()
        existing = {
            r["src_relpath"]: r
            for r in self.conn.execute(
                "SELECT p.id, p.src_relpath, p.src_size, p.src_mtime_ns, p.thumb_relpath, "
                "p.display_relpath, s.satellite, s.sector, s.dir_relpath "
                "FROM products p JOIN scans s ON s.id = p.scan_id"
            )
        }
        files_to_delete: list[str] = []
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            scan_ids: dict[str, int] = {}
            for rel, f in result.files.items():
                row = existing.get(rel)
                if row is None:
                    scan_id = scan_ids.get(f.scan_relpath) or self._ensure_scan(f)
                    scan_ids[f.scan_relpath] = scan_id
                    self.conn.execute(
                        "INSERT INTO products (scan_id, kind, key, display_name, description, "
                        "band, src_relpath, src_size, src_mtime_ns) VALUES (?,?,?,?,?,?,?,?,?) "
                        "ON CONFLICT(scan_id, key) DO NOTHING",
                        (
                            scan_id,
                            f.name.kind,
                            f.name.key,
                            f.name.display_name,
                            f.name.description,
                            f.name.band,
                            rel,
                            f.size,
                            f.mtime_ns,
                        ),
                    )
                    stats.new += 1
                elif row["src_size"] != f.size or row["src_mtime_ns"] != f.mtime_ns:
                    files_to_delete += [
                        p for p in (row["thumb_relpath"], row["display_relpath"]) if p
                    ]
                    self.conn.execute(
                        "UPDATE products SET src_size = ?, src_mtime_ns = ?, status = 'pending', "
                        "attempts = 0, worker_deaths = 0, next_attempt_at = 0, last_error = NULL, "
                        "thumb_relpath = NULL, display_relpath = NULL WHERE id = ?",
                        (f.size, f.mtime_ns, row["id"]),
                    )
                    stats.changed += 1

            # A row may only be removed when its own root and sector were listed this pass.
            def root_of(row) -> str:
                return row["dir_relpath"].split("/", 1)[0]

            unlisted = sorted(
                {(root_of(r), r["satellite"], r["sector"]) for r in existing.values()}
                - result.listed_sectors
            )
            for root, sat, sector in unlisted:
                if root in result.ok_roots:
                    log.warning(
                        "%s/%s/%s is missing or unreadable; keeping its indexed products",
                        root,
                        sat,
                        sector,
                    )
            for root in sorted({root_of(r) for r in existing.values()} - result.ok_roots):
                log.warning("%s/ is missing or unreadable; keeping its indexed products", root)
            missing = [
                row
                for rel, row in existing.items()
                if rel not in result.files
                and (root_of(row), row["satellite"], row["sector"]) in result.listed_sectors
                and row["dir_relpath"] not in result.failed_scans
            ]
            if missing:
                limit = self.settings.delete_guard_fraction * len(existing)
                if len(missing) > limit:
                    stats.removal_skipped = len(missing)
                    log.warning(
                        "delete guard: %d of %d indexed products are missing at the source "
                        "(more than SATDS_DELETE_GUARD_FRACTION=%s); not removing anything. "
                        "Check the SatDump mount, or raise SATDS_DELETE_GUARD_FRACTION for one run.",
                        len(missing),
                        len(existing),
                        self.settings.delete_guard_fraction,
                    )
                else:
                    for row in missing:
                        self.conn.execute("DELETE FROM products WHERE id = ?", (row["id"],))
                        files_to_delete += [
                            p for p in (row["thumb_relpath"], row["display_relpath"]) if p
                        ]
                    stats.removed = len(missing)
                    self.conn.execute(
                        "DELETE FROM scans WHERE NOT EXISTS "
                        "(SELECT 1 FROM products p WHERE p.scan_id = scans.id)"
                    )
            files_to_delete += self._update_emwin(result, stats)
            if result.text_walked:
                self._update_text(result, text_rows, stats)
            self._update_dcs(result, dcs_rows, stats)
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        # Row first, then files: an orphaned file is harmless and removed at next startup.
        for rel in files_to_delete:
            (self.data_dir / rel).unlink(missing_ok=True)
        return stats

    def _update_emwin(self, result: WalkResult, stats: PassStats) -> list[str]:
        """Apply the walk's EMWIN files to ``emwin_images``; return derivative files to delete.

        Runs inside ``update_index``'s transaction, so nothing here may raise on a data
        conflict: a file that would duplicate an image's (key, time, seq) is skipped.
        """
        existing = {
            r["src_relpath"]: r
            for r in self.conn.execute(
                "SELECT id, src_relpath, src_size, src_mtime_ns, thumb_relpath, display_relpath, "
                "dir_relpath FROM emwin_images"
            )
        }
        files_to_delete: list[str] = []
        for rel, f in result.emwin_files.items():
            row = existing.get(rel)
            if row is None:
                n = f.name
                inserted = self.conn.execute(
                    "INSERT INTO emwin_images (source, product_id, key, issued_time, seq, "
                    "dir_relpath, src_relpath, src_size, src_mtime_ns) VALUES (?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT DO NOTHING",
                    (
                        n.source,
                        n.product_id,
                        emwin_product(n.product_id)[0],
                        n.issued_iso,
                        n.seq,
                        f.dir_relpath,
                        rel,
                        f.size,
                        f.mtime_ns,
                    ),
                ).rowcount
                if inserted:
                    stats.emwin_new += 1
                elif rel not in self._emwin_conflicts:
                    self._emwin_conflicts.add(rel)
                    log.warning(
                        "not indexing %s: another image of the same product has the same "
                        "time and sequence number",
                        rel,
                    )
            elif row["src_size"] != f.size or row["src_mtime_ns"] != f.mtime_ns:
                files_to_delete += [p for p in (row["thumb_relpath"], row["display_relpath"]) if p]
                self.conn.execute(
                    "UPDATE emwin_images SET src_size = ?, src_mtime_ns = ?, status = 'pending', "
                    "attempts = 0, worker_deaths = 0, next_attempt_at = 0, last_error = NULL, "
                    "thumb_relpath = NULL, display_relpath = NULL WHERE id = ?",
                    (f.size, f.mtime_ns, row["id"]),
                )
                stats.emwin_changed += 1

        # Removal, guarded per directory (EMWIN/<folder>, IMAGES for LRIT charts): a directory
        # that was not listed keeps everything, and so does one that would lose more than the
        # guard fraction of its own images (an emptied IMAGES/ or small folder would otherwise
        # pass a table-wide check). Imagery products have their own check in update_index.
        indexed: dict[str, int] = {}
        missing: dict[str, list] = {}
        for rel, row in existing.items():
            d = row["dir_relpath"]
            indexed[d] = indexed.get(d, 0) + 1
            if rel not in result.emwin_files:
                missing.setdefault(d, []).append(row)
        for d in sorted(set(indexed) - result.listed_emwin_dirs):
            log.warning("%s/ is missing or unreadable; keeping its indexed EMWIN images", d)
        for d, rows in sorted(missing.items()):
            if d not in result.listed_emwin_dirs:
                continue
            fraction = self.settings.delete_guard_fraction
            if len(rows) > fraction * indexed[d]:
                stats.emwin_removal_skipped += len(rows)
                log.warning(
                    "delete guard: %d of %d indexed EMWIN images in %s/ are missing at the "
                    "source (more than SATDS_DELETE_GUARD_FRACTION=%s); not removing them. "
                    "Check the SatDump mount, or raise SATDS_DELETE_GUARD_FRACTION for one run.",
                    len(rows),
                    indexed[d],
                    d,
                    fraction,
                )
                continue
            for row in rows:
                self.conn.execute("DELETE FROM emwin_images WHERE id = ?", (row["id"],))
                files_to_delete += [p for p in (row["thumb_relpath"], row["display_relpath"]) if p]
            stats.emwin_removed += len(rows)
        return files_to_delete

    def load_text_rows(self) -> dict:
        """Every ``emwin_text`` row by source relpath: what a pass needs, and no more."""
        return {
            r["src_relpath"]: r
            for r in self.conn.execute(
                "SELECT id, src_relpath, src_size, src_mtime_ns, status FROM emwin_text"
            )
        }

    def _update_text(self, result: WalkResult, existing: dict, stats: PassStats) -> None:
        """Apply the walk's text bulletins to ``emwin_text``, inside ``update_index``'s transaction.

        New names become ``pending``; ``read_text`` takes them from there. A row is removed
        when its file is gone, guarded with ``EMWIN/Text`` as one unit of its own.
        """
        for rel, f in result.text_files.items():
            row = existing.get(rel)
            if row is None:
                n = f.name
                inserted = self.conn.execute(
                    "INSERT INTO emwin_text (product_id, key, type, office, suffix, issued_time, "
                    "seq, src_relpath, src_size, src_mtime_ns) VALUES (?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT DO NOTHING",
                    (
                        n.product_id,
                        n.product_id.lower(),
                        n.type,
                        n.office,
                        n.suffix,
                        n.issued_iso,
                        n.seq,
                        rel,
                        f.size,
                        f.mtime_ns,
                    ),
                ).rowcount
                if inserted:
                    stats.text_new += 1
                elif rel not in self._emwin_conflicts:
                    self._emwin_conflicts.add(rel)
                    log.warning(
                        "not indexing %s: another bulletin of the same product has the same "
                        "time and sequence number",
                        rel,
                    )
            elif row["src_size"] != f.size or row["src_mtime_ns"] != f.mtime_ns:
                self.conn.execute(
                    "UPDATE emwin_text SET src_size = ?, src_mtime_ns = ?, status = 'pending', "
                    "attempts = 0, next_attempt_at = 0, last_error = NULL WHERE id = ?",
                    (f.size, f.mtime_ns, row["id"]),
                )
                stats.text_changed += 1

        if not existing:
            return
        if TEXT_DIR_REL not in result.listed_emwin_dirs:
            log.warning(
                "%s/ is missing or unreadable; keeping its indexed text bulletins", TEXT_DIR_REL
            )
            return
        missing = [row for rel, row in existing.items() if rel not in result.text_seen]
        if not missing:
            return
        fraction = self.settings.delete_guard_fraction
        if len(missing) > fraction * len(existing):
            stats.text_removal_skipped = len(missing)
            log.warning(
                "delete guard: %d of %d indexed text bulletins in %s/ are missing at the "
                "source (more than SATDS_DELETE_GUARD_FRACTION=%s); not removing them. "
                "Check the SatDump mount, or raise SATDS_DELETE_GUARD_FRACTION for one run.",
                len(missing),
                len(existing),
                TEXT_DIR_REL,
                fraction,
            )
            return
        self.conn.executemany(
            "DELETE FROM emwin_text WHERE id = ?", [(row["id"],) for row in missing]
        )
        stats.text_removed = len(missing)

    # ---------------------------------------------------------- text bulletins

    def read_text(self, limit: int | None = None) -> int:
        """Read up to ``limit`` settled bulletins; return how many were handled.

        Each becomes ``ready`` or ``hidden`` (read, with its zone prefixes, headline and
        end time stored) or ``error`` (retried with backoff). Runs in this process: a read
        is a small local file and a line scan, cheaper than handing it to a worker.

        Unread bulletins come first. What is left of the limit goes to bulletins an earlier
        version of this step read (``read_version`` below ``TEXT_READ_VERSION``), newest
        first. Those stay ``ready`` or ``hidden`` until their turn, so none leaves the site
        while it waits. One that can no longer be read fails like any other.
        """
        if limit is None:
            limit = TEXT_MAX_READS_PER_STEP
        if limit <= 0 or not self.settings.emwin_text_enabled or self.stop_event.is_set():
            return 0
        now = self.clock()
        settled_before_ns = int((now - self.settings.settle_seconds) * 1e9)
        rows = self.conn.execute(
            "SELECT id, product_id, type, issued_time, src_relpath, attempts FROM emwin_text "
            "WHERE status IN ('pending', 'error') AND next_attempt_at <= ? AND src_mtime_ns <= ? "
            "ORDER BY issued_time DESC, seq DESC, id LIMIT ?",
            (now, settled_before_ns, limit),
        ).fetchall()
        if len(rows) < limit:
            again = self.conn.execute(TEXT_REREAD_SQL, (limit - len(rows),)).fetchall()
            if again:
                # The catch-up after an upgrade is over when this line stops appearing.
                log.info(
                    "reading %d text bulletin(s) again for read version %d",
                    len(again),
                    TEXT_READ_VERSION,
                )
                rows += again
        if not rows:
            return 0
        regions = self.settings.emwin_text_region_set
        national = self.settings.emwin_text_national
        real_root = os.path.realpath(self.satdump_dir)
        # Read everything first: the write lock is held only for the updates, never while
        # waiting on the SatDump directory (web's startup migrate() needs that lock too).
        failed: list[tuple] = []
        done: list[tuple] = []
        for r in rows:
            try:
                body = decode_emwin_text(self._read_bulletin(real_root, r["src_relpath"]))
            except (OSError, ValueError) as exc:
                attempts = r["attempts"] + 1
                log.warning("failed to read %s (attempt %d): %s", r["src_relpath"], attempts, exc)
                failed.append(
                    (
                        attempts,
                        now + self.backoff(attempts),
                        f"{type(exc).__name__}: {exc}"[:500],
                        r["id"],
                    )
                )
                continue
            prefixes = emwin_text_prefixes(body)
            visible = emwin_text_visible(r["product_id"], prefixes, regions, national)
            done.append(
                (
                    "ready" if visible else "hidden",
                    ",".join(prefixes),
                    emwin_text_headline(r["type"], body),
                    emwin_text_expires(body, r["issued_time"]),
                    TEXT_READ_VERSION,
                    r["id"],
                )
            )
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.executemany(
                "UPDATE emwin_text SET status = 'error', attempts = ?, next_attempt_at = ?, "
                "last_error = ? WHERE id = ?",
                failed,
            )
            self.conn.executemany(
                "UPDATE emwin_text SET status = ?, prefixes = ?, headline = ?, "
                "expires_time = ?, read_version = ?, last_error = NULL WHERE id = ?",
                done,
            )
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return len(rows)

    @staticmethod
    def _read_bulletin(real_root: str, rel: str) -> bytes:
        """A bulletin's bytes. Raises for a path outside the SatDump directory, without opening it."""
        return read_contained(real_root, rel, EMWIN_TEXT_MAX_BYTES)

    # ---------------------------------------------------------- DCS gauge messages

    def load_dcs_rows(self) -> dict:
        """Every ``dcs_messages`` row by source relpath: what a pass needs, and no more."""
        return {
            r["src_relpath"]: r
            for r in self.conn.execute(
                "SELECT id, src_relpath, src_size, src_mtime_ns, status FROM dcs_messages"
            )
        }

    def _update_dcs(self, result: WalkResult, existing: dict, stats: PassStats) -> None:
        """Apply the walk's DCS messages to ``dcs_messages``, inside ``update_index``'s transaction.

        New names become ``pending``; ``read_dcs`` takes them from there. A row is removed
        when its file is gone, guarded with ``DCS`` as one unit of its own.
        """
        for rel, f in result.dcs_files.items():
            row = existing.get(rel)
            if row is None:
                self.conn.execute(
                    "INSERT INTO dcs_messages (src_relpath, src_size, src_mtime_ns) "
                    "VALUES (?, ?, ?)",
                    (rel, f.size, f.mtime_ns),
                )
                stats.dcs_new += 1
            elif row["src_size"] != f.size or row["src_mtime_ns"] != f.mtime_ns:
                self.conn.execute(
                    "UPDATE dcs_messages SET src_size = ?, src_mtime_ns = ?, status = 'pending', "
                    "attempts = 0, next_attempt_at = 0, last_error = NULL WHERE id = ?",
                    (f.size, f.mtime_ns, row["id"]),
                )
                stats.dcs_changed += 1

        if not existing:
            return  # nothing indexed: a SatDump directory with no DCS/ is not worth a word
        if not result.dcs_listed:
            log.warning("%s/ is missing or unreadable; keeping its indexed messages", DCS_ROOT)
            return
        missing = [row for rel, row in existing.items() if rel not in result.dcs_seen]
        if not missing:
            return
        fraction = self.settings.delete_guard_fraction
        if len(missing) > fraction * len(existing):
            stats.dcs_removal_skipped = len(missing)
            log.warning(
                "delete guard: %d of %d indexed messages in %s/ are missing at the source "
                "(more than SATDS_DELETE_GUARD_FRACTION=%s); not removing them. "
                "Check the SatDump mount, or raise SATDS_DELETE_GUARD_FRACTION for one run.",
                len(missing),
                len(existing),
                DCS_ROOT,
                fraction,
            )
            return
        self.conn.executemany(
            "DELETE FROM dcs_messages WHERE id = ?", [(row["id"],) for row in missing]
        )
        stats.dcs_removed = len(missing)

    def read_dcs(self, limit: int | None = None) -> int:
        """Read up to ``limit`` settled message files; return how many were handled.

        Each becomes ``ready`` (read: a data message with its readings, a missed-message
        notice, or one that gives no readings) or ``error`` (retried with backoff). Runs in
        this process, like ``read_text``, and has the same shape.

        Unread files come first, in descending order of name: a row has no time before it
        is read, and names sort by time. What is left of the limit goes to messages an
        earlier version of this step read (``read_version`` below ``DCS_READ_VERSION``).
        Those stay ``ready`` until their turn, so the gauge page keeps its values.
        """
        if limit is None:
            limit = DCS_MAX_READS_PER_STEP
        if limit <= 0 or self.stop_event.is_set():
            return 0
        now = self.clock()
        settled_before_ns = int((now - self.settings.settle_seconds) * 1e9)
        rows = self.conn.execute(
            "SELECT id, src_relpath, attempts FROM dcs_messages "
            "WHERE status IN ('pending', 'error') AND next_attempt_at <= ? AND src_mtime_ns <= ? "
            "ORDER BY src_relpath DESC LIMIT ?",
            (now, settled_before_ns, limit),
        ).fetchall()
        if len(rows) < limit:
            again = self.conn.execute(DCS_REREAD_SQL, (limit - len(rows),)).fetchall()
            if again:
                log.info(
                    "reading %d DCS message(s) again for read version %d",
                    len(again),
                    DCS_READ_VERSION,
                )
                rows += again
        if not rows:
            return 0
        real_root = os.path.realpath(self.satdump_dir)
        # Read everything first, as read_text does: the write lock is held for the updates only.
        failed: list[tuple] = []
        done: list[tuple] = []
        for r in rows:
            rel = r["src_relpath"]
            try:
                msg = dcs.parse_message(self._read_message(real_root, rel))
            except (OSError, ValueError, ArithmeticError, RecursionError) as exc:
                # Broadcast content: whatever the parser trips on costs one error row,
                # never the pass (an exception here would leave the whole batch unread).
                attempts = r["attempts"] + 1
                log.warning("failed to read %s (attempt %d): %s", rel, attempts, exc)
                failed.append(
                    (
                        attempts,
                        now + self.backoff(attempts),
                        f"{type(exc).__name__}: {exc}"[:500],
                        r["id"],
                    )
                )
                continue
            if msg.blocks > 1:
                log.warning("%s holds %d blocks; only the first is read", rel, msg.blocks)
            done.append(
                (
                    DCS_READ_VERSION,
                    msg.kind,
                    msg.address,
                    msg.time,
                    msg.station_name,
                    msg.measure_name,
                    msg.lat,
                    msg.lon,
                    msg.code,
                    msg.newest_time,
                    msg.interval_minutes,
                    json.dumps(msg.readings) if msg.readings is not None else None,
                    r["id"],
                )
            )
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            self.conn.executemany(
                "UPDATE dcs_messages SET status = 'error', attempts = ?, next_attempt_at = ?, "
                "last_error = ? WHERE id = ?",
                failed,
            )
            self.conn.executemany(
                "UPDATE dcs_messages SET status = 'ready', last_error = NULL, read_version = ?, "
                "kind = ?, address = ?, carrier_time = ?, station_name = ?, measure_name = ?, "
                "lat = ?, lon = ?, code = ?, newest_time = ?, interval_minutes = ?, readings = ? "
                "WHERE id = ?",
                done,
            )
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        return len(rows)

    @staticmethod
    def _read_message(real_root: str, rel: str) -> bytes:
        """A message file's bytes, with the checks ``_read_bulletin`` makes."""
        return read_contained(real_root, rel, DCS_MAX_BYTES)

    def _ensure_scan(self, f: SourceFile) -> int:
        row = self.conn.execute(
            "SELECT id FROM scans WHERE dir_relpath = ?", (f.scan_relpath,)
        ).fetchone()
        if row:
            return row[0]
        return self.conn.execute(
            "INSERT INTO scans (satellite, sector, sat_slug, sector_slug, start_time, dir_relpath) "
            "VALUES (?,?,?,?,?,?)",
            (
                f.scan.satellite,
                f.scan.sector,
                f.scan.sat_slug,
                f.scan.sector_slug,
                f.scan.start_iso,
                f.scan_relpath,
            ),
        ).lastrowid

    # ---------------------------------------------------------- scheduling

    @property
    def capacity(self) -> int:
        return 2 * self.settings.ingest_workers

    def due_jobs(self, limit: int) -> list[Job]:
        """Eligible work from both tables, newest first (scan start or EMWIN issue time)."""
        if limit <= 0:
            return []
        now = self.clock()
        settled_before_ns = int((now - self.settings.settle_seconds) * 1e9)

        def busy_clause(table: str) -> tuple[str, list[int]]:
            ids = [j.product_id for j in self.in_flight.values() if j.table == table]
            if not ids:
                return "", []
            return f"AND id_ NOT IN ({','.join('?' * len(ids))})", ids

        deriv = self.settings.derivatives_dir
        candidates: list[tuple[str, int, Job]] = []

        clause, busy = busy_clause("products")
        for r in self.conn.execute(
            f"""
            SELECT p.id, p.src_relpath, p.src_mtime_ns, p.key, p.kind,
                   s.sat_slug, s.sector_slug, s.start_time
            FROM products p JOIN scans s ON s.id = p.scan_id
            WHERE p.status IN ('pending', 'error') AND p.next_attempt_at <= ?
              AND p.src_mtime_ns <= ? {clause.replace("id_", "p.id")}
            ORDER BY s.start_time DESC, p.id
            LIMIT ?
            """,
            (now, settled_before_ns, *busy, limit),
        ):
            job = Job(
                product_id=r["id"],
                src_path=str(self.satdump_dir / r["src_relpath"]),
                src_mtime_ns=r["src_mtime_ns"],
                out_dir=str(deriv / r["sat_slug"] / r["sector_slug"] / ts_slug(r["start_time"])),
                key=r["key"],
                thumb_size=self.settings.thumb_size,
                display_size=self.settings.display_size,
                lut=_lut_for(r["kind"], r["key"]),
            )
            candidates.append((r["start_time"], 0, job))

        clause, busy = busy_clause("emwin_images")
        for r in self.conn.execute(
            f"""
            SELECT id, src_relpath, src_mtime_ns, key, issued_time, seq
            FROM emwin_images
            WHERE status IN ('pending', 'error') AND next_attempt_at <= ?
              AND src_mtime_ns <= ? {clause.replace("id_", "id")}
            ORDER BY issued_time DESC, seq DESC, id
            LIMIT ?
            """,
            (now, settled_before_ns, *busy, limit),
        ):
            image_id = emwin_image_id(r["issued_time"], r["seq"])
            job = Job(
                product_id=r["id"],
                src_path=str(self.satdump_dir / r["src_relpath"]),
                src_mtime_ns=r["src_mtime_ns"],
                out_dir=str(deriv / "emwin" / r["key"] / image_id),
                key=r["key"],
                thumb_size=self.settings.thumb_size,
                display_size=self.settings.display_size,
                table="emwin_images",
            )
            candidates.append((r["issued_time"], 1, job))

        # Newest first across both tables; imagery wins ties. ISO UTC strings sort by time.
        candidates.sort(key=lambda c: (c[0], -c[1]), reverse=True)
        return [job for _t, _src, job in candidates[:limit]]

    def _ensure_executor(self) -> Executor:
        if self.executor is None:
            self.executor = self.executor_factory(self.settings.ingest_workers)
        return self.executor

    def fill(self) -> int:
        """Submit due jobs up to capacity; return the number submitted."""
        if self.stop_event.is_set():
            return 0
        jobs = self.due_jobs(self.capacity - len(self.in_flight))
        if not jobs:
            return 0
        executor = self._ensure_executor()
        for job in jobs:
            self.conn.execute(
                f"UPDATE {_table(job.table)} SET status = 'processing' WHERE id = ?",
                (job.product_id,),
            )
        submitted = 0
        for i, job in enumerate(jobs):
            try:
                fut = executor.submit(self.job_fn, job)
            except BrokenProcessPool:
                # A crash that collect() has not seen yet. This job and the rest of the
                # batch never ran: back to pending, not left in 'processing'.
                self._reset_pending(jobs[i:])
                self._handle_broken_pool()
                self.pool_restarted = True
                break
            self.in_flight[fut] = job
            submitted += 1
        return submitted

    def collect(self, timeout: float | None) -> int:
        """Wait up to ``timeout`` for in-flight jobs and record results; return count handled."""
        if not self.in_flight:
            return 0
        done, _ = wait(list(self.in_flight), timeout=timeout, return_when=FIRST_COMPLETED)
        broken = False
        for fut in done:
            job = self.in_flight.pop(fut)
            try:
                res = fut.result()
            except BrokenProcessPool:
                broken = True
                self._record_worker_death(job)
            except Exception as exc:  # decode/encode failure
                self._record_failure(job, exc)
            else:
                self._record_success(job, res)
        if broken:
            self._handle_broken_pool()
        return len(done)

    def _handle_broken_pool(self) -> None:
        log.error("worker pool broke; recreating it and requeuing in-flight work")
        for job in list(self.in_flight.values()):
            self._record_worker_death(job)
        self.in_flight.clear()
        if self.executor is not None:
            self.executor.shutdown(wait=False, cancel_futures=True)
        self.executor = None

    def _record_worker_death(self, job: Job) -> None:
        table = _table(job.table)
        row = self.conn.execute(
            f"SELECT worker_deaths, attempts FROM {table} WHERE id = ?", (job.product_id,)
        ).fetchone()
        if row is None:
            return
        deaths = row["worker_deaths"] + 1
        if deaths >= MAX_WORKER_DEATHS:
            self._set_error(
                table, job.product_id, row["attempts"] + 1, "worker process died", deaths
            )
        else:
            self.conn.execute(
                f"UPDATE {table} SET status = 'pending', worker_deaths = ? WHERE id = ?",
                (deaths, job.product_id),
            )

    def _reset_pending(self, jobs: list[Job]) -> None:
        for job in jobs:
            self.conn.execute(
                f"UPDATE {_table(job.table)} SET status = 'pending' "
                "WHERE id = ? AND status = 'processing'",
                (job.product_id,),
            )

    def backoff(self, attempts: int) -> float:
        return min(self.settings.retry_max_seconds, RETRY_BASE_SECONDS * 2 ** (attempts - 1))

    def _set_error(
        self, table: str, product_id: int, attempts: int, message: str, deaths: int | None = None
    ):
        self.conn.execute(
            f"UPDATE {_table(table)} SET status = 'error', attempts = ?, next_attempt_at = ?, "
            "last_error = ?, worker_deaths = COALESCE(?, worker_deaths) WHERE id = ?",
            (attempts, self.clock() + self.backoff(attempts), message[:500], deaths, product_id),
        )

    def _record_failure(self, job: Job, exc: Exception) -> None:
        row = self.conn.execute(
            f"SELECT attempts, src_mtime_ns FROM {_table(job.table)} WHERE id = ?",
            (job.product_id,),
        ).fetchone()
        if row is None:
            return
        if row["src_mtime_ns"] != job.src_mtime_ns:
            return  # source changed meanwhile; already reset to pending
        attempts = row["attempts"] + 1
        log.warning("failed to process %s (attempt %d): %s", job.src_path, attempts, exc)
        self._set_error(job.table, job.product_id, attempts, f"{type(exc).__name__}: {exc}")

    def _record_success(self, job: Job, res: JobResult) -> None:
        table = _table(job.table)
        row = self.conn.execute(
            f"SELECT src_mtime_ns FROM {table} WHERE id = ?", (job.product_id,)
        ).fetchone()
        rels = {v: str(Path(p).relative_to(self.data_dir)) for v, p in res.paths.items()}
        if row is None or row["src_mtime_ns"] != res.src_mtime_ns:
            # Product removed or source replaced while we worked: discard this output.
            for p in res.paths.values():
                Path(p).unlink(missing_ok=True)
            return
        self.conn.execute(
            f"UPDATE {table} SET status = 'ready', width = ?, height = ?, thumb_relpath = ?, "
            "display_relpath = ?, last_error = NULL WHERE id = ?",
            (res.width, res.height, rels["thumb"], rels["display"], job.product_id),
        )

    # ---------------------------------------------------------- retention prune

    def prune_due(self) -> bool:
        if self.settings.retention_days is None:
            return False
        value = db.get_state(self.conn, "last_prune_at")
        if value is None:
            return True
        last, now = float(value), self.clock()
        # A last prune in the future means the clock went back: do not wait for it to catch up.
        return now - last >= PRUNE_INTERVAL_SECONDS or last > now

    def prune_if_due(self) -> str | None:
        """Run one step of the daily prune when one is due.

        Returns None when retention is off or no prune is due. Otherwise ``done`` (every
        expired entry was attempted; the next prune is a day away), ``more`` (a per-pass
        limit or a stop signal cut the step short; the next pass continues) or ``blocked``
        (``IMAGES/`` could not be listed, so nothing was touched; the next pass tries again).
        """
        if not self.prune_due():
            return None
        sel = retention.select_expired(self.satdump_dir, self.clock(), self.settings.retention_days)
        if not sel.images_listed:
            if not self._prune_blocked_logged:
                self._prune_blocked_logged = True
                log.warning(
                    "prune: %s/IMAGES is missing, unreadable or a symbolic link; "
                    "not deleting anything until it can be listed",
                    self.satdump_dir,
                )
            return PRUNE_BLOCKED
        self._prune_blocked_logged = False
        if sel.cutoff is None:
            log.info("prune: no scans in IMAGES/ to measure age against; nothing deleted")
            return self._prune_complete()

        stats = PruneStats()
        warnings: list[str] = []
        more = False
        try:
            more = self._prune_step(sel, stats, warnings)
        finally:
            # Also when a unit raised: what was already deleted is still reported.
            self._log_prune(sel, stats, warnings, more)
        if more:
            return PRUNE_MORE
        return self._prune_complete()

    def _prune_step(self, sel: retention.Selection, stats: PruneStats, warnings: list[str]) -> bool:
        """Delete up to the per-pass limits; True when expired entries remain untried."""
        attempted = 0
        for rel in sel.scans:
            if rel in self._prune_failed:
                continue
            if self.stop_event.is_set() or attempted >= PRUNE_MAX_SCAN_DIRS_PER_PASS:
                return True
            attempted += 1
            self._prune_scan(rel, stats, warnings)
        attempted = 0
        for f in sel.files:
            if f.relpath in self._prune_failed:
                continue
            if self.stop_event.is_set() or attempted >= PRUNE_MAX_FILES_PER_PASS:
                return True
            attempted += 1
            self._prune_file(f, stats, warnings)
        self._prune_orphaned_emwin_rows(sel, stats)
        self._prune_orphaned_text_rows(sel, stats)
        for d in sel.empty_dirs:
            if d.relpath not in self._prune_failed:
                self._prune_empty_dir(d, stats, warnings)
        return False

    def _log_prune(
        self, sel: retention.Selection, stats: PruneStats, warnings: list[str], more: bool
    ) -> None:
        for message in warnings[:PRUNE_MAX_WARNINGS]:
            log.warning("prune: could not delete %s", message)
        if len(warnings) > PRUNE_MAX_WARNINGS:
            log.warning(
                "prune: could not delete %d more entries", len(warnings) - PRUNE_MAX_WARNINGS
            )
        if stats.any:
            self._prune_active = True
            log.info(
                "prune: cutoff=%s removed scan_dirs=%d (files=%d) flat_files=%d empty_dirs=%d | "
                "index products=%d emwin_images=%d emwin_text=%d derivatives=%d | failed=%d | %s",
                sel.cutoff_iso,
                stats.scan_dirs,
                stats.scan_files,
                stats.files,
                stats.empty_dirs,
                stats.products,
                stats.emwin_images,
                stats.emwin_text,
                stats.derivatives,
                stats.failed,
                "more remains" if more else "complete",
            )
        elif not more and not self._prune_active:
            log.info("prune: cutoff=%s nothing expired; nothing deleted", sel.cutoff_iso)

    def _prune_complete(self) -> str:
        db.set_state(self.conn, "last_prune_at", repr(self.clock()))
        self._prune_failed.clear()
        self._prune_active = False
        return PRUNE_DONE

    def _remove_derivatives(self, rows, stats: PruneStats) -> None:
        """Unlink the rows' derivative files, then their directory if that emptied it."""
        dirs: set[Path] = set()
        for row in rows:
            for rel in (row["thumb_relpath"], row["display_relpath"]):
                if rel:
                    path = self.data_dir / rel
                    path.unlink(missing_ok=True)
                    dirs.add(path.parent)
                    stats.derivatives += 1
        for d in dirs:
            with contextlib.suppress(OSError):
                os.rmdir(d)  # only when empty: IMAGES/ and L2/ scans can share one

    def _prune_scan(self, rel: str, stats: PruneStats, warnings: list[str]) -> None:
        """Delete one expired scan directory, then the rows whose source is really gone."""
        rows = self.conn.execute(
            "SELECT p.id, p.src_relpath, p.thumb_relpath, p.display_relpath "
            "FROM products p JOIN scans s ON s.id = p.scan_id WHERE s.dir_relpath = ?",
            (rel,),
        ).fetchall()
        removed, failed = retention.remove_tree(self.satdump_dir / rel)
        stats.scan_files += removed
        if failed:
            self._prune_failed.add(rel)
            stats.failed += 1
            warnings.append(f"{rel} ({len(failed)} entries left)")
        else:
            stats.scan_dirs += 1
        # Only a source that is known to be gone loses its row: a link that could not be
        # removed, or a file in a directory that cannot be read, still counts as present.
        gone = [r for r in rows if retention.is_gone(self.satdump_dir / r["src_relpath"])]
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            for row in gone:
                self.conn.execute("DELETE FROM products WHERE id = ?", (row["id"],))
            self.conn.execute(
                "DELETE FROM scans WHERE dir_relpath = ? AND NOT EXISTS "
                "(SELECT 1 FROM products p WHERE p.scan_id = scans.id)",
                (rel,),
            )
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        stats.products += len(gone)
        # Row first, then files, as in update_index: an orphan is removed at next startup.
        self._remove_derivatives(gone, stats)

    def _prune_file(self, f: retention.ExpiredFile, stats: PruneStats, warnings: list[str]) -> None:
        """Delete one expired flat file and, when it is indexed, its row and derivatives."""
        if not retention.remove_file(self.satdump_dir / f.relpath):
            self._prune_failed.add(f.relpath)
            stats.failed += 1
            warnings.append(f.relpath)
            return
        stats.files += 1
        if f.table == "emwin_text":
            stats.emwin_text += self.conn.execute(
                "DELETE FROM emwin_text WHERE src_relpath = ?", (f.relpath,)
            ).rowcount
            return
        if f.table != "emwin_images":
            return
        rows = self.conn.execute(
            "SELECT id, thumb_relpath, display_relpath FROM emwin_images WHERE src_relpath = ?",
            (f.relpath,),
        ).fetchall()
        for row in rows:
            self.conn.execute("DELETE FROM emwin_images WHERE id = ?", (row["id"],))
        stats.emwin_images += len(rows)
        self._remove_derivatives(rows, stats)

    def _prune_orphaned_emwin_rows(self, sel: retention.Selection, stats: PruneStats) -> None:
        """Drop expired ``emwin_images`` rows whose file an earlier, interrupted prune deleted.

        A crash or database error between unlinking a file and deleting its row leaves a
        row prune never sees again (the file is gone). The guarded removal clears it in a
        large folder, but in one with fewer than ``1 / delete_guard_fraction`` images a
        single missing file is already over the guard fraction and would be kept forever.
        """
        rows = self.conn.execute(
            "SELECT id, dir_relpath, src_relpath, thumb_relpath, display_relpath "
            "FROM emwin_images WHERE issued_time < ?",
            (sel.cutoff_iso,),
        ).fetchall()
        listable: dict[str, bool] = {}
        gone = []
        for row in rows:
            d = row["dir_relpath"]
            if d not in listable:
                path = self.satdump_dir / d
                listable[d] = path.is_dir() and not path.is_symlink()
            if listable[d] and retention.is_gone(self.satdump_dir / row["src_relpath"]):
                gone.append(row)
        for row in gone:
            self.conn.execute("DELETE FROM emwin_images WHERE id = ?", (row["id"],))
        stats.emwin_images += len(gone)
        self._remove_derivatives(gone, stats)

    def _prune_orphaned_text_rows(self, sel: retention.Selection, stats: PruneStats) -> None:
        """The same for ``emwin_text``: expired rows whose file an interrupted prune deleted."""
        folder = self.satdump_dir / TEXT_DIR_REL
        if not folder.is_dir() or folder.is_symlink():
            return
        gone = [
            (row["id"],)
            for row in self.conn.execute(
                "SELECT id, src_relpath FROM emwin_text WHERE issued_time < ?", (sel.cutoff_iso,)
            ).fetchall()
            if retention.is_gone(self.satdump_dir / row["src_relpath"])
        ]
        self.conn.executemany("DELETE FROM emwin_text WHERE id = ?", gone)
        stats.emwin_text += len(gone)

    def _dir_has_rows(self, d: retention.EmptyDir) -> bool:
        """True while the index still refers to ``d`` (rows the delete guard is holding).

        Matched by equality, never LIKE: directory names contain ``_``, a LIKE wildcard.
        """
        if d.kind == "emwin":
            if (
                d.relpath == TEXT_DIR_REL
                and self.conn.execute("SELECT 1 FROM emwin_text LIMIT 1").fetchone()
            ):
                return True
            sql, args = "SELECT 1 FROM emwin_images WHERE dir_relpath = ? LIMIT 1", [d.relpath]
        elif d.kind in ("satellite", "sector"):
            prefix = d.root + "/"
            sql = "SELECT 1 FROM scans WHERE satellite = ? AND substr(dir_relpath, 1, ?) = ?"
            args = [d.satellite, len(prefix), prefix]
            if d.kind == "sector":
                sql += " AND sector = ?"
                args.append(d.sector)
            sql += " LIMIT 1"
        else:
            return False
        return self.conn.execute(sql, args).fetchone() is not None

    def _prune_empty_dir(
        self, d: retention.EmptyDir, stats: PruneStats, warnings: list[str]
    ) -> None:
        if self._dir_has_rows(d):
            return
        try:
            os.rmdir(self.satdump_dir / d.relpath)
        except OSError as exc:
            # Gained an entry or vanished since the listing: expected, not a failure.
            if exc.errno in (errno.ENOTEMPTY, errno.EEXIST, errno.ENOENT):
                return
            self._prune_failed.add(d.relpath)
            stats.failed += 1
            warnings.append(d.relpath)
            return
        stats.empty_dirs += 1

    # ---------------------------------------------------------- passes

    def walk_and_index(self) -> PassStats:
        started = time.monotonic()
        # Text bulletins: one read of the table serves the walk (which names need no stat)
        # and the index update. With text indexing off the folder's bulletins are not looked
        # at, and update_index leaves emwin_text alone.
        text_on = self.settings.emwin_text_enabled
        text_rows = self.load_text_rows() if text_on else None
        census = Counter() if text_on and not self._text_census_logged else None
        dcs_rows = self.load_dcs_rows()
        result = walk(
            self.satdump_dir,
            dcs_known={rel for rel, r in dcs_rows.items() if r["status"] == "ready"},
            text=text_on,
            text_known={
                rel for rel, r in (text_rows or {}).items() if r["status"] in ("ready", "hidden")
            },
            text_census=census,
        )
        self.last_walk = result
        if not result.images_ok:
            log.warning("cannot list %s/IMAGES; skipping this pass", self.satdump_dir)
        stats = self.update_index(result, text_rows, dcs_rows)
        if census is not None and TEXT_DIR_REL in result.listed_emwin_dirs:
            self._log_text_census(census)
        stats.seconds = time.monotonic() - started
        db.set_state(self.conn, "last_pass_at", repr(self.clock()))
        self._log_pass(stats)
        return stats

    def _log_text_census(self, census: Counter) -> None:
        """Once per start: US bulletins the name filter leaves out, by type, so a missing type
        can be spotted. That is mostly types not in the catalog, plus the few catalogued ones
        excluded by product ID (NAVTEX forecasts, national types not on the national list)."""
        self._text_census_logged = True
        if not census:
            return
        top = census.most_common(TEXT_CENSUS_TYPES_LOGGED)
        log.info(
            "text bulletins not indexed (US suffix, not a wanted product): %d files of "
            "%d types; most common: %s",
            sum(census.values()),
            len(census),
            " ".join(f"{t}={n}" for t, n in top),
        )

    def _log_pass(self, stats: PassStats) -> None:
        counts = dict(
            self.conn.execute("SELECT status, COUNT(*) FROM products GROUP BY status").fetchall()
        )
        total = sum(counts.values())
        emwin = dict(
            self.conn.execute(
                "SELECT status, COUNT(*) FROM emwin_images GROUP BY status"
            ).fetchall()
        )
        text = dict(
            self.conn.execute("SELECT status, COUNT(*) FROM emwin_text GROUP BY status").fetchall()
        )
        gauges = dict(
            self.conn.execute(
                "SELECT status, COUNT(*) FROM dcs_messages GROUP BY status"
            ).fetchall()
        )
        log.info(
            "pass done in %.2fs: new=%d changed=%d removed=%d removal_skipped=%d | "
            "ready=%d/%d pending=%d processing=%d error=%d | "
            "emwin new=%d changed=%d removed=%d removal_skipped=%d "
            "emwin_ready=%d/%d emwin_error=%d | "
            "text new=%d changed=%d removed=%d removal_skipped=%d text_ready=%d/%d text_pending=%d "
            "text_error=%d | "
            "dcs new=%d changed=%d removed=%d removal_skipped=%d dcs_ready=%d/%d dcs_pending=%d "
            "dcs_error=%d",
            stats.seconds,
            stats.new,
            stats.changed,
            stats.removed,
            stats.removal_skipped,
            counts.get("ready", 0),
            total,
            counts.get("pending", 0),
            counts.get("processing", 0),
            counts.get("error", 0),
            stats.emwin_new,
            stats.emwin_changed,
            stats.emwin_removed,
            stats.emwin_removal_skipped,
            emwin.get("ready", 0),
            sum(emwin.values()),
            emwin.get("error", 0),
            stats.text_new,
            stats.text_changed,
            stats.text_removed,
            stats.text_removal_skipped,
            text.get("ready", 0),
            sum(text.values()),
            text.get("pending", 0),
            text.get("error", 0),
            stats.dcs_new,
            stats.dcs_changed,
            stats.dcs_removed,
            stats.dcs_removal_skipped,
            gauges.get("ready", 0),
            sum(gauges.values()),
            gauges.get("pending", 0),
            gauges.get("error", 0),
        )

    def run_once(self) -> None:
        """One walk, then process everything currently due until idle. For CLI ``--once`` and tests."""
        try:
            self.walk_and_index()
            while self.prune_if_due() == PRUNE_MORE and not self.stop_event.is_set():
                pass  # a due prune runs to completion; blocked or failed entries do not loop
            while self.read_text():
                pass  # every settled bulletin; a failed read is not due again, so this ends
            while self.read_dcs():
                pass  # likewise for DCS messages
            while True:
                self.pool_restarted = False
                self.fill()
                if not self.in_flight:
                    if self.pool_restarted:
                        continue  # the batch was requeued onto a fresh pool
                    break
                self.collect(timeout=None)
            self._log_pass(PassStats())
            log.info("idle")
        finally:
            self.close()

    def run_forever(self) -> None:
        self._install_signal_handlers()
        try:
            while not self.stop_event.is_set():
                self.walk_and_index()
                self.read_text()  # one step per pass: a backlog is spread over passes
                self.read_dcs()
                self.prune_if_due()
                deadline = time.monotonic() + self.settings.poll_seconds
                while not self.stop_event.is_set():
                    self.fill()
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        break
                    if self.in_flight:
                        self.collect(timeout=min(remaining, 1.0))
                    else:
                        self.stop_event.wait(min(remaining, 1.0))
            self.drain(SHUTDOWN_GRACE_SECONDS)
        finally:
            self.close()

    def drain(self, grace: float) -> None:
        """Stop submitting, wait up to ``grace`` seconds for in-flight jobs, requeue the rest."""
        deadline = time.monotonic() + grace
        while self.in_flight and time.monotonic() < deadline:
            self.collect(timeout=max(0.0, deadline - time.monotonic()))
        if self.in_flight:
            log.info("shutdown: requeuing %d unfinished jobs", len(self.in_flight))
            self._reset_pending(list(self.in_flight.values()))
            self.in_flight.clear()

    def _install_signal_handlers(self) -> None:
        def handler(signum, _frame):
            log.info("received signal %d; shutting down", signum)
            self.stop_event.set()

        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, handler)

    def close(self) -> None:
        if self.executor is not None:
            self.executor.shutdown(wait=True, cancel_futures=True)
            self.executor = None
        self.conn.close()


# ------------------------------------------------------------------ health


def ingest_health(settings: Settings, now: float | None = None) -> tuple[bool, str]:
    """Healthy if a pass completed within ``health_stale_passes * poll_seconds``."""
    now = time.time() if now is None else now
    try:
        conn = db.connect(settings.db_path, create=False)
    except sqlite3.OperationalError:
        return False, "unhealthy: database not found"
    try:
        if not db.schema_ready(conn):
            return False, "unhealthy: schema not created"
        value = db.get_state(conn, "last_pass_at")
    finally:
        conn.close()
    if value is None:
        return False, "unhealthy: no ingest pass recorded yet"
    age = now - float(value)
    limit = settings.health_stale_passes * settings.poll_seconds
    if age > limit:
        return False, f"unhealthy: last pass {age:.0f}s ago (limit {limit:.0f}s)"
    return True, f"healthy: last pass {age:.0f}s ago"
