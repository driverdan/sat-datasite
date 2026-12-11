# Tasks

## 1. Naming: EMWIN and LRIT formats and the product table

- [x] 1.1 In `naming.py`, add `EMWIN_FILE_RE`/`parse_emwin_file` and `LRIT_FILE_RE`/`parse_lrit_file`. Each returns the source, raw product ID, ISO issued time from the KWIN or LRIT timestamp, and seq (`''` for LRIT), or `None`. Add the image ID helpers `emwin_image_id` and `parse_emwin_image_id` (design D2). Verify with new `tests/test_naming.py` cases:
  - Time comes from KWIN, not `DDHHMM`: `GMS008JA` `010700` vs `20261201190033` gives 19:00:33.
  - The `002138`/`002141` pair parses to distinct seqs.
  - `.txt`, `abc.lrit.gif`, `20261120120000-_x.lrit.gif` (name must start alphanumeric) and a lowercase-extension mismatch are rejected.
  - Image IDs round-trip with and without a seq.
  - `20261340T000000Z` and `x-123` are rejected.
- [x] 1.2 Add `EMWIN_SUBJECTS`, the `EMWIN_PRODUCTS` table from design D2 (all 40 EMWIN IDs and 19 LRIT names, with `IMGFNT00/06/12/18` → `imgfnt`), and `emwin_product(product_id)` with the fallbacks: EMWIN gets the lowercased ID; LRIT gets `lrit-` + slug of the full name, suffix kept. Both fallbacks go in subject Other. Verify with tests:
  - Every subject in the table is in `EMWIN_SUBJECTS`.
  - No EMWIN key contains a hyphen, and every LRIT key starts with `lrit-`.
  - Keys are unique per product, except the deliberate `imgfnt` group, and no two LRIT names in the table share a key.
  - The unknown `ABCDEFUS` maps to `abcdefus` / Other.
  - Unknown `foo_latest` and `foo_latestBW` map to two different keys.
- [x] 1.3 Check the display names marked † in design D2 (`G02HURUS`, `MOD91EUS`, `MOD93SUS`, `MOD96FBW`) against the legends of a full-resolution sample of each from `~/live_output/EMWIN/`, read-only, and correct the table. Verify by listing each checked ID with the legend text it was matched to in the task notes.
  - Notes (2026-12-11, 4 samples each of the MOD products):
    - `G02HURUS`: footer "NOAA/NESDIS/STAR - GOES-19 - Band 13", tropical Atlantic and Caribbean. Kept as "GOES-East tropical Atlantic IR".
    - `MOD91EUS`: "6-hour QPF", filled, valid for the 6 h right after issue (issued 0535Z → valid 06–12Z; 1723Z → 18–00Z). Renamed "WPC 6-hour QPF, first period".
    - `MOD93SUS`: "6-Hour QPF", contoured, valid 6–19 h after issue. Kept as "WPC 6-hour QPF, later period".
    - `MOD96FBW`: "WPC Fronts/NDFD Weather Type", valid about 1–1.5 days after issue. Renamed "WPC fronts and weather type forecast".

## 2. Schema and walk

- [x] 2.1 Append migration 2 to `db.MIGRATIONS`, creating `emwin_images` and its three indexes exactly as in design D1, with no `subject` or `display_name` columns. Don't touch migration 1. Verify with a `test_db.py` case:
  - Migrating a database that only has migration 1 applied, and that holds a product row, ends at version 2 with the row intact and `emwin_images` present.
  - Two concurrent `migrate()` calls still apply it once.
- [x] 2.2 Extend `build_tree()` in `tests/conftest.py` with exactly the files in design D8's table, including the escaping symlink #8 and the ignored files. Cut the truncated GIF at half its length, because a GIF missing only its trailer still loads. Put the D8 expected counts (10 indexed, 9 ready, 1 error; 6 visible products in 5 subjects) in the docstring. Update the AGENTS.md fixture paragraph to match. Verify that the existing suite still passes with its unchanged imagery counts (13 files, 12 ready, 1 error).
- [x] 2.3 Extend `ingest.walk()` (design D3):
  - Parse top-level `IMAGES/` files with `parse_lrit_file`.
  - Add `_walk_emwin` over `EMWIN/*/`, regex before `stat`.
  - Fill `emwin_files` and `listed_emwin_dirs`.
  - Treat a missing `EMWIN/` as a silent skip.

  Verify with ingest tests:
  - The fixture yields the 10 D8 files, including both collision files, the symlink and the LRIT chart.
  - `Text/`, the non-matching file and `abc.lrit.gif` are absent.
  - A tree without `EMWIN/` walks with no warning logged.
  - `result.files` (imagery) is unchanged.

## 3. Ingest lifecycle across both tables

- [x] 3.1 Add `table` to `derivatives.Job` (default `"products"`). Make the per-job methods use an allowlisted table name: `fill` (the `processing` update), `_record_success`, `_record_failure`, `_record_worker_death`, `_reset_pending`, and `_set_error(table, …)`. Make busy exclusion use `(table, id)` (design D4). Add the separate `emwin_*` counters to `PassStats`. Don't add EMWIN rows yet. Verify:
  - The whole existing suite passes unchanged, including the pool crash, death-cap and recovery tests in `test_ingest_robust.py`.
  - A new test runs a hand-built `Job(table="emwin_images", product_id=N)` through `fill` → success and failure, and the `products` row with the same id keeps its status.
- [x] 3.2 Make `update_index` insert and update `emwin_images` rows (design D5):
  - New rows go in with `ON CONFLICT DO NOTHING`, and `emwin_new` counts by `rowcount`. A constraint-skipped file gets one warning per process.
  - A changed size or mtime resets the row to pending and deletes the old derivatives.

  Make `due_jobs` merge both tables newest first, with EMWIN `out_dir` = `derivatives/emwin/<key>/<image-id>/`. Make `recover` reset and collect relpaths across both tables. Add the startup key refresh (`UPDATE OR IGNORE`, one warning for blocked rows). Add the `emwin_*` counters and `emwin_ready=N/M` to the pass log. Verify with ingest tests using `InlineExecutor`:
  - After `run_once`, the 9 D8 images are `ready` and the truncated GIF is `error`. Imagery still has 12 ready and 1 error.
  - A second pass reports `emwin_new == 0`.
  - Two LRIT files forced onto one key and timestamp (via a monkeypatched catalog) produce one row and one warning, and the imagery update in the same pass still commits.
  - Changing a key in the catalog and restarting `Ingestor` re-keys the rows without resetting status. A re-key that would collide leaves the rows unchanged and logs a warning.
  - Interleaving: with limit 1, the newer of an imagery and an EMWIN job is chosen.
  - `recover` keeps EMWIN derivatives, deletes an orphan under `derivatives/emwin/`, and resets `processing` rows in both tables.
- [x] 3.3 Add EMWIN removal with the per-directory listing check, the "missing or unreadable; keeping" warning, and the per-directory fraction check (design D5). Verify with tests, simulating unreadable directories by monkeypatching `ingest._scandir` rather than with `chmod`, which does nothing under root:
  - Deleting one `RADALLAK` file removes that row and its derivatives, with `emwin_removed == 1`.
  - A failed listing of `EMWIN/GOES/` keeps its rows and logs a warning naming `EMWIN/GOES`. So does deleting the folder. Deleting a folder that has no indexed rows logs nothing.
  - Emptying `IMAGES/` keeps the LRIT row: this extends `test_empty_images_dir_removes_nothing` to count `emwin_images` too.
  - Deleting most of `EMWIN/NWS/` with fraction 0.5 skips that folder's removals (`emwin_removal_skipped`), logs `delete guard`, and still removes a deleted file in `EMWIN/GOES/`.
  - Deleting all EMWIN files doesn't change the imagery `removed`/`removal_skipped` counters, and vice versa.
- [x] 3.4 In `make_derivatives`, write the display derivative losslessly when the source mode is `P`; thumbnails stay q80 (design D4). Add derivative tests:
  - A palette GIF with a transparency index, and an RGBA PNG, produce RGBA WebPs whose transparent pixels stay transparent. An RGB JPG produces RGB.
  - A P-mode source smaller than the display size decodes from its display WebP to exactly the source pixels after RGB(A) conversion.
  - An existing `L`/RGB/RGBA imagery source is still written lossy (byte size differs from a lossless encode). Update AGENTS.md:
  - "SatDump data facts" gets the EMWIN facts: flat folders, KWIN time vs `DDHHMM`, seq collisions and wrap, the `Text/` exclusion, LRIT charts in `IMAGES/`, and the truncated files seen.
  - The `naming.py` row in Layout mentions the EMWIN/LRIT table.
  - The delete-guard invariant mentions EMWIN directories.

  Verify with the test, and by reading the AGENTS.md diff.

## 4. Web: EMWIN section

- [x] 4.1 Add the `db.py` read queries from design D6: `emwin_product_index`, `get_emwin_image`, `list_emwin_images` (date filter, paging) and `emwin_neighbor` (row-value comparison), all ready-only. Also add `emwin_last_received` (source `emwin` only, any status). Verify with `test_db.py` cases:
  - The collision pair is ordered by seq.
  - `emwin_neighbor` from `002138` returns `002141` as newer.
  - `IMGFNT00` and `IMGFNT06` images are both in the `imgfnt` history.
  - Pending and error rows are never returned by the ready-only queries.
  - `emwin_last_received` counts a pending row's mtime, and LRIT rows don't affect it.
- [x] 4.2 Add EMWIN URL builders to `web/urls.py` (with the original URL carrying the source extension). Factor the version-check, containment and cache-header logic out of the imagery `/img/` handler. Add `GET /img/emwin/{key}/{id}/{file}`, registered before the generic routes. Verify with `test_web.py` cases:
  - The GIF original is byte-identical with `image/gif`, and the JPG is `image/jpeg`.
  - Derivative cache headers are `immutable`.
  - An outdated version gets a 302 to the current one.
  - A wrong original extension, malformed ID or unknown key gets a 404.
  - A fixture EMWIN symlink escaping the data root gets a 404.
  - Every existing imagery image test still passes.
- [x] 4.3 Add the `/emwin/`, `/emwin/{key}/` and `/emwin/{key}/{id}/` pages with three templates, with subject and display name looked up through `naming.emwin_product` (design D6). Add the header nav in `base.html` and neutralize the GOES-only title and tagline. Verify with `test_web.py` cases:
  - The catalog shows the 6 visible D8 products under Radar, Satellite, Surface analysis, Marine and Other, in that order, with no `radrefus`. The empty-index catalog returns 200 with the "no EMWIN images" text.
  - A monkeypatched catalog display name shows on the page without reingesting.
  - History filters by date and 404s for an unknown key.
  - The image page shows "Issued", and its older/newer links step through the collision pair.
  - `/emwin/radallak/` is served by the EMWIN handler, not the sector handler.
  - Every page has links to `/` and `/emwin/`.
- [x] 4.4 Add `GET /api/emwin/products` and `GET /api/emwin/products/{key}` (design D6). Add the new routes to the README routes table (with a sentence on EMWIN image IDs) and to `ROUTE_EXAMPLES` in `tests/test_readme.py`. Extend that test's `GET /img/` branch so a documented `/img/emwin/…` route is actually requested: take the URLs from `/api/emwin/products` and accept a `.gif`/`.jpg` original. Verify with a `test_web.py` shape test (key, display name, subject, history URL, newest image's ID, time and URLs; paging with `has_more`) and with `uv run pytest tests/test_readme.py`.

## 5. EMWIN freshness

- [x] 5.1 Add `stale_minutes_emwin: float = 45` to `Settings`, plus its row in the README settings table. Verify with `uv run pytest tests/test_readme.py tests/test_config.py`.
- [x] 5.2 Add the EMWIN feed to `FreshnessCache` (design D7), render it in `_status.html` linking to `/emwin/`, and add the top-level `emwin` object (or `null`) to `/api/status`. Verify with `test_status.py` cases using an injected clock:
  - A just-indexed, still-pending EMWIN file counts as received.
  - EMWIN goes stale after 45 min while GOES-19 Full Disk stays fresh.
  - With no EMWIN rows, the panel has no EMWIN entry and the API has `"emwin": null`.
  - An LRIT-only index also gives `null`.
  - The `feeds` items keep their existing keys.

## 6. Integration check

- [x] 6.1 Run `uv run pytest` and confirm the whole suite passes. Then, against a copied subset of real data under a scratch directory (a few hundred files from each `EMWIN/` folder plus some `IMAGES/*.lrit.gif`; never the live tree's cache), run `uv run sat-datasite ingest --once` with `SATDS_*` paths pointing at the copy. Confirm:
  - Before ingesting, a standalone Pillow `open` + `load()` over the copy found the expected failures. As of 2026-12-11 the live tree has 4 truncated EMWIN files and 48 broken LRIT GIFs (design Context), so include at least one of each in the copy.
  - Every copied image file is indexed (the count equals the number of copied image files).
  - The `error` rows are exactly the files the Pillow pre-check flagged.
  - No product lands in Other.
  - The derivative total per source is reported, including lossless displays for P-mode sources, to check the D4 size risk.

  Then start `uv run sat-datasite web` on a spare port, under `timeout`, and screenshot `/emwin/`, one radar history and one collision-pair image page with headless Firefox (throwaway profile). Stop the server you started. Verify by attaching the ingest summary line and the screenshots to the task notes.
  - **Result (2026-12-11):** the live pre-check found 4 truncated EMWIN files and 48 bad LRIT GIFs (47 "broken data stream", 1 truncated). The copy held 1,262 files (about 300 from each `EMWIN/` folder, 60 LRIT charts including 3 bad ones, all 4 bad EMWIN files, and 2 collision pairs). Ingest at 2 workers took 55 s: `emwin new=1262 … emwin_ready=1255/1262 emwin_error=7`. The 7 error rows equal the pre-check list; 56 keys, none in Other.
  - Derivatives were 65% of source size (thumbs 34.7 MB + displays 157.4 MB for 294.6 MB): GOES RGB 37%, Himawari P 81%, Meteosat 118%, NWS P 122%, NWS RGB 32%, LRIT P 115%. Extrapolated to the live 4.4 GB, that's about 2.3 GB. Recorded under Retention in `TODO.md`.
  - Screenshots: `/tmp/claude-1000/-home-dan-Projects-sat-datasite/8c2a6b04-aa94-4183-9f9c-0245c3be10de/scratchpad/integ/shots/` (catalog, radar history, collision-pair image). They showed 600×550 radar being stretched to the page width, so EMWIN image pages now show the display image at natural size (`.viewer.natural`).
- [x] 6.2 Update `TODO.md`: tick **EMWIN images**, noting it was done in `add-emwin-images` with LRIT charts included. Add the open follow-ups: cross-source dedupe (`CSA001US`/`CAR_latest`), a product switcher and animation for radar, and EMWIN's share of disk growth under Retention. Verify by reading the diff.

## Workflow follow-up

- After deploying, watch `docker compose logs -f ingest` until `emwin_ready` reaches its total, and check `viterbi_ber` on `:8080/api` once during the backfill.
- Archive the change with `openspec archive add-emwin-images` once it is merged and deployed.
