# Proposal

## Why

SatDump already saves the DCS messages of the five tracked gauges near Chattanooga (four water-level gauges and one rain gauge) to `DCS/`, one JSON file an hour per gauge. The site shows none of it. This is the "DCS gauge data" item in `TODO.md`.

Measured on the live folder on 2026-12-14 (1,374 files, 6.6 MB, starting 2026-11-24):

- The folder is not capped at 1,000 files, as the TODO feared. Nothing has been rotated out so far.
- Each message carries eight readings 15 minutes apart, so consecutive messages overlap by an hour. No two messages disagree about a reading.
- Only about 57% of hourly messages arrive. The gaps are the same for all five gauges, so they come from the receiver. The longest is 52 hours.
- SatDump's decoded `data_values` are wrong in every message from the three gauges that send coordinates: the coordinates appear under "Voltage - battery". The message text (`data_ascii`) is regular in all 1,372 data messages.
- Six messages, all from 2026-11-24, have a carrier start time exactly an hour before their message end time. The file name and file date agree with the end time. In every other message the two are about 3 seconds apart.

## What Changes

- Ingest indexes the files in `DCS/` and reads each one once: the station, the message time, the name of what is measured and the first group of readings in the message text. A later upgrade that changes what is recorded reads them all again by itself.
- A new page, `/dcs/`, with a header link:
  - **At the top, the current value of every station.** For a water level that is the latest reading. For a counter, such as the precipitation accumulator `PC`, it is the increase over the 24 hours before the latest reading, never the counter value.
  - **Below, one chart per station covering the last 30 days, one value per day.** For a water level the value is the day's last reading. For a counter it is the day's increase.
- A new JSON endpoint, `/api/dcs/stations`, with the same data.
- Only the first series of a message is used. Battery voltage and the other groups (`VB`, `AC`, `BL`, `PWR`, `SN`) are not read.
- Days are UTC days, as everywhere else on the site.
- Removal of deleted files goes through the delete guard, with `DCS/` as one unit of its own.
- No new settings. A data directory with no `DCS/` gives an empty page and no error.

Out of scope:

- Every 15-minute reading on a chart, the day's highest or lowest value, and per-station pages or a selectable period.
- Battery voltage and any other secondary series.
- Local time. A time-zone setting would be site-wide and is its own change.
- Pruning `DCS/`. Retention keeps leaving it alone; it grows by about 120 MB a year.
- A DCS entry in the receiver status panel, and a "stale" mark on a station.
- Decoding messages that are not in this text form (binary and pseudo-binary formats).

## Capabilities

### New Capabilities

- `dcs-gauges`: indexing the DCS gauge messages SatDump saves, and showing each station's current value and daily history as a page and a JSON endpoint.

### Modified Capabilities

None. `retention` already says that nothing under `DCS/` is deleted, and that stays true.

## Impact

- **Database:** one new table, `dcs_messages`, in a new migration. Both processes apply it at start, as with earlier migrations.
- **Ingest:** the walk lists `DCS/` on every pass (about 68 new files a day at today's reception, 120 if every message arrived), and the main process reads new files itself. No work goes to the worker pool. The first pass after the upgrade reads the backlog, 500 files a pass.
- **Web:** two new routes, one template, a header link, and chart styles in `style.css`. Charts are inline SVG built on the server: no JavaScript and no new dependency.
- **Code:** `naming.py` (file name pattern, code table), a new `dcs.py` (message parsing and series arithmetic), `db.py`, `ingest.py`, `web/app.py`, `web/urls.py`, a new `web/charts.py`.
- **Docs:** `README.md` (routes table, a section on gauges), `AGENTS.md` (layout, invariants, data facts, fixture) and `TODO.md`.
- **SatDump:** nothing changes. The feature needs `--parse_dcs` and `--tracked_addresses`, which the reference station already uses.
