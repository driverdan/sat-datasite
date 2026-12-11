# Tasks

## 1. Project scaffolding

- [x] 1.1 Create the Python package layout (`src/sat_datasite/` with `config`, `db`, `ingest`, `web` modules, plus `tests/`) and a `pyproject.toml` with FastAPI, Uvicorn, Jinja2, Pillow, httpx and pydantic-settings, with pytest and respx as dev dependencies. Lock with `uv`. Verify that `uv sync` succeeds and `uv run python -c "import sat_datasite"` runs.
- [x] 1.2 Add a `sat-datasite` CLI entry point with `web`, `ingest` and `ingest-health` subcommands, all stubs for now. Verify that `uv run sat-datasite --help` lists all three.
- [x] 1.3 Add `.gitignore`, `.dockerignore`, and a pytest config. Verify that `uv run pytest` runs and exits cleanly with no tests collected.

## 2. Configuration

- [x] 2.1 Implement settings with the `SATDS_` prefix and every setting and default in design D12. Verify with unit tests for the defaults (`/data`, `/cache`, `/cache/index.sqlite3`) and for overriding `SATDS_DATA_DIR`.
- [x] 2.2 Implement startup validation: the data dir exists and is readable, `IMAGES/` exists (ingest only), and the cache dir and DB parent are writable. Exit non-zero with a message naming the setting. Verify with unit tests for a missing data dir, a data dir without `IMAGES/`, and an unwritable cache dir.
- [x] 2.3 Add a settings table (name, default, meaning) to `README.md`. Verify with a test that parses the table and asserts it matches the settings class fields and defaults exactly.

## 3. Index database

- [x] 3.1 Implement the SQLite connection helper (WAL mode, `busy_timeout=5000`) and a `migrate()` that runs numbered steps inside `BEGIN IMMEDIATE` with a `schema_version` table (D13). Verify with tests that a second `migrate()` on a fresh DB is a no-op, and that two processes calling `migrate()` at the same time both succeed and apply each step once.
- [x] 3.2 Create the `scans`, `products` and `ingest_state` tables and indexes from D8. Verify with a test that inserts scans and products and queries them back newest-first by satellite and sector.
- [x] 3.3 Implement the read queries:
  - newest visible image of the first available default product per satellite/sector
  - paginated scans, filtered by date and by product key
  - a scan with its visible products
  - nearest older and newer scan containing a given product
  - last-received time per satellite/sector
  - lookup of a product by natural key

  Verify with tests against seeded data that include partial scans, `pending` and `error` rows (excluded), and a newest scan that lacks the default product.

## 4. Discovery and minimal ingest loop

- [x] 4.1 Build a pytest fixture that generates a fake data tree following the real layout. It includes:
  - GOES-19 Full Disk and Mesoscale scans, and GOES-18 scans
  - `Unknown/` and loose `*.lrit.gif` files in `IMAGES/`
  - a non-conforming directory and `product.cbor`
  - a `_1.png` duplicate
  - band PNGs and RGB/RGBA composites, including 500² ones
  - a truncated PNG
  - a symlink escaping the root

  Verify that the fixture builds in a temporary directory.
- [x] 4.2 Implement path parsing for scan directories and product filenames, the slug and key rules, and the ABI band name table (D9, D10). Verify with unit tests for the spec scenarios: Full Disk discovered, non-conforming entries ignored, raw band 13, `abi_ABI_False_Color.png` becomes `ABI False Color` / `abi-false-color`, and `product.cbor` and `_1.png` ignored.
- [x] 4.3 Implement the full-tree walk and the diff against the DB into new, changed and missing sets (D3). Verify with tests that a late file is added to the existing scan without duplicates, and that a changed size or mtime is detected.
- [x] 4.4 Implement a minimal end-to-end ingest pass that runs in a single process: walk, diff, settle check by mtime age with an injected clock (D4), decode, write derivatives, mark ready, and record the last pass time in `ingest_state`. Wire it to `sat-datasite ingest`. Verify with tests that a fresh-mtime file is not visible until the clock advances past `SETTLE_SECONDS`, and that running `sat-datasite ingest --once` against the fixture tree produces ready rows.

## 5. Ingest robustness

- [x] 5.1 Implement derivative generation (D6): sizes up to `THUMB_SIZE`/`DISPLAY_SIZE` on the longest edge, no upscaling, alpha preserved, versioned cache paths, and writes to `*.tmp` followed by `os.replace`. Verify with tests for 5424² and 500² inputs (dimensions), RGBA preserved, and the source byte-identical afterwards.
- [x] 5.2 Implement the decode error path: `error` status, attempts and `next_attempt_at` with exponential backoff capped at `RETRY_MAX_SECONDS`, reset when the file changes. Verify with tests using the truncated PNG: it is not retried before the backoff time, the backoff never exceeds the cap, and other products ingest normally.
- [x] 5.3 Implement replaced-source handling: regenerate the derivatives under the new versioned path and delete the old files. Verify with a test that rewrites a source with a new mtime and checks that the new path exists and the old one is gone.
- [x] 5.4 Implement removal of deleted sources together with the delete guard (D5). Verify with tests for these spec scenarios:
  - a deleted scan dir is removed along with its derivatives
  - an empty `IMAGES/` against a populated index removes nothing and logs a warning
  - a missing sector dir keeps its rows
  - deletion above `DELETE_GUARD_FRACTION` is skipped, and deletion below it proceeds
- [x] 5.5 Move decode and encode into a `ProcessPoolExecutor` (D7) with newest-first ordering, at most `2 × workers` jobs in flight, and only the main process writing to the DB. Verify with a test that, with a pre-populated archive and an empty index, the newest scan's products become ready before older ones.
- [x] 5.6 Implement crash and shutdown recovery:
  - recreate the pool on `BrokenProcessPool` and reset in-flight items
  - mark a product `error` after 3 worker deaths
  - on SIGTERM, drain in-flight work, then exit
  - on startup, delete `*.tmp` files and reset `processing` rows to `pending`

  Verify with tests that kill a worker mid-job and simulate a leftover `.tmp` and `processing` row. The product must end up ready and valid, and must never be visible while incomplete.
- [x] 5.7 Verify restart behavior: after a completed ingest, a second run over unchanged sources has zero worker calls and unchanged derivative mtimes. Implement this as a test that asserts both.
- [x] 5.8 Implement `sat-datasite ingest-health`, which exits 0 only if the last pass time is within `HEALTH_STALE_PASSES × POLL_SECONDS`. Verify with tests for a fresh state, a stale state and a missing DB.
- [x] 5.9 Add structured ingest logging: pass duration, counts of new, changed and removed files, backfill progress (done/total), errors, and delete-guard warnings. Verify by running `timeout -k 10 120 uv run sat-datasite ingest --once` against the fixture tree and checking the log lines.

## 6. Web: imagery pages and API

- [x] 6.1 Set up the FastAPI app with Jinja2 templates, a base layout, static files with htmx vendored, and `/healthz`. Handle a missing DB or schema by showing "No data yet" (D13). Verify with TestClient tests: `/healthz` returns 200 with a DB and non-200 without one, and `/` returns 200 with "No data yet" when the DB file is missing.
- [x] 6.2 Implement the image routes from D10:
  - natural-key lookup
  - version check that redirects (302) when the version is out of date
  - `realpath` containment check
  - Cache-Control headers

  Verify with tests:
  - the original is byte-identical
  - a derivative's `max-age` is at least 86400
  - an out-of-date version redirects to the current one
  - unknown satellites, sectors, scans, products and variants return 404
  - a symlinked product resolving outside the data root returns 404
  - rewriting a source changes the issued URL
- [x] 6.3 Implement the home overview: one entry per satellite/sector with the newest image of the first available default product, UTC time and age, a link to the detail page with the product selected, a 60 s htmx refresh partial, and the empty state. Verify with TestClient tests for "Overview with data", "Newest scan lacks the default product" and "No data yet", and that the refresh partial returns the updated entry after a newer image is seeded.
- [x] 6.4 Implement the scan detail page: metadata, product list with band descriptions, display image, product switcher, full-resolution link, and product-aware older and newer links. Verify with tests for "Switch product", "Navigate past a partial scan" and "Oldest scan with the product".
- [x] 6.5 Implement the history page for each satellite/sector: paginated and newest-first, with date and product filters. Verify with tests for "Browse by date" and "Filter by product".
- [x] 6.6 Implement the JSON API: latest imagery, paginated scans with a product filter, and scan products with versioned URLs, all without internal IDs. Verify with TestClient tests of the response shape. Also verify that after deleting the DB and cache and re-ingesting the fixture, the API returns the same URLs.
- [x] 6.7 Document the routes and JSON endpoints in the README. Verify with a test that requests every documented route against the fixture data and expects 200 (or 302 where documented).

## 7. Receiver status

- [x] 7.1 Implement the SatDump status client (D11) with a 2 s timeout, a 5 s cache, and a mapping to a stable shape. Verify with respx-mocked tests for locked, not locked, connection refused, timeout and malformed JSON.
- [x] 7.2 Implement data freshness as the last-received time per satellite/sector, using the configured thresholds and a 30 s cache. Verify with tests for "Normal HRIT delivery delay" (old scan start, recent file: not stale) and "Stale feed".
- [x] 7.3 Add the status panel partial (htmx refresh every 15 s) to all pages, and a `/api/status` JSON endpoint. Verify with TestClient tests: the panel renders "unavailable" when upstream is down while imagery pages still return 200, and the JSON does not contain the configured status URL's host or port.

## 8. Container deployment

- [x] 8.1 Write the Dockerfile (D12): `python:3.12-slim`, install from the uv lock, build-arg `UID`/`GID` for the app user, and `/cache` created and owned by the app user, with no image-level `HEALTHCHECK`. Verify that `timeout -k 10 900 docker compose build` succeeds, and that `docker run --rm <image> sh -c 'id && ls -ld /cache'` shows the non-root user owning `/cache`.
- [x] 8.2 Write `docker-compose.yml` and `.env.example` (D12) with:
  - `web` and `ingest` services from one image
  - a long-form read-only bind with `create_host_path: false` and the required `SATDUMP_OUTPUT`
  - the `satds-cache` volume
  - `extra_hosts` on web only
  - ingest resource limits (`cpus`, `mem_limit`, `blkio_config.weight`)
  - per-service health checks

  Verify that:
  - `docker compose config` validates
  - starting with an unset or missing `SATDUMP_OUTPUT` fails instead of mounting an empty directory
  - writing to `/data` inside a container fails
  - a fresh named volume is writable by the app user
- [x] 8.3 Document deployment in the README: the `.env` setup, `docker compose up -d`, watching backfill logs, the delete guard and how to override it, and a reset by removing the volume. Verify by following the README from a clean checkout, with every wait wrapped in `timeout`.

## 9. Integration verification

- [x] 9.1 Run the stack with Compose against a small subset of real scans (a few days, bind-mounted read-only). Verify that:
  - the overview, detail, history, full-resolution and status pages work in a browser
  - the status panel shows live SatDump values from inside the `web` container (host-gateway path)
  - both services report healthy in `docker compose ps`
- [x] 9.2 Record a 30-minute baseline of SatDump BER, SNR and lock state from `:8080/api` before starting a backfill. Then run ingest against the live `~/live_output` and confirm that:
  - during backfill, median BER stays within 20% of baseline and there are no more lock losses than in the baseline (otherwise lower `INGEST_WORKERS` and repeat)
  - new GOES-19 Full Disk products appear within about one poll interval after settling

  Record the baseline, the backfill throughput and the result in the README.
- [x] 9.3 Run `uv run pytest` and `openspec validate add-goes-imagery-viewer --strict`, and confirm that both pass.
