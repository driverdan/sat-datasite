# Tasks

Don't build or start anything with Compose from this directory until 4.1 is done: until then `docker-compose.yml` still uses the old names.

Groups 1 and 2 must stay in this order, and group 1 must be finished before group 2 starts (design D2): `data_dir` changes meaning between them.

## 1. Give SatDump's directory its own name

- [ ] 1.1 In `src/`, rename `data_dir` to `satdump_dir` (`config.py`, `ingest.py`, `retention.py`, `web/app.py`) and the setting to `SATDS_SATDUMP_DIR`, default `/satdump`. Change comments, docstrings, log messages and errors that say "data directory", "data root" or "data mount" to "SatDump directory" or "SatDump mount". Verify that `grep -rniE "data_dir|data director|data root|data mount" src` finds nothing.
- [ ] 1.2 Do the same in `tests/`, including `make_settings`, environment variables, matched error texts and test names, put the fixture's SatDump tree in a directory that isn't called `data`, and rename `test_data_dir_untouched.py` to `test_satdump_dir_untouched.py`. Update the setting's row in the README table. Verify that `grep -rniE "data_dir|data director|data root|data mount" src tests` finds nothing and that `uv run pytest` passes.

## 2. Rename the cache directory to the data directory

- [ ] 2.1 Rename `cache_dir` to `data_dir` and the setting to `SATDS_DATA_DIR`, default `/data`, with `SATDS_DB_PATH` defaulting to `/data/index.sqlite3`, in `src/` and `tests/`. Reword comments and messages that call the index or derivatives a cache, and update the rows in the README table. Rename `test_urls_stable_after_rebuild` and `test_text_urls_stable_after_rebuild` in `test_web.py` for what they now show: a fresh installation gives the same URLs. Leave HTTP caching, `lru_cache` and the caches in `status.py` alone. Verify that `uv run pytest` passes, and that the remaining hits of `grep -rni cache src tests` are all real caches.
- [ ] 2.2 Review every use of `data_dir` and `satdump_dir` in `ingest.py`, `retention.py` and `web/app.py`: source reads and prune deletions use `satdump_dir`; derivative reads, writes and deletions use `data_dir`. Verify by listing them with `grep -n` and checking each one.

## 3. Keep the two directories apart

- [ ] 3.1 Add the check from design D3 to `validate_settings`, for both roles and as its first check. Verify with a test in `test_config.py` for each scenario of "SatDump directory and data directory are kept apart", for both roles, each also asserting that nothing was created. Cover a missing data directory and neighboring names (`satdump`, `satdump-data`).
- [ ] 3.2 Verify with a test that the `web` and `ingest` commands exit with status 2 and name both settings when `SATDS_DATA_DIR` points to a tree that holds `IMAGES/` and `SATDS_SATDUMP_DIR` is not set, and that the tree is unchanged.

## 4. Deployment files and user documentation

- [ ] 4.1 Update `docker-compose.yml`: mount `SATDUMP_OUTPUT` at `/satdump` and the required `SATDS_DATA_PATH` at `/data`, both with `create_host_path: false`; set the three path variables; remove the `satds-cache` volume. Add `SATDS_DATA_PATH=./data` to `.env.example`, with a note that it must be outside the SatDump output, on a local filesystem and writable by `APP_UID`. Verify with `docker compose --env-file <scratch file> config`: it fails naming the variable when `SATDS_DATA_PATH` is unset, and otherwise shows both mounts and no volumes.
- [ ] 4.2 Update the `Dockerfile` to create `/satdump` and `/data`, with `/data` owned by the app user, and change the `cache` entries in `.gitignore` (`/data/`) and `.dockerignore` (`data`). Verify that `git check-ignore data/index.sqlite3` matches, and with an image built under a scratch tag that the app user can write to `/data`, then remove that image.
- [ ] 4.3 Update the README: creating the data directory in the deployment steps (writable by `APP_UID`, outside the SatDump output, on a local filesystem), container paths, "cache" wording, and the sentence that URLs "stay valid after the index is rebuilt". Replace "Reset" with a section saying that the data directory is permanent, what it holds, what deletes from it, and that `git clean -fdx` would delete `./data`. Verify that `uv run pytest tests/test_readme.py` passes and that `grep -niE "cache|rebuil|down -v" README.md` shows only HTTP caching and true statements.
- [ ] 4.4 Update `AGENTS.md`: the layout table, the "never create, modify or move" rule (now about the SatDump directory), a new invariant that the data directory is permanent (never run `git clean -x` in a checkout that holds `./data`), the note on recoloring derived products (delete only the `derived` products' derivatives and set their rows to `pending`, never the whole directory), the renamed test file and the live-system cautions. Verify that `grep -niE "cache|data director|data root" AGENTS.md` shows only uses that are right under the new meaning.
- [ ] 4.5 Reword the Purpose of `openspec/specs/app-configuration/spec.md`, which a delta can't change: the data directory is a required host directory, not "cache on a persistent volume". Verify with `openspec validate app-configuration --type spec --strict`, comparing its warnings with those from before the edit.

## 5. Integration checks

- [ ] 5.1 Run `uv run pytest`, `uv run pre-commit run --all-files` and `openspec validate make-app-data-permanent --strict`. Verify that all pass.

## 6. Move the current deployment

- [ ] 6.1 Set `SATDS_DATA_PATH=./data` in `.env` while `data/` doesn't exist yet. Note the number of ready rows in `products` and `emwin_images`, run `docker compose build` and `docker compose down`, then `docker compose up -d`. Verify that Compose refuses to start and does not create the directory, then run `docker compose down` again.
- [ ] 6.2 Create `data/` and copy the old volume's content into it with the command in the design's migration plan. Verify, before starting anything, that `index.sqlite3` is there and that the number of files matches the volume's.
- [ ] 6.3 Run `docker compose up -d`. Verify that both services become healthy, that the first pass reports only files that arrived during the move as new and no mass removal, that the ready counts are not far from those noted, and that the overview, an older image, an original and `/dcs/` load.

## Workflow follow-up

- Right after archiving, correct these scenario titles in `openspec/specs/` (titles only; design D6), then run `openspec validate --specs --strict`:
  - `app-configuration`: "Missing data directory", "Data directory without IMAGES", "Retention on a read-only data directory" and "Web with retention on a read-only data directory" say "SatDump directory" instead.
  - `dcs-gauges`: "Data directory untouched" and "Symlink escaping the data directory", likewise.
  - `emwin-images` and `emwin-text`: "Symlink escaping the data directory", likewise.
  - `imagery-viewer`: "Path escapes the data directory", likewise.
  - `retention`: "Link that points outside the data directory", likewise; "No empty cache directories left behind" becomes "No empty derivatives directories left behind".
- Once the user confirms the site, finish the move by removing the old volume: `docker volume rm sat-datasite_satds-cache`.
