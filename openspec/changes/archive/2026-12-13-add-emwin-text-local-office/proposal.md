# Proposal

## Why

The text catalog at `/emwin/text/` lists about 70 products from a dozen forecast offices, sorted by name within each subject. The bulletins from the viewer's own office are the ones read most, and they sit scattered among the neighbouring offices' rows.

## What Changes

- A new optional setting, `SATDS_EMWIN_TEXT_LOCAL_OFFICE`, names one NWS office by its three-letter code (`MRX`). It is unset by default, and then nothing changes.
- On the text catalog page, that office's products move to the top of their own subject section and are highlighted: a coloured left edge, the office code in the highlight colour, and a light tint on the row. The sections and their order stay as they are.
- The catalog's introduction names the local office, so a mistyped code is easy to spot.
- Each product in the text JSON API gains a `local` flag, in the product list and in the per-product endpoint. The order of the list does not change.
- The setting changes presentation only. It never makes a hidden bulletin visible: a bulletin from the local office that names only zones outside the configured regions stays hidden. The README says so.
- A malformed value stops web at startup. Ingest does not read the setting and starts whatever it holds, so a typo cannot stop imagery from being indexed.

Decisions taken while exploring and after review:

- **Top of each section, not a section of its own.** A local warning then sits at the top of the warnings section, next to the neighbouring offices' warnings for the same area.
- **Bulletins outside the configured regions stay hidden,** even from the local office. Showing them would change ingest's visibility rule; adding the state to the regions setting is the way to see them.
- **One office.** A list of offices was not asked for.
- **`KMRX` is accepted as `MRX`.** Only a leading `K` is dropped. Other four-letter identifiers do not map by dropping a letter (`TJSJ` is office `SJU`), so they are rejected, with a message that points to the code in the catalog's Office column.
- **Letters only.** Forecast office codes have no digits; digits occur only in national product designators such as `DY1`.
- **National products are never local.** Their "office" is a product designator, not a forecast office.
- **No check against a list of offices.** The project has no such list. A code that matches no bulletin highlights nothing.
- **A new highlight colour, teal `#39c5cf`.** The palette's green, amber and red already mean receiver and freshness status, and blue means a link. Links in a local row stay blue: teal and the link blue are too close to tell apart as text side by side. The row tint stays at 10% or less, because the headline column is muted text and a stronger tint takes it below AA contrast.
- **Web checks the setting; ingest ignores it.** Both processes share one `.env`, and the existing startup check runs for both.
- **No design document.** The change has no migration, no ingest change and no new dependency: the office is already stored for every bulletin.

Out of scope: the product history page, the bulletin page, the overview page, and any change to ingest or to which bulletins are visible.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `emwin-text`: the catalog page's order within a subject changes when a local office is set, and the product list API gains a `local` field (modified requirements); local rows are highlighted and the flag is defined for both API endpoints (new requirements).
- `app-configuration`: one new setting, with its format check when web starts.

## Impact

- `src/sat_datasite/config.py`: the new setting, its normalisation, and its check for the web role only.
- `src/sat_datasite/web/app.py`: the catalog page's sort and the `local` flag on catalog entries and in the product JSON (both endpoints).
- `src/sat_datasite/web/templates/emwin_text_catalog.html` and `static/style.css`: the highlight and the introduction line.
- `README.md` (settings table, which `tests/test_readme.py` checks, and the EMWIN text section) and `.env.example`.
- Tests: `tests/test_config.py`, `tests/test_web.py` (including the existing `test_text_api_shapes`, which compares a whole product entry).
- The setting takes effect when web restarts.
- No database migration and no re-read of bulletins.
