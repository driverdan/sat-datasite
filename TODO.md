# TODO

v1 (GOES imagery and receiver status) is done. These items were identified while planning it and are still open.

## Other product types

These are already in the SatDump output. Each is a candidate for its own change.

- [x] **DCS gauge data:** JSON messages from the 5 tracked DCPs (four water-level gauges and a rain gauge). Done in the OpenSpec change `add-dcs-gauges`: `/dcs/` shows each station's current value and a chart of one value per day over the last 30 days. `DCS/` is not capped or rotated.
  - [ ] The day's range on level charts. The last reading of the day hides a crest: Friar Branch peaked at 6.24 ft on 2026-12-07 and ended the day at 3.67 ft. The readings are all stored.
  - [ ] Local time for the day boundary. Days are UTC days, so a rain "day" ends at 19:00 Eastern. A time-zone setting would be site-wide.
  - [ ] The two Tennessee River gauges 30 m apart (`244412c2`, `244eb368`) could share a chart.
  - [ ] Battery voltage and the other groups of a message are not read.
  - [ ] A retention rule for `DCS/`, which grows by about 120 MB a year.
- [x] **L2 products:** ACHA, ACHT, DSI, TPW, LST, SST (GOES-19 Full Disk, about 4.6 GB). Done in the OpenSpec change `add-l2-products`: indexed under their sector as kind `derived`, colorized with SatDump's LUTs, and browsable product-first.
  - Still open: the color scale has no units, because SatDump's output carries no calibration. Labels need NOAA's HRIT L2 quantization tables.
- [x] **EMWIN images:** about 30k GIF/JPG/PNG files (NWS radar and charts; GOES, Himawari and Meteosat imagery). Done in the OpenSpec change `add-emwin-images`, with the LRIT charts in `IMAGES/*.lrit.gif` included: an `/emwin/` section grouped by subject, with per-product history and image pages.
  - [ ] Cross-source dedupe: `CSA001US` (EMWIN) and `CAR_latest` (LRIT) are the same Caribbean surface analysis, shown as two products.
  - [ ] Radar: a switcher between the 15 regional radar products. (Loops of recent frames are done; see `add-image-loops`.)
- [ ] **Admin messages:** NOAA channel notices. Seen during the data survey but not yet considered as a feature.

## Operations

- [x] **Retention policy:** done in the OpenSpec change `add-retention-prune`. With `SATDS_RETENTION_DAYS` set, ingest deletes SatDump output older than that once a day, along with its index entries and derivatives. It is off by default. At 30 days the archive settles at about 185 GB (it grew by about 6.2 GB/day).
  - [ ] Different periods per kind of data. Full Disk composites are about 71% of the archive and can be regenerated from the bands, so a shorter period for them alone would let everything else last several times longer.

## Public hosting

The scope so far is LAN first, public later.

- [ ] Rate limiting.
- [ ] CDN or static offload. Full-resolution originals are up to 42 MB each.
  - Loops load every frame's display image: a 48-frame Full Disk ABI False Color loop is about 20 MB on first view. A size between thumbnail and display would cut this.

## Viewer features left out of v1

- [ ] Zoomable tiles or deep zoom.
- [ ] Map projections and overlays. These need `product.cbor` (calibration and projection), which v1 doesn't parse.
- [ ] Real-time push (WebSockets or SSE) instead of periodic refresh.

## Tuning

- [ ] Thumbnail and display sizes (`SATDS_THUMB_SIZE`, `SATDS_DISPLAY_SIZE`) and WebP quality (the `WEBP_QUALITY` constant in `derivatives.py`), after looking at real output.
- [ ] Staleness thresholds per sector (`SATDS_STALE_MINUTES_*`), especially for Mesoscale, whose coverage is intermittent.
