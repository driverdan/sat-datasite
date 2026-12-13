# Proposal

## Why

SatDump saves about 24,000 EMWIN text bulletins a day to `EMWIN/Text/`: forecasts, warnings, discussions and reports, mixed in with coded data. The site indexes none of them; retention only expires them. Most of that volume is irrelevant to any one deployment, so showing it needs a filter by product type and by region.

## What Changes

- Index human-readable bulletins from `EMWIN/Text/`: forecasts, marine forecasts, watches/warnings/advisories, and reports and statements. A catalog of allowed product types decides this from the filename; every other bulletin is ignored as it is today.
- Add a region filter, `SATDS_EMWIN_TEXT_REGIONS`: a list of two-letter zone-code prefixes, which are US states (`IN`, `FL`) and marine areas (`LM`, `GM`, `AM`, `PZ`). A bulletin with zone codes in its body is shown when any of them is in a configured region. A bulletin without zone codes is shown when the state at the end of its product ID is configured. `US` is not a region.
- Add national products (Storm Prediction Center outlooks, Weather Prediction Center discussions, space weather, tsunami messages, NWS high seas forecasts) behind `SATDS_EMWIN_TEXT_NATIONAL`, on by default. They are named by full product ID, whatever its suffix.
- Show a headline in listings for the product types whose bulletins carry a usable one (advisories, flood and severe weather statements, record reports, public statements, convective outlooks).
- With no regions set, only national products are shown. With no regions set and national products off, `EMWIN/Text/` is not indexed at all.
- Add pages under `/emwin/text/`: a catalog of products per issuing office with each one's newest bulletin, a history page per product, and a page per bulletin with a link to the unchanged original. Add a matching JSON API under `/api/emwin/text/`.
- Add a header link to the text catalog on every page.
- Bulletins that retention deletes leave the index in the same step, as EMWIN images do.

Out of scope:

- Data products (METAR and TAF collectives, river and rainfall data, tide and buoy reports, coded analyses). A separate change will cover them.
- Tabular forecasts (`PFM`, `AFM`, `SFT`), tabular fire weather products (`FWF`, `RFD`, `SMF`) and tabular reports (`RWR`, `CLI`, `CF6`).
- Foreign and international bulletins, and NAVTEX forecasts.
- Hurricane-season and other products absent from the December data the catalog was built from. They can be added to the catalog later without a migration.
- Parsing of warning validity (VTEC), so an expired or cancelled warning is not marked as such.

## Capabilities

### New Capabilities

- `emwin-text`: discovery, type and region filtering, indexing, browsing and serving of EMWIN text bulletins.

### Modified Capabilities

- `emwin-images`: image discovery no longer says that text bulletins are never indexed, only that they are never indexed as images.
- `app-configuration`: two new settings (text regions, national products), and startup validation of the regions value. Added as new requirements; existing ones are unchanged.

## Impact

- Code: `naming.py` (bulletin name parsing, type catalog, national list, zone-code parsing), `ingest.py` (walk, index update, reading bulletins, delete guard, prune), `retention.py` (bulletins become indexed files), `db.py` (new table and queries), `config.py`, `web/app.py`, `web/urls.py`, new templates.
- Database: one new table through an appended migration. No change to existing tables.
- Ingest cost: each pass now matches every `EMWIN/Text/` name against the type catalog and reads each new allowed bulletin once (about 3,200 small files a day across all states). At 30 days of retention this roughly doubles the 0.5 s walk.
- Documentation: README settings table and routes, `AGENTS.md` data facts and fixture notes, `.env.example`.
- No new dependencies.
