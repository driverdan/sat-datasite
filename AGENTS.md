# AGENTS.md

Notes for coding agents working in this repo. The README covers settings, routes and deployment. Read it first; this file doesn't repeat it.

## Commands

```sh
uv sync                                   # install deps (Python 3.12, uv-managed)
uv run pytest                             # full suite, about 4 s; no network, no Docker
uv run sat-datasite ingest --once         # one walk, then process until idle (needs SATDS_* paths)
uv run sat-datasite web                   # dev server on :8000
openspec validate <change> --strict       # validate planning artifacts
```

`uv run pytest` exits with code 5 when no tests are collected. That's pytest's "no tests" code, not a failure.

## Layout

| Path | Role |
|---|---|
| `src/sat_datasite/naming.py` | **The only place that knows SatDump's path and filename formats.** Scan dir regex, band/composite patterns, ABI band table, slug and key rules, timestamp conversions. |
| `src/sat_datasite/ingest.py` | Walk → diff → index update (with delete guard) → job queue → process pool → results. Also startup recovery and `ingest_health`. |
| `src/sat_datasite/derivatives.py` | Runs in worker processes: decode, resize, atomic WebP write. No DB access. |
| `src/sat_datasite/db.py` | Connection helper, append-only `MIGRATIONS`, and all read queries. |
| `src/sat_datasite/status.py` | SatDump `/api` client (2 s timeout, 5 s cache) and per-sector freshness. |
| `src/sat_datasite/web/` | FastAPI app factory `create_app(settings, status_client=, clock=)`, `urls.py` URL builders, Jinja templates, vendored `htmx.min.js` (2.0.4). |
| `tests/conftest.py` | `build_tree()` builds a fake SatDump tree with every edge case (see below), plus `make_settings()`. |
| `openspec/` | Specs and change history. Requirements live in `openspec/changes/*/specs/` until archived to `openspec/specs/`. |

## Invariants: don't break these

- **Never write to the data directory.** It's SatDump's live archive, mounted read-only in Docker. All output goes under `SATDS_CACHE_DIR`.
- **Only the main ingest process writes to the database.** Workers return a `JobResult`, and the main process records it. Web opens read connections only (`create=False`), except for `migrate()` at startup.
- **URLs never contain internal IDs.** Pages and images are addressed by satellite slug, sector slug, scan timestamp and product key. Image URLs carry `src_mtime_ns` as their version. Build URLs only through `web/urls.py`.
- **A product is visible only when `status = 'ready'`.** A row becomes ready only after both derivatives are fully written (`*.tmp`, then `os.replace`). Don't add any other path to visibility.
- **Migrations are append-only.** Add a new entry to `db.MIGRATIONS`; never edit an applied one. Both processes run `migrate()` concurrently under `BEGIN IMMEDIATE`.
- **Removals go through the delete guard** in `Ingestor.update_index`. Never delete index rows for a satellite or sector whose directory wasn't listed successfully in the current pass.
- **Serve files only via DB-stored relpaths and a `realpath` containment check**, as the `/img/` route does. Never build a filesystem path from URL text.

## SatDump data facts (verified against real output)

These are why the code looks the way it does. Don't "simplify" them away.

- **Scans are never complete.**
  - Files trickle in for minutes to hours: the longest gap seen is 7.1 h.
  - Many scans are partial: some Full Disk scans have only 1–2 PNGs, and the :20/:50 ones carry only bands 2, 7 and 13.
  - This is why every pass walks the whole tree and the overview picks the newest image of a *product*, not the newest scan.
- **`product.cbor` is rewritten after every file**, so it can't serve as a completion marker.
- **HRIT delivery lags scan start by about 14–27 minutes.** Freshness is therefore measured from file mtime ("last received"), never from scan start time.
- **Extra files to ignore:**
  - Rare duplicate band files `G19_<band>_<ts>_1.png` sit next to the real file.
  - About 2.2k loose `*.lrit.gif` files sit directly in `IMAGES/`.
  - `IMAGES/Unknown/` exists.
- **Composite names can end in digits** (`abi_7_13_15.png`). Only band files get the `_<n>` duplicate rule.
- **Most composites are RGBA,** not only the "(Transparent)" ones. That's why derivatives are WebP: JPEG would lose the alpha channel.
- **Size:** about 28.5k PNGs and about 150 GB; Full Disk PNGs are up to 42 MB, 5424². A full walk takes about 0.5 s, and a full backfill about 53 min at 4 workers. Derivatives come to about 6 GB (about 4% of source).

## Testing conventions

- **Tests are deterministic.** Inject `clock=` into `Ingestor`, `create_app` and `ingest_health`. Never `sleep`.
- **Use `InlineExecutor`** (`executor_factory=lambda n: InlineExecutor()`) to run jobs in-process. Use the real `process_pool_factory` only for pool/crash tests. Job functions passed to a real pool must be top-level and picklable.
- **Fixture tree.** `build_tree()` gives all files `OLD_MTIME`, so they're settled at `NOW`. It covers a truncated PNG, a symlink that escapes the data root, a `_1.png` duplicate, `product.cbor`, a non-conforming directory, `Unknown/`, a loose `.lrit.gif`, 500² Mesoscale images and RGBA composites. Expected counts: 10 product files, 9 ready, 1 error.
- **Status mocking.** Mock SatDump with `respx`. `TestClient` traffic doesn't go through respx, so don't add pass-through routes.
- **The README is tested.** `tests/test_readme.py` fails if the settings table drifts from `Settings`, or if a documented route has no example or doesn't respond. When you add a setting or a route, update the README table, and for routes, `ROUTE_EXAMPLES`.

## Live system cautions

- **The host runs the live SatDump receiver** (`~/run_satdump.sh`, status at `:8080/api`). Heavy work on this machine, such as a full backfill or big test runs against real data, competes with the decoder. Watch `viterbi_ber` and lock state while doing it.
- **A deployment may be running** from this directory (`docker compose`, project `sat-datasite`, port 8000, volume `sat-datasite_satds-cache`). Don't `docker compose down -v` it unless asked; that forces a ~1 h backfill. For experiments, use a separate project name (`docker compose -p <name>`) and a copied data subset.
- **`.env` holds the local deployment's settings** and is git-ignored. `.env.example` is the template.
- **To view pages,** render them with headless Firefox using a throwaway profile:

  ```sh
  firefox --headless --no-remote --profile <tmpdir> --screenshot out.png <url>
  ```

  Lazy-loaded images don't render in screenshot mode.
