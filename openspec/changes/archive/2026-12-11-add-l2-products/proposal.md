# Proposal

## Why

SatDump already writes GOES-19 Level 2 (derived) products to `L2/`, but the viewer ignores them. That's about 2.1k images (4.6 GB) of cloud top height and temperature, stability, precipitable water, and sea and land surface temperature. They're 8-bit grayscale data fields with value 0 meaning "no data", so shown raw they're hard to read. SatDump ships a color table for each one. The imagery pipeline can carry these products with modest changes. Each L2 product arrives about hourly in whichever scan directory is current, so the viewer should be browsable product-first rather than scan-first.

## What Changes

- **Ingest a second root, `L2/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/`,** with the same layout rules as `IMAGES/`.
  - Files named `G<NN>_<NAME>_<timestamp>.png` (ACHA, ACHT, DSI, TPW, SST, LST, and RRQPE when it appears) are indexed as a third product kind, **derived**, under the same satellite and sector as the imagery (for example GOES-19 / Full Disk).
  - A missing `L2/` directory is not an error.
- **Colorize derived products** with SatDump's per-product color tables (256-entry LUTs, vendored into this repo with GPL-3 attribution).
  - Colorization happens at full resolution, before resizing, so that no-data edges don't produce false colors.
  - Thumbnail and display derivatives are colorized. The original route still serves the byte-identical grayscale source.
  - The detail page shows the product's color scale as an unlabeled gradient. SatDump's output carries no physical units.
- **Delete guard is per root.** Removals are skipped for a satellite or sector whose directory in that root (`IMAGES/` or `L2/`) wasn't listed successfully.
- **BREAKING: URLs become product-first, timestamp last,** for all products. Old URLs are dropped; there are no redirects.
  - `/img/{sat}/{sector}/{product}/{ts}/{thumb,display}.{version}.webp` and `.../original.{version}.png`
  - `/{sat}/{sector}/{product}/{ts}/`: one product at one time, with older and newer links for that product.
  - `/{sat}/{sector}/{product}/`: that product's history, filterable by date. This replaces the `?product=` filter.
  - `/{sat}/{sector}/`: a product picker showing the newest image of each product.
- **Products are grouped** as Bands, Composites and Derived wherever they're listed. On the detail page, switching products jumps to that product's nearest image in time. Derived products rarely share a scan with imagery.
- **JSON endpoints follow the new scheme.** The scan endpoint keeps a time-based form that returns every visible product at that start time, from both roots.
- **README route table, `ROUTE_EXAMPLES` and URL builders** are updated to match.

## Capabilities

### New Capabilities

None. Derived products extend the existing ingest and viewer capabilities.

### Modified Capabilities

- `imagery-ingest`:
  - Discovery covers the optional `L2/` root.
  - Product identification adds the derived kind.
  - Derivative generation colorizes derived products.
  - The delete guard applies per root.
- `imagery-viewer`:
  - URLs become product-first, timestamp last.
  - The detail page is addressed by product and time, and its older/newer navigation follows that product.
  - History is per product.
  - The sector page lists products, grouped by kind.
  - The overview's fallback order may include derived products.
  - Derived products show a color scale.
  - The JSON endpoints change shape.

## Impact

- **Code:**
  - `naming.py`: L2 filename pattern and product table.
  - `ingest.py`: second walk root, per-root delete guard.
  - `derivatives.py`: colorize with a LUT before resizing.
  - `db.py`: read queries keyed by product and time. Possibly a migration for the `kind` value and any per-product LUT reference. Scan identity stays one row per directory.
  - `web/app.py`, `web/urls.py`, templates: new routes and pages.
  - `config.py`: the startup check still requires `IMAGES/`; `L2/` stays optional.
- **New files:** vendored LUT PNGs or extracted tables, with a notice crediting SatDump (GPL-3).
- **Data:**
  - Backfill adds about 2.1k products, a few minutes of work.
  - Every existing derivative URL changes. Cached derivatives on disk can be reused, since only the URLs change, not the files.
- **Freshness:** L2 files count toward GOES-19 Full Disk "last received". An L2-only outage won't show as stale while imagery keeps arriving. This is accepted for now.
- **Tests:**
  - The `build_tree()` fixture gains an `L2/` tree: a derived product, an L2-only timestamp, and a timestamp shared with imagery.
  - URL, README and route tests are rewritten for the new scheme.
