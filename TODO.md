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
- [ ] **EMWIN images:** about 30k GIF/JPG files (NWS radar; GOES, Himawari and Meteosat imagery). Low–medium effort.
- [ ] **Admin messages:** NOAA channel notices. Seen during the data survey but not yet considered as a feature.

## Operations

- [ ] **Retention policy:** nothing deletes old SatDump output. At about 5.5 GB/day with 1.3 TB free (as of 2026-12-11), the disk fills in roughly 7–8 months.
  - Decide what to keep and for how long, and whether this app or a separate job does the deleting.
  - The app already removes derivatives when their source disappears. Bulk deletions go through the delete guard (`SATDS_DELETE_GUARD_FRACTION`).

## Public hosting

The scope so far is LAN first, public later.

- [ ] Authentication or read-only hardening.
- [ ] Rate limiting.
- [ ] CDN or static offload. Full-resolution originals are up to 42 MB each.
- [ ] Possibly a separate host for the public site.

## Viewer features left out of v1

- [ ] Animations and loops.
- [ ] Zoomable tiles or deep zoom.
- [ ] Map projections and overlays. These need `product.cbor` (calibration and projection), which v1 doesn't parse.
- [ ] Real-time push (WebSockets or SSE) instead of periodic refresh.

## Tuning

- [ ] Thumbnail and display sizes (`SATDS_THUMB_SIZE`, `SATDS_DISPLAY_SIZE`) and WebP quality (the `WEBP_QUALITY` constant in `derivatives.py`), after looking at real output.
- [ ] Staleness thresholds per sector (`SATDS_STALE_MINUTES_*`), especially for Mesoscale, whose coverage is intermittent.
