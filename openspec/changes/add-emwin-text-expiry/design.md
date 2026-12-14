# Design

## Context

See `proposal.md` for the motivation. The constraints that shape the approach:

- **A bulletin is read once.** `Ingestor.read_text` reads each `pending` row, stores its zone prefixes and headline, and sets it `ready` or `hidden`. Read rows are not opened or stat'ed again. About 12.6k rows are already read, with no end time stored.
- **Visibility is a stored status.** `ready` and `hidden` come from the region settings and are recomputed only at ingest start (`refresh_text_visibility`). A hidden row's pages return 404.
- **Only the main ingest process writes to the database.** Web reads, and runs `migrate()` at startup.
- **The zone-line parser is in `naming.py`**, the only module that knows SatDump's and the bulletins' formats. `emwin_text_prefixes` already recognises the line that ends a zone line (`_UGC_END_RE`).
- **Web has an injected clock** (`create_app(..., clock=)`), used for freshness today.
- **"Expired" already has a meaning in this code base**: `retention.py` uses it for files past `SATDS_RETENTION_DAYS` (`select_expired`, `ExpiredFile`), and the spec's "Bulletins and retention" requirement uses it the same way. The new "Expired bulletins" requirement states that its sense is separate.

## Goals / Non-Goals

**Goals:**

- Expiry is decided at request time, so a bulletin drops off the catalog when its end time passes, with no ingest pass or restart involved.
- No bulletin disappears from the site during the upgrade.
- The catch-up read costs one empty index seek a pass once it has finished.

**Non-Goals:**

- A rule for bulletins that state no end time.
- Parsing VTEC lines or following an event across bulletins.
- Changing `ready`/`hidden`, the region filter, the delete guard or retention.

## Decisions

### 1. Store the end time; compare it with the clock in web

A new nullable column `emwin_text.expires_time` holds the end time as ISO UTC, the same form as `issued_time`. Web turns `clock()` into the same form and compares strings.

The catalog keeps its query (`text_product_index`: the newest `ready` row of each key) and filters the result in Python. That is about 70 rows today, and the rule "judge a product by its newest bulletin" falls out of it directly. One helper in `web/app.py` decides "expired" for the catalog, the history rows, the bulletin page and the tests.

Alternatives considered:

- **Ingest sets expired rows to `hidden`.** Rejected: hidden rows 404, so the archive would be lost, and it adds a second path to visibility. Ingest would also have to sweep on a timer, since nothing arrives when a bulletin expires.
- **Filter in SQL** (`expires_time > ?` in the window query). Rejected: placed inside the window it would pick the newest *non-expired* bulletin, which brings a warning back after its cancellation notice expires. Placed outside it saves nothing over the Python filter.

### 2. One scan of the zone lines returns prefixes and end time

`emwin_text_prefixes(body)` becomes a thin wrapper over a new scan that walks the zone lines once and returns both the prefixes and the `DDHHMM` values of the lines that finish a zone line. A second function resolves those against the bulletin's `issued_time` and returns the latest as ISO, or `None`.

Keeping one scan means the two can't disagree about what a zone line is: the indented advisory list at the end of a forecast discussion stays out of both.

### 3. Resolve the date to the nearest matching day

`DDHHMM` has no month. Candidates are that day and time in the issue month, the month before and the month after; dates that don't exist (30 February) are skipped; the candidate nearest to `issued_time` wins.

"First matching date on or after the issue date" was the earlier idea. It fails when a bulletin's KWIN time is just past its own end time (a late relay, or a notice issued at expiry): `-102359-` on a bulletin stamped 00:05 on the 11th would resolve to the 10th of next month and pin the bulletin to the catalog for 30 days. Nearest resolves it to five minutes ago.

A bad time counts as no time, so the bulletin fails towards being shown:

- Day 0 or above 31, hour above 23 or minute above 59: dropped.
- Nearest candidate more than 10 days from `issued_time`: dropped. Real end times are hours to a few days ahead. Without this limit a nonsense day resolves to "a month ago" and hides the bulletin at once, and a day 12 to 20 days ahead resolves to last month. The limit also removes the tie case, which sits at about 15 days.

If no zone line gives a usable time, the bulletin has no end time and stays shown, which is today's behaviour. A dropped time doesn't affect the line's zone codes or the other zone lines.

### 4. A read version drives the one-time re-read

A second new column, `emwin_text.read_version INTEGER NOT NULL DEFAULT 0`, records which version of the read step last read a row. `ingest.py` gets a constant `TEXT_READ_VERSION = 1`; a successful read stores it.

`read_text` fills its per-step limit in two parts:

1. `pending` and `error` rows, as today.
2. With what is left of the limit, `ready` and `hidden` rows whose `read_version` is below the constant, newest first.

A re-read updates prefixes, headline, end time, status and version in one statement, exactly like a first read. The row is `ready` before and after, so it never leaves the site.

A re-read that fails takes the normal failure path (`error`, backoff, retry). For a missing, oversized or escaping file the page would 404 anyway. A transient read error hides a visible bulletin until the retry, at least the 60 s base backoff. That is accepted as the simplest implementation: no second failure path.

The second query names its index (`INDEXED BY emwin_text_by_read_version`). Left to itself SQLite picks `emwin_text_by_status` and visits every `ready` and `hidden` row on every pass, about 12 ms at 90k rows, because nothing runs `ANALYZE`. With the index named, the query is a seek that finds nothing once every row is current. Rows stuck in `error` (oversized files, escaping symlinks) keep version 0; the status condition skips them, so they cost a few index entries and no reads.

At 500 rows a pass and a 15 s poll, the 12.6k rows indexed on 2026-12-13 take about 26 passes, under 10 minutes. The table grows by about 3k rows a day up to the retention period: about 90k rows at 30 days, which is about 180 passes or 45 minutes. `ingest --once` already loops `read_text` until it returns 0, so it finishes the catch-up before exiting; a failed read is not due again within the run, so the loop ends.

Alternatives considered:

- **The migration sets read rows back to `pending`.** Rejected: every bulletin leaves the site until it is read again, and the migration may be run by web.
- **A sentinel in `expires_time`** (`NULL` for "not read yet", `''` for "none"). Rejected: every reader would have to treat two values as "none", and the next parser change would need another trick. The version column can be bumped again.

### 5. Migration 5

One appended entry in `db.MIGRATIONS`:

```sql
ALTER TABLE emwin_text ADD COLUMN expires_time TEXT;
ALTER TABLE emwin_text ADD COLUMN read_version INTEGER NOT NULL DEFAULT 0;
CREATE INDEX emwin_text_by_read_version ON emwin_text (read_version);
```

The two column additions are metadata-only in SQLite, and the index builds in milliseconds at this size. `migrate()` splits a migration on `;`, so its comment must not contain one. Either process may run it; web only reads `expires_time`, so the order doesn't matter. Old code works against the new schema (its statements name their columns), so a rollback needs no schema change. Bulletins first read by the rolled-back code have version 0 and are read again at the next upgrade.

### 6. Naming: `expires_time` in data, "expired" in the UI, never in ingest

The column and the API field are `expires_time`; pages say "Expired". In `ingest.py` and `retention.py` the word stays with retention. The read step speaks of a bulletin's "end time", and the web helper is named for text (`text_expired` or similar), so a search for `expired` in ingest still finds only retention.

### 7. Pages and API

- **Catalog**: the introduction's last sentence ("A warning is shown as issued, even after it has expired") is replaced by one saying that a product leaves the list when its newest bulletin passes its end time. The empty message has two forms; the page tells them apart by whether `text_product_index` returned any row before filtering.
- **History**: an "Expired" marker in each expired row, with a `data-expired` attribute for tests.
- **Bulletin page**: the end time on the "Issued …" line ("expires …" or "expired …"), and a notice above the text when expired.
- **API**: `expires_time` is added to `text_bulletin_json`, which builds both the `newest` object of the list and the history items. The product list filters as the catalog does. `/api/emwin/text/products/{key}` keeps using `require_text_product`, which does not filter, so an expired product still answers.

No `expired` boolean in the API: it would be stale as soon as it was cached, and a client can compare `expires_time` with its own clock.

## Risks / Trade-offs

- **An in-effect warning can leave the catalog early.** If an office issues a 24-hour Flood Statement and then a different, short-lived bulletin of the same product (a cancellation for another river), the row goes when the short one expires. → Accepted for this change. The opposite rule (show the newest non-expired bulletin) resurrects cancelled warnings, which is worse. The real fix is VTEC event tracking, listed as out of scope. The history page still holds every bulletin.
- **A product with nothing current has no link on the site.** → Accepted in exploration. Its history URL keeps working, and the API serves it by key.
- **End times are nominal for some types.** A Public Information Statement carries a 12-hour life, so a damage survey leaves the catalog the same day. → The user chose one rule for all types.
- **The catalog can look empty on a quiet day** for a deployment with national products off and no routine forecasts in its regions. → The page says "no bulletin is current" instead of "nothing ingested".
- **Old outdated rows stay listed during the catch-up**, until the re-read reaches them. The stale rows that prompted this change are the last of the newest ones to be reached: a three-day-old statement is about 9k rows deep, around pass 18. → Accepted: it is bounded by the catch-up time and happens once.
- **A routine forecast can leave the catalog shortly before its replacement arrives.** Measured on the live history on 2026-12-13, over 13 consecutive bulletins of 10 routine products (ZFP, HWO, REC, SRF): nine always had the next bulletin issued 81 minutes to 11 hours before the previous end time. `zfpffcga` twice ended before or within 25 minutes of the next issue, at worst 28 minutes before; with the 0–25 minute delivery lag it would be missing for up to about an hour. A reception gap lengthens this for every product. → The user chose no grace period.
- **A valid end time more than 10 days ahead is dropped**, so such a bulletin never expires. → None seen; the bulletin is shown, which is the safe side.
- **An end time 21 or more days ahead resolves to last month, inside the limit**, so that bulletin counts as expired at once: issued on the 1st with `-211200-` gives the 21st of the month before. → None seen, and nothing issues an end time that far ahead. The fix would be a tighter limit on times before the issue time, which is a spec change.
- **A wrong system clock on the host hides or keeps everything.** → Same exposure as the freshness display; no mitigation added.

## Migration Plan

1. Deploy; both containers restart. Whichever starts first applies migration 5.
2. Ingest re-reads existing rows over the next passes (10 to 45 minutes, by table size). Each step that re-reads logs `reading N text bulletin(s) again for read version 1`; the catch-up is done when that line stops appearing.
3. Rollback: redeploy the previous image. The extra columns and index are ignored. Rows the new code read keep their end times for the next upgrade.

## Open Questions

None.
