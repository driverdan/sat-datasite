"""Ingest worker: walk SatDump output, diff against the index, produce derivatives.

Design notes (see openspec design D3-D7):
- Every pass walks the whole ``IMAGES/`` and ``L2/`` trees and diffs ``(relpath, size, mtime_ns)``
  against the ``products`` table. There is no open/closed scan state.
- The same pass walks ``EMWIN/<folder>/`` and the loose ``IMAGES/*.lrit.gif`` charts into the
  separate ``emwin_images`` table (change add-emwin-images).
- A file is eligible once its mtime is older than ``settle_seconds``.
- Decoding/encoding runs in a process pool; only this process writes to the database.
- Removals are guarded against a missing/empty mount (D5), per walk root.
"""

from __future__ import annotations

import logging
import os
import signal
import sqlite3
import threading
import time
from concurrent.futures import Executor, Future, ProcessPoolExecutor, wait, FIRST_COMPLETED
from concurrent.futures.process import BrokenProcessPool
from dataclasses import dataclass, field
from multiprocessing import get_context
from pathlib import Path
from typing import Callable

from . import db
from .config import Settings
from .derivatives import Job, JobResult, make_derivatives
from .naming import (
    EMWIN_ROOT,
    EmwinName,
    ProductName,
    ScanDir,
    is_satellite_dir,
    is_sector_dir,
    ROOT_PARSERS,
    lut_path,
    emwin_image_id,
    emwin_product,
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


def walk(data_dir: Path) -> WalkResult:
    """List every scan directory of every root and stat every product PNG.

    ``L2/`` is optional: when it does not exist it is skipped silently.
    """
    result = WalkResult()
    for root_name, parse in ROOT_PARSERS.items():
        root = data_dir / root_name
        if not root.is_dir():
            continue  # a missing IMAGES/ is reported by walk_and_index
        _walk_root(root, root_name, parse, result)
    emwin = data_dir / EMWIN_ROOT
    if emwin.is_dir():  # optional, like L2/
        _walk_emwin(emwin, result)
    return result


def _add_emwin_file(entry: os.DirEntry, dir_rel: str, name: EmwinName, result: WalkResult) -> None:
    try:
        st = entry.stat()  # follows symlinks; containment is checked when serving
    except OSError:
        return
    if not os.path.isfile(entry.path):
        return
    rel = f"{dir_rel}/{entry.name}"
    result.emwin_files[rel] = EmwinFile(rel, st.st_size, st.st_mtime_ns, dir_rel, name)


def _walk_emwin(root: Path, result: WalkResult) -> None:
    """List each ``EMWIN/<folder>/``; names are matched before any stat (``Text/`` is 50k+)."""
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
        for entry in entries:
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
    seconds: float = 0.0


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
        self.data_dir = settings.data_dir
        self.cache_dir = settings.cache_dir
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
        self.recover()
        self.refresh_emwin_keys()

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
                elif str(path.relative_to(self.cache_dir)) not in known:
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

    # ---------------------------------------------------------- index update

    def update_index(self, result: WalkResult) -> PassStats:
        """Apply a walk to the index: add new, reset changed, remove missing (guarded)."""
        stats = PassStats()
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
                    files_to_delete += [p for p in (row["thumb_relpath"], row["display_relpath"]) if p]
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
                        "Check the data mount, or raise SATDS_DELETE_GUARD_FRACTION for one run.",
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
            self.conn.execute("COMMIT")
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        # Row first, then files: an orphaned file is harmless and removed at next startup.
        for rel in files_to_delete:
            (self.cache_dir / rel).unlink(missing_ok=True)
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
                    "Check the data mount, or raise SATDS_DELETE_GUARD_FRACTION for one run.",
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
            return "AND id_ NOT IN (%s)" % ",".join("?" * len(ids)), ids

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
                src_path=str(self.data_dir / r["src_relpath"]),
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
                src_path=str(self.data_dir / r["src_relpath"]),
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
        log.warning(
            "failed to process %s (attempt %d): %s", job.src_path, attempts, exc
        )
        self._set_error(job.table, job.product_id, attempts, f"{type(exc).__name__}: {exc}")

    def _record_success(self, job: Job, res: JobResult) -> None:
        table = _table(job.table)
        row = self.conn.execute(
            f"SELECT src_mtime_ns FROM {table} WHERE id = ?", (job.product_id,)
        ).fetchone()
        rels = {v: str(Path(p).relative_to(self.cache_dir)) for v, p in res.paths.items()}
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

    # ---------------------------------------------------------- passes

    def walk_and_index(self) -> PassStats:
        started = time.monotonic()
        result = walk(self.data_dir)
        self.last_walk = result
        if not result.images_ok:
            log.warning("cannot list %s/IMAGES; skipping this pass", self.data_dir)
        stats = self.update_index(result)
        stats.seconds = time.monotonic() - started
        db.set_state(self.conn, "last_pass_at", repr(self.clock()))
        self._log_pass(stats)
        return stats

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
        log.info(
            "pass done in %.2fs: new=%d changed=%d removed=%d removal_skipped=%d | "
            "ready=%d/%d pending=%d processing=%d error=%d | "
            "emwin new=%d changed=%d removed=%d removal_skipped=%d "
            "emwin_ready=%d/%d emwin_error=%d",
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
        )

    def run_once(self) -> None:
        """One walk, then process everything currently due until idle. For CLI ``--once`` and tests."""
        try:
            self.walk_and_index()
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
