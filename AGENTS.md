# AGENTS.md

Notes for coding agents working in this repo. The README covers settings, routes, deployment and development setup. Read it first; this file doesn't repeat it.

## Commands

```sh
uv sync                                   # install deps (Python 3.12, uv-managed)
uv run pytest                             # full suite, about 4 s; no network, no Docker
uv run sat-datasite ingest --once         # one walk, then process until idle (needs SATDS_* paths)
uv run sat-datasite web                   # dev server on :8000
uv run ruff check --fix .                 # lint Python, applying safe fixes
uv run ruff format .                      # format Python
uv run pre-commit run --all-files         # every commit hook, on the whole repo
openspec validate <change> --strict       # validate planning artifacts
```

`uv run pytest` exits with code 5 when no tests are collected. That's pytest's "no tests" code, not a failure.

## Linting and commit hook

- **Run `uv run pre-commit run --all-files` before committing.** The commit hook runs ruff (lint, then format) on staged Python files, and a hook that changes a file fails the commit. Stage the changes and commit again.
- **The hook also runs in git worktrees,** which share the clone's hooks. It builds a missing `.venv` from `uv.lock` on first use.
- **A file with both staged and unstaged changes can't be auto-fixed.** The hook rolls its fix back and the commit fails. Stage the whole file, or run ruff on it yourself.
- **Use `uv run ruff`, not `uvx ruff`.** Only the first uses the version pinned in `uv.lock`.
- **Ruff settings are in `pyproject.toml`.** The formatter owns line length (100), and it skips Markdown.
- **A hook for another file type goes in `.pre-commit-config.yaml`.** Its header describes the two ways to add one. Keep `uv run pre-commit run --all-files` as the one whole-repo check.
- **Never amend, rebase or squash a commit listed in `.git-blame-ignore-revs`.** The file refers to it by hash.

## Layout

| Path | Role |
|---|---|
| `src/sat_datasite/naming.py` | **The only place that knows SatDump's path and filename formats.** Scan dir regex, band/composite patterns (`IMAGES/`), the L2 derived-product pattern and table (`L2/`), the root → parser map, ABI band table, LUT lookup, slug and key rules, timestamp conversions. Also the EMWIN and LRIT filename patterns, the EMWIN product/subject catalog (`EMWIN_PRODUCTS`, `emwin_product`) and EMWIN image IDs. For text bulletins: the `EMWIN/Text/` name pattern (`parse_emwin_text_file`), the type catalog (`EMWIN_TEXT_TYPES`), the national list, the name filter (`emwin_text_wanted`), the zone-line parser (`emwin_text_prefixes` for the region prefixes, `emwin_text_expires` for the end time; one scan serves both), headlines and the visibility rule (`emwin_text_visible`). For DCS gauge messages: the `DCS/` name rule (`is_dcs_file`) and the code table (`DCS_CODES`, `dcs_measure`), which gives a code's unit, its kind (level or counter) and a fallback name. |
| `src/sat_datasite/ingest.py` | Walk → diff → index update (with delete guard) → job queue → process pool → results. Also startup recovery and `ingest_health`. Two job tables share one lifecycle: `products` (imagery, L2) and `emwin_images` (EMWIN, LRIT charts); a `Job` names its `table`. Also the daily retention prune (`prune_if_due`), which applies what `retention.py` selects. Text bulletins (`emwin_text`) have no jobs: the main process reads them itself in `read_text`, at most `TEXT_MAX_READS_PER_STEP` a pass, and `refresh_text_visibility` recomputes `ready`/`hidden` from stored prefixes at each start. `read_text` takes unread bulletins first, then read ones whose `read_version` is below `TEXT_READ_VERSION`. DCS gauge messages (`dcs_messages`) work the same way: `read_dcs` reads at most `DCS_MAX_READS_PER_STEP` files a pass, unread ones first in descending name order, then read ones below `DCS_READ_VERSION`. Both read steps open files through `read_contained`. |
| `src/sat_datasite/dcs.py` | DCS gauge messages, as pure functions: no database, no web, no file access. `parse_message` reads one `DCS/*.dcs.json` file's content. `merge`, `daily_levels`, `daily_increases` and `increase_24h` are the arithmetic of the gauge page, and `summarize` builds its stations from index rows. |
| `src/sat_datasite/retention.py` | Retention: `select_expired()` lists what is past `SATDS_RETENTION_DAYS` (pure: no DB, no deletion), plus the two deletion helpers. The only code that deletes from the SatDump directory. An `ExpiredFile` names the index `table` its row is in (`emwin_images`, `emwin_text` or none), decided from the name alone. |
| `src/sat_datasite/derivatives.py` | Runs in worker processes: decode, colorize derived products, resize, atomic WebP write (lossless display for palette sources). No DB access. |
| `src/sat_datasite/db.py` | Connection helper, append-only `MIGRATIONS`, and all read queries. |
| `src/sat_datasite/status.py` | SatDump `/api` client (2 s timeout, 5 s cache) and per-sector freshness. |
| `src/sat_datasite/web/` | FastAPI app factory `create_app(settings, status_client=, clock=)`, `urls.py` URL builders, Jinja templates, vendored `htmx.min.js` (2.0.4) and L2 color tables (`static/lut/`). Text bulletin pages (`/emwin/text/…`) render the source file in a `<pre>`, autoescaped. The gauge page (`/dcs/`) and `/api/dcs/stations` are built from one list (`dcs_stations`), so they cannot disagree. `text_catalog()` leaves out products whose newest bulletin is expired, for either reason: past its end time, or with none and at the maximum age. `text_catalog(conn, local_first=True)` is for the catalog page only: the API list keeps one order whatever the local office is. |
| `src/sat_datasite/web/charts.py` | Geometry of the daily charts on `/dcs/`: point positions, line segments that break at empty days, bars, axis ticks and the text of each mark. It knows nothing about DCS. The template `dcs.html` writes inline SVG from it: no JavaScript. |
| `src/sat_datasite/web/static/loop.js` | The loop player, plain JS with no build step. It reads the frames the server embeds in `#loop-data`, stacks the decoded `<img>` elements and toggles which is shown: swapping one `<img>`'s `src` drops frames on 2048² images. Loop pages (`…/{key}/loop/`) **must be registered before** the `{ts}` and `{image_id}` page routes, which would otherwise take `loop` as a time or ID and 404. No automated JS tests; check the player in Firefox. |
| `src/sat_datasite/web/static/webm.js` | WebM writer for the loop player's **Export video**: encoded VP8/VP9 frames in, a `Blob` out. It knows nothing about the player and sets one global, `SatdsWebm`. The export itself is in `loop.js`: it encodes a snapshot of the loaded frames with WebCodecs `VideoEncoder` at one video frame per speed interval. The video has no hold on the last frame, unlike playback on the page. Nothing goes to the server. `VideoEncoder` exists only on HTTPS or `localhost`, so the button stays hidden when the site is opened by another address over plain HTTP. A frame's `width` and `height` are the source's; the video's size comes from the decoded image (`naturalWidth`, `naturalHeight`). Check an export by hand in Firefox, then with `ffprobe` (packet times, frame rate, duration) and a full `ffmpeg` decode of the file. |
| `.pre-commit-config.yaml` | Commit hooks, one entry per tool. Ruff runs from the project environment (`uv run --frozen`), so `uv.lock` is its only version pin. |
| `tests/conftest.py` | `build_tree()` builds a fake SatDump tree with every edge case (see below), plus `make_settings()`. |
| `openspec/` | Specs and change history. Requirements live in `openspec/changes/*/specs/` until archived to `openspec/specs/`. |

## Invariants: don't break these

- **Two directories, never mixed up.** The SatDump directory (`SATDS_SATDUMP_DIR`, `satdump_dir`) is SatDump's live archive. The data directory (`SATDS_DATA_DIR`, `data_dir`) is the app's own. Until 2026-12 `SATDS_DATA_DIR` meant SatDump's output, and archived changes still use it that way. `validate_settings` refuses overlapping directories before it creates anything: keep that check first.
- **The data directory is permanent, not a cache.** It holds the index and the derivatives, and the index is created only by a fresh installation. Don't write code, docs or advice that deletes it to fix or rebuild something. On the host it is `./data`, which git ignores: **never run `git clean -x` in a checkout that holds it.**
- **Never create, modify or move anything in the SatDump directory.** All output goes under `SATDS_DATA_DIR`.
  - **Only the retention prune deletes from it** (`retention.py`, called from `Ingestor.prune_if_due`), and only when `SATDS_RETENTION_DAYS` is set. Don't add a second code path that deletes source files. The mount is read-write in Docker so that prune can work; web never writes to it (`tests/test_satdump_dir_untouched.py`).
  - **Prune's safety rules:**
    - Age comes from the name (scan start time, KWIN timestamp), never from mtime. The one exception is an empty directory with no time in its name, which goes when its mtime is past the cutoff and no index row refers to it.
    - The reference time is the earlier of the clock and the newest `IMAGES/` scan.
    - Nothing is pruned when `IMAGES/` can't be listed.
    - Links are never descended, at any level.
    - `IMAGES/`, `L2/` and `EMWIN/` themselves are never removed.
- **Only the main ingest process writes to the database.** Workers return a `JobResult`, and the main process records it. Web opens read connections only (`create=False`), except for `migrate()` at startup.
- **URLs never contain internal IDs.** Pages and images are addressed by satellite slug, sector slug, product key and scan timestamp, in that order (product first, timestamp last): `/{sat}/{sector}/{key}/{ts}/` and `/img/{sat}/{sector}/{key}/{ts}/…`. `(sat, sector, key, ts)` names one product across both roots, because band/composite files only parse under `IMAGES/` and derived ones only under `L2/`. Image URLs carry `src_mtime_ns` as their version. Build URLs only through `web/urls.py`.
- **A product is visible only when `status = 'ready'`.** A row becomes ready only after both derivatives are fully written (`*.tmp`, then `os.replace`). Don't add any other path to visibility.
- **Migrations are append-only.** Add a new entry to `db.MIGRATIONS`; never edit an applied one. Both processes run `migrate()` concurrently under `BEGIN IMMEDIATE`.
- **Prune removes its own index rows; the delete guard is never relaxed for it.** Per unit (one scan directory or one flat file) the order is source, then rows whose source is known to be gone (`retention.is_gone`: `lstat` says not found; any other error counts as still there), then derivatives. A crash leaves at most one unit for the guarded removal below. A prune step returns `done`, `more` (a per-pass limit hit; the next pass continues) or `blocked`; `last_prune_at` in `ingest_state` is written on `done` only, and an entry that fails to delete is not retried until the next daily prune.
- **Text routes come before the routes that would swallow them.** `/emwin/text/…` pages must be registered before `/emwin/{key}/…` (which would take `text` as an image product), and `/api/emwin/text/…` before `/api/{sat}/{sector}/products…` (which would take `emwin` and `text` as a satellite and sector, and answer with an imagery-shaped 404 or list).
- **A text bulletin's body is never stored.** The index keeps its zone prefixes and headline; pages and `original.txt` read the source file through the stored relpath and the `realpath` check. The read step in ingest makes the same check before opening a file, so a symlink in `EMWIN/Text/` can't put outside content in `headline`.
- **Removals go through the delete guard** in `Ingestor.update_index`. It works per walk root (`IMAGES/`, `L2/`; a row's root is the first segment of its scan's `dir_relpath`). Never delete index rows for a root, satellite or sector whose directory wasn't listed successfully in the current pass.
  - EMWIN rows are guarded per directory (`emwin_images.dir_relpath`: each `EMWIN/<folder>`, and `IMAGES` for LRIT charts). Both the listing check and the bulk-removal fraction apply to each directory on its own, separately from imagery. An empty-but-listed `IMAGES/` is caught only by that fraction.
  - Text rows are one more unit, `EMWIN/Text`. When text indexing is off the folder isn't walked and the unit is skipped silently: no removals and no warning.
  - **One exception:** at start, `refresh_text_visibility` deletes text rows whose *name* is no longer wanted (a type taken out of the catalog). That depends on code, not on a listing, so the guard doesn't apply.
- **The local office is presentation only.** `SATDS_EMWIN_TEXT_LOCAL_OFFICE` reorders and highlights rows of the text catalog and sets `local` in the text API. It never decides visibility, and ingest never reads it.
  - Only the web role validates it, so a typo can't stop ingest. Both processes share one `.env`.
  - A national product is never local: its "office" is a product designator (`DY1`), not a forecast office.
- **A text bulletin's expiry is presentation only.** Web decides it per request from its clock (`text_past_end` in `web/app.py`): from `expires_time`, or, when there is none, from `issued_time` plus the configured maximum age (`SATDS_EMWIN_TEXT_MAX_AGE_HOURS`, 36 by default, `0` for off). Nothing is stored, and ingest never changes a row's status because of it.
  - The maximum age never applies to a bulletin that has an end time. `aged_out` on an entry is true only for that second reason; `past_end` is true for either.
  - `expires_time` keeps its meaning, in the database and the API: the end time the bulletin states. Don't write a computed time into it.
  - Only web reads and validates the setting, like the local office. It is a whole number of hours, but text in `Settings`, so that `36h` can't fail while ingest builds its settings; `validate_settings` parses it inside the web branch, and the `emwin_text_max_age` property falls back to the default instead of raising.
  - An expired bulletin stays `ready`: its page, original and place in the history are unchanged. Only the catalog and the API product list leave out a product whose *newest* bulletin is expired.
  - Don't pick the newest non-expired bulletin instead. That brings a cancelled warning back once its cancellation notice has expired.
  - In `ingest.py` and `retention.py`, "expired" always means past `SATDS_RETENTION_DAYS`. Call the bulletin's own time its "end time" there.
- **DCS readings come from the message text, never from SatDump's decoded values.** `dcs.parse_message` reads the first group of `data_ascii`. `data_values` puts the station coordinates under "Voltage - battery" for every station that sends them.
  - A message's time comes from its header: `carrier_start`, unless `message_end` is more than five minutes later, and then `message_end`. The time in the file name is not parsed.
  - A message gives no readings unless every check passes: both file CRCs, the block's `crc_pass`, no `parity_errors`, no `no_eot`, and a first group that fits the pattern exactly. Don't loosen the pattern: the message sent last wins a disagreement, so one garbled value would replace a good one.
  - Nothing under `DCS/` is ever written or deleted. Retention does not look at it.
- **The gauge page computes everything per request** from the stored messages (`dcs.summarize`). Don't store daily values: "today" changes with every message, and the rules would be fixed in stored data.
  - A counter (`PC`) is never shown as its own value, only as an increase. A drop anywhere between the two readings compared means a reset, and that span has no value.
  - A message timed after the request is not used.
- **Link static assets only through `urls.static_url()`** (`/static/{name}?v={content hash}`). A bare `/static/...` URL lets browsers keep the old file after a deploy.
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
- **L2 (derived) products live in a separate root,** `L2/<sat>/<sector>/<scan>/G19_<NAME>_<ts>.png` (ACHA, ACHT, DSI, TPW, SST, LST; RRQPE is possible). They're indexed under the same satellite and sector as the imagery, as kind `derived`.
  - Every L2 PNG is 8-bit grayscale (`L`), 1086² or 5424². Pixel value 0 means no data (42–87% of pixels).
  - L2 `product.cbor` has projection data only: no scale, offset or units. Pixel values can't be turned into physical values.
  - Each product arrives about hourly, but in whichever scan slot is current: TPW at :00 or :50, ACHA at :10/:40/:50, DSI at :00/:40/:50. A scan directory holds an arbitrary 2–5 products, which is why browsing is product-first. Many L2 start times have no `IMAGES/` scan.
  - SST and LST come every 4 h (02, 06, 10, 14, 18, 22 UTC) with about 70 min lag; the others lag about 30 min.
  - `L2/` may be absent. Only `IMAGES/` is required at startup.
- **Derived derivatives are colorized** with SatDump's LUTs, vendored in `src/sat_datasite/web/static/lut/` (see the `NOTICE` there; GPL-3.0). That one copy is used by the workers and served as the color scale on the image page.
  - Colorize at full resolution, *then* resize. Value 0 becomes transparent. Colorized images resample with BOX, not Lanczos, which rings at no-data edges.
  - A derivative's version is only the source mtime. **Changing a LUT doesn't regenerate existing derivatives:** to recolor, stop ingest, set the `derived` rows of `products` to `status = 'pending'` and start it again. Never delete the data directory for this.
- **EMWIN images live in flat folders,** `EMWIN/{GOES,Himawari,Meteosat,NWS}/Z_<TTAAii><CCCC><DDHHMM>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<prio>-<PRODUCTID>.{GIF,JPG,PNG}`, about 30k images over 40 product IDs. `EMWIN/Text/` holds text bulletins, indexed in `emwin_text` (see the next item) and expired by retention.
    - They arrive at about 24k a day (96k after five days, as of 2026-12-13), named `<X>_<…>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<prio>-<ID>.txt` or `.TXT`. `<X>` is `A` for nearly all and `Z` for a few.
    - The walk lists this folder on every pass, so its size is a cost to watch.
  - **The WMO `DDHHMM` repeats every 12 hours.** The image time is the 14-digit KWIN timestamp.
  - **About 2% of files share a product and KWIN time but are different images** (e.g. radar valid 21:08 vs 21:12). Only the 6-digit sequence number differs: it's under 100 apart within a pair and wraps at 10⁶ across days. That's why EMWIN image IDs always carry it (`20261120T211529Z-002141`) and the table is unique on `(key, issued_time, seq)`.
  - Modes are P (GIF), RGB (JPG) and RGB/RGBA (PNG), single-frame, at most 2,200×1,700. Files arrive whole, 0–25 min after the KWIN time.
  - **LRIT charts** sit loose in `IMAGES/` as `<YYYYMMDDhhmmss>-<name>.lrit.gif` (about 2.2k, 19 names, up to 2,448×1,584). They're indexed with EMWIN, never as imagery scans.
  - **Decode failures are normal:** 4 EMWIN files are truncated, and 48 of 2,242 LRIT GIFs (2.1%) fail with "broken data stream" (as of 2026-12-11). They stay `error` rows and are never shown.
- **EMWIN text bulletins** (`EMWIN/Text/`, about 100k files, 1.1 GB, as of 2026-12-13). Only readable US products are indexed (a filter on the name), and only those for the configured regions are shown. Names the filter rejects are never opened or stat'ed.
  - **The product ID is always 8 characters:** type (3), office (3), suffix (2). All names seen fit one pattern; the key is the ID in lower case.
  - **The suffix is the issuing office's state, not the area covered.** `US` marks national centres, and other suffixes are foreign (`CN`, `MX`, …), which also occur on readable types such as `SPS`. CT, DE, DC, NH, NJ and RI have no office of their own, so nothing carries their suffix; their bulletins come from a neighbouring state's office.
  - **Regions match on zone codes first.** 73% of wanted bulletins have a zone line (`NCZ033-048>050-110400-`). A line can change state partway (`KSZ073-097-MOZ055>058-`) and run over several lines, so every code on it counts. Marine zones have their own prefixes (`AM`, `GM`, `LM`, `PZ`, …). A bulletin with no zone line falls back to its suffix.
  - **A zone line is unindented and made only of zone characters.** Forecast discussions end with an indented list of zones under advisory (`     GAZ132>136-149-364.`). Reading those as zone lines makes a discussion appear and disappear with the day's hazards.
  - **Every wanted name is read once per version of the read step, whatever the regions are,** and its prefixes, headline and end time are stored. A settings change then applies at the next ingest start without reading anything again. About 12.6k of 100k names are wanted.
    - `TEXT_READ_VERSION` in `ingest.py` is that version. Raise it when `read_text` starts to record something new: every read bulletin is then read again, 500 a pass, newest first, and stays `ready` or `hidden` while it waits.
    - The re-read query names its index (`INDEXED BY emwin_text_by_read_version`). Without that SQLite takes the status index and visits every read row on every pass, since nothing runs `ANALYZE`.
  - **A zone line ends with its end time,** `DDHHMM` in UTC (`-101200-` is the 10th at 12:00). It is stored as `expires_time`; a bulletin with several zone lines takes the latest.
    - The day has no month. It resolves to the date nearest the bulletin's own time, in that month or a neighbour. "The first such day on or after the issue date" is wrong: a bulletin stamped just after its own end time would resolve to next month.
    - A bad end time counts as none, so the bulletin stays shown until the maximum age: a day, hour or minute that doesn't exist, or a nearest date more than 10 days from the bulletin's time (`EMWIN_TEXT_END_MAX_DISTANCE`).
    - About 46% of products have no end time at all (as of 2026-12-13): every national product, forecast discussions and storm reports. They expire at the maximum age instead, 36 hours by default.
    - That default is set by three once-a-day products, 24.0 to 25.3 hours apart over about four intervals each (as of 2026-12-14): the Preliminary Extended Forecast Discussion (`NWXPREUS`), the Day 3-8 Fire Weather Outlook (`FWDD38US`) and the Daily Space Weather Summary (`DAYDSFUS`). A 24-hour limit would drop each from the catalog daily. Every other product with no end time is replaced at most every 15 hours, or only issued when something happens.
    - End times are nominal for reports (a Public Information Statement gets 12 hours), and a cancellation notice gets about 1 hour.
  - **Tabular and coded products are left out on purpose** (PFM, AFM, SFT, RWR, CLI, CF6, FWF, RFD, SMF, and all data such as METAR). So are NAVTEX forecasts (`OFFN<nn>US`) and Canadian discussions with a `US` suffix.
  - **Headlines are kept only for types where the first `...LINE...` is one** (SVS, FLS, WSW, NPW, CFW, MWW, SWO, PNS, RER). Elsewhere the first dotted line is a section label (`...New AVIATION...`), and so is any one-word run (`...DISCUSSION...`).
  - Lines end CR CR LF. A few bulletins hold bytes that aren't UTF-8. Bulletins are small (11 kB on average); anything over 1 MiB is an `error` row.
  - Indexed bulletins aren't stat'ed again: at 30 days the folder holds about 720k names, and the walk only lists and filters them (about 0.4 s).
- **DCS messages** (`DCS/`, 1,380 files, 6.6 MB, starting 2026-11-24, as of 2026-12-14). One JSON file per message of a tracked platform, named `pH-<YYDDDhhmmss>-A.dcs.json`, about 3.6 kB, one block each. The folder is not capped or rotated.
  - Five stations near Chattanooga send hourly: four water levels (`HG`, `HK`) and one precipitation accumulator (`PC`). SatDump writes files only for the addresses in `--tracked_addresses`.
  - **Each message carries eight readings 15 minutes apart,** so consecutive messages overlap by an hour and one missed message leaves no gap. No two messages disagree about a reading.
  - **Only about 57% of hourly messages arrive** (about 68 files a day, where full reception would give 120). The gaps are the same for all stations, so they come from the receiver; the longest is 52 hours. One or two whole days per station have no reading.
  - The first group is `:<code> <age> #<interval> <values…>`, values newest first. The newest reading's time is the message time with its seconds dropped, minus the age: that lands on :00, :15, :30 or :45 in every message. Don't round to the nearest minute: three stations transmit at :30 past a minute.
  - **Six messages of 2026-11-24 have a `carrier_start` exactly an hour early.** Their `message_end`, file name and file date agree with each other, and one of them matches the neighbouring river gauge only when timed by `message_end`. Everywhere else the two header times are about 3 s apart.
  - Every CRC flag is true and `parity_errors` and `no_eot` are false in all data messages, so those rules are tested on made-up fixtures only. Two files are "Missed Message" blocks, with `platform_address` and `window_end` and no data.
  - The counter never decreases in the 20 days. Its last reading of the day is before 18:00 UTC on 6 of 21 days, so a daily bar often covers more or less than 24 hours; the bars still add up to the counter's rise.
  - The one `HK` station is on the Tennessee River, 30 m from an `HG` gauge that reads within 0.07 ft of it, and its platform details say river stage. That is why the measure name comes from `pe_info`, not from the code.
  - Units are an assumption (feet, inches). The platform details say "(FT, M)" and "(IN, MM)" without choosing.
- **Size:** about 28.5k PNGs and about 150 GB; Full Disk PNGs are up to 42 MB, 5424². A full walk takes about 0.5 s, and a full backfill about 53 min at 4 workers. Derivatives come to about 6 GB (about 4% of source). EMWIN/LRIT derivatives are far larger relative to source, about 65%, because palette displays are lossless.

## Testing conventions

- **Tests are deterministic.** Inject `clock=` into `Ingestor`, `create_app` and `ingest_health`. Never `sleep`.
- **Use `InlineExecutor`** (`executor_factory=lambda n: InlineExecutor()`) to run jobs in-process. Use the real `process_pool_factory` only for pool/crash tests. Job functions passed to a real pool must be top-level and picklable.
- **Fixture tree.** `build_tree()` gives all files `OLD_MTIME`, so they're settled at `NOW`. It covers a truncated PNG, a symlink that escapes the SatDump directory, a `_1.png` duplicate, `product.cbor`, a non-conforming directory, `Unknown/`, a non-matching loose `abc.lrit.gif`, 500² Mesoscale images and RGBA composites. Its `L2/` tree has TPW at a start time shared with an imagery scan, ACHA and an unknown `XYZ` at an L2-only start time, `product.cbor` and a misplaced band file. Expected imagery counts: 13 product files, 12 ready, 1 error.
  - Text bulletins come from `add_text_bulletins(tree)`, separate from `build_tree()` so its counts stay put. Its docstring lists the cases. It gives 17 `emwin_text` rows and 6 names that are never indexed; with `emwin_text_regions="IN"` and national products on, 8 are ready, 7 hidden and 2 error (`TXT_READY_IN`, `TXT_HIDDEN_IN`, `TXT_ERROR`). With default settings only `SWODY1US` and `PMDSPDMD` are visible. `build_tree()`'s own bulletin is a wanted name (`ZFPINDIN`), so a default ingest of the plain tree makes one hidden row.
  - Its bulletins are issued on 2026-12-11 and those with a zone line end between 2026-12-10T21:00Z (`ESFSJTTX`, already past when issued) and 2026-12-13T02:45Z (`SWOWKCUS`). Of the ready ones with `IN`: `ZFPINDIN` and `PNSINDIN` end 2026-12-12T04:00Z, both `NPWINDIN` end 2026-12-11T21:00Z, and the other four have no end time.
  - Real time is past all of those. A web test that reaches a text route without `clock=` sees them as expired; `NOW` (2025-12-07) is before every one.
  - The ones with no end time expire by age: a web test with a clock more than 36 hours after 2026-12-11T11:14:53Z sees each of those as expired, and from 2026-12-13T02:45Z (`SWOWKCUS`'s end time) every fixture bulletin is. To change the limit, pass it to `make_settings` as text (`emwin_text_max_age_hours="24"`, `"0"` for off); a number there is a pydantic error.
  - To test the re-read, ingest, then set `read_version = 0` and `expires_time = NULL` on every row (`as_read_by_an_earlier_version` in `tests/test_ingest_text.py`).
  - DCS gauge messages come from `add_dcs_messages(tree)`, also separate from `build_tree()`. Its docstring lists the cases. It gives 21 `dcs_messages` rows: 19 ready (15 data, 3 other, 1 missed) and 2 error (a truncated file and a symlink that escapes the SatDump directory). `notes.txt` is never indexed.
    - Message times run from 2026-11-10 to 2026-12-12. Use `RETAIN_NOW` (2026-12-11T12:00Z) as the web clock: the window is then 2026-11-12 to 2026-12-11 and four stations are listed (`DCS_LISTED`). `NOW` is before every message, so nothing is listed.
    - Expected values are in `DCS_RIVER_DAYS` and `DCS_RAIN_DAYS`. The river's latest reading is 13.55 at 10:00; the rain gauge's 24-hour increase is 0.09.
    - Build other messages with `dcs_doc()` and `dcs_missed_doc()`, and write them with `write_dcs()`. Seed rows without files with `add_dcs()` in `tests/dbseed.py`.
    - To test the DCS re-read, use `as_read_by_an_earlier_version` in `tests/test_ingest_dcs.py`. Raise `DCS_READ_VERSION` in `ingest.py` when `dcs.parse_message` starts to record something new or decides something differently.
  - Its `EMWIN/` tree has a `RADALLAK` pair with the same KWIN time but different sequence numbers, a palette GIF with transparency, a truncated GIF, `IMGFNT00` and `IMGFNT06` (one product), an unknown-ID RGBA PNG, a symlink that escapes the SatDump directory, an RGB JPG in `GOES/`, a `Text/` bulletin and a non-matching file. `IMAGES/` also holds one valid LRIT chart. Expected EMWIN counts (`emwin_images`): 10 indexed (9 EMWIN, 1 LRIT), 9 ready, 1 error; 6 visible products in 5 subjects.
- **Retention tests.** `build_tree()` can't produce an expired scan: all its scans fall within one hour on 2026-12-11, and the reference time is capped at the newest one. Use `add_old_data(tree)` with `RETAIN_NOW` as the clock and a 30-day period (cutoff 2026-11-11T10:30:20Z). It adds 5 product files, 3 Meteosat images, 1 LRIT chart and 1 bulletin, and leaves `build_tree()`'s counts alone.
  - Directory mtimes are real wall-clock times. Set every one a test depends on with `os.utime`.
  - Lower `ingest.PRUNE_MAX_SCAN_DIRS_PER_PASS` and `PRUNE_MAX_FILES_PER_PASS` with `monkeypatch` to test the per-pass limits.
  - After `chmod`-ing a fixture directory, restore its original mode before comparing a `snapshot()`.
- **Status mocking.** Mock SatDump with `respx`. `TestClient` traffic doesn't go through respx, so don't add pass-through routes.
- **The README is tested.** `tests/test_readme.py` fails if the settings table drifts from `Settings`, or if a documented route has no example or doesn't respond. When you add a setting or a route, update the README table, and for routes, `ROUTE_EXAMPLES`.

## Live system cautions

- **The host runs the live SatDump receiver** (`~/run_satdump.sh`, status at `:8080/api`). Heavy work on this machine, such as a full backfill or big test runs against real data, competes with the decoder. Watch `viterbi_ber` and lock state while doing it.
- **A deployment may be running** from this directory (`docker compose`, project `sat-datasite`, port 8000), with its permanent data in `./data`. Don't stop it or touch `./data` unless asked. **A separate project name (`docker compose -p <name>`) is not enough for experiments:** it still reads `.env`, so it would share `./data` and the live SatDump output, with retention on, and build the same image tag. Use a copy of the project in another directory, with its own `.env`, data directory, port, image name and a copied subset of the SatDump output.
- **For work against real text bulletins, copy a subset of `EMWIN/Text/` by name** into a scratch SatDump directory with its own data directory, and run with `SATDS_EMWIN_TEXT_REGIONS=GA,TN` and national products on. The settings alone don't bound the work, since every wanted name is read; the subset does. Never point a test at the live folder.
- **For work against real DCS messages, copy `~/live_output/DCS/` with `cp -p`** into a scratch SatDump directory that has an empty `IMAGES/`, with its own data directory. A plain `cp` gives every file a new date, and the settle interval then holds them all back.
- **`.env` holds the local deployment's settings** and is git-ignored. `.env.example` is the template.
- **To view pages,** render them with headless Firefox using a throwaway profile:

  ```sh
  firefox --headless --no-remote --profile <tmpdir> --screenshot out.png <url>
  ```

  Lazy-loaded images don't render in screenshot mode.
