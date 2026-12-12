# sat-datasite

A web viewer for GOES imagery decoded by [SatDump](https://github.com/SatDump/SatDump) from a live GOES HRIT receiver.

It has two processes, built from one Docker image:

- **ingest** watches the SatDump output directory, which is mounted read-only. It indexes image products (`IMAGES/`) and, when present, Level 2 derived products (`L2/`: cloud top height and temperature, stability, precipitable water, sea and land surface temperature) in SQLite, and writes web-sized WebP derivatives to a cache volume. Derived products are 8-bit grayscale data, so their derivatives are colorized with SatDump's color tables (vendored in `src/sat_datasite/web/static/lut/`, GPL-3.0; see the `NOTICE` there).
- **web** serves the pages, the image files and a JSON API. It also shows live receiver status from SatDump's built-in HTTP server.

## Configuration

All settings are environment variables with the `SATDS_` prefix.

<!-- settings-table:start -->
| Variable | Default | Meaning |
|---|---|---|
| `SATDS_DATA_DIR` | `/data` | SatDump output directory (the one that contains `IMAGES/` and, optionally, `L2/`). Mounted read-only. |
| `SATDS_CACHE_DIR` | `/cache` | Writable directory for derivatives (`<cache>/derivatives`). |
| `SATDS_DB_PATH` | `/cache/index.sqlite3` | SQLite index database. |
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
| `SATDS_HEALTH_STALE_PASSES` | `8` | Ingest is unhealthy if no pass has completed within this many poll intervals. |
| `SATDS_STALE_MINUTES_FULL_DISK` | `90` | A Full Disk feed is stale after this many minutes without a new file. |
| `SATDS_STALE_MINUTES_MESOSCALE` | `45` | A Mesoscale feed is stale after this many minutes without a new file. |
| `SATDS_STALE_MINUTES_GOES18_FULL_DISK` | `240` | The GOES-18 Full Disk feed is stale after this many minutes without a new file. |
| `SATDS_STALE_MINUTES_EMWIN` | `45` | The EMWIN feed is stale after this many minutes without a new EMWIN file (radar comes every 15 minutes). LRIT charts don't count. |
<!-- settings-table:end -->

## Pages and API

URLs use natural keys only (satellite, sector, scan time, product), so they stay valid after the index is rebuilt. Slugs are lowercase with hyphens, for example `goes-19` and `full-disk`. Scan times use the form `20261211T145020Z`.

<!-- routes-table:start -->
URLs name the product first and the scan time last. `{key}` is a product key such as `band-13`, `abi-false-color` or `tpw`. `{ts}` is the scan start time, as in `20261211T100020Z`.

EMWIN images and the LRIT charts have their own section under `/emwin/`, with no satellite or sector. Their `{key}` is a product key such as `radallak`, `imgfnt` or `lrit-pac24`. An EMWIN image `{id}` is the issue time plus the 6-digit EMWIN sequence number, as in `20261120T211529Z-002141`, because two different images of one product can share an issue time. An LRIT chart `{id}` is the time alone, as in `20261120T120000Z`.

| Route | Returns |
|---|---|
| `GET /` | Latest image of each satellite/sector's default product. Refreshes every 60 s. |
| `GET /{sat}/{sector}/` | Every product of the sector, grouped as Composites, Derived and Bands, each with its newest image. |
| `GET /{sat}/{sector}/{key}/` | One product's history, newest first. Query: `date=YYYY-MM-DD`, `page=N`. |
| `GET /{sat}/{sector}/{key}/{ts}/` | One product at one time, with older and newer links for that product, a switcher to every other product at its nearest time, and a color scale for derived products. |
| `GET /{sat}/{sector}/{key}/loop/` | Animated loop of the product's last N images, played in the browser. Live (follows new images) unless `end={ts}` anchors it at that image. Query: `frames=1..48` (default 24; the page offers 12, 24 and 48). |
| `GET /img/{sat}/{sector}/{key}/{ts}/{thumb,display}.{version}.webp` | Derivative image, cached for a year (`immutable`). An out-of-date version redirects (302) to the current one. Derived (L2) products are colorized. |
| `GET /img/{sat}/{sector}/{key}/{ts}/original.{version}.png` | Original PNG, byte-identical (grayscale for derived products). Cached for one day. |
| `GET /emwin/` | EMWIN and LRIT products grouped by subject (Radar, Satellite, Surface analysis, Marine, …), each with its newest image. |
| `GET /emwin/{key}/` | One EMWIN product's history, newest first. Query: `date=YYYY-MM-DD`, `page=N`. |
| `GET /emwin/{key}/{id}/` | One EMWIN image with its issue time and older and newer links. |
| `GET /emwin/{key}/loop/` | Animated loop of an EMWIN product, as for imagery. Query: `frames=1..48`, `end={id}`. |
| `GET /img/emwin/{key}/{id}/{thumb,display}.{version}.webp` | EMWIN derivative image; caching and redirects as for imagery. |
| `GET /img/emwin/{key}/{id}/original.{version}.{gif,jpg,png}` | Original EMWIN or LRIT file, byte-identical, with its own extension. Cached for one day. |
| `GET /api/latest` | JSON: latest default-product image per satellite/sector. |
| `GET /api/{sat}/{sector}/products` | JSON: the sector's products, each with its newest image. |
| `GET /api/{sat}/{sector}/products/{key}` | JSON: one product's images, paginated. Same query parameters as the history page. |
| `GET /api/{sat}/{sector}/products/{key}/loop` | JSON: the product's last N images, oldest first, as loop frames (`id`, `time`, `label`, `page_url`, `width`, `height`, `thumb`, `display`). Query: `frames=1..48` (default 24), `end={ts}` to end at that image. |
| `GET /api/{sat}/{sector}/times/{ts}` | JSON: every product at one scan time, from both `IMAGES/` and `L2/`, with thumbnail, display and original URLs. |
| `GET /api/emwin/products` | JSON: EMWIN products with subject, display name and newest image. |
| `GET /api/emwin/products/{key}` | JSON: one EMWIN product's images, paginated. Same query parameters as its history page. |
| `GET /api/emwin/products/{key}/loop` | JSON: loop frames of one EMWIN product, in the same shape. Query: `frames=1..48`, `end={id}`. |
| `GET /api/status` | JSON: receiver lock state, SNR, BER, and last-received time and stale flag per satellite/sector. |
| `GET /partials/overview`, `GET /partials/status` | HTML fragments used for auto-refresh. |
| `GET /healthz` | `200` when the index database can be read, otherwise `503`. |
<!-- routes-table:end -->

Product keys are `band-<n>` for single ABI bands. For composites, the key is a slug of the composite name, such as `abi-false-color`. `{version}` is the source file's modification time in nanoseconds. Clients should take image URLs from the pages or the API instead of building them.

## Deployment

You need Docker with Compose v2.24 or newer, and SatDump running on the same host with `--http_server 0.0.0.0:8080`.

1. Create the env file and point it at the SatDump output directory, as an absolute path:

   ```sh
   cp .env.example .env
   # edit .env: SATDUMP_OUTPUT=/home/<you>/live_output, and optionally SATDS_PORT
   ```

   If `SATDUMP_OUTPUT` is unset or the path doesn't exist, Compose refuses to start. It never mounts an empty directory in its place. Set `APP_UID`/`APP_GID` to a user that can read the SatDump files (default 1000).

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
- `ingest` walks `/data/IMAGES` and `/data/L2` every `SATDS_POLL_SECONDS`, and writes derivatives and the index to the `satds-cache` volume. It is limited to 4 CPUs, 2 GB of memory and a low block-I/O weight, so the backfill doesn't starve the live SatDump decoder. A stop signal lets in-flight images finish (up to 20 s); anything left over is requeued.
- Health checks: `web` uses `GET /healthz`. `ingest` uses `sat-datasite ingest-health`, which fails if no pass has completed in `SATDS_HEALTH_STALE_PASSES × SATDS_POLL_SECONDS`.

### Delete guard

When source files disappear (for example after you delete old SatDump output), ingest removes them from the index and deletes their derivatives. It skips removals in a pass when:

- the root (`IMAGES/` or `L2/`), or the satellite/sector directory holding them in that root, is missing or unreadable (only that root's or sector's products are kept), or
- more than `SATDS_DELETE_GUARD_FRACTION` (default 10%) of indexed products would be removed at once (then nothing is removed).

When this happens, the log shows `delete guard: N of M indexed products are missing ...`. If the deletion was intentional, allow it for one run:

```sh
docker compose stop ingest
docker compose run --rm -e SATDS_DELETE_GUARD_FRACTION=1 ingest ingest --once
docker compose start ingest
```

### Reset

```sh
docker compose down -v     # removes the index and derivatives volume; source data is never touched
docker compose up -d       # rebuilds everything; page and image URLs stay the same
```

## Measured on the reference station

These were measured on 2026-12-11: GOES-East HRIT through an RTL-SDR, with SatDump on the same 24-core host, about 150 GB of output and 28,563 PNGs. Ingest ran with the default `SATDS_INGEST_WORKERS=4` and Compose limits of 4 CPUs and 2 GB.

| Measure | Result |
|---|---|
| Full backfill | 28,563 products in 53 min (about 9 images/s), 0 errors, ingest peak memory about 0.5 GB |
| Derivative cache | 6.0 GB (about 4% of source) |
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
