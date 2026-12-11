# Design

## Context

See `proposal.md` for the motivation and `specs/` for the required behavior. These facts about the current code and data shape the approach.

**Index model.** The index is `scans` (one row per scan directory, `dir_relpath UNIQUE`) → `products` (`scan_id NOT NULL`). Satellite, sector and start time live on the scan. Every read query, the freshness cache and the overview iterate satellite/sector pairs taken from `scans`.

**The ingest lifecycle is written against `products`.** That covers `update_index`, `due_jobs`, `fill` (which marks rows `processing`), `_record_success`, `_record_failure`, `_set_error(product_id, …)`, `_record_worker_death`, `_reset_pending`, `recover` and the pass-log counts. `PassStats` has one set of counters (`new`, `changed`, `removed`, `removal_skipped`), and existing tests assert their exact values.
- `derivatives.Job` carries a `product_id` and an `out_dir`. Workers never touch the database.
- `Ingestor.in_flight` excludes busy work by `product_id`.

**Walk.** `walk()` lists `IMAGES/` and `L2/` down to the scan directories. It already reads the top level of `IMAGES/`, which includes the loose `*.lrit.gif` files, and throws those entries away.

**Routes.** Pages are `/{sat}/{sector}/…` and images are `/img/{sat}/{sector}/{key}/{ts}/{file}`. FastAPI matches routes in the order they are registered. Satellite directories must match `^GOES-\d+$`, so no satellite slug can be `emwin`.

**Real data,** surveyed on 2026-12-11:
- **EMWIN folders.** `EMWIN/{GOES,Himawari,Meteosat,NWS}/` are flat and hold about 30.2k images. Himawari and Meteosat hold only about 300 each. `EMWIN/Text/` holds 51k bulletins.
  - Every image name matches `Z_<TTAAii><CCCC><DDHHMM>_C_KWIN_<14 digits>_<6 digits>-<1 digit>-<[A-Z0-9]+>.<GIF|JPG|PNG>`.
  - There are 40 product IDs.
- **Timestamps and sequence numbers.**
  - `DDHHMM` repeats every 12 hours.
  - 611 pairs share a product and KWIN time. They differ only in the sequence number, which is under 100 apart within each pair and wraps at 10⁶ across days.
- **Image formats.**
  - Modes are P (GIF), RGB (JPG) and RGBA or RGB (PNG). All files are single-frame. No sampled GIF has a transparency index.
  - EMWIN images are at most 2,200×1,700; most are about 600×550. LRIT charts reach 2,448×1,584.
  - Most are palette radar mosaics or black-and-white line charts, where lossy WebP visibly softens text and lines.
- **Decode failures.** As of 2026-12-11, 4 EMWIN files are truncated and 48 of 2,242 LRIT GIFs (2.1%) fail with "broken data stream", most likely from reception gaps. These become `error` rows and are never shown.
- **LRIT charts.** `IMAGES/<14 digits>-<name>.lrit.gif` covers about 2.2k files and 19 names. All names end in `_latest` or `_latestBW`, and none collide.
- **Arrival.** Files arrive whole, 0–25 minutes after the KWIN time.

## Goals / Non-Goals

**Goals:**
- Leave the imagery index, its queries and its URLs untouched. EMWIN rows must never show up in sector lists, the overview or the per-sector freshness.
- Reuse the worker pipeline (decode, resize, atomic WebP) and the job lifecycle (settle, retry with backoff, worker-death cap, recovery) rather than copying them.
- Keep all knowledge of EMWIN and LRIT filename formats and product IDs in `naming.py`.

**Non-Goals:**
- Product switching on the image page (imagery's nearest-time switcher), and animation.
- Reading the valid time printed inside images, or any WMO header field beyond what identity needs.
- Deduplicating across sources (`CSA001US` and `CAR_latest`).
- Configurable subjects or display names. The table is code.

## Decisions

### D1. A separate `emwin_images` table, added by migration 2

```
emwin_images (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  source TEXT NOT NULL,            -- 'emwin' | 'lrit'
  product_id TEXT NOT NULL,        -- raw: 'RADALLAK', 'pac24_latestBW'
  key TEXT NOT NULL,               -- URL key: 'radallak', 'imgfnt', 'lrit-pac24'
  issued_time TEXT NOT NULL,       -- ISO UTC from the KWIN / LRIT timestamp
  seq TEXT NOT NULL DEFAULT '',    -- 6 digits for EMWIN, '' for LRIT
  dir_relpath TEXT NOT NULL,       -- 'EMWIN/NWS' or 'IMAGES': the delete-guard unit
  src_relpath TEXT NOT NULL UNIQUE,
  src_size, src_mtime_ns, width, height,
  status, attempts, worker_deaths, next_attempt_at, last_error,
  thumb_relpath, display_relpath,  -- same types and defaults as products
  UNIQUE (key, issued_time, seq)
)
indexes: (key, status, issued_time, seq); (status, next_attempt_at); (source, src_mtime_ns)
```

The lifecycle columns copy `products` exactly, so lifecycle SQL can be shared by naming the table (D4).

Subject and display name are **not stored**. Pages look them up from `naming` by `product_id` at render time (D5), so editing the catalog can never conflict with stored rows. Only `key` is stored, because queries and URLs need it.

`seq` is text so that its zero padding survives the trip into URLs. Ordering by `(issued_time, seq)` as text is correct because both values are fixed-width.

*Alternatives:*
- **Synthetic scans in `scans`/`products`, for example satellite `EMWIN` with the folder as sector.** That means a migration anyway: there is one directory for thousands of files, and `dir_relpath UNIQUE` holds a scan per directory. Every existing query, the overview and freshness would also need an "exclude EMWIN" filter. That's exactly the model distortion that option B rejected.
- **A nullable `products.scan_id` plus a `source` column.** SQLite can't relax `NOT NULL` without rebuilding the 28k-row `products` table under concurrent migration. Every imagery query would also gain a join condition.

### D2. Naming: parsers, the product table and the image ID format (`naming.py`)

- `EMWIN_FILE_RE` (the pattern above) and `parse_emwin_file(name)` give the source, product ID, issued time and seq.
- `LRIT_FILE_RE = ^(\d{14})-([A-Za-z0-9][A-Za-z0-9_]*)\.lrit\.gif$` and `parse_lrit_file(name)`. The name must start with a letter or digit, so its slug is never empty.
- `EMWIN_PRODUCTS: dict[str, tuple[key, subject, display_name]]` is keyed by the raw ID. LRIT names are looked up in the same table.
  - An unknown EMWIN ID gets key `id.lower()`, subject Other, and the raw ID as its name.
  - An unknown LRIT name gets key `lrit-` + slug(full name), subject Other, and the raw name. The suffix is **not** stripped, so `foo_latest` and `foo_latestBW` stay two products.
- `emwin_product(product_id) -> (key, subject, display_name)` applies the table or the fallback. Both ingest (for the key) and the web pages (for subject and name) use it.
- `EMWIN_SUBJECTS`: Radar, Satellite, Surface analysis, Marine, Hazards & outlooks, Precipitation forecasts, Other. Its order is the display order.
- Image IDs:
  - `emwin_image_id(issued_iso, seq)` gives `20261120T211529Z-002141`, or `20261114T230000Z` when `seq == ''`.
  - `parse_emwin_image_id` accepts `^(\d{8}T\d{6}Z)(?:-(\d{6}))?$` and validates the date.

**Keys can't collide across sources.** EMWIN keys come from `[A-Z0-9]` IDs, so they have no hyphen. Every LRIT key starts with `lrit-`. The one hand-assigned key, `imgfnt`, also has no hyphen and isn't an 8-character ID. Naming tests assert all of this over the table, and also that no two LRIT names in the table share a key. An unknown LRIT name could still slug to a key the table uses (for example a bare `pac24`). D5's conflict handling makes that a skipped file with a warning, not a failed pass.

**Initial table.** Display names are read from the image legends. Four names that weren't readable at thumbnail size were checked against full-resolution legends in task 1.3.

| Subject | ID → key: display name |
|---|---|
| Radar | `RADREFUS` CONUS radar · `RADALLAK` Alaska radar · `RADALLHI` Hawaii radar · `RADALLPR` Puerto Rico radar · `RADALLGU` Guam radar · `RADNTHES` Northeast radar · `RADSTHES` Southeast radar · `RADGRTLK` Great Lakes radar · `RADUMSVY` Upper Mississippi Valley radar · `RADSMSVY` Southern Mississippi Valley radar · `RADSTHPL` Southern Plains radar · `RADRCKNT` Northern Rockies radar · `RADRCKST` Southern Rockies radar · `RADPACNW` Pacific Northwest radar · `RADPACSW` Pacific Southwest radar |
| Satellite | `G10FDIUS` GOES-West full disk IR · `G10CIRUS` GOES-West western US IR · `G16CIRUS` GOES-East CONUS IR · `G02HURUS` GOES-East tropical Atlantic IR · `IMGSJUPR` Puerto Rico IR · `GMS008JA` Himawari full disk IR · `INDCIRUS` Meteosat Indian Ocean IR |
| Surface analysis | `IMGFNT00/06/12/18` → `imgfnt` WPC North America surface analysis · `CSA001US` NHC Caribbean surface analysis · `NPSA01US` OPC Pacific surface analysis · `USA_latest` → `lrit-usa` Unified surface analysis · `CAR_latest` Caribbean · `EPAC_latest` Eastern Pacific · `GULF_latest` Gulf · `WATL_latest` Southwest North Atlantic surface analysis |
| Marine | `atl48_latestBW` / `atl72_latestBW` Atlantic 48/72 h wind and wave forecast · `atl48per_latest` / `atl72per_latestBW` Atlantic 48/72 h wave period and direction · `atlsea_latestBW` Atlantic sea state analysis · `atlsfc24/48/72_latestBW` Atlantic 24/48/72 h surface forecast · `pac24/48_latestBW` Eastern Pacific 24/48 h wind and wave forecast · `pac48per_latestBW` Eastern Pacific 48 h wave period and direction · `pacsfc24/48/72_latestBW` Eastern Pacific 24/48/72 h surface forecast · `NPIC01US` Alaska sea ice concentration |
| Hazards & outlooks | `IMGWWAUS` Watches, warnings and advisories · `MODDY1US` / `MODDY2US` SPC day 1/2 convective outlook · `MOD94SUS` WPC day 1 excessive rainfall outlook · `USHZTHRT` WPC 3–7 day hazards outlook · `GPHJ88US` Significant river flood outlook |
| Precipitation forecasts | `MODQP1US` / `MODQP2US` WPC day 1/2 QPF · `MOD91EUS` WPC 6-hour QPF, first period · `MOD93SUS` WPC 6-hour QPF, later period · `MOD96FBW` WPC fronts and weather type forecast |

Keys for LRIT names *in the table* are hand-assigned short forms without the `_latest`/`_latestBW` suffix (`lrit-atl48`, `lrit-atl48per`, `lrit-pacsfc24`, and so on). Within a subject, the catalog orders products by display name.

**Merging `IMGFNT`.** This is the one place several IDs share a key. `(key, issued_time, seq)` stays unique because sequence numbers are per broadcast. Merging was the recommendation from exploration, and it is a single table edit to undo.

### D3. Walk: two more sources in the same pass

`WalkResult` gains:
- `emwin_files: dict[relpath, EmwinFile]`, where `EmwinFile` holds the relpath, size, mtime_ns, dir_relpath and the parsed name.
- `listed_emwin_dirs: set[str]`.

It gets filled in two places:
- **LRIT.** In `_walk_root` for `IMAGES`, top-level *file* entries are run through `parse_lrit_file`. They're already listed, so this adds no I/O. `"IMAGES"` joins `listed_emwin_dirs` when the root listing succeeds. An empty `IMAGES/` therefore counts as listed, so D5's per-directory fraction is what protects LRIT rows from an empty mount.
- **EMWIN.** `_walk_emwin(data_dir / "EMWIN")` lists each subdirectory, without following symlinks, the same way imagery does. A successful listing adds `"EMWIN/<name>"`. A missing `EMWIN/` is skipped silently.
  - Names are matched against the regex before any `stat`, so `Text/`'s 50k entries cost one `scandir` and no stats.
  - Files must be regular files after following symlinks. Containment is checked when serving, as it is for imagery.

There's no folder allowlist, so a new EMWIN image folder is picked up automatically.

### D4. One job lifecycle, parameterized by table

`Job` gains `table: str = "products"`. The lifecycle methods take the table name from a fixed allowlist (`products`, `emwin_images`) and put it into otherwise identical SQL. The allowlist guarantees no user text ever reaches the SQL. In detail:
- **Per-job methods** use `job.table`: `fill` (the `processing` update), `_record_success`, `_record_failure`, `_record_worker_death` and `_reset_pending`. `_set_error` takes the table as a parameter. Missing one of these would let an EMWIN job change the imagery row with the same id.
- **Busy exclusion** is per table. IDs overlap between tables, so `in_flight` exclusion uses the `(table, id)` pair.
- **`due_jobs`** fetches up to `limit` due rows from each table, merges them newest first (`start_time` and `issued_time` respectively), and takes `limit`. EMWIN therefore interleaves with imagery during a backfill instead of waiting behind it.
- **`out_dir`** for EMWIN is `<cache>/derivatives/emwin/<key>/<image-id>/`. No satellite slug can be `emwin`, so this can't collide.
- **`recover`** resets `processing` rows in both tables. It builds its known-file set from both tables' relpaths before deleting orphans.
- **`PassStats`** gets separate `emwin_new`, `emwin_changed`, `emwin_removed` and `emwin_removal_skipped` counters, so the existing imagery counters and their tests are unaffected. The pass log adds these and `emwin_ready=N/M`, so backfill progress stays visible.

`derivatives.make_derivatives` changes in one way: when the source mode is `P`, the **display** derivative is written as lossless WebP. Thumbnails stay lossy at quality 80. A 600×550 palette radar or line chart compresses well losslessly, and lossy encoding visibly softens its text and lines. No imagery or L2 source is palette mode (they're `L`, RGB or RGBA), so imagery output doesn't change. `_target_mode` already handles P-with-transparency and RGBA, and none of these images needs a LUT.

*Alternative:* a second `Ingestor`-like class for EMWIN. That doubles the retry, backoff and death-cap code, which has the subtlest tests in the repo, and it would compete with the imagery ingestor for the same pool.

### D5. `update_index` for EMWIN: insert, change, guarded removal; key refresh at startup

This runs in the same `BEGIN IMMEDIATE` transaction as the imagery update, so nothing in it may raise on a data conflict:
- **New files** are inserted with `INSERT … ON CONFLICT DO NOTHING`. `emwin_new` counts only rows actually inserted (`rowcount`). A file skipped by the `UNIQUE(key, issued_time, seq)` constraint is logged as a warning once per process, not on every pass.
- **A changed size or mtime** resets the row to pending and deletes its derivatives, exactly as for products.
- **Removal is guarded per directory** (`dir_relpath`: each `EMWIN/<folder>`, and `IMAGES` for LRIT):
  - A directory with indexed rows that isn't in `listed_emwin_dirs` keeps all its rows. The pass logs `<dir> is missing or unreadable; keeping its indexed EMWIN images`. That covers a missing `EMWIN/` with rows still indexed. With no rows, nothing is logged.
  - If a listed directory's removable rows exceed `delete_guard_fraction ×` its indexed rows, that directory's removals are skipped with a `delete guard` warning, and the count goes into `emwin_removal_skipped`. Other directories proceed.
  - The imagery products check is unchanged and separate.

Checking per directory, not per table, matters because the units differ a lot in size. An emptied `IMAGES/` (about 2.2k LRIT rows, 7% of the table) or `EMWIN/Himawari/` (about 1%) would pass a table-wide 10% check. A per-directory check also stops a bulk EMWIN cleanup from being hidden inside the much larger imagery count, and vice versa. One trade-off: a deliberate cleanup that removes more than 10% of one folder at once needs the same one-run override as imagery (see the README's delete-guard section).

**Catalog changes.** Subject and display name aren't stored (D1), so a catalog edit changes them on the next page render. The key is stored. When `Ingestor` starts (next to `recover`), it refreshes keys. For each distinct `(source, product_id)` whose stored key differs from `emwin_product(product_id)`, it runs `UPDATE OR IGNORE emwin_images SET key = ? WHERE …`. Rows the constraint blocks keep their old key and are reported in one warning. Running once at startup is enough, because the table only changes when the code is deployed. Derivative relpaths are stored, so renamed keys orphan nothing. URLs of re-keyed images change, which is expected after a deliberate catalog edit.

*Alternative:* refreshing metadata on every pass inside the shared transaction. That costs a comparison over 32k rows on each pass, and an `IntegrityError` there would roll back the imagery update, on every pass.

### D6. Web: routes registered before the generic ones

New routes:
- `GET /emwin/`, `GET /emwin/{key}/`, `GET /emwin/{key}/{id}/`
- `GET /img/emwin/{key}/{id}/{file}`
- `GET /api/emwin/products`, `GET /api/emwin/products/{key}`

They are registered before `/{sat}/{sector}/…` and `/api/{sat}/{sector}/…`. Tests assert that `/emwin/` and `/emwin/radallak/` reach the EMWIN handlers.

Image files:
- `VARIANT_FILE_RE` is reused for derivatives.
- Originals use `^original\.(\d+)\.(gif|jpg|png)$`. The extension must equal the source's lowercased extension, or the request gets a 404. The media type comes from that extension.
- The version check, the `realpath` containment check and the cache headers are factored out of the imagery `/img/` handler and shared, so the path-safety logic exists once.

New `db.py` queries, all with `status = 'ready'` except `emwin_last_received`:
- `emwin_product_index()`: the newest image per key via `ROW_NUMBER() OVER (PARTITION BY key ORDER BY issued_time DESC, seq DESC)`.
- `get_emwin_image(key, issued, seq)`.
- `list_emwin_images(key, date, limit, offset)`.
- `emwin_neighbor(key, issued, seq, direction)`, using SQLite row-value comparison `(issued_time, seq) < (?, ?)`.
- `emwin_last_received()`: `MAX(src_mtime_ns) WHERE source = 'emwin'`, over rows of **any** status. That matches imagery's `last_received`: freshness means "a file arrived", not "a file is ready". A ready-only check would show EMWIN as stale during the backfill and lag by the settle time.

`urls.py` gains `emwin_catalog_url`, `emwin_product_url`, `emwin_image_page_url` and `emwin_image_url`/`emwin_image_urls`. The original URL carries the source extension.

Handlers attach subject and display name from `naming.emwin_product(product_id)` and group and sort the catalog in Python (D1). There are three new templates: `emwin_catalog.html`, `emwin_product.html` and `emwin_image.html`. The image page labels the time "Issued", because it's the KWIN time, not the valid time printed on the chart. `base.html` gets a header nav ("GOES imagery" `/`, "EMWIN" `/emwin/`), and the tagline and title default no longer say only "GOES".

### D7. EMWIN freshness

- **Setting.** `Settings.stale_minutes_emwin: float = 45`. Radar arrives every 15 minutes with 0–25 minutes of delivery lag, so 45 minutes means about two missed cycles.
- **Cache.** `FreshnessCache.emwin(conn, now)` returns a `Feed`-like record or `None`, cached with the same 30 s TTL.
- **Status panel.** `_status.html` renders it as one more `<li>` linking to `/emwin/`.
- **API.** `/api/status` gains a top-level `"emwin": {last_received, age_seconds, stale, stale_after_minutes}` or `null`. It's additive, and the `feeds` items keep their satellite/sector shape.

LRIT charts are excluded. They arrive irregularly with HRIT imagery, so imagery freshness already covers that link.

### D8. Test fixture

`build_tree()` adds the files below, all with `OLD_MTIME`. Images are small (64×64) and generated with Pillow in the stated mode.

| # | Path | Mode / content | Product → key, subject | Outcome |
|---|---|---|---|---|
| 1 | `EMWIN/NWS/Z_QABA00KWBC200915_C_KWIN_20261120211529_002138-3-RADALLAK.GIF` | P | `RADALLAK` → `radallak`, Radar | ready |
| 2 | `EMWIN/NWS/Z_QABA00KWBC200915_C_KWIN_20261120211529_002141-3-RADALLAK.GIF` | P, different pixels | same as #1 | ready; newer than #1 |
| 3 | `EMWIN/NWS/Z_QAFA00KWBC200915_C_KWIN_20261120211530_002150-3-RADALLHI.GIF` | P with a transparency index | `RADALLHI` → `radallhi`, Radar | ready |
| 4 | `EMWIN/NWS/Z_QATA00KWBC200930_C_KWIN_20261120213031_002200-3-RADREFUS.GIF` | truncated at half | `RADREFUS` → `radrefus`, Radar | error |
| 5 | `EMWIN/NWS/Z_QPTA98KWNH200000_C_KWIN_20261120001500_001000-4-IMGFNT00.GIF` | P | `IMGFNT00` → `imgfnt`, Surface analysis | ready |
| 6 | `EMWIN/NWS/Z_QPTC98KWNH200600_C_KWIN_20261120061500_001100-4-IMGFNT06.GIF` | P | `IMGFNT06` → `imgfnt`, Surface analysis | ready |
| 7 | `EMWIN/NWS/Z_QXXX00KWBC201200_C_KWIN_20261120120000_001200-4-ABCDEFUS.PNG` | RGBA | unknown → `abcdefus`, Other | ready |
| 8 | `EMWIN/NWS/Z_QABA00KWBC201000_C_KWIN_20261120220000_002300-3-RADALLAK.GIF` | symlink to `outside/secret.gif` | `radallak` | ready (indexed like imagery's escaping symlink; serving returns 404) |
| 9 | `EMWIN/GOES/Z_EIPZ00KWBC201200_C_KWIN_20261120120030_001250-4-G10FDIUS.JPG` | RGB | `G10FDIUS` → `g10fdius`, Satellite | ready |
| 10 | `IMAGES/20261120120000-pac24_latestBW.lrit.gif` | P | `pac24_latestBW` → `lrit-pac24`, Marine | ready |
| – | `EMWIN/NWS/notes.bin`, `EMWIN/Text/A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT`, `IMAGES/abc.lrit.gif` (kept) | – | – | ignored |

**Expected counts:** 10 indexed EMWIN images (9 `emwin`, 1 `lrit`), 9 ready and 1 error. That's 6 visible products in 5 subjects: Radar (`radallak`, `radallhi`), Satellite, Surface analysis, Marine and Other. `radrefus` has no visible image, so it doesn't appear. The imagery counts stay at 13 product files, 12 ready, 1 error. The docstring states both sets.

## Risks / Trade-offs

- **[Route shadowing]** If someone reorders the route registration, the `/{sat}/{sector}/` handlers would take `/emwin/…` and return 404s. → Tests hit each EMWIN route, and a comment marks the ordering requirement.
- **[Sequence wraps inside a collision pair]** The order of two images with the same timestamp would invert. → The chance is about 10⁻⁴ per pair (spread under 100 out of 10⁶), and the only effect is a swapped order for two adjacent images. Accepted.
- **[Table drift]** New NWS product IDs appear under Other with raw names until someone adds them to the table. → That's visible and harmless. The D5 metadata refresh means adding them later needs no reindex.
- **[Per-folder guard on small folders]** Himawari and Meteosat hold about 300 images each, so a retention job that deletes more than about 30 of them in one pass trips the guard. → Same override as imagery. Retention policy is still a TODO and can set the cadence so this doesn't happen.
- **[2% of LRIT charts never show]** 48 broken GIFs become permanent `error` rows. They're retried with backoff and capped at `SATDS_RETRY_MAX_SECONDS`, so they cost about one decode per hour each. → Accepted. Showing partial images (Pillow `LOAD_TRUNCATED_IMAGES`) would show corrupt charts as if they were real.
- **[Lossless display size]** Lossless WebP of a palette chart can be larger than q80. → It applies only to P-mode sources, which are small (600×550 to 2,448×1,584 line art). Check the total derivative size in task 6.1.
- **[Display names]** Names come from reading legends, so one could mislabel a chart. → The four unclear ones were checked at full resolution (task 1.3).
- **[Disk growth]** About 160 MB/day of EMWIN source (4.2 GB over 27 days) plus derivatives is added to the existing retention TODO. → It goes into that TODO item; this change does nothing new about it.
- **[Load on the live receiver]** The backfill adds about 32k decodes. → These are small images that run in minutes under the same 4-worker, low-I/O-weight limits as the imagery backfill. Watch `viterbi_ber` once during the first deploy.
- **[Shared lifecycle refactor]** Parameterizing the lifecycle SQL touches code that imagery depends on. → The existing ingest tests (crash, retry, death cap, recovery) must pass unchanged before any EMWIN-specific test is added (tasks 3.1–3.2).

## Migration Plan

1. Deploy: both processes run `migrate()`. Migration 2 creates `emwin_images` and its indexes under `BEGIN IMMEDIATE`, and existing data is untouched.
2. The next ingest pass indexes about 32k EMWIN and LRIT images, and the backfill finishes in minutes.
3. Rollback: older code ignores the extra table. Rebuilding without migration 2 needs a cache reset (`down -v`). Rolling back the code alone is safe, because the migration is purely additive.
