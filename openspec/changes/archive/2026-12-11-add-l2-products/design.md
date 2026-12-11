# Design

## Context

See `proposal.md` for the motivation, and `specs/` for the required behavior. These facts about the current code shape the approach:

- **Walk.** `ingest.walk()` lists only `IMAGES/`. `WalkResult` tracks one `images_ok` flag and a set of `(satellite, sector)` pairs that were listed successfully. The delete guard in `Ingestor.update_index` uses both.
- **Schema.**
  - `scans` has one row per directory (`dir_relpath UNIQUE`). Nothing makes `(satellite, sector, start_time)` unique, so an `L2/` directory and an `IMAGES/` directory with the same name can coexist as two rows.
  - `products.kind` is free text. Products are unique on `(scan_id, key)`.
- **Derivatives** are written to `<cache>/derivatives/<sat>/<sector>/<ts>/<key>.<variant>.<mtime>.webp`. The path has no root component, and keys from the two roots can't collide (see D2), so L2 needs no layout change.
- **Read queries and routes are scan-first.**
  - `get_scan` and `get_product` match on `(sat_slug, sector_slug, start_time)` and return one row.
  - `list_scans` and `neighbor_scan` work on scan rows.
  - The routes are `/{sat}/{sector}/{ts}/?product=` and `/img/{sat}/{sector}/{ts}/{key}/…`. URL builders live only in `web/urls.py`.
- **The real L2 data** has these properties:
  - 8-bit `L` PNGs, either 1086² or 5424².
  - 0 means no data.
  - `product.cbor` carries no calibration.
  - SatDump's per-product LUTs are 256×10 RGB strips in `/usr/share/satdump/resources/lut/goes/abi/L2/`, mapping a value to the color in column *v*.

## Goals / Non-Goals

**Goals:**
- No schema migration. Existing imagery rows and derivatives keep working, and only their URLs change.
- One code path for every product kind from walk to derivative. Derived products differ only in filename parsing and one colorize step in the worker.
- Product-first read queries that never depend on which root a row came from.

**Non-Goals:**
- Physical values, units or labeled legends. That would need NOAA's HRIT quantization tables.
- Map projection or overlays from `product.cbor`.
- Per-root freshness, a separate "L2 stale" flag, and any new setting.
- Regenerating derivatives when a vendored LUT changes later (see Risks).

## Decisions

### D1. `L2/` is a second walk root; the root is implied by `dir_relpath`

`walk()` iterates `("IMAGES", "L2")` with the same satellite → sector → scan logic, and gives each root its own filename parser.

`WalkResult` changes:
- `images_ok` becomes `ok_roots: set[str]`.
- `listed_sectors` becomes a set of `(root, satellite, sector)`.

Existing rows get their root from the first segment of `scans.dir_relpath`, so the index needs no new column.

The delete guard removes a missing row only if all three hold: its root is in `ok_roots`, its `(root, sat, sector)` was listed, and its scan directory isn't in `failed_scans`. The fraction check stays global.

A missing `L2/` is normal: that root just isn't in `ok_roots`. `validate_settings` still requires `IMAGES/`.

*Alternatives:*
- A `source` column on `scans`, which needs a migration. It adds nothing the relpath doesn't already say.
- Merging both directories into one scan row, keyed by `(sat, sector, start_time)`. That means a migration and a unique-key change, and it gets awkward when one root's directory disappears.

### D2. Root-specific parsers, and a derived-product table in `naming.py`

`parse_product_file(filename)` becomes root-aware:
- `parse_image_file` is today's behavior.
- `parse_l2_file` matches `^G\d{2}_([A-Z]+)_\d{8}T\d{6}Z\.png$`.

Because bands are digits and L2 names are letters, and each root accepts only its own pattern, `(sat, sector, key, start_time)` identifies at most one product. That holds even though the database can't enforce it.

`DERIVED_PRODUCTS` maps each code to a description and LUT file. The key is the lowercased code. The display name is the code (`TPW`), with the long name as the description, the way bands show `Band 13` plus a description.

| Code | Description | LUT |
|---|---|---|
| ACHA | Cloud Top Height | `acha.png` |
| ACHT | Cloud Top Temperature | `acht.png` |
| DSI | Derived Stability Index (CAPE) | `dsi-cape.png` |
| TPW | Total Precipitable Water | `tpw.png` |
| LST | Land Surface Temperature | `lst.png` |
| SST | Sea Surface Temperature | `sst.png` |
| RRQPE | Rainfall Rate | `rrqpe.png` |

Unknown codes get `description = ""` and no LUT.

Derived keys could in theory collide with a composite slug, for example a SatDump composite literally named `tpw`. No real composite name comes close. `get_product` still orders deterministically (bands, then composites, then derived) so lookups can't be ambiguous.

### D3. Colorize in the worker, at full resolution, before resizing

`Job` gains `lut: str | None`, the absolute path of the LUT PNG. The main process resolves it from `DERIVED_PRODUCTS`, so the worker still has no DB access.

`make_derivatives` with a LUT:
1. Read row 5 of the strip as 256 RGB triples.
2. Build an RGBA palette where index 0 has alpha 0 and every other index has alpha 255.
3. Attach it to the decoded `L` image as `P` mode, then `convert("RGBA")`.
4. Hand the result to the existing `_resized`/WebP path.

The output is RGBA WebP, which the pipeline already handles for composites.

Pillow 13 resamples RGBA with premultiplied alpha in both `reduce()` and `thumbnail(LANCZOS)`. A check on a 0/200 test image gave no off-color pixels from `reduce`. `thumbnail` gave two, both at alpha ≤ 22, which is rounding at the edge. That's why the spec scenario applies to pixels that are at least half opaque.

*Implementation finding:* Lanczos rings at no-data edges. In a 3000² 0/200 test, about 1.2k fully opaque display pixels came out brightened by up to 11 levels: the same hue, but a misstated value. Colorized products therefore resample with `Image.Resampling.BOX` (after the integer `reduce()`). That keeps every at-least-half-opaque pixel within 1 level of the table color. Imagery keeps Lanczos.

Lossy WebP (quality 80) adds up to about 14 levels of color error, separately from resampling. Lossless WebP would remove it, but it makes the ACHT and SST display images 3–4× larger (about 4.6 MB versus 1.3 MB). Lossy encoding was kept (decided 2026-12-11), and the spec scenario was worded to match: the "within rounding" property applies to the resampled image before encoding, and is tested there. The written files are tested for transparency and for having no intermediate-value colors.

Peak memory for a 5424² product is about 118 MB of RGBA, the same as existing Full Disk RGBA composites.

*Alternatives:*
- Resizing the grayscale image first and colorizing after. That blends values across no-data edges and produces false colors.
- Using `NEAREST` resampling. It's fast, but the thumbnails alias.
- Using SatDump's `_transparent` LUT variants. They exist only for SST and LST. Setting index 0 to transparent ourselves covers every product the same way.

### D4. Vendor the opaque LUTs once, under `web/static/lut/`

The seven LUT PNGs from D2 are copied into `src/sat_datasite/web/static/lut/`. A `NOTICE` there credits SatDump and names its license (GPL-3.0) and source path.

That single copy serves two purposes:
- The worker resolves the path through `naming.lut_path(code)`, which is relative to the package.
- The detail page shows the strip as the color scale through the existing `/static` mount (`/static/lut/tpw.png`), stretched horizontally. Index 0 is 1/256 of the strip, which isn't worth cropping.

The scale is labeled only "low" and "high" (source value 0 → 255).

*Alternatives:*
- Reading `/usr/share/satdump` at runtime. It isn't in the container image.
- Extracting the colors into a Python table. That's harder to audit against upstream, and it still needs an image or CSS gradient for the legend.

### D5. URL scheme and routes

Pages:

| Route | Shows |
|---|---|
| `GET /{sat}/{sector}/` | Sector product index |
| `GET /{sat}/{sector}/{key}/` | Product history, with `?date=&page=` |
| `GET /{sat}/{sector}/{key}/{ts}/` | Product image page |

Images:

| Route | Serves |
|---|---|
| `GET /img/{sat}/{sector}/{key}/{ts}/{thumb,display}.{version}.webp` | Derivatives |
| `GET /img/{sat}/{sector}/{key}/{ts}/original.{version}.png` | Original PNG |

JSON:

| Route | Returns |
|---|---|
| `GET /api/latest` | Unchanged shape, with new `page_url` |
| `GET /api/{sat}/{sector}/products` | Products, each with its newest image |
| `GET /api/{sat}/{sector}/products/{key}` | One product's images, with `?date=&page=` |
| `GET /api/{sat}/{sector}/times/{ts}` | Every visible product at that time, from both roots |

The old `/{sat}/{sector}/{ts}/`, `/api/{sat}/{sector}/scans` and `/api/{sat}/{sector}/{ts}` routes are deleted, with no redirects.

No two routes match the same path:
- Pages differ in segment count, and each page route ends in `/`.
- The JSON routes use the literal segments `products` and `times`, so a product key is never read as a timestamp or the other way round.
- Bad timestamps return 404 through `ts_from_slug`, as today.

`urls.py` gets these builders:
- `sector_url(row)`
- `product_url(row, **params)`, for history
- `image_page_url(row)`
- `image_url(row, variant)`, with the new order

`scan_url` is removed. The old `sector_url(..., product=)` filter usage goes away.

### D6. Product-first read queries in `db.py`

Every lookup joins `products` to `scans` and filters on `(s.satellite, s.sector, p.key)`, plus `s.start_time` where needed. None of them care which root a row came from.

| Function | Status | Purpose |
|---|---|---|
| `get_product(sat_slug, sector_slug, key, start_time)` | changed | Argument order follows the URL; adds deterministic ordering (D2) |
| `list_product_images(satellite, sector, key, date, limit, offset)` | new | Product history |
| `neighbor_image(satellite, sector, key, start_time, direction)` | new | Replaces `neighbor_scan` |
| `nearest_images(satellite, sector, start_time)` | new | For each sector product, the visible image nearest to `start_time` (ties go to the older one) |
| `sector_product_index(satellite, sector)` | new | Each product with its newest visible image |
| `products_at(satellite, sector, start_time)` | new | Union across both roots' scan rows |

`nearest_images` is two `LIMIT 1` lookups per product, one at or before `start_time` and one after, using `products_by_key` and `scans_by_sector`. A sector has about 30 products, so that's about 60 indexed point queries per page view, which is trivial for SQLite. A window-function version is possible later if it ever matters.

Removed: `list_scans`, `get_scan`, `scan_products`, `products_for_scans`, `neighbor_scan` and `pick_product_key`. `pick_product_key` stays if the overview still uses it.

The display order everywhere is bands by number, then composites by name, then derived by code. One SQL `ORDER BY` expression serves all of them.

### D7. Freshness, overview and settings unchanged

- `last_received` already groups by `(satellite, sector)`, so L2 files count toward GOES-19 Full Disk, as the proposal accepts.
- `latest_default_images` keeps its logic. One fix is needed in its fallback, `newest_any_product`, which orders by `kind DESC` to put composites before bands at equal time. Alphabetically `band < composite < derived`, so that order would put derived products first. It switches to the shared explicit kind order from D6, with composite before band before derived in this fallback, so that imagery is preferred whenever a timestamp has both.
- `SATDS_DEFAULT_PRODUCTS` can name a derived key such as `tpw` if someone wants that.

### D8. Tests

- **Fixtures.** `build_tree()` gains an `L2/GOES-19/Full Disk/` tree:
  - TPW at `2026-12-11_10-00-20`, a timestamp shared with band 13.
  - ACHA at an L2-only `2026-12-11_10-40-20`.
  - An unknown `G19_XYZ_…png`.
  - `product.cbor`.
  - A misplaced `G19_13_…png`.

  Expected counts become 13 product files, 12 ready and 1 error, and they're updated where tests assert them.
- **Colorization.** A unit test runs `make_derivatives` on a 0/200 L image with a real vendored LUT.
- **Delete guard.** A test removes `L2/` and checks that imagery removals still apply while derived rows are kept.
- **Web.** Web and README tests move to the new routes. `ROUTE_EXAMPLES` gets an entry per new route.

## Risks / Trade-offs

- **[Risk] A vendored LUT is later edited, but existing derivatives keep the old colors.** The derivative version is the source mtime only. → We accept this. Changing a LUT means deleting the derived derivatives, or bumping the version scheme. Note it in AGENTS.md.
- **[Risk] Rolling back to the previous version deletes all derived products.** The old walk doesn't see `L2/`, and derived products are about 7% of the index, under the default 10% delete guard. → Harmless: they come back when this version is redeployed, after a few minutes of backfill.
- **[Risk] An L2-only outage is hidden from the stale flag while imagery keeps arriving.** → Accepted in the proposal. It can be split later.
- **[Risk] A composite slug could someday equal a derived key.** → Ordering is deterministic (D2), and a `naming` test asserts that every `DERIVED_PRODUCTS` key differs from the slugs of the composite names seen in real data.
- **[Trade-off] The color scale has no numbers,** so it's useful for "more or less" but not for reading values. → If NOAA's HRIT L2 scaling tables turn up, labels can be added without changing URLs or the pipeline.
- **[Trade-off] The product switcher runs about 60 small queries per page view.** → Fine at this scale (about 31k products, LAN use).
- **[Trade-off] Every bookmark and cached image URL changes once.** → The user accepted this for a project still in development.

## Migration Plan

1. Deploy. `migrate()` has nothing new to apply.
2. On the first pass, ingest walks `L2/` and queues about 2.1k derived products. That's a few minutes at 4 workers; ACHT and SST at 5424² dominate.
3. Existing imagery derivatives stay on disk. Only the URLs that point at them change, so nothing is regenerated.
4. Rollback: redeploy the previous image. Derived rows are removed on its first pass (see Risks). Imagery is unaffected.
