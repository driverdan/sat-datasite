# sat-datasite

A web viewer for GOES imagery decoded by [SatDump](https://github.com/SatDump/SatDump) from a live GOES HRIT receiver.

![The overview page: receiver status and feed freshness above the latest image from each GOES-19 and GOES-18 sector](docs/screenshot.jpg)

It has two processes, built from one Docker image:

- **ingest** watches the SatDump output directory. It indexes image products (`IMAGES/`) and, when present, Level 2 derived products (`L2/`: cloud top height and temperature, stability, precipitable water, sea and land surface temperature) in SQLite, and writes web-sized WebP derivatives to the [data directory](#application-data). It also indexes EMWIN images and text bulletins (`EMWIN/`) and DCS gauge messages (`DCS/`). It never changes the SatDump output, except to delete what is older than the [retention period](#retention) when you set one. Derived products are 8-bit grayscale data, so their derivatives are colorized with SatDump's color tables (vendored in `src/sat_datasite/web/static/lut/`, GPL-3.0; see the `NOTICE` there).
- **web** serves the pages, the image files and a JSON API. It also shows live receiver status from SatDump's built-in HTTP server.

## Configuration

All settings are environment variables with the `SATDS_` prefix.

<!-- settings-table:start -->
| Variable | Default | Meaning |
|---|---|---|
| `SATDS_SATDUMP_DIR` | `/satdump` | SatDump output directory (the one that contains `IMAGES/` and, optionally, `L2/`). Mounted read-write so that retention can delete from it; nothing is ever created or changed there. |
| `SATDS_DATA_DIR` | `/data` | The app's own [permanent data](#application-data): the index and the derivatives (`<data>/derivatives`). The app refuses to start if this is SatDump's output, or if either directory is inside the other. |
| `SATDS_DB_PATH` | `/data/index.sqlite3` | SQLite index database. Can't be in the SatDump directory. |
| `SATDS_SATDUMP_STATUS_URL` | `http://host.docker.internal:8080/api` | SatDump `--http_server` status endpoint. Never shown to clients. |
| `SATDS_HOST` | `0.0.0.0` | Web server listen address. |
| `SATDS_PORT` | `8000` | Web server listen port. |
| `SATDS_POLL_SECONDS` | `15` | Seconds between ingest passes. |
| `SATDS_SETTLE_SECONDS` | `30` | A file must be unmodified for this long before it is processed. |
| `SATDS_RETRY_MAX_SECONDS` | `3600` | Cap on the backoff between retries of files that fail to decode. |
| `SATDS_INGEST_WORKERS` | `4` | Worker processes for decoding and encoding images. |
| `SATDS_THUMB_SIZE` | `400` | Longest edge of thumbnails, in pixels. |
| `SATDS_DISPLAY_SIZE` | `2048` | Longest edge of display images, in pixels. |
| `SATDS_DEFAULT_PRODUCTS` | `abi-false-color,band-13,band-2` | Product keys, in fallback order, shown on the overview. |
| `SATDS_DELETE_GUARD_FRACTION` | `0.1` | Skip removals in a pass that would remove more than this fraction of indexed products. |
| `SATDS_RETENTION_DAYS` | `unset` | Days of SatDump output to keep, from 1 to 36500. When unset or empty, nothing is ever deleted. See [Retention](#retention). |
| `SATDS_EMWIN_TEXT_REGIONS` | `unset` | Regions whose EMWIN text bulletins are shown: two-letter codes, comma separated, such as `GA,TN,AM`. US states and marine areas. When unset or empty, no regional bulletin is shown. See [EMWIN text bulletins](#emwin-text-bulletins). |
| `SATDS_EMWIN_TEXT_NATIONAL` | `True` | Show national text products (convective and fire weather outlooks, national forecast discussions, space weather, tsunami messages, high seas forecasts). With this off and no regions set, `EMWIN/Text/` is not indexed at all. |
| `SATDS_EMWIN_TEXT_LOCAL_OFFICE` | `unset` | Your NWS forecast office, as its three-letter code (`MRX`; `KMRX` also works). Its products are listed first in each section of the text catalog and highlighted. It never changes which bulletins are shown. See [EMWIN text bulletins](#emwin-text-bulletins). |
| `SATDS_EMWIN_TEXT_MAX_AGE_HOURS` | `36` | Whole hours after which a text bulletin that states no end time counts as expired and its product leaves the text catalog, from 1 to 8760. `0` turns the limit off; that differs from `SATDS_RETENTION_DAYS`, where `0` is an error. See [Expired bulletins](#emwin-text-bulletins). |
| `SATDS_HEALTH_STALE_PASSES` | `8` | Ingest is unhealthy if no pass has completed within this many poll intervals. |
| `SATDS_STALE_MINUTES_FULL_DISK` | `90` | A Full Disk feed is stale after this many minutes without a new file. |
| `SATDS_STALE_MINUTES_MESOSCALE` | `45` | A Mesoscale feed is stale after this many minutes without a new file. |
| `SATDS_STALE_MINUTES_GOES18_FULL_DISK` | `240` | The GOES-18 Full Disk feed is stale after this many minutes without a new file. |
| `SATDS_STALE_MINUTES_EMWIN` | `45` | The EMWIN feed is stale after this many minutes without a new EMWIN file (radar comes every 15 minutes). LRIT charts don't count. |
<!-- settings-table:end -->

## Pages and API

URLs use natural keys only (satellite, sector, scan time, product), never internal IDs. Slugs are lowercase with hyphens, for example `goes-19` and `full-disk`. Scan times use the form `20261211T145020Z`.

<!-- routes-table:start -->
URLs name the product first and the scan time last. `{key}` is a product key such as `band-13`, `abi-false-color` or `tpw`. `{ts}` is the scan start time, as in `20261211T100020Z`.

EMWIN images and the LRIT charts have their own section under `/emwin/`, with no satellite or sector. Their `{key}` is a product key such as `radallak`, `imgfnt` or `lrit-pac24`. An EMWIN image `{id}` is the issue time plus the 6-digit EMWIN sequence number, as in `20261120T211529Z-002141`, because two different images of one product can share an issue time. An LRIT chart `{id}` is the time alone, as in `20261120T120000Z`.

EMWIN text bulletins are under `/emwin/text/`. Their `{key}` is the 8-character product ID in lower case, such as `afdffcga` (type, office, state), and a bulletin `{id}` is always the issue time plus the sequence number.

| Route | Returns |
|---|---|
| `GET /` | Latest image of each satellite/sector's default product. Refreshes every 60 s. |
| `GET /{sat}/{sector}/` | Every product of the sector, grouped as Composites, Derived and Bands, each with its newest image. |
| `GET /{sat}/{sector}/{key}/` | One product's history, newest first. Query: `date=YYYY-MM-DD`, `page=N`. |
| `GET /{sat}/{sector}/{key}/{ts}/` | One product at one time, with older and newer links for that product, a switcher to every other product at its nearest time, and a color scale for derived products. |
| `GET /{sat}/{sector}/{key}/loop/` | Animated loop of the product's last N images, played in the browser. Live (follows new images) unless `end={ts}` anchors it at that image. Query: `frames=1..48` (default 24; the page offers 12, 24 and 48). **Export video** saves the loop as a WebM file, encoded in the browser: offered only where the browser can encode one, and only when the page is opened over HTTPS or on `localhost`. |
| `GET /img/{sat}/{sector}/{key}/{ts}/{thumb,display}.{version}.webp` | Derivative image, cached for a year (`immutable`). An out-of-date version redirects (302) to the current one. Derived (L2) products are colorized. |
| `GET /img/{sat}/{sector}/{key}/{ts}/original.{version}.png` | Original PNG, byte-identical (grayscale for derived products). Cached for one day. |
| `GET /emwin/` | EMWIN and LRIT products grouped by subject (Radar, Satellite, Surface analysis, Marine, …), each with its newest image. |
| `GET /emwin/{key}/` | One EMWIN product's history, newest first. Query: `date=YYYY-MM-DD`, `page=N`. |
| `GET /emwin/{key}/{id}/` | One EMWIN image with its issue time and older and newer links. |
| `GET /emwin/{key}/loop/` | Animated loop of an EMWIN product, as for imagery, with the same video export. Query: `frames=1..48`, `end={id}`. |
| `GET /img/emwin/{key}/{id}/{thumb,display}.{version}.webp` | EMWIN derivative image; caching and redirects as for imagery. |
| `GET /img/emwin/{key}/{id}/original.{version}.{gif,jpg,png}` | Original EMWIN or LRIT file, byte-identical, with its own extension. Cached for one day. |
| `GET /emwin/text/` | EMWIN text products for the configured regions whose newest bulletin is not expired (past its end time, or with none and older than `SATDS_EMWIN_TEXT_MAX_AGE_HOURS`), grouped by subject (Watches, warnings & advisories, Forecasts, Marine, Reports & statements, National), each with that bulletin. |
| `GET /emwin/text/{key}/` | One text product's bulletins, newest first, expired ones included and marked. Query: `date=YYYY-MM-DD`, `page=N`. |
| `GET /emwin/text/{key}/{id}/` | One bulletin as fixed-width text, with older and newer links. |
| `GET /emwin/text/{key}/{id}/original.txt` | The bulletin's source file, byte-identical, as `text/plain`. Cached for one day. |
| `GET /dcs/` | DCS gauges: the current value of every station heard in the last 30 days (a water level, or a rain gauge's increase over 24 hours), then one chart per station with one value per UTC day. See [DCS gauges](#dcs-gauges). |
| `GET /api/latest` | JSON: latest default-product image per satellite/sector. |
| `GET /api/{sat}/{sector}/products` | JSON: the sector's products, each with its newest image. |
| `GET /api/{sat}/{sector}/products/{key}` | JSON: one product's images, paginated. Same query parameters as the history page. |
| `GET /api/{sat}/{sector}/products/{key}/loop` | JSON: the product's last N images, oldest first, as loop frames (`id`, `time`, `label`, `page_url`, `width`, `height`, `thumb`, `display`). Query: `frames=1..48` (default 24), `end={ts}` to end at that image. |
| `GET /api/{sat}/{sector}/times/{ts}` | JSON: every product at one scan time, from both `IMAGES/` and `L2/`, with thumbnail, display and original URLs. |
| `GET /api/emwin/products` | JSON: EMWIN products with subject, display name and newest image. |
| `GET /api/emwin/products/{key}` | JSON: one EMWIN product's images, paginated. Same query parameters as its history page. |
| `GET /api/emwin/products/{key}/loop` | JSON: loop frames of one EMWIN product, in the same shape. Query: `frames=1..48`, `end={id}`. |
| `GET /api/emwin/text/products` | JSON: text products with subject, display name, type, office, `local` (true for a product of the local office) and newest bulletin. Products whose newest bulletin is expired are left out, as on the catalog page. Each bulletin has `expires_time`, the end time it states, or `null` when it states none; the maximum age is not reflected in it. |
| `GET /api/emwin/text/products/{key}` | JSON: one text product's bulletins, paginated, expired ones included. Same query parameters as its history page. |
| `GET /api/dcs/stations` | JSON: the same stations as `/dcs/`, with the window's first and last date. Each station has its address, name, coordinates, code, measure, unit, kind (`level` or `counter`), current value and daily values. A counter's values also carry `from_time`, the earlier of the two readings they lie between. |
| `GET /api/status` | JSON: receiver lock state, SNR, BER, and last-received time and stale flag per satellite/sector. |
| `GET /partials/overview`, `GET /partials/status` | HTML fragments used for auto-refresh. |
| `GET /healthz` | `200` when the index database can be read, otherwise `503`. |
<!-- routes-table:end -->

Product keys are `band-<n>` for single ABI bands. For composites, the key is a slug of the composite name, such as `abi-false-color`. `{version}` is the source file's modification time in nanoseconds. Clients should take image URLs from the pages or the API instead of building them.

## Deployment

You need Docker with Compose v2.24 or newer, and SatDump running on the same host with `--http_server 0.0.0.0:8080`.

1. Create the env file and the data directory, and point the env file at the SatDump output directory, as an absolute path:

   ```sh
   cp .env.example .env
   mkdir data
   # edit .env: SATDUMP_OUTPUT=/home/<you>/live_output, and optionally SATDS_PORT
   ```

   `SATDS_DATA_PATH` in `.env` is the host directory for the app's own data, `./data` by default in `.env.example`. It must be outside the SatDump output, on a local disk (SQLite needs one) and writable by `APP_UID`. See [Application data](#application-data).

   If `SATDUMP_OUTPUT` or `SATDS_DATA_PATH` is unset or the path doesn't exist, Compose refuses to start. It never mounts an empty directory in its place. Set `APP_UID`/`APP_GID` to a user that can read the SatDump files (default 1000).

2. Build and start:

   ```sh
   docker compose up -d --build
   docker compose ps          # both services should become "healthy"
   ```

   The web UI is at `http://<host>:${SATDS_PORT:-8000}/`.

3. Watch the first backfill:

   ```sh
   docker compose logs -f ingest
   ```

   Every pass logs a line like `pass done in 0.12s: new=0 changed=0 removed=0 ... ready=1234/28000 pending=26766 ...`. Newest scans are processed first, so the site is useful long before the backfill finishes.

### What runs

- `web` serves the UI and API. It reaches SatDump's status endpoint via `host.docker.internal` (the `host-gateway` mapping), which requires the host firewall to allow container traffic to port 8080.
- `ingest` walks `/satdump/IMAGES`, `/satdump/L2`, `/satdump/EMWIN` and `/satdump/DCS` every `SATDS_POLL_SECONDS`, and writes derivatives and the index to `/data`. It is limited to 4 CPUs, 2 GB of memory and a low block-I/O weight, so the backfill doesn't starve the live SatDump decoder. A stop signal lets in-flight images finish (up to 20 s); anything left over is requeued.
- Health checks: `web` uses `GET /healthz`. `ingest` uses `sat-datasite ingest-health`, which fails if no pass has completed in `SATDS_HEALTH_STALE_PASSES × SATDS_POLL_SECONDS`.

### Delete guard

When source files disappear (for example after you delete old SatDump output), ingest removes them from the index and deletes their derivatives. It skips removals in a pass when:

- the root (`IMAGES/` or `L2/`), or the satellite/sector directory holding them in that root, is missing or unreadable (only that root's or sector's products are kept), or
- more than `SATDS_DELETE_GUARD_FRACTION` (default 10%) of indexed products would be removed at once (then nothing is removed).

Retention never trips the guard: it removes the index entries of what it deletes itself, however many that is.

When the guard does skip removals, the log shows `delete guard: N of M indexed products are missing ...`. If the deletion was intentional, allow it for one run:

```sh
docker compose stop ingest
docker compose run --rm -e SATDS_DELETE_GUARD_FRACTION=1 ingest ingest --once
docker compose start ingest
```

### EMWIN text bulletins

SatDump saves about 24,000 EMWIN text bulletins a day to `EMWIN/Text/`. The site shows the readable ones (forecasts, discussions, watches and warnings, statements and reports) for the regions you choose, under `/emwin/text/`. Coded data, tabular products and foreign bulletins are never shown.

```sh
SATDS_EMWIN_TEXT_REGIONS=GA,TN
```

A region is the two-letter prefix of a zone code. A bulletin is shown when:

- its zone lines (such as `GAZ033-048>050-121200-`) name a zone or county in one of your regions, whichever office issued it; or
- it has no zone lines, and the state at the end of its product ID is one of your regions. The product ID is the last part of the file name, as in `AFDFFCGA`. That state is the issuing office's, which matters in two cases below.

**States served from a neighbouring state.** These have no office of their own, so list the office's state as well to get its bulletins without zone lines (forecast discussions, mainly):

| State | Offices and their states |
|---|---|
| Connecticut | `BOX` (`MA`), `OKX` (`NY`), `ALY` (`NY`) |
| Delaware | `PHI` (`PA`) |
| District of Columbia | `LWX` (`MD`) |
| New Hampshire | `GYX` (`ME`) |
| New Jersey | `PHI` (`PA`), `OKX` (`NY`) |
| Rhode Island | `BOX` (`MA`) |

**Marine forecasts.** Coastal, nearshore and offshore forecasts carry marine zone codes, not state ones, so a coastal state needs its marine area listed too (`SATDS_EMWIN_TEXT_REGIONS=FL,AM,GM`):

| Prefix | Area |
|---|---|
| `AM`, `AN` | Atlantic south and north of Cape Hatteras |
| `GM` | Gulf |
| `PZ`, `PK`, `PH`, `PM`, `PS` | Pacific: West Coast, Alaska, Hawaii, Marianas, Samoa |
| `LS`, `LM`, `LH`, `LC`, `LE`, `LO`, `SL` | Lakes Superior, Michigan, Huron, St. Clair, Erie, Ontario and the St. Lawrence |

`US` is not a region: national products have their own switch, `SATDS_EMWIN_TEXT_NATIONAL`. A code that is not a known state or marine area is accepted, and ingest logs a warning in case it is a typo.

Every bulletin of a shown type is read once when it arrives, whatever the regions are, and the zone prefixes found are kept in the index. So changing either setting and restarting ingest shows or hides the bulletins already received, without reading them again. An upgrade that records something new from each bulletin reads them all again once, 500 every pass; they stay on the site meanwhile. Bulletins are served straight from SatDump's files and are deleted with [retention](#retention).

**Local office.** Set `SATDS_EMWIN_TEXT_LOCAL_OFFICE` to your forecast office's three-letter code, as shown in the catalog's Office column, and restart web:

```sh
SATDS_EMWIN_TEXT_LOCAL_OFFICE=MRX
```

That office's products are then listed first in each section of `/emwin/text/`, with a coloured edge and office code, and carry `"local": true` in the JSON API (the product list and each product's own endpoint). The order of the JSON list does not change. National products are never local.

The local office never widens the regions. A bulletin from your office that names only zones outside `SATDS_EMWIN_TEXT_REGIONS` stays hidden; add that state to the regions to see it. Only web reads this setting: a malformed value stops web at startup with a message, and ingest runs on regardless.

**Expired bulletins.** Most regional bulletins state when they end: their zone line finishes with a day and time in UTC, so `GAZ033-048>050-121200-` ends on the 12th at 12:00. Once that time passes, the bulletin is expired:

- Its product leaves `/emwin/text/` and `/api/emwin/text/products`, until the office issues a newer bulletin. Only the newest bulletin of a product counts.
- Its history page (`/emwin/text/{key}/`) and bulletin pages stay where they were, marked "Expired". An expired product has no link from the catalog and is not in the JSON product list. Keep its URL, or request `/api/emwin/text/products/{key}` with its key.
- The rule is the same for every type. A Public Information Statement with a 12-hour end time leaves the list like a warning does.

A bulletin with no end time expires once it is 36 hours old, counted from its own time. That covers bulletins with no zone line (all national products, forecast discussions, storm reports) and the rare one whose end time is not a real day and time or falls more than 10 days from its issue time. A bulletin that does state an end time is never affected, however old it is.

- Change the limit with `SATDS_EMWIN_TEXT_MAX_AGE_HOURS` and restart web. `0` turns it off: such a bulletin is then listed whatever its age. Only web reads this setting: a malformed value stops web at startup with a message, and ingest runs on regardless.
- `expires_time` in the JSON API stays `null` for these bulletins, since they state no end time. A client that wants the same rule adds the limit to `issued_time`.
- The default is 36 hours because some products come once a day, 24 to 25.3 hours apart (the Preliminary Extended Forecast Discussion, the Day 3-8 Fire Weather Outlook, the Daily Space Weather Summary). At 24 hours they would leave the catalog each day until the next issue arrived.
- A value under about 15 hours hides products that are issued twice a day, between issues.

A cancelled warning is not marked as such: the cancellation is a newer bulletin of the same product, which replaces it in the catalog. A routine forecast can be missing from the catalog for a while if its replacement arrives after its end time.

### DCS gauges

GOES relays the reports of data collection platforms: river, lake and rain gauges that transmit about once an hour. With `--parse_dcs` and `--tracked_addresses <address>,<address>,…`, SatDump saves each message of the platforms you list to `DCS/`, and the site shows them at `/dcs/`. There is nothing to configure. Use a tracked list: the page shows every station SatDump writes files for.

**Current values, at the top.** One row per station heard in the last 30 days:

- A water level is the gauge's latest reading, with its time and age.
- A counter, such as a rain gauge's accumulator, is the increase over the 24 hours before its latest reading. The counter's own value is never shown.
  - When no reading exists from 24 hours earlier, the increase since the nearest earlier reading is shown with the real span, such as "over 27 h", up to 36 hours.
  - It is "not available" when there is no reading within 36 hours, or when the counter went down in that time (a reset).

**Charts, below.** One per station, covering 30 UTC days with one value a day. Hover over a point or bar for its value and reading times.

- For a water level, the value is the day's last reading. The line breaks at a day with no reading. A crest earlier in the day does not show.
- For a counter, the value is the day's last reading minus the last reading of the day before.
  - A day's last reading is often hours before midnight, so a bar can cover more or less than 24 hours. Its text gives the two reading times it lies between. From the first bar on, the bars add up to the counter's rise, unless the counter was reset: the day of a reset has no bar.
  - After a day with no reading at all, one lighter bar spans the days it covers.

What to expect from the data:

- **Gaps are normal.** Messages are lost whenever the receiver loses lock. Each message repeats the last two hours of readings, so one missed message leaves no gap.
- **Readings come from the message text.** SatDump's own decoded values are not used: they mislabel the fields of some stations.
- **Only the first group of a message is read,** which is the gauge's main sensor. Battery voltage and other values are not shown.
- **Units are assumed:** feet for water levels (`HG`, `HK`) and inches for precipitation (`PC`). The messages don't state them. Any other code is shown as a level with no unit.
- **A message that failed a check gives no readings:** a CRC failure, parity errors, a missing end of transmission, or text in another form. A station with only such messages is listed with a note.

[Retention](#retention) leaves `DCS/` alone: the folder grows by about 120 MB a year. If you delete message files yourself, the [delete guard](#delete-guard) applies to `DCS/` as a unit of its own.

### Retention

SatDump never deletes its output, so the archive grows until the disk is full (about 6 GB a day on the reference station). Set `SATDS_RETENTION_DAYS` in `.env` to have ingest delete what is older:

```sh
SATDS_RETENTION_DAYS=30
```

**Deletion is permanent.** There is no trash directory and no dry run. Retention is off until you set the variable.

Once a day, ingest deletes:

- scan directories under `IMAGES/` and `L2/` whose start time is past the period, with everything in them;
- EMWIN images, LRIT charts and `EMWIN/Text/` bulletins whose time is past the period;
- empty directories under `IMAGES/`, `L2/` and `EMWIN/` (a satellite, a sector, an EMWIN folder, `IMAGES/Unknown/`) that have not changed for longer than the period.

It never deletes `IMAGES/`, `L2/` or `EMWIN/` themselves, anything under `DCS/` or `Admin Messages/`, or a file or non-empty directory whose name carries no time. It doesn't follow symbolic links. The index entries and derivatives of deleted files go in the same step.

How age is measured:

- **From the name, not the file date.** A scan's age is its start time; an EMWIN file's age is its KWIN timestamp. A file that arrived late expires with its scan.
- **Against the newest scan, not only the clock.** The reference time is the earlier of the system clock and the newest scan under `IMAGES/`. If the receiver has been down for weeks, the last `SATDS_RETENTION_DAYS` days of data are kept, and a clock that jumps ahead deletes nothing extra.
- **Nothing is deleted while `IMAGES/` can't be listed.** That includes an `IMAGES/` that is a symbolic link: retention never follows links, at any level.

The first prune runs on the first pass after you enable it, and the next one 24 hours after that one finished. A pass deletes at most 50 scan directories and 20,000 files, so a large backlog is spread over consecutive passes while new images keep being indexed. Each pass that deletes something logs a line like:

```
prune: cutoff=2026-11-14T16:00:21Z removed scan_dirs=50 (files=412) flat_files=0 empty_dirs=0 | index products=398 emwin_images=0 emwin_text=0 derivatives=796 | failed=0 | more remains
```

An entry that can't be deleted is named in a warning, stays in the index, and is tried again the next day.

Ingest refuses to start if retention is set and the SatDump directory isn't writable, for example when it is mounted read-only.

### Application data

The data directory (`SATDS_DATA_PATH` on the host, `/data` in the containers) is permanent. It holds:

- `index.sqlite3`, the index, with its `-wal` and `-shm` files while the app runs;
- `derivatives/`, the thumbnails and display images.

It stays as it is across restarts, upgrades and `docker compose down`, with or without `-v`. An image's index entry and derivatives are deleted only when its source file is deleted (by [retention](#retention) or by you) or replaced.

**Don't run `git clean -fdx` in the project directory when the data is in `./data`.** Git ignores that directory, and `-x` deletes ignored files. `git clean -fd` leaves it alone.

The app refuses to start when its data directory or database would be in SatDump's output. It can't see this when the data directory is in a subdirectory of the SatDump output on the host, because the containers mount the two separately, so keep them apart.

To move the data, stop the stack, move the whole directory, change `SATDS_DATA_PATH` and start again.

## Measured on the reference station

These were measured on 2026-12-11: GOES-East HRIT through an RTL-SDR, with SatDump on the same 24-core host, about 150 GB of output and 28,563 PNGs. Ingest ran with the default `SATDS_INGEST_WORKERS=4` and Compose limits of 4 CPUs and 2 GB.

| Measure | Result |
|---|---|
| Full backfill | 28,563 products in 53 min (about 9 images/s), 0 errors, ingest peak memory about 0.5 GB |
| Derivatives | 6.0 GB (about 4% of source) |
| Full tree walk per pass | about 0.5 s |
| New file → visible in API | 31–32 s (30 s settle interval + about 2 s processing) |

SatDump's decoder was sampled every 10 s from `:8080/api`, during the backfill and for 30 minutes afterwards as the no-load baseline. The baseline was taken after the backfill rather than before it, because the backfill began as soon as the stack started.

| SatDump | During backfill (53 min) | Baseline (30 min) |
|---|---|---|
| Median Viterbi BER | 0.0332 | 0.0344 |
| p95 Viterbi BER | 0.0491 | 0.0565 |
| Median SNR | 4.63 dB | 4.54 dB |
| Lock losses | 0 | 0 |

Median BER under load was within 4% of the baseline, inside the ±20% acceptance limit, with no lock losses, so the default worker count is safe on this host.

## Development

The project is managed with [uv](https://docs.astral.sh/uv/) and needs Python 3.12.

```sh
uv sync                              # install the app and the dev tools
uv run pre-commit install            # once per clone: install the commit hook
uv run pytest                        # run the tests
uv run pre-commit run --all-files    # run every hook on the whole repo
```

### Linting and formatting

[Ruff](https://docs.astral.sh/ruff/) lints and formats the Python code. Its settings are in `pyproject.toml` and its version is pinned in `uv.lock`. Run it as `uv run ruff`, not `uvx ruff`, so you get the pinned version:

```sh
uv run ruff check --fix .    # lint, applying safe fixes
uv run ruff format .         # format
```

The commit hook runs both on the staged Python files. Git worktrees share the hook, so they are covered by the one install.

- **When the hook changes a file, the commit fails.** Review the change, stage it and commit again.
- **A file with both staged and unstaged changes can't be fixed by the hook.** The commit fails with "Stashed changes conflicted with hook auto-fixes" and the file is left as it was. Stage or stash the rest of the file, or run the two commands above on it yourself.
- **The hook needs `uv` on `PATH`.** A git GUI or editor that can't find it fails the commit with "Executable `uv` not found".

Hooks are listed in `.pre-commit-config.yaml`. Its header explains how to add one for another file type.

### Blame

One commit reformatted the whole codebase. To keep it out of `git blame`, run this once per clone:

```sh
git config blame.ignoreRevsFile .git-blame-ignore-revs
```

With that set, `git blame` fails on a checkout from before `.git-blame-ignore-revs` existed. Unset it, or pass `--ignore-revs-file ""`, for those.
