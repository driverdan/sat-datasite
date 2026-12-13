# Proposal

## Why

Nothing deletes old SatDump output. The archive grows by about 6.2 GB/day (179 GB over the 29 days since 2026-11-14), and with 1.3 TB free the disk fills in roughly 7 months. `EMWIN/Text/` alone gains about 24k files a day. The app is the only component that knows which files belong to which scan and which index rows and derivatives depend on them, so it is the right place to expire them.

## What Changes

- Add an opt-in retention period, `SATDS_RETENTION_DAYS`. It is unset by default, and then nothing is ever deleted from the data directory.
- When it is set, the ingest process prunes once a day: it deletes SatDump output older than the period and, in the same step, removes the matching index rows and derivatives.
  - Covered: scan directories under `IMAGES/` and `L2/` (whole directories, including `product.cbor` and other unindexed files), EMWIN images, LRIT charts and `EMWIN/Text/` bulletins.
  - Also covered: directories under `IMAGES/`, `L2/` and `EMWIN/` that are empty and have not changed for longer than the period, such as a sector that stopped receiving scans or the empty `IMAGES/Unknown/`. The three root directories themselves are never removed.
  - Not covered: `DCS/`, `Admin Messages/`, and any file or non-empty directory whose name carries no recognizable time.
- Prune removes its own index rows, so the delete guard never sees those deletions. The guard itself is unchanged and still protects against a missing or empty mount.
- Age is taken from the time in the directory or file name, and measured against the earlier of the system clock and the newest imagery scan. A wrong clock or a receiver outage cannot expire the archive.
- **BREAKING** (deployment): the Compose file mounts the SatDump output read-write instead of read-only, for both services, through the one shared mount definition. The rule "never write to the data directory" narrows to "only the prune step deletes from it; nothing creates or modifies files there".
- Ingest refuses to start when retention is enabled but the data directory is not writable.

Out of scope: different periods per kind of data (for example a shorter one for Full Disk composites), keeping derivatives after their sources are gone, a free-space trigger, a dry-run mode, and pruning `DCS/` or `Admin Messages/`.

## Capabilities

### New Capabilities
- `retention`: expiring old SatDump output from the data directory. Covers what is eligible, how age is measured, the daily schedule, how the index and derivatives follow, and the safety limits on what may be deleted.

### Modified Capabilities
- `app-configuration`: adds the retention period to the settings, adds startup checks on the period and on the data directory being writable when retention is enabled, and changes the container deployment from a read-only to a read-write data mount.
- `imagery-ingest`: its "Web derivatives" requirement says the system never deletes files in the data directory. That is narrowed to allow deletion by retention only.

`emwin-images` is not modified. The removal and delete-guard requirements of both ingest capabilities keep applying to source files that disappear for any reason other than prune.

## Impact

- **Code:** a new `src/sat_datasite/retention.py` (selection of expired entries), `ingest.py` (the daily prune step and its index removal), `naming.py` (the `EMWIN/Text/` bulletin name pattern), `config.py` (the setting and the startup check).
- **Deployment:** `docker-compose.yml` (drop `read_only` on the data mount) and `.env.example`. The local deployment's `.env` gets `SATDS_RETENTION_DAYS=30`.
- **Data:** this is the first feature that deletes SatDump output. At 30 days the archive settles at about 185 GB. The oldest output dates from 2026-11-14 20:00, so with 30 days nothing is expired until about 2026-12-14 20:00; a first run before then deletes nothing.
- **Docs:** README (settings table, deployment notes, a retention section), `AGENTS.md` (the data-directory invariant, layout table), `TODO.md`.
- **No change** to URLs, the database schema, or the web app's behavior. Pruned products disappear from pages the same way externally deleted ones do today.
