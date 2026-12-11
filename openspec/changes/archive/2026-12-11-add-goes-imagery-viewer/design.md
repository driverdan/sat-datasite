# Design

## Context

The motivation is in the proposal, and the requirements are in `specs/`. This section lists only the facts observed in `~/live_output` (written by `satdump legacy live goes_hrit ... --http_server 0.0.0.0:8080`) that shape the approach.

**Layout**
- Scans are stored as `IMAGES/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/`.
- Satellites are `GOES-19` and `GOES-18` (relayed), plus an empty `Unknown`. Sectors are `Full Disk`, `Mesoscale 1` and `Mesoscale 2`.
- `IMAGES/` also holds about 2.2k loose `*.lrit.gif` files that are not in any scan directory.
- Folder names are UTC and match the timestamps in the filenames, with no mismatches found.

**Volume**
- About 4.8k scan directories, holding about 28k PNGs (about 33k files in total).
- GOES-19 Full Disk: about 790 scans, about 143 GB.
- Mesoscale 1 and 2: about 1.9k scans each, about 3.6 GB each.
- GOES-18 Full Disk: about 316 scans at :30, :40 and :50 past the hour, 1.6 GB.
- Growth is about 5.5 GB/day.
- A full `scandir` plus `stat` of the whole tree takes 0.05–0.1 s with a warm cache.

**Products**
- Raw bands are `G<NN>_<band>_<ts>.png`: 8-bit grayscale, with bands 2, 7, 8, 9, 13, 14 and 15 seen.
- Composites are `abi_<Name>.png`: 14 names seen. Mostly RGBA (not only the "(Transparent)" ones), some RGB, and a few grayscale.
- Two scans contain a duplicate `..._1.png` next to the normal band file.
- Each scan also has a `product.cbor`, which is binary calibration data.

**Image sizes**
- GOES-19 Full Disk is 5424×5424. Files have a median of 10 MB, a 95th percentile of 30 MB and a maximum of 42 MB.
- GOES-18 Full Disk is 2712×2712.
- Mesoscale is 500×500 to 2000×2000, with files as small as 12 KB.

**How scans are written**
- Files arrive over time, and `product.cbor` is rewritten each time a file is added, so it is not a completion marker.
- The longest gap between consecutive files in a Full Disk scan has a median of about 3 minutes, a 95th percentile of about 23 minutes and a maximum of 7.1 hours.
- Many scans are partial:
  - 111 of about 790 Full Disk scans have only 1–2 PNGs, and the most any scan has is 21.
  - Full Disk scans at :20 and :50 only carry bands 2, 7 and 13.
  - Only about 75% of Full Disk scans include `ABI False Color`.
- **Delivery delay.** The first file arrives 14 minutes after scan start (median), 27 minutes at the 95th percentile. When the next scan directory appears, the newest scan's start time is typically 44 minutes old for Full Disk and 16 minutes old for Mesoscale.

**Status API and host**
- `GET :8080/api` returns JSON with `ccsds_conv_concat_decoder.{deframer_state, viterbi_state, viterbi_ber}` and `psk_demod.{snr, peak_snr, freq}`.
- Current values are SNR about 5 dB and BER about 0.03, a marginal link that fluctuates on its own.
- SatDump uses about 40% of one core.
- Source files are mode 664 and directories 775, owned by UID 1000.
- The host has 24 cores and 27 GB RAM, with `ufw` disabled. Docker is version 29 and Compose 2.40.

## Goals / Non-Goals

**Goals:**
- Imagery viewable within about one poll interval of a file settling.
- Correct handling of partial, late, replaced and deleted files, without ever touching the source data.
- One codebase and one image, with simple operations: no external database, queue or build toolchain.
- Keep a path open to public hosting: stable, cacheable URLs, a JSON API, and no LAN-only assumptions.

**Non-Goals:**
- Parsing `product.cbor` (calibration and projection). Paths and filenames give everything v1 needs.
- Real-time push (WebSockets or SSE). Periodic refresh in the browser is enough.
- Tiling or deep zoom, map projections or overlays, animation.
- Horizontal scaling, or multiple ingest workers on separate hosts.

## Decisions

### D1. Stack: FastAPI + Jinja2 templates + htmx, Pillow, httpx, SQLite
- Pages are rendered on the server. htmx (a vendored static file) refreshes the status panel and the overview entries without a JS build.
- FastAPI provides the HTML routes and the JSON API from one app.
- Pillow handles decoding and encoding.
- httpx is an async client for the SatDump API.
- SQLite runs in WAL mode.
- Python 3.12; dependencies are in `pyproject.toml`, managed with `uv` and a lock file.
- *Alternatives:*
  - Flask has no native async for the status proxy.
  - A SPA frontend adds a second toolchain with no v1 benefit.
  - Postgres adds a service to run, for a single-writer workload.

### D2. Two processes from one image: `web` and `ingest`
Compose runs the same image twice, as `sat-datasite web` and `sat-datasite ingest`, sharing one volume for the database and cache. Ingest is CPU- and I/O-heavy, so it must not stall HTTP requests and needs its own resource limits.
*Alternative:* a background task inside the web process. That ties restarts together and competes for the event loop and GIL.

### D3. Discovery: walk the whole tree every pass and compare with the database
Each pass (default every 15 s):
1. `scandir` the satellite, sector and scan directories, and `stat` each PNG.
2. Compare `(relpath, size, mtime_ns)` against the `products` table to find new, changed and missing files.

A full walk costs about 0.1 s today and stays cheap until roughly a million files. There is therefore no open/closed scan state, no close window and no separate sweep. Late files are found whenever they arrive, including after 7 hours.
*Alternatives:*
- inotify does not reliably cross Docker bind mounts and does not survive restarts.
- An open/closed lifecycle saves nothing at this scale, and its close window was already wrong once (5 h assumed, 7.1 h observed).
- *Revisit* if a pass takes more than about 2 s. The fix then is to walk only recent scans each pass, and the full tree every N passes.

### D4. File readiness = mtime age + successful decode
A new or changed file becomes eligible when `now - mtime >= SETTLE_SECONDS` (default 30). Ingest and SatDump share one host clock, so age alone is sufficient and there's no need to compare stat across two passes.
- The file is visible only after it decodes and its derivatives are written (D6).
- If decoding fails, the row gets `status=error`, `attempts` is incremented, and `next_attempt_at` is set with exponential backoff. The backoff is capped at `RETRY_MAX_SECONDS` (default 3600).
- A change in size or mtime resets the attempts.

### D5. Protection against deleting the whole index
Missing files are found by the diff in D3. A pass removes nothing if:
- `IMAGES/` is missing or cannot be listed. The satellite or sector directories holding the missing rows also count: if one of them is missing or errors, those rows are kept.
- The missing products are more than `DELETE_GUARD_FRACTION` (default 0.10) of all indexed products. A warning is logged, and nothing is removed until the condition clears or an operator lowers the guard.

Removal deletes the row and then its derivative files. An orphaned derivative file is harmless and cleaned up on a later pass, so a crash between those two steps is safe.

### D6. Derivatives: WebP, two sizes, atomic writes
- Each product gets a thumbnail (longest edge `THUMB_SIZE`, default 400) and a display image (longest edge `DISPLAY_SIZE`, default 2048), both lossy WebP at quality about 80, with alpha kept.
- Images are never upscaled. When a source is smaller than a target size, the derivative keeps the source dimensions. No guarantee is made that the derivative is smaller in bytes.
- Cache path: `<CACHE_DIR>/derivatives/<sat>/<sector>/<scan-ts>/<key>.<variant>.<mtime_ns>.webp`.
- **Atomic writes.** Each derivative is written to `*.tmp` in the same directory and then moved into place with `os.replace`. The row becomes `ready` in the database only after both files are in place.
  - On startup, leftover `*.tmp` files are deleted.
  - Rows still in `processing` go back to `pending`.
- **Memory.** PNG has no reduced decode mode, so each full decode costs about 118 MB for a 5424² RGBA image. Add the compressed file (up to 42 MB) and the intermediate copies, and peak use is about 200 MB per worker. `Image.reduce()` only makes the resize step faster; it doesn't reduce peak memory.
- *Alternatives:*
  - AVIF is smaller but slow to encode for the backfill.
  - Generating images on demand at request time would put 10–42 MB PNG decodes in the web process.

### D7. Processing pool: newest first, bounded, crash-tolerant
- Products waiting to be processed are ordered by scan start time, newest first. Live data and backfill share this one ordering, so new scans automatically go first.
- Work runs in a `ProcessPoolExecutor` with `INGEST_WORKERS` workers (default 4). At most `2 × workers` jobs are submitted at a time, so the queue in memory stays small.
- Only the main ingest process writes to the database.
- If a worker dies (`BrokenProcessPool`, for example from an OOM kill), the pool is recreated and in-flight items are reset to `pending`. A product that kills a worker 3 times is marked `error` with backoff.
- On SIGTERM, ingest stops submitting new work, waits briefly for in-flight jobs (default up to 20 s), resets what didn't finish, and exits cleanly.
- Throughput estimate: about 1–2 s per Full Disk image, so a full backfill takes hours.

### D8. Data model (SQLite)
- `scans(id, satellite, sector, start_time_utc, dir_relpath UNIQUE)`
- `products(id, scan_id, kind {band,composite}, key, display_name, band NULL, src_relpath UNIQUE, src_size, src_mtime_ns, width, height, status {pending,processing,ready,error}, attempts, next_attempt_at, thumb_relpath, display_relpath)`
- `ingest_state(key, value)`: holds the last pass time, which the health check (D12) reads, and the backfill counts.
- Indexes:
  - `scans(satellite, sector, start_time_utc DESC)`
  - `products(key, status, scan_id)`, for product-aware navigation and the history filter
  - `products(scan_id)`
- Last-received time (receiver-status spec) is `MAX(src_mtime_ns)` per satellite/sector. It is computed with a join and cached for 30 s in the web process.
- Visibility rule: a product is visible only when `status = 'ready'`, and a scan only when it has at least one visible product.
- Internal IDs never appear in URLs (D10), so a database rebuild is safe.

### D9. Product naming and default product
- Band names come from a static table of ABI bands 1–16. For example: band 2 is "Red (0.64 µm)", band 13 is "Clean IR Longwave (10.3 µm)".
- Composite names are the filename stem after `abi_`, with underscores replaced by spaces.
- The product key is `band-<n>`, or a lowercase URL-safe slug of the composite name (for example `abi-false-color`).
- `DEFAULT_PRODUCTS` is an ordered fallback list (default `abi-false-color,band-13,band-2`). For each satellite/sector, the overview uses the first key in the list that has any visible image, and shows the newest image of that product.

### D10. URLs and file serving
- Satellite and sector appear in URLs as slugs: `goes-19`, `full-disk`, `mesoscale-1`. Scan time appears as `20261211T145020Z`.
- Pages:
  - `/`
  - `/<sat>/<sector>/` (history, with `?date=` and `?product=` filters)
  - `/<sat>/<sector>/<ts>/?product=<key>` (scan detail)
- Images:
  - `/img/<sat>/<sector>/<ts>/<key>/<variant>.<mtime_ns>.webp` for derivatives
  - `/img/<sat>/<sector>/<ts>/<key>/original.<mtime_ns>.png` for originals
- The `mtime_ns` in an image URL is its version. If the requested version is out of date, the server redirects (302) to the current one; if the product doesn't exist, it returns 404.
- Responses at versioned URLs get `Cache-Control: public, max-age=31536000, immutable` for derivatives, and `max-age=86400` for originals.
- The handler looks up the product by its natural key and reads the relpath stored in the database. It never builds a path from URL text. It then calls `realpath` on root plus relpath and checks the result is still inside that root before using `FileResponse`.

### D11. Receiver status proxy and freshness
- The web process fetches `SATDUMP_STATUS_URL` with a 2 s timeout and caches the result for 5 s, so many viewers cost one upstream call.
- Fields are mapped into a stable internal shape. Anything missing or malformed means "unavailable".
- The browser refreshes the panel every 15 s with htmx. The overview entries refresh every 60 s.
- Freshness is time since the last file was received (D8). Initial thresholds, chosen from observed delivery gaps:
  - GOES-19 Full Disk: 90 min
  - Mesoscale: 45 min
  - GOES-18 Full Disk: 4 h
- The default status URL is `http://host.docker.internal:8080/api`. Only `web` gets `extra_hosts: host.docker.internal:host-gateway`. This assumes the host firewall allows container traffic to port 8080; `ufw` is currently disabled.

### D12. Configuration, image and Compose
- **Settings** are read with `pydantic-settings` under the `SATDS_` prefix:

  | Setting | Default |
  |---|---|
  | `DATA_DIR` | `/data` |
  | `CACHE_DIR` | `/cache` |
  | `DB_PATH` | `/cache/index.sqlite3` |
  | `SATDUMP_STATUS_URL` | `http://host.docker.internal:8080/api` |
  | `HOST` | `0.0.0.0` |
  | `PORT` | `8000` |
  | `POLL_SECONDS` | `15` |
  | `SETTLE_SECONDS` | `30` |
  | `RETRY_MAX_SECONDS` | `3600` |
  | `INGEST_WORKERS` | `4` |
  | `THUMB_SIZE` | `400` |
  | `DISPLAY_SIZE` | `2048` |
  | `DEFAULT_PRODUCTS` | `abi-false-color,band-13,band-2` |
  | `DELETE_GUARD_FRACTION` | `0.10` |
  | `HEALTH_STALE_PASSES` | `8` |
  | `STALE_MINUTES_FULL_DISK` | `90` |
  | `STALE_MINUTES_MESOSCALE` | `45` |
  | `STALE_MINUTES_GOES18_FULL_DISK` | `240` |

- **Image:**
  - Based on `python:3.12-slim`.
  - Build args `UID`/`GID` (default 1000) create the app user.
  - The Dockerfile runs `mkdir /cache && chown app:app /cache`, so a new named volume starts out owned by the app user.
  - The image has no `HEALTHCHECK` of its own; checks are defined per service.
- **Compose:**
  - **Data mount:** long-form bind syntax with `read_only: true` and `bind.create_host_path: false`. The source is `${SATDUMP_OUTPUT:?set SATDUMP_OUTPUT in .env}`. It's required, with no `~` default, because `~` would resolve to `/root` under `sudo`.
  - **Cache:** named volume `satds-cache` at `/cache`, mounted read-write in both services. SQLite WAL readers need write access to `-shm`.
  - **`web`:**
    - publishes `${SATDS_PORT:-8000}`
    - health check `python -c "import urllib.request,sys; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=3)"`
  - **`ingest`:**
    - `cpus: 4`, `mem_limit: 2g`, `blkio_config.weight: 100` (low)
    - health check `sat-datasite ingest-health`, which exits non-zero if the last pass in `ingest_state` is older than `HEALTH_STALE_PASSES × POLL_SECONDS`

### D13. Schema creation and migrations
- Both processes call `migrate()` at startup inside `BEGIN IMMEDIATE`, so only one applies each migration; the other waits on `busy_timeout` and then sees it already done.
- Migrations are numbered SQL steps recorded in `schema_version`. No Alembic.
- The web server also handles a missing database file or missing tables by showing "No data yet". `/healthz` checks only that the database can be opened and queried.

### D14. Testing
- pytest, run against a generated fixture tree that follows the real layout. It includes partial scans, late files, a file with a fresh mtime, a corrupt PNG, loose `*.lrit.gif`, `Unknown/`, a `_1.png` duplicate, 500² and RGBA images, and a symlink that escapes the data root.
- Ingest tests inject the clock and run passes directly. There are no sleeps.
- Restart tests check that derivative mtimes are unchanged and the worker call count is 0.
- Web tests use FastAPI's `TestClient`, with `respx` mocking the SatDump API (locked, unlocked, refused, timeout, malformed).
- The README's settings table is checked against the settings class by a test.

## Risks / Trade-offs

- **Backfill could degrade the live SatDump decode.** The likely cause is disk I/O and page-cache pressure from reading about 150 GB, not CPU, since SatDump uses about 40% of one core. → Ingest gets low blkio weight, a CPU limit and a memory limit. Task 9.2 records a 30-minute baseline of BER, SNR and lock state before backfill. During backfill, the median BER must stay within 20% of baseline and the lock loss rate must not rise; otherwise lower `INGEST_WORKERS` and repeat.
- **SQLite contention between ingest writes and web reads.** → WAL mode, short transactions with one per batch of products, and `busy_timeout=5000`.
- **The delete guard can block legitimate large deletions,** such as a first retention run that removes more than 10%. → It logs a clear warning that names the setting. The operator raises `DELETE_GUARD_FRACTION` for one run.
- **The cache grows without bound because source data has no retention.** Measured at about 4% of source size (6.0 GB for 150 GB), which is still small, and derivatives follow source deletions.
- **SatDump output layout or naming may change between SatDump versions.** → Discovery and naming are isolated in one module, and unrecognized entries are skipped with a debug log.
- **Exposing originals publicly later means up to 42 MB downloads per click.** That's accepted for v1 on the LAN. Rate limiting or a CDN is part of the later public-hosting change.
- **Clock and timezone confusion.** → Everything is UTC from folder names, and the UI shows UTC plus a relative age. Freshness compares the host clock with file mtimes on the same host.

## Migration Plan

This is a new deployment with no existing system to migrate.
1. Copy `.env.example` to `.env` and set `SATDUMP_OUTPUT`.
2. Run `docker compose build && docker compose up -d`.
3. Watch the ingest logs for backfill progress, and the status panel for any change in SatDump's lock state or BER.
4. Rollback: `docker compose down`. The source data is untouched. Deleting the `satds-cache` volume resets the app completely, and URLs stay valid after a rebuild.

## Open Questions

- The derivative sizes and WebP quality may need tuning after viewing real derivatives on screen. They are configuration values and don't affect the specs.
- The staleness thresholds are initial guesses based on observed delivery gaps; Mesoscale coverage in particular is intermittent. They will be tuned from real operation.
