# TODO

v1 (GOES imagery and receiver status) is done. These items were identified while planning it and are still open.

## Other product types

These are already in the SatDump output. Each is a candidate for its own change.

- [ ] **EMWIN text:** about 46k bulletins (NWS forecasts, observations, warnings). Needs parsing of WMO headers. Medium value, medium effort.
- [ ] **DCS gauge data:** JSON messages from the 5 tracked DCPs (river/lake gauges, with name, lat/lon and sensor readings). Show them as charts. Niche, low–medium effort.
  - Don't trust SatDump's `data_values`: one message had the station coordinates under "Voltage - battery". Use `data_ascii` plus the DCP metadata instead.
  - Check first whether SatDump caps or rotates DCS output. `DCS/` held exactly 1,000 files covering about 17 days, which limits how much history is available.
- [x] **L2 products:** ACHA, ACHT, DSI, TPW, LST, SST (GOES-19 Full Disk, about 4.6 GB). Done in the OpenSpec change `add-l2-products`: indexed under their sector as kind `derived`, colorized with SatDump's LUTs, and browsable product-first.
  - Still open: the color scale has no units, because SatDump's output carries no calibration. Labels need NOAA's HRIT L2 quantization tables.
- [x] **EMWIN images:** about 30k GIF/JPG/PNG files (NWS radar and charts; GOES, Himawari and Meteosat imagery). Done in the OpenSpec change `add-emwin-images`, with the LRIT charts in `IMAGES/*.lrit.gif` included: an `/emwin/` section grouped by subject, with per-product history and image pages.
  - [ ] Cross-source dedupe: `CSA001US` (EMWIN) and `CAR_latest` (LRIT) are the same Caribbean surface analysis, shown as two products.
  - [ ] Radar: a switcher between the 15 regional radar products. (Loops of recent frames are done; see `add-image-loops`.)
- [ ] **Admin messages:** NOAA channel notices. Seen during the data survey but not yet considered as a feature.

## Operations

- [ ] **Retention policy:** nothing deletes old SatDump output. At about 5.5 GB/day with 1.3 TB free (as of 2026-12-11), the disk fills in roughly 7–8 months.
  - EMWIN and LRIT add about 160 MB/day of source (4.4 GB as of 2026-12-11). Their derivatives are about 65% of source size, far more than imagery's ~4%, because palette displays are lossless WebP (Himawari's palette photos are the costliest). Estimated ~2.3 GB of EMWIN derivatives for the current archive.
  - Decide what to keep and for how long, and whether this app or a separate job does the deleting.
  - The app already removes derivatives when their source disappears. Bulk deletions go through the delete guard (`SATDS_DELETE_GUARD_FRACTION`).

## Public hosting

The scope so far is LAN first, public later.

- [ ] Authentication or read-only hardening.
- [ ] Rate limiting.
- [ ] CDN or static offload. Full-resolution originals are up to 42 MB each.
  - Loops load every frame's display image: a 48-frame Full Disk ABI False Color loop is about 20 MB on first view. A size between thumbnail and display would cut this.
- [ ] Possibly a separate host for the public site.

## Viewer features left out of v1

- [x] Animations and loops. Done in the OpenSpec change `add-image-loops`: `/{sat}/{sector}/{key}/loop/` and `/emwin/{key}/loop/` play a product's last N frames (live or anchored with `?end=`) in a browser player.
  - Still open: time-period windows, rock mode, and the loop controls sitting below the fold on smaller screens (the stage uses the image page's 85vh cap).
- [ ] Zoomable tiles or deep zoom.
- [ ] Map projections and overlays. These need `product.cbor` (calibration and projection), which v1 doesn't parse.
- [ ] Real-time push (WebSockets or SSE) instead of periodic refresh.

## Tuning

- [ ] Thumbnail and display sizes (`SATDS_THUMB_SIZE`, `SATDS_DISPLAY_SIZE`) and WebP quality (the `WEBP_QUALITY` constant in `derivatives.py`), after looking at real output.
- [ ] Staleness thresholds per sector (`SATDS_STALE_MINUTES_*`), especially for Mesoscale, whose coverage is intermittent.
