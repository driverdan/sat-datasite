# Design

## Context

See `proposal.md` for the motivation and the measurements. The facts that shape the design:

- `DCS/` is flat: one file per message, named `pH-<YYDDDhhmmss>-A.dcs.json`, about 3.6 kB each. About 68 arrive a day at today's 57% reception; five stations sending hourly would give 120. Each file holds one block.
- A data block has `header` (with `corrected_address`, `carrier_start`, `message_end` and the flags `crc_pass`, `parity_errors` and `no_eot`), `dcp` (description, latitude, longitude, `pe_info`), `data_ascii` and `data_values`. A "Missed Message" block has `header.platform_address` and `header.window_end`, and no data.
- `message_end` is about 3 s after `carrier_start` in 1,368 data messages. In the other six, all from 2026-11-24, it is exactly an hour and 3 s after. The file name and file date agree with `message_end` in those six, and one of them matches the neighbouring river gauge only when timed by it. So `carrier_start` is the wrong one.
- The file name's time runs about 12 s after `carrier_start` (after `message_end` in those six).
- Every data message seen has the form `:<code> <age> #<interval> <values…>` first, then other groups.
- The carrier start minus the age falls on :00, :15, :30 or :45 in all 1,372 messages, once the seconds are dropped. Three stations transmit at :30 past a minute, so rounding to the nearest minute would be wrong.

The closest existing feature is EMWIN text: flat files, read by the main ingest process with no worker jobs, with a per-pass limit and one guard unit. This design follows it wherever the two are alike.

## Goals / Non-Goals

**Goals:**

- The index keeps mirroring the folder, one row per file, so the delete guard and the walk work as they do for text.
- Everything a visitor sees is computed per request from stored messages, so a change to the presentation rules needs no re-read.
- The arithmetic (merging, daily values, the 24-hour increase) is in pure functions with no database and no web, tested on their own.

**Non-Goals:**

- Storing the message text or SatDump's decoded values.
- Any JavaScript on the page.

## Decisions

### 1. One table, one row per file

Migration 6 adds `dcs_messages`:

| Column | Notes |
|---|---|
| `id` | primary key |
| `src_relpath`, `src_size`, `src_mtime_ns` | as in `emwin_text`; `src_relpath` is unique |
| `status`, `attempts`, `next_attempt_at`, `last_error` | `pending`, `ready` or `error` |
| `kind` | `data`, `missed` or `other`; null until read |
| `address` | eight hex digits, lower case |
| `carrier_time` | ISO UTC; for a missed message, its window end |
| `station_name`, `lat`, `lon` | from the `dcp` block; any may be null |
| `measure_name` | the first `pe_info` name, without its bracketed units; may be null |
| `code`, `newest_time`, `interval_minutes` | the first group; null unless `kind` is `data` |
| `readings` | JSON array of numbers, newest first; null unless `kind` is `data` |
| `read_version` | the version of the read step that last read the row; 0 until read |

Indexes:

- `dcs_by_time (carrier_time)` for the page's window query;
- `dcs_by_address (address, carrier_time)` for the baseline query;
- `dcs_by_status (status, next_attempt_at)` for the read step;
- `dcs_by_read_version (read_version)` for the re-read.

The window and re-read queries name their index with `INDEXED BY`. Nothing runs `ANALYZE`, and without statistics SQLite takes `dcs_by_status` for both and visits every `ready` row, which is the whole table. `emwin_text` has the same problem and the same answer (`TEXT_REREAD_SQL`).

Alternative considered: a `dcs_readings` table with one row per reading. It makes "last reading of the day" a SQL query, but each reading arrives in up to eight messages, so rows would need a message reference and removal would need a cascade. The page reads at most about 3,600 rows of eight numbers; merging them in Python takes milliseconds.

Alternative considered: a `dcs_stations` table. Station details are three small columns, and "the newest message that has a description" is one query on the address index.

### 2. Discovery by suffix; the name carries nothing

`naming.py` gets the rule: a name ending `.dcs.json`, in `DCS/` itself. The time in the name is not parsed, since the header has the real one and retention does not look at `DCS/`. A stricter pattern would only risk dropping files if SatDump changes the prefix.

The walk lists `DCS/` on every pass. As with text, a name whose row is `ready` is recorded as present without a stat: files arrive whole, and the folder gains tens of thousands of names a year that are never pruned. A symlink is recorded without a stat of its target, and the read step rejects it if it resolves outside the data directory.

### 3. The main process reads files; no worker jobs

A new `read_dcs` step sits next to `read_text` and has the same shape: settled rows that are `pending` or due `error`, in descending order of `src_relpath`, at most `DCS_MAX_READS_PER_STEP` (500) a pass, files read before the write transaction opens, results written in one `BEGIN IMMEDIATE`. `run_once` loops it until it returns 0. `run_forever` calls it once per pass, where `read_text` is called.

The order is by name because a row has no time before it is read. Names sort by time, so this is newest first in practice; a wrong order would only change which file is read first.

What is left of the limit goes to `ready` rows whose `read_version` is below `DCS_READ_VERSION` (1 in this change), as in `read_text`. They stay `ready` while they wait. Raise the constant when `parse_message` starts to record something new or decides something differently.

The containment check and the 1 MiB limit are the ones `_read_bulletin` makes. That helper becomes shared (it takes the size limit as an argument) instead of being copied.

### 4. What the read step decides

`dcs.parse_message(raw: bytes)` returns a parsed message or raises `ValueError`. It is pure.

- **Error (retried with backoff):** not JSON, not an object, no `blocks`, no usable address, or no usable time.
- **`missed`:** the block's type is "Missed Message". Address from `platform_address`, time from `window_end`.
- **`data`:** the block's type is "DCS Message"; the top-level `header_crc_pass` and `file_crc_pass` and the block's `header.crc_pass` are true; `header.parity_errors` and `header.no_eot` are not true; and `data_ascii` starts with a group in the form of decision 5.

The message time is `carrier_start`, unless `message_end` is more than `DCS_MAX_MESSAGE_SECONDS` (300) after it; then it is `message_end`. A message with no `message_end` uses `carrier_start`. A transmit window is 10 s, so five minutes separates a normal message from the hour-off ones with a wide margin.
- **`other`:** any other block. It is `ready`, so it is not read again, and it counts as a message of its station.

Only the first block is read. A file with more than one block logs a warning that names it. No such file exists today.

Alternative considered: one row per block. Rows must exist before a file is read, when the number of blocks is unknown, so the walk would need a second table or placeholder rows. That is not worth it for a case that has never occurred.

### 5. The first group, strictly

`^:([A-Z]{2}) (\d+) #(\d+)((?: -?\d+(?:\.\d+)?)+)(?: :|$)`, with an interval of at least 1.

If the first group does not fit exactly, the message is `other`. A partly garbled message could otherwise put a wrong value on the page as the current river level. Because the group must end at the next ` :` or at the end of the text, a non-numeric value fails the whole message.

The pattern cannot tell a message cut off inside a number (`… 13.46 13.4`) from a complete one, and the message sent last wins a disagreement (decision 6). The `no_eot` check in decision 4 is what stops that: a message with no end of transmission gives no readings.

The newest reading's time is the message time of decision 4 with seconds dropped, minus the age. That is stored as `newest_time`, so web never repeats the calculation.

### 6. Web computes the series per request

`db.dcs_window(conn, start, end)` returns the `ready` rows with `carrier_time` from `start` to `end`, where `end` is the time of the request. A reading is never later than its message, so this also keeps out every reading after the request. `db.dcs_baseline(conn, address, code, start)` returns the newest `data` row of one station and code before `start`: the earlier reading a counter's first bar needs. It filters on the station's current code, so a message with another code just before the window cannot hide an older usable one.

`dcs.py` then works on plain values:

- `merge(messages, code)`: a map from reading time to value. Messages are applied oldest first, so the message sent last wins a disagreement.
- `daily_levels(series, days)` and `daily_increases(series, days)`: the rules in the spec's "Daily values" requirements. An increase carries the times of both readings.
- `increase_24h(series)`: the rule in "Current value of a counter".

A decrease is looked for among every known reading between the two that are compared, not only at the ends. A reset followed by rain would otherwise give a plausible wrong number.

The limits are constants in `dcs.py`: `WINDOW_DAYS = 30`, `CHANGE_HOURS = 24`, `CHANGE_MAX_HOURS = 36`.

Alternative considered: computing daily values at ingest and storing them. The rules would then be fixed in stored data, and "today" changes with every message.

### 7. The code table is in `naming.py`

`DCS_CODES = {"HG": ("River stage", "ft", "level"), "HK": ("Lake level", "ft", "level"), "PC": ("Precipitation", "in", "counter")}`, with a function that falls back to a level named by its code with no unit.

The code decides the unit and the kind. The name shown comes from the platform details first: `pe_info[0].name` with its trailing bracketed units removed (`Height, river stage (FT, M)` becomes "Height, river stage"). The table's name is the fallback when a message has no `pe_info`. The first `pe_info` entry is the first group's sensor in all five stations.

The units are an assumption. The platform details say "(FT, M)" and "(IN, MM)" without choosing. The values (a Tennessee River stage of about 13.5, a creek at about 4) fit feet and inches, which is also what these agencies report in.

Alternative considered: naming the measure from the code alone. The one `HK` station is on the Tennessee River, 30 m from an `HG` gauge that reads within 0.07 ft of it, and its platform details say river stage. "Lake level" next to "River stage" would present the two as different measures.

Values are shown to two decimals, the precision every message has.

### 8. Charts are inline SVG, with geometry computed in Python

A new `web/charts.py` turns daily values into coordinates: point positions, line segments split at empty days, bar rectangles, axis ticks and the text of each mark. It knows nothing about DCS. The template `dcs.html` writes the SVG from that.

- **Sizing:** a fixed `viewBox` with `width: 100%` in CSS.
- **Colours:** classes in `style.css` using the existing variables (`--accent`, `--muted`, `--border`), so charts match the site.
- **Text of a mark:** a `<title>` child, which browsers show on hover and screen readers read. A bar's text gives both reading times, since a "day" often ends early: the rain gauge's last reading is before 18:00 UTC on 6 of its 21 days. Each chart has `role="img"` and an `aria-label` naming the station and measure.
- **Level scale:** the lowest to the highest value shown, padded by 5% of the range. When all values are equal the padding is a fixed 0.1, so the scale is never empty.
- **Counter scale:** zero to the highest value, or to 0.1 when every value is zero.
- **Multi-day bar:** spans its days, clipped at the chart's left edge, with a class that draws it lighter.
- **Date ticks:** every seventh day, counted back from the current day.

Alternative considered: a JavaScript chart library. It would be the site's first runtime dependency beyond htmx, for 30 points a chart. Geometry in Python can be asserted in pytest; the project has no JS tests.

Alternative considered: writing the SVG in a Jinja macro with the arithmetic in the template. That puts untested arithmetic in a template.

### 9. Routes

`GET /dcs/` and `GET /api/dcs/stations`, built through `urls.dcs_url()` and `urls.dcs_api_url()`. Both go with the other fixed-path routes, before the `/{sat}/{sector}/…` routes. Neither can collide today (`/dcs/` has one segment and `/api/dcs/stations` three, where the sector routes have two and four), but the position keeps that from depending on segment counts.

One function builds the list of stations; the page and the API both use it, so they cannot disagree. The page does not refresh itself: data changes hourly.

The address appears in the API, not in any URL. It is NOAA's public identifier for the platform, not an internal ID.

### 10. Delete guard

`_update_dcs` in `update_index` follows `_update_text`: `DCS` is one unit; a row is removed when its name was not seen; nothing is removed when the folder was not listed in the pass or when the missing rows exceed `SATDS_DELETE_GUARD_FRACTION` of the indexed ones. A folder that does not exist and has no rows is silent. One that is missing while rows exist logs the warning.

## Risks / Trade-offs

- **[A carrier start that falls just before a minute boundary puts a message's readings one minute off the others.]** → The daily values barely change: the day's last reading is then one of two nearly identical ones. One station transmits 0.29 s after a minute boundary, and all 274 of its messages were on the right side. If it happens, snap reading times to the interval.
- **[The page lists every station SatDump writes files for.]** Without `--tracked_addresses` SatDump may write every platform it hears, which would be thousands of stations on one page. → The README says the feature expects a tracked list. A limit can be added if someone runs it that way.
- **[The day's last reading hides a crest.]** Friar Branch peaked at 6.24 ft on 2026-12-07 and ended the day at 3.67 ft. → This is the chosen presentation. The readings are all stored, so a range per day can be added later without reading files again.
- **[A counter's increase is assigned to the day the next reading arrives.]** Rain that fell before midnight during an outage counts for the following day, and a bar labelled with one day can cover more or less than 24 hours. → The total stays right, which matters more for a rain chart. Each bar states the two reading times it lies between, and a whole missing day is shown as a multi-day bar.
- **[The CRC, parity and end-of-transmission rules have never fired.]** Every flag is clean in all 1,374 data messages, so those rules are tested on made-up fixtures only. → They can only withhold readings, never add wrong ones.
- **[The hour-off carrier start is unexplained.]** It happened in six messages in the receiver's first two hours and not since. → The rule keys on the two header times disagreeing, not on the date.
- **[`DCS/` is never pruned, so the table and the per-pass listing grow without limit.]** → About 25k rows and names a year at today's reception, 44k at full reception; the listing takes no stat for a read row. Revisit together with a retention rule for `DCS/` if it ever matters.
- **[Units are assumed, not stated by the data.]** → They are in one table, and the README says so.
- **[The 24-hour figure counts back from the station's latest reading, not from now.]** After an outage it describes an older period. → Every current value shows its reading time and age.

## Migration Plan

1. Deploy as usual. Both processes apply migration 6 at start.
2. Ingest indexes `DCS/` on its first pass and reads the backlog over the next passes, 500 files each (three passes for today's 1,374 files). Rows are written with the current read version, so nothing is read twice.
3. Rollback: run the previous version. It ignores the extra table. Nothing in the data directory was changed.

## Open Questions

- Whether the two Tennessee River gauges 30 m apart (`244412c2` and `244eb368`) should share a chart. They are separate stations here; combining them would be a presentation change only.
