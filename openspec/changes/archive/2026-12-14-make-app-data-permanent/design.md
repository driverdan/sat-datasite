# Design

## Context

See `proposal.md` for the motivation. What shapes the approach:

- `SATDS_DATA_DIR`, `Settings.data_dir` and the container path `/data` all exist today and mean SatDump's output. After this change, all three mean the app's own directory. A missed reference would still run, but against the wrong directory.
- `retention.py` and `Ingestor` delete files below `data_dir`. These are the references where a mistake costs the most.
- `Settings` ignores unknown variables (`extra="ignore"`), so a leftover `SATDS_CACHE_DIR` gives no error.
- The app data directory is created when it is missing (`_writable_dir`), as part of validation.
- `products` and `emwin_images` store derivative paths relative to `cache_dir` (`derivatives/...`), and source paths relative to SatDump's output. No absolute path is stored, so the files can move as they are.
- There is one deployment, and it can be shut down for the move.

## Goals / Non-Goals

**Goals:**

- No step of the rename, and no stale configuration, can make the app write into SatDump's archive.
- The current database and derivatives are kept. Nothing is reindexed.

**Non-Goals:**

- Compatibility with the old setting names, or migration code in the app.
- Detecting an empty or lost database. A fresh installation legitimately starts with one.

## Decisions

### D1: Names

| | Setting | Attribute | In the container | On the host (`.env`) |
|---|---|---|---|---|
| SatDump output | `SATDS_SATDUMP_DIR` | `satdump_dir` | `/satdump` | `SATDUMP_OUTPUT` (unchanged) |
| App data | `SATDS_DATA_DIR` | `data_dir` | `/data` | `SATDS_DATA_PATH` (new) |
| Database | `SATDS_DB_PATH` | `db_path` | `/data/index.sqlite3` | |

`SATDS_SATDUMP_DIR` matches the existing `SATDS_SATDUMP_STATUS_URL`. In prose and messages, the two are always "the SatDump directory" and "the data directory".

*Alternative:* a new word for app data (`SATDS_STATE_DIR`), which would avoid reusing a name. Rejected: "data" is the plain name for it, and D3 covers the reuse.

### D2: Rename in two separate steps

1. `data_dir` → `satdump_dir` everywhere, with its setting, default and messages. Then a search for `data_dir` and `SATDS_DATA_DIR` in `src/` and `tests/` must find nothing, and the full suite must pass.
2. Only then `cache_dir` → `data_dir`.

Between the steps the old name doesn't exist, so the search finds every missed reference. The search is the real safeguard: a stale `Settings(data_dir=...)` argument or environment variable is ignored without an error. Done in one step, a missed reference would silently be the wrong directory.

### D3: A startup check keeps the directories apart

`validate_settings` gets the check for both roles, since web also writes to the database location. It comes **first**, before the check that the SatDump directory exists. Nothing has been created by then, and an old configuration gets this error instead of "`/satdump` does not exist". It fails when:

- the data directory, or the database's directory, holds an `IMAGES/` directory;
- the data directory and the SatDump directory are the same, or either is inside the other;
- the database's directory is the SatDump directory or inside it.

Paths are compared after `resolve()`, so links are covered. Two bind mounts of one host directory have different paths in the container; the `IMAGES/` rule catches those.

Each error names the setting to fix, and for the directory checks it names both settings and says that `SATDS_DATA_DIR` is now the app's own directory.

How old configurations fail:

| Configuration | Result |
|---|---|
| Old Compose file, new image | `SATDS_DATA_DIR=/data` holds `IMAGES/`: refused |
| Old variables outside Docker | The same |

A leftover `SATDS_CACHE_DIR` is ignored, like any unknown variable. It can't endanger the SatDump output, and there is no other installation to warn.

### D4: App data is a bind mount to a required host directory

Compose mounts `${SATDS_DATA_PATH:?...}` at `/data` with `create_host_path: false`, as it already does for `SATDUMP_OUTPUT`. Permanent data then has a visible place that the user chose, and no Docker command for volumes deletes it. A mistyped path stops Compose instead of starting an empty site.

The directory is `./data` in the project directory, for the current deployment and as the value in `.env.example`. Compose resolves a relative path against the directory of `docker-compose.yml`. Git and the Docker build both ignore `data`.

The user creates the directory, writable by `APP_UID`. The image still creates `/data` owned by the app user, for use without Compose.

`.env` is also passed into the containers, so `SATDS_DATA_PATH` is visible there. It is not a setting, and `Settings` ignores it.

*Alternative:* a renamed named volume. It needs no setup, but `docker compose down -v` deletes it. An `external: true` volume avoids that but must be created by hand too, and its files are out of sight under `/var/lib/docker`.

### D5: The current files are moved by hand

With the stack down, the whole content of the old volume goes to the new host directory in one command: the database, its `-wal` and `-shm` files if present, and `derivatives/`. The paths in the database are relative and the schema doesn't change, so the new version continues where the old one stopped.

The volume and the host directory are separate mounts, so a move is a copy followed by a deletion. The deletion, `docker volume rm`, comes last, after the new deployment is confirmed.

*Alternative:* start empty and index the SatDump output again. Rejected: this data is permanent, and the current database is kept.

### D6: Spec wording

Every requirement that says "data directory" is restated, because the term changes meaning. Two requirements are renamed for the same reason. The scenarios about deleting and rebuilding the index become "Fresh installation": a fresh installation over the same SatDump output gives the same URLs.

OpenSpec refuses a modified requirement that drops or retitles a scenario. So:

- The three URL requirements that hold an "Index rebuilt" scenario are removed and added again under new names, with that scenario reworded.
- Other scenarios keep their old titles in the deltas, even where the title says "data directory" and the text says "SatDump directory". The titles are corrected in the main specs right after archiving (see the follow-up in `tasks.md`).

## Risks / Trade-offs

- **[A missed rename reads or deletes in the wrong directory]** → D2's two steps, and the existing test that the SatDump directory is untouched. Prune also does nothing in a directory without `IMAGES/`.
- **[An old configuration makes the app write into SatDump's archive]** → D3, checked before any write.
- **[The new version starts before the files are in place, or with derivatives but no database]** → It would start a backfill, and in the second case delete the derivatives as orphans. The whole volume is copied while the stack is down, and the old volume is kept until the new deployment is confirmed.
- **[`git clean -fdx` in the project directory deletes the permanent data]** → `./data` is ignored by git, and `-x` removes ignored files. The README and `AGENTS.md` warn against it; `git clean -fd`, without `-x`, leaves the directory alone.
- **[The data directory is on a network filesystem]** → SQLite's WAL mode needs a local one. The README and `.env.example` say so.
- **[The host data directory is inside the SatDump output on the host]** → The containers can't see this, because the two mounts look unrelated. The README and `.env.example` say to keep them apart. Prune only visits `IMAGES/`, `L2/` and `EMWIN/`, so it would not delete app data placed elsewhere in the SatDump output.
- **[Compose commands fail in the project directory until `SATDS_DATA_PATH` is set]** → The deployment steps set it first. Running containers are not affected.

## Migration Plan

1. Create `data/` in the project directory, owned by `APP_UID`, and set `SATDS_DATA_PATH=./data` in `.env`.
2. `docker compose build`, then `docker compose down`.
3. Copy the volume's content as the app user, keeping file times:

   ```sh
   docker run --rm --entrypoint cp \
     -v sat-datasite_satds-cache:/from:ro -v "$PWD/data":/to \
     sat-datasite:latest -a /from/. /to/
   ```

4. `docker compose up -d`. The first pass reports only files that arrived during the move as new.
5. When the site is confirmed, remove the old volume: `docker volume rm sat-datasite_satds-cache`.
