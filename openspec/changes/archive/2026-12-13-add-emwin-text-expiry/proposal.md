# Proposal

## Why

The text catalog shows the newest bulletin of each product whatever its age. A product that an office issues only now and then keeps its last bulletin at the top of its row for days. On 2026-12-13 the catalog still listed a Special Weather Statement for morning fog from 2026-12-10, 84 hours after the time the statement itself gave as its end.

Most regional bulletins state their own end: the zone line finishes with a day and time (`-101200-`). The system already finds that line for the region filter and throws the time away. On the live catalog, 38 of 70 products had an end time, and 16 of those were past it.

## What Changes

- Record each bulletin's end time when it is read: the day and time that finishes its zone line. A bulletin with several zone lines takes the latest. An end time that isn't a real day and time, or that falls more than 10 days from the bulletin's own time, counts as none.
- A bulletin is expired once its end time has passed. This is one rule for every type: a Public Information Statement with a nominal 12-hour life is treated like a warning.
- **The text catalog no longer lists a product whose newest bulletin is expired.** `/api/emwin/text/products` drops the same products. **BREAKING** for a client that expects every product with a visible bulletin in that list.
- The product history page and the bulletin page stay reachable by URL for an expired product. They label expired bulletins, and the bulletin page shows the end time.
- Bulletin objects in the JSON API gain `expires_time` (null when the bulletin states none).
- Bulletins already indexed are read once more to get their end times. They stay visible while that happens, unless a file can't be read.

Out of scope:

- Bulletins that state no end time (all national products, forecast discussions, storm reports) are shown as they are today, whatever their age. A maximum age for them can be a later change.
- Tracking a warning through its updates and cancellation (VTEC event codes). The catalog judges a product by its newest bulletin only.
- A setting to turn the rule off or adjust it, and a grace period after the end time. A routine forecast whose replacement arrives late can be off the catalog for up to about an hour.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `emwin-text`: adds the bulletin end time and the expiry rule; the catalog page and the product list of the JSON API leave out products whose newest bulletin is expired; the history page, bulletin page and API bulletin objects show the end time or an expired label.

## Impact

- `src/sat_datasite/naming.py`: the zone-line parser also returns the end time.
- `src/sat_datasite/db.py`: a new migration (two columns and an index on `emwin_text`), and the text queries return the end time.
- `src/sat_datasite/ingest.py`: the read step stores the end time and reads already-indexed bulletins again, once.
- `src/sat_datasite/web/app.py` and the three text templates: the catalog filter, the labels and the API field.
- `README.md` (EMWIN text section, route table) and `AGENTS.md` (data facts, invariants, fixture notes).
- One-time cost at the first ingest start after deploy: every indexed bulletin is read again, 500 a pass (about 12.6k small files on 2026-12-13, up to about 90k at 30 days of retention).
- No new setting, route or dependency. No URL changes.
