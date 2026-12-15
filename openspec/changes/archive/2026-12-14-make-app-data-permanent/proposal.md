# Proposal

## Why

The index database and the derivatives (thumbnails and display images) are the app's permanent data, but the project calls them a cache. They live under `SATDS_CACHE_DIR`, in a volume named `satds-cache`, and the README shows how to delete and rebuild them. "Cache" says the data is temporary and safe to throw away, which is wrong: the database is created once, by a fresh installation, and never recreated.

The name that fits, "data directory", is taken today by SatDump's output. That name is too general for a directory that belongs to another program.

## What Changes

- **BREAKING: SatDump's output directory gets a specific name.** `SATDS_DATA_DIR` becomes `SATDS_SATDUMP_DIR`, with default `/satdump` instead of `/data`. The host-side `SATDUMP_OUTPUT` in `.env` is unchanged.
- **BREAKING: the app's own directory becomes the data directory.** `SATDS_CACHE_DIR` becomes `SATDS_DATA_DIR`, with default `/data` instead of `/cache`. The default `SATDS_DB_PATH` becomes `/data/index.sqlite3`.
- **BREAKING: Compose keeps app data in a host directory** instead of the `satds-cache` named volume. A new required `.env` variable, `SATDS_DATA_PATH`, names it. Compose refuses to start when it is unset or the directory doesn't exist. `docker compose down -v` can no longer delete app data.
- **The two directories are kept apart.** `SATDS_DATA_DIR` keeps its name but changes meaning, so an old configuration could point the app's output at SatDump's live archive. Both roles refuse to start, before writing anything, when the two directories are the same, when one is inside the other, when the data directory holds `IMAGES/`, or when the database would be in the SatDump directory.
- **Permanence is a requirement.** Index entries and derivatives survive restarts, upgrades and recreated containers. The specs no longer describe deleting and rebuilding the index, and the README's "Reset" section goes. URLs still come out the same when a fresh installation indexes the same SatDump output.

Out of scope:

- Pruning. It works exactly as today: an expired source file goes together with its index entry and derivatives.
- The delete guard, removal of deleted sources, and the startup cleanup of leftover files. Their behavior is unchanged.
- Database backups, and recovery from a lost database.
- Old setting names as aliases, and any migration code in the app. The one deployment's files are moved by hand.
- Real caches: HTTP `Cache-Control` headers and the short in-memory caches in `status.py` keep their names.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `app-configuration`: the renamed settings and defaults, app data in a required host directory, the startup check that keeps the two directories apart, and the permanence of app data.
- `imagery-ingest`: derivatives go to the data directory; SatDump's output is the "SatDump directory".
- `imagery-viewer`: the same terms; the "Index rebuilt" scenario becomes "Fresh installation".
- `emwin-images`: the same terms; the "Index rebuilt" scenario becomes "Fresh installation".
- `emwin-text`: the same terms; the "Index rebuilt" scenario becomes "Fresh installation".
- `dcs-gauges`: the same terms.
- `retention`: the same terms. What is deleted, and when, does not change.

Because "data directory" changes meaning, every requirement that uses the term is restated. Outside `app-configuration`, these are changes of wording, apart from those scenarios.

## Impact

- **Code:** `config.py` (settings and validation), `ingest.py`, `retention.py` and `web/app.py` (renamed attributes, parameters and messages).
- **Deployment:** `docker-compose.yml`, `Dockerfile`, `.env.example`, `.gitignore`, `.dockerignore`.
- **The current deployment:** it is shut down, its database and derivatives (13 GB) are moved from the old volume to the new host directory, and the new version starts on them. Nothing is reindexed.
- **Tests:** fixtures and tests that use the old names, plus new tests for the startup check.
- **Docs:** `README.md` and `AGENTS.md`. Archived changes keep the old terms as history.
- **URLs, API and database schema:** unchanged.
