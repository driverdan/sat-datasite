# Proposal

## Why

SatDump already saves about 30k EMWIN images (4.2 GB over 27 days) and about 2.2k NWS charts sent over LRIT, but the viewer ignores both:

- EMWIN: NWS radar mosaics every 15 minutes, GOES/Himawari/Meteosat imagery, and WPC/SPC/NHC/OPC analysis and forecast charts.
- LRIT: the loose `IMAGES/*.lrit.gif` files.

These are some of the most readable products the station receives. They're finished images, so they need no colorizing or calibration, and the existing derivative pipeline can carry them. They don't fit the satellite → sector → scan model, though. EMWIN folders are flat, one directory holds thousands of files, and a "product" is an NWS product ID rather than an ABI band. So they get their own section of the site.

## What Changes

- **Index two new sources** into a separate index of "EMWIN images":
  - Files in `EMWIN/<folder>/` named `Z_<TTAAii><CCCC><DDHHMM>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<priority>-<PRODUCTID>.{GIF,JPG,PNG}`. All 30,205 real image files matched this pattern on 2026-12-11.
  - `IMAGES/<YYYYMMDDhhmmss>-<name>.lrit.gif` (LRIT charts).
  - `EMWIN/Text/` and other non-image files are ignored. A missing `EMWIN/` is not an error.
- **A product is identified by its NWS product ID** (`RADALLAK`, `G10FDIUS`…) or by its LRIT chart name (`pac24_latestBW`). One table maps the known products (59 today) to a URL key, a display name and a **subject**. Unknown IDs still appear, under their raw ID, in subject "Other".
  - The four WPC surface analysis IDs `IMGFNT00/06/12/18` map to one product, so its history steps every 6 hours.
- **An image's time is the 14-digit KWIN timestamp,** not the WMO `DDHHMM`, which wraps every 12 hours. About 2% of EMWIN files share a product and timestamp but are different images. Only the sequence number tells them apart, so **EMWIN image IDs always include it**: `20261120T211529Z-002141`. LRIT charts never collide and use the bare timestamp.
- **A new site section at `/emwin/`:**
  - `/emwin/`: a catalog grouped by subject (Radar, Satellite, Surface analysis, Marine, Hazards & outlooks, Precipitation forecasts, Other), with each product's newest image.
  - `/emwin/{key}/`: one product's history, newest first, filterable by date and paged.
  - `/emwin/{key}/{id}/`: one image, with older and newer links and a link to the original.
  - `/img/emwin/{key}/{id}/{thumb,display}.{version}.webp` and `/img/emwin/{key}/{id}/original.{version}.{gif,jpg,png}`.
  - JSON: `/api/emwin/products` and `/api/emwin/products/{key}`.
  - The site header gets navigation between GOES imagery and EMWIN.
- **Same rules as the existing index:**
  - Settle-time gating, a ready-only visibility rule, atomic WebP derivatives, decode-error retry with backoff, and startup recovery.
  - Removal of deleted sources behind the delete guard. For EMWIN, both the listing check and the bulk-removal fraction apply per directory (each `EMWIN/` folder, and `IMAGES/` for LRIT), separately from imagery.
- **Palette images** (most radar mosaics and line charts) get a lossless display derivative, so text and lines stay sharp. Thumbnails, and all imagery derivatives, are unchanged.
- **Freshness:** the status panel and `/api/status` gain an EMWIN entry: when an EMWIN file was last received, and whether that's stale. A new setting, `SATDS_STALE_MINUTES_EMWIN`, sets the threshold (default 45).

## Capabilities

### New Capabilities

- `emwin-images`: discovering, identifying, processing and browsing EMWIN and LRIT chart images. Covers filename parsing, the product and subject table, image identity including collisions, the delete guard for these sources, the `/emwin/` pages, their image routes and JSON API.

### Modified Capabilities

- `imagery-ingest`: Scan discovery says loose files directly under `IMAGES/` are not imagery scans. It now names `.lrit.gif` charts as belonging to `emwin-images`, so the two specs don't conflict.
- `receiver-status`: The status JSON API adds an EMWIN object. A new requirement adds an EMWIN freshness entry to the status panel, alongside the per-satellite/sector feeds.
- `app-configuration`: Environment-based configuration adds the EMWIN staleness threshold.

## Impact

- **Code:**
  - `naming.py`: EMWIN and LRIT filename patterns, the product/subject table and image ID format. This keeps the rule that it is the only module that knows SatDump's formats.
  - `db.py`: an append-only migration adding an `emwin_images` table, plus read queries.
  - `ingest.py`: walks `EMWIN/*/` and the top of `IMAGES/`, updates the index with the per-directory guard, and schedules jobs across both indexes.
  - `derivatives.py`: lossless display WebP for palette sources. `Job` gains a target table.
  - `status.py`, `config.py`: the EMWIN feed and setting.
  - `web/app.py`, `web/urls.py`, new templates, a navigation change in `base.html`.
- **Docs:** the README route and settings tables and `ROUTE_EXAMPLES`. AGENTS.md gets EMWIN facts (flat folders, the KWIN-time vs. `DDHHMM` trap, the sequence-number collisions, truncated files) and the updated fixture description.
- **Data:**
  - A backfill of about 32k small images. Sources average about 130 KB and the largest is 2,448×1,584, so this takes minutes, not the imagery backfill's hour.
  - About 52 files never become visible because they don't decode: 4 truncated EMWIN files and 48 of 2,242 LRIT GIFs (2.1%), as of 2026-12-11.
  - Expect roughly 1–2 GB of derivatives.
  - Existing imagery URLs and derivatives are unaffected.
- **Tests:** `build_tree()` gains an `EMWIN/` tree and a valid `.lrit.gif`. Imagery counts stay the same; EMWIN counts are asserted separately.
- **Out of scope:**
  - EMWIN text bulletins (separate TODO).
  - Animation loops.
  - Deduplicating products that appear in both sources, such as NHC's Caribbean analysis as `CSA001US` and `CAR_latest`.
  - Parsing the valid time printed inside images.
