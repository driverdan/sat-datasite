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

- [x] **Retention policy:** done in the OpenSpec change `add-retention-prune`. With `SATDS_RETENTION_DAYS` set, ingest deletes SatDump output older than that once a day, along with its index entries and derivatives. It is off by default. At 30 days the archive settles at about 185 GB (it grew by about 6.2 GB/day).
  - [ ] Different periods per kind of data. Full Disk composites are about 71% of the archive and can be regenerated from the bands, so a shorter period for them alone would let everything else last several times longer.
  - [ ] Keep derivatives after their sources are gone. Derivatives are about 4% of imagery source size, so the site could stay browsable for years without the originals. This reverses the "Removal of deleted sources" requirement, and a lost cache volume would then be unrecoverable.
  - [ ] The walk lists `EMWIN/Text/` on every pass, and that folder gains about 24k bulletins a day (about 730k at 30 days). Skip it in `_walk_emwin` if passes slow down; retention does its own listing.
  - [ ] Not verified: that SatDump recreates a satellite, sector or EMWIN folder that prune removed after it sat empty for a whole period.
  - EMWIN and LRIT add about 160 MB/day of source. Their derivatives are about 65% of source size, far more than imagery's ~4%, because palette displays are lossless WebP (Himawari's palette photos are the costliest).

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
