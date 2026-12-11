# Tasks

## 1. Tests first

- [x] 1.1 In `tests/test_web.py`, change `test_sector_index_grouped` to assert the heading order `<h2>Composites</h2>` < `<h2>Derived</h2>` < `<h2>Bands</h2>`; confirm it fails with `uv run pytest tests/test_web.py -k sector_index_grouped`
- [x] 1.2 Add a test that a product image page (e.g. `/goes-19/full-disk/band-13/<ts>/` from the fixture tree) renders its switcher headings in the order Composites, Derived, Bands; confirm it fails before 2.1
- [x] 1.3 Add a test that a sector with no derived products (a Mesoscale sector in the fixture tree, or one built for the test) shows Composites before Bands and no Derived heading; it may already pass, since empty groups are dropped

## 2. Implementation

- [x] 2.1 Reorder `KINDS` in `src/sat_datasite/naming.py` to `("composite", "derived", "band")`; verify tests 1.1-1.3 pass
- [x] 2.2 Leave `db.KIND_RANK`, `PRODUCT_ORDER` and `FALLBACK_ORDER` unchanged; verify by `git diff --stat` showing no change to `src/sat_datasite/db.py`

## 3. Docs and verification

- [x] 3.1 Update `README.md` route table: `GET /{sat}/{sector}/` reads "grouped as Composites, Derived and Bands"; verify with `uv run pytest tests/test_readme.py`
- [x] 3.2 Run the full suite with `timeout -k 10 120 uv run pytest`; all tests pass
- [x] 3.3 Run `openspec validate reorder-product-kinds --strict`; it passes
