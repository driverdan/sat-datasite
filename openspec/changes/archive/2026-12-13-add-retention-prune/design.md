# Design

## Context

See `proposal.md` for the motivation. The constraints that shape the approach:

- **The data directory is SatDump's live archive.** Until now nothing in the app wrote to it, and Compose mounted it read-only. This change adds the first and only write: deleting expired output.
- **Only the main ingest process writes to the database.** Workers return results and web opens read connections.
- **The delete guard cannot tell a deliberate bulk delete from an empty mount.** It skips index removal when more than `SATDS_DELETE_GUARD_FRACTION` (10%) of a root's products, or of one EMWIN folder's images, are missing in a pass. EMWIN folders are small (Himawari and Meteosat hold about 300 images each), so even modest deletions there can trip it.
- **The walk only knows indexed file types.** It never stats `product.cbor`, `_1.png` duplicates or `EMWIN/Text/` bulletins, and a scan directory with no product file does not appear in the walk result at all.
- **Measured on 2026-12-13:** 179 GB over 29 days. `IMAGES/GOES-19/Full Disk` is 157 GB of it. `EMWIN/Text/` holds about 96k bulletins from only five days (about 24k files a day), all named `<X>_<…>_C_KWIN_<14 digits>_<seq>-<prio>-<ID>.txt` or `.TXT`.

Decisions made with the user before this design: prune runs inside the container, once a day, and bypasses the delete guard; one period for all data, off by default, 30 days in the local deployment; one shared read-write mount.

## Goals / Non-Goals

**Goals:**

- A crash, a restart or a failed delete at any point leaves the index consistent with the disk, or close enough that the existing guarded removal finishes the job.
- The delete guard keeps its full strength against mount problems.
- Filename knowledge stays in `naming.py`.
- Prune is testable without a real clock, real time or a process pool.

**Non-Goals:**

- Choosing what to keep by anything other than age (kind, size, free space).
- Speeding up the regular walk of `EMWIN/Text/` (see Risks).
- Recovering deleted data. There is no trash directory and no dry run.

## Decisions

### D1. Prune is a step of the ingest loop

`run_forever` calls a new `Ingestor.prune_if_due()` after `walk_and_index()` in each pass. `run_once` calls it repeatedly after its walk while it reports that more remains (D7).

The ingest process is the only place that satisfies all three constraints at once: it is in the container, it may write to the database, and it can therefore remove the index rows for exactly the files it deleted.

*Alternatives:* a separate `prune` service or CLI command could delete files but not rows. It would need a side channel to tell ingest which disappearances to exempt from the guard, or it would have to switch the guard off. A host cron job (`find -mtime -delete`) is outside the container and has the same problem.

### D2. "Bypass" means prune removes its own rows; the guard is not touched

Prune deletes source files and then deletes their rows and derivatives itself. The next walk finds nothing unexpectedly missing, so `update_index`'s guard has nothing to judge. No flag, no raised fraction, no exemption list.

This matters more now than before: the process has write access to the archive, so an empty or wrong mount must still never empty the index.

*Alternative:* skip the guard on the pass after a prune. Rejected: a mount failure that coincides with that pass would wipe the index.

### D3. Selection is a pure function in a new `retention.py`

`retention.py` lists the data directory and returns what is expired. It has no database access and deletes nothing, so it is tested on its own against `build_tree()`.

- It never descends through a symbolic link at any level: root, satellite, sector, EMWIN folder or scan directory. The regular walk has the same rule (`is_dir(follow_symlinks=False)`).
- `parse_emwin_text` is applied only to names in `EMWIN/Text/`, and the image parser only in the other EMWIN folders, as the walk does.
- It does its own listing, by name only (no `stat`): sector directories under each root in `ROOT_PARSERS`, the loose files in `IMAGES/`, and each `EMWIN/<folder>/`. The regular walk result is not enough, for the reasons in Context.
- It returns three kinds of entry: **scan directories** (`parse_scan_dir` succeeds, entry is a real directory, start time before the cutoff; empty ones included), **flat files** (`parse_emwin_file`, `parse_lrit_file`, or the new bulletin parser succeeds, time before the cutoff) and **stale empty directories** (D11).
- It also returns the newest imagery scan start time it saw, for D4, and whether `IMAGES/` was listed.
- `naming.py` gains `parse_emwin_text(filename) -> iso time | None`, matching `_C_KWIN_(\d{14})_` with a `.txt` extension in either case. Bulletins start with `A_` (and a few with `Z_`), so the pattern does not fix the first letter.

The extra listing costs about as much as one walk (0.5 s plus the `Text/` listing) and happens once a day, plus once per step of a backlog.

### D4. Reference time: the earlier of the clock and the newest imagery scan

`cutoff = min(clock(), newest IMAGES scan start) - retention_days`.

| Fault | Effect with wall clock only | Effect with `min` |
|---|---|---|
| Clock jumps forward | Everything expires | Newest scan caps it; nothing extra expires |
| Receiver down for weeks | Archive drains to empty | The last N days of data stay |
| A scan directory dated in the future | None | Clock caps it; nothing extra expires |
| Clock jumps backward | Less is deleted | Less is deleted |

Only `IMAGES/` scans count for the newest time: they are the product that must be present (`IMAGES/` is required at startup) and they arrive every 10 minutes or better. If `IMAGES/` cannot be listed, prune does nothing and stays due: this is the mount-problem case, the check is one failed listing per pass, and the walk already warns about it. If `IMAGES/` lists but has no scan, there is nothing to measure against, so prune deletes nothing and completes.

Both faults at once (clock ahead and a future-dated directory) would still over-delete. That is accepted.

### D5. Order: source first, then row, then derivative, one unit at a time

A unit is one scan directory or one flat file.

```
for each expired unit (until the per-pass limit or a stop signal):
    1. delete the source      scan dir: remove its entries, then the directory
                              flat file: unlink
    2. one transaction        delete the rows whose source file is now gone;
                              delete the scan row when it has no products left
    3. unlink derivatives     of the rows just deleted, then rmdir their directory
```

- **Rows are deleted only for sources that are really gone.** After step 1, each row's source path is checked with `os.lstat`, and only "not found" counts as gone. A link that could not be removed still counts as present even when its target is missing, and so does a file in a directory that cannot be read (`os.path.lexists` would report that one as gone). A file that could not be deleted keeps its row and stays viewable, and a warning names it. This also covers a partly deleted scan directory.
- **A crash between 1 and 2** leaves at most one unit's rows without sources: about 20 products out of 28k, or one EMWIN image. The normal guarded removal clears that on the next pass in all but one case: an EMWIN folder with fewer than ten indexed images, where a single missing file is already over the 10% guard fraction. So the last step of a prune also drops `emwin_images` rows older than the cutoff whose file is gone, in folders that exist. In normal operation it finds none.
- **Derivative directories are removed with `os.rmdir`,** ignoring "not empty" and "not found". `make_derivatives` creates one cache directory per scan and one per EMWIN image, and nothing removes them today, so about 1,200 empty directories a day would otherwise pile up.
- **A crash between 2 and 3** leaves orphaned derivative files, which `recover()` already removes at startup. This is the same row-then-file order `update_index` uses.
- **In-flight jobs** for a pruned product need no new handling: `_record_success` discards output when the row is gone, and `_record_failure` returns early. Jobs run newest-first, so expired products are rarely in flight.

*Alternative:* rows first, then sources. A crash would leave unindexed files that the next walk re-indexes and reprocesses, only for the next prune to delete them again. Worse, a file that can never be deleted would be re-indexed and regenerated every day.

*Alternative:* one transaction for the whole prune. A crash mid-way could leave more missing rows than the guard allows, and the index would then need a manual override. Per-unit transactions avoid that. SQLite in WAL mode handles the roughly 1,200 small transactions a day (about 180 scan directories and 1,000 EMWIN images) without trouble; text bulletins have no rows and need none.

### D6. Deleting safely

- Entries are deleted with `os.unlink` and `os.rmdir`, never by following links. The directory-removal helper checks its own argument with `lstat` and refuses a link, in case a directory was swapped for one after selection; a directory that has vanished counts as removed. A scan directory is emptied entry by entry: files and links are unlinked, and a nested real directory (none exist in SatDump output) is removed recursively. A scan "directory" that is itself a symbolic link is not selected, matching the walk's `is_dir(follow_symlinks=False)`.
- Paths are built from the data directory plus names returned by `os.scandir`, never from database text, so nothing outside the data directory can be named.
- Directories without a time in their name are removed only under the rule in D11, and only with `os.rmdir`.

### D7. Schedule and backlog

- `ingest_state` gets a `last_prune_at` key (no migration: the table is key/value). A prune is due when the key is absent, when `clock() - last_prune_at >= 86400`, or when `last_prune_at` is in the future (the clock went back).
- A pass attempts at most `PRUNE_MAX_SCAN_DIRS_PER_PASS` scan directories (50) and `PRUNE_MAX_FILES_PER_PASS` flat files (20,000). Both are module constants. Two limits are needed because the units differ by orders of magnitude: a text bulletin is a few kB, while a Full Disk scan directory averages about 174 MB (157 GB over 901 scans). 50 scan directories is at most about 9 GB of unlinks between two rounds of `fill()` and `collect()`.
- A step returns one of three outcomes:

  | Outcome | Meaning | `last_prune_at` | Next pass | `run_once` |
  |---|---|---|---|---|
  | done | Every expired unit was attempted | Written | Nothing until tomorrow | Stops |
  | more | A limit or `stop_event` cut the step short | Not written | Continues | Calls again (unless stopping) |
  | blocked | `IMAGES/` could not be listed | Not written | Tries again | Stops |

- **Failures do not keep a prune open.** A unit that could not be deleted counts as attempted. Its path goes into an in-memory set for the current prune, and later steps of the same prune skip it, so failures can neither starve the limits nor repeat their warnings every pass. The set is cleared when the prune completes; the next daily prune tries again. After a restart the set is empty, so each failure is tried once more at most.
- The loop checks `stop_event` between units, so a stop signal ends the step within one unit and the prune resumes after restart.
- Normal load is about 210 scan directories a day (about 31 Full Disk, 150 Mesoscale and the L2 ones) and about 25k flat files, of which about 24k are text bulletins. A daily prune therefore takes about five passes, a little over a minute. The limits matter most for the backlog case (retention enabled on a long archive, or a long ingest outage), where an unbounded prune would hold up indexing for minutes and fail the `ingest-health` check, which allows `SATDS_HEALTH_STALE_PASSES x SATDS_POLL_SECONDS` (2 minutes) between passes.

Counts are used instead of a time budget so that tests stay deterministic with the injected clock. Unlink speed under the live decoder's load has not been measured; the scan-directory limit is the knob if it turns out to be too slow.

### D8. Setting and startup check

- `Settings.retention_days: float | None = None`. A "before" validator turns an empty string into `None`, so `SATDS_RETENTION_DAYS=` in an env file means off.
- The range check lives in `validate_settings`, for both roles, not in a pydantic validator: the value must be finite and between 1 and 36500 (`math.isfinite`, so `nan` and `inf` are rejected; a huge value would overflow the date arithmetic and crash every pass). A pydantic validation error would name `retention_days` and exit through a traceback, because the CLI only formats `ConfigError`; the spec asks for a message naming the setting. The minimum of a day exists because SatDump keeps adding files to a scan for up to 7.1 hours, and a shorter period could delete scans that are still being written.
- `validate_settings(..., role="ingest")` also fails with a `ConfigError` naming `SATDS_RETENTION_DAYS` when the period is set and the data directory is not writable (`os.access(data, os.W_OK)`, which is false on a read-only mount). The web role skips this check: both services read the same `.env`, and web never deletes.

Failing at startup follows the existing validation pattern and is deliberate: a retention setting that silently does nothing would let the disk fill, which is the problem this change exists to prevent.

`tests/test_readme.py` compares the backticked README default with `str()` of the field default, which would be `None`. Its formatter is extended to map `None` to the word `unset`, which the README row then shows. An empty pair of backticks would render literally in Markdown.

### D9. Compose

The shared data mount in `x-app` loses `read_only: true`. `create_host_path: false` stays, so a missing host path still fails instead of mounting an empty directory. Both services get the same mount; web's code never writes to it (D1), which the spec states. Task 4.3 asserts it: a snapshot of the fixture data directory (names, sizes, mtimes) is identical before and after requesting every documented route.

The container user is built with `APP_UID`/`APP_GID`, which already match the owner of the SatDump output on the reference host, so deletes need no ownership change.

### D10. Logging

One summary line per prune step, at INFO: cutoff time, scan directories, flat files and empty directories deleted, rows removed per table, derivatives removed, failures, and whether more remains. Warnings name each entry that could not be deleted, capped at a fixed number per step so a permissions problem on a whole tree does not flood the log.

### D11. Stale empty directories

Requested by the user after the first draft: empty directories past the cutoff are removed too. Expired scan directories were already covered by name, empty or not. This decision adds the directories that have no time in their name: satellite and sector directories, EMWIN folders, and unrecognized ones such as the empty `IMAGES/Unknown/` and a non-conforming directory inside a sector.

- **Rule:** a real directory below `IMAGES/`, `L2/` or `EMWIN/` is removed when it has no entries, its mtime is before the cutoff from D4, and no index row refers to it. The three roots are never candidates: `IMAGES/` is required at startup and all three are walk roots.
- **Why mtime here:** these names carry no time, and a directory's mtime changes whenever an entry is added or removed, so "empty with an old mtime" means "nothing has happened here for a whole retention period". This is the one place prune reads an mtime, and the one `stat` per candidate is only made for directories the listing found empty.
- **It cascades slowly on purpose.** Emptying a sector updates its mtime, so the sector goes one period later; removing it updates the satellite directory's mtime, so that goes a period after that. A sector with a gap in coverage shorter than the period is never removed.
- **`os.rmdir` only.** It fails on a directory that gained an entry since the listing; that failure is expected and not logged as a warning. One race remains: SatDump checks that a sector exists, prune removes it, and SatDump's creation of the scan directory fails. The window is a few microseconds and only exists for a folder that has been idle for a whole period.
- **The index check** protects the delete guard's "listed successfully" logic. Rows that the guard is holding for a sector (their sources vanished but removal was skipped) would otherwise be kept forever once the sector directory is gone, because an unlisted sector never has rows removed. The check is one query per candidate, by equality and never by `LIKE` (names contain `_`, a `LIKE` wildcard): a sector candidate is matched on the `scans.satellite` and `scans.sector` columns together with the root prefix taken by `substr` on `dir_relpath`, a satellite candidate the same without the sector, and an EMWIN folder on `emwin_images.dir_relpath`. Unrecognized directories can have no rows and skip the check. `retention.py` stays free of database access: it returns candidates and `Ingestor` filters them.
- **Order within a step:** scan directories and flat files first, then empty directories. A directory emptied in this step has a fresh mtime and is not a candidate anyway.

*Assumption:* SatDump creates a missing satellite, sector or EMWIN folder when it next writes there. It created all of them on its own originally, and scan directories are created per scan. Task 6.2 checks this on the copied subset where it can; the live check is that a removed folder reappears when its product resumes.

## Risks / Trade-offs

- **[Deletion is permanent and there is no dry run]** → Off by default; the period must be at least a day; selection is a pure function with its own tests; the first run on the reference archive deletes nothing (see Migration Plan). Task 6 runs prune against a copied subset under a separate Compose project before the live deployment is touched.
- **[Web has OS-level write access to the archive]** → Accepted with the single shared mount. Web's routes only open files for reading, behind the existing `realpath` containment check.
- **[The mount is read-write even with retention off]** → Accepted for a single mount definition. With retention off, no code path deletes anything; the spec's "No period configured" scenario is tested.
- **[A wrong clock and a future-dated scan directory at once]** → D4 does not cover both together. Unlikely enough to accept.
- **[`EMWIN/Text/` is listed on every regular walk]** → At 30 days it will hold about 730k names, listed every 15 s. This is an existing cost that grows with the archive, not something prune causes, and prune is what bounds it. If the walk slows, skipping `Text/` in `_walk_emwin` is a small follow-up. Out of scope here.
- **[Large unlinks compete with the live decoder]** → A day of data is about 700 large files and 28k small ones; the per-pass limit spreads a backlog. Ingest already runs with a low block-I/O weight.
- **[A prune in progress shows products whose originals are gone]** → The window is between a unit's step 1 and step 2, a few milliseconds per unit.
- **[SatDump does not recreate a removed folder]** → See the assumption in D11. Only folders idle for a whole retention period are removed, so the active sectors and EMWIN folders are never touched. If a product resumed into a removed folder and failed to write, restoring the folder by hand fixes it.
- **[SatDump writes a late file into an expired scan]** → SatDump recreates the directory, the file is indexed, and the next daily prune removes it. The longest gap seen is 7.1 hours against a period of at least a day, so in practice this does not happen.

## Migration Plan

1. Deploy the new image and Compose file. With `SATDS_RETENTION_DAYS` unset, behavior is unchanged apart from the mount mode.
2. Add `SATDS_RETENTION_DAYS=30` to `.env` and recreate the `ingest` container. The first pass runs a prune. The oldest output is from 2026-11-14 20:00, so before about 2026-12-14 20:00 that prune reports that nothing was expired. `IMAGES/Unknown/` (empty, last changed 2026-11-24) goes around 2026-12-24.
3. Check the prune log line and the SatDump lock state, and again after the first prune that deletes something.

**Rollback:** remove the setting and recreate `ingest`; nothing further is deleted. Restoring `read_only: true` in the Compose file brings back the old mount. Deleted output cannot be restored.
