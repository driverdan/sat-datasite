# Tasks

## 1. Setting

- [x] 1.1 Add `emwin_text_local_office` to `Settings` in `src/sat_datasite/config.py` (unset by default, empty means unset) with a property that gives the normalised code: stripped, upper-cased, a leading `K` dropped from a four-letter value. Verify with new tests in `tests/test_config.py` for the three "Local office setting" scenarios.
- [x] 1.2 Check the format in `validate_settings` for the web role only (exactly three letters after normalising), raising `ConfigError` with a message that starts `SATDS_EMWIN_TEXT_LOCAL_OFFICE:` and asks for the three-letter code shown in the catalog's Office column. Verify with tests that `Knoxville`, `MR`, `DY1`, `MRX,OHX` and `TJSJ` fail for web, that `XYZ` passes for web, and that `Knoxville` passes for the ingest role.
- [x] 1.3 Add the setting to the README settings table and to `.env.example` (commented out, next to the other text settings). Verify `uv run pytest tests/test_readme.py` passes.

## 2. Catalog page

- [x] 2.1 In `src/sat_datasite/web/app.py`, give each text entry a `local` value (office equals the configured office and the subject is not National). Apply the local-first sort for the catalog page only: `text_catalog()` also feeds `/api/emwin/text/products`, whose order must not change, so give it a parameter or sort in the page route. Verify with tests in `tests/test_web.py`, seeded with `dbseed.add_text`, for the scenarios "Local office first within a subject", "Several local products in a subject", "Local office does not move sections" and "National product with a matching designator".
- [x] 2.2 In `emwin_text_catalog.html`, mark local rows with `class="local"` and `data-local`, and name the local office in the introduction's settings sentence (the one inside `{% if enabled %}`) when one is set. Verify with tests for "Local row highlighted", "Introduction names the office", "Office with no visible product", "No local office" (no `data-local` in the page and no local office named) and "Text indexing off".
- [x] 2.3 Add a `--local` colour (`#39c5cf`) to `static/style.css` and style local catalog rows: a 3px left edge drawn as `box-shadow: inset 3px 0 var(--local)` on the first cell (a border on one row of a collapsed, fixed-layout table can shift its columns), left padding on the first column of every catalog row so text clears the edge, the Office cell's text in `--local`, and a row tint of `--local` at 10% or less. Links keep `--accent`. Verify with task 2.5's screenshot: the local rows stand out, columns line up with the header and with the other sections, and the headline text is still readable.
- [x] 2.4 Add a test that a bulletin hidden by the region filter stays unlisted when its office is the local office ("Local office bulletin outside the configured regions"), seeded with `status="hidden"`. Verify it passes.
- [x] 2.5 Screenshot the catalog from seeded data, not real data: build a scratch database with `dbseed.add_text` rows for two offices in two subjects plus one national product, start web on a spare port against it with the local office set (under `timeout`, stopped by PID afterwards), and capture `/emwin/text/` with headless Firefox using a throwaway profile. Verify the points in task 2.3 by eye and keep the image in the scratchpad for review.

## 3. JSON API

- [x] 3.1 Add `local` to `text_product_json`, which builds the product for both `/api/emwin/text/products` and `/api/emwin/text/products/{key}`. Update the existing `test_text_api_shapes` in `tests/test_web.py`, which compares a whole product entry. Verify with tests for "Local flag in the list", "List order unchanged", "Local flag on one product" and "Local flag with no local office".
- [x] 3.2 Describe the highlight and the `local` field in the README's EMWIN text section, and state there that the local office never widens the regions: a local office bulletin for zones outside `SATDS_EMWIN_TEXT_REGIONS` stays hidden. Verify `uv run pytest tests/test_readme.py` passes.

## 4. Integration checks

- [x] 4.1 Run `uv run pytest`, `uv run pre-commit run --all-files` and `openspec validate add-emwin-text-local-office --strict`; all pass.
- [x] 4.2 Check against real bulletins with `SATDS_EMWIN_TEXT_LOCAL_OFFICE=MRX`. Copy by name into a scratch data directory with its own cache (never the live folder): every `EMWIN/Text/` name whose product ID has office `MRX`, plus those of two neighbouring offices (`OHX`, `FFC`) and a few national products. Run `ingest --once` with `SATDS_EMWIN_TEXT_REGIONS=GA,TN` under `timeout`, start web on a spare port under `timeout`, and screenshot `/emwin/text/` with headless Firefox. Verify that every section holding an MRX row lists its MRX rows first and highlighted, that National is unchanged, and that `/api/emwin/text/products` marks the same rows `local`. Stop web by PID and confirm no process is left.

## Workflow follow-up

- Set `SATDS_EMWIN_TEXT_LOCAL_OFFICE=MRX` in the deployment's `.env` and restart web, once the change is merged.
- Archive the change after review.
