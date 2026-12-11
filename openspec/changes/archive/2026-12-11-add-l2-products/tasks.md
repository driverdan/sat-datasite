# Tasks

## 1. Derived product naming and vendored LUTs

- [x] 1.1 Copy `acha.png`, `acht.png`, `dsi-cape.png`, `tpw.png`, `lst.png`, `sst.png` and `rrqpe.png` from `/usr/share/satdump/resources/lut/goes/abi/L2/` into `src/sat_datasite/web/static/lut/`. Add a `NOTICE` crediting SatDump, its GPL-3.0 license and the source path. Verify that each file is 256×10 and byte-identical to the upstream file (`cmp`).
- [x] 1.2 In `naming.py`:
  - Split product parsing into `parse_image_file` (current rules) and `parse_l2_file` (`G<NN>_<LETTERS>_<ts>.png` → kind `derived`).
  - Add the `DERIVED_PRODUCTS` table (code → description, LUT file) and `lut_path(code)` (design D2).
  - Verify with new `tests/test_naming.py` cases: TPW identified, unknown `XYZ` with an empty description, `G19_13_…` rejected by the L2 parser, `G19_TPW_…` rejected by the image parser, `_1` duplicate and `product.cbor` ignored, and every `lut_path` existing.
- [x] 1.3 Add a `naming` test asserting that no `DERIVED_PRODUCTS` key equals the slug of a band or of any composite name in the fixture tree, plus the known real names (`abi_7_13_15`, `ABI False Color` and so on). Verify that `uv run pytest tests/test_naming.py` passes.

## 2. Ingest: second root and per-root delete guard

- [x] 2.1 Extend `build_tree()` in `tests/conftest.py` with `L2/GOES-19/Full Disk/`:
  - TPW at `2026-12-11_10-00-20`
  - ACHA at `2026-12-11_10-40-20`
  - `G19_XYZ_…png`
  - `product.cbor`
  - a misplaced `G19_13_…png`

  Update the docstring and the expected counts (13 product files, 12 ready, 1 error) wherever tests assert them. Verify that the existing suite still collects.
- [x] 2.2 Make `ingest.walk()` iterate the `IMAGES` and `L2` roots with their own parsers. Replace `images_ok` with `ok_roots` and key `listed_sectors` by `(root, satellite, sector)` (design D1). Treat a missing `L2/` as a silent skip. Verify with ingest tests:
  - L2 products are indexed under GOES-19 Full Disk.
  - Band 13 and TPW at the shared timestamp are both indexed, as two scan rows.
  - The fixture with no `L2/` ingests with no warning.
- [x] 2.3 Make the delete guard in `Ingestor.update_index` per root: derive each existing row's root from `dir_relpath` and remove only rows whose root and `(root, sat, sector)` were listed. Verify with a test that deletes `L2/` and one imagery file: the imagery row is removed, the derived rows are kept, and a warning is logged.
- [x] 2.4 Update AGENTS.md:
  - Add `L2/` facts to "SatDump data facts": 8-bit grayscale, 0 = no data, product slots vary by hour, SST and LST every 4 h with about 70 min lag, `product.cbor` has no calibration.
  - Update the fixture description and counts.
  - Extend the delete-guard invariant to per root.

  Verify by reading the diff.

## 3. Colorized derivatives

- [x] 3.1 Add `lut: str | None` to `derivatives.Job`, and set it in `Ingestor.due_jobs` from `naming.lut_path` for derived products with a known code (the query needs `p.kind` and the code). Verify with an ingest test that a TPW job carries the TPW LUT path, and that band and unknown-derived jobs carry `None`.
- [x] 3.2 Implement colorize-before-resize in `make_derivatives`: take row 5 of the LUT strip as a palette, set index 0 to alpha 0, convert to RGBA, then use the existing resize and WebP path (design D3). Verify with unit tests:
  - A 0/200 L image yields RGBA derivatives.
  - Pixels at source 0 are fully transparent.
  - Pixels at least half opaque match the LUT color for 200 within ±3, and none match the color for 100.
  - With `lut=None`, a derived product gets grayscale output.
- [x] 3.3 Document in AGENTS.md that derived derivatives are colorized with the vendored LUTs, and that changing a LUT does not regenerate existing derivatives. Verify by reading the diff.

## 4. Product-first read queries

- [x] 4.1 Add a shared SQL kind-order expression (bands by number, composites by name, derived by code) and use it in every product listing. Fix the `newest_any_product` fallback to prefer composite, then band, then derived (design D7). Verify with a `test_db.py` case: a timestamp holding only a derived product doesn't win the overview fallback over imagery at the same time.
- [x] 4.2 Implement in `db.py` (design D6):
  - `get_product(sat_slug, sector_slug, key, start_time)` with deterministic ordering
  - `list_product_images`
  - `neighbor_image`
  - `nearest_images`, with ties going to the older image
  - `sector_product_index`
  - `products_at`, a union across roots

  Remove the scan-first functions that nothing uses any more. Verify with `test_db.py` cases for each function:
  - TPW history crosses scan directories.
  - `neighbor_image` skips ACHA-only directories.
  - `nearest_images` breaks ties toward the older image.
  - `products_at` returns band 13 and TPW at the shared time.

## 5. Routes, URL builders and templates

- [x] 5.1 Rewrite `web/urls.py` for the product-first scheme: `sector_url`, `product_url`, `image_page_url`, and `image_url` with the new segment order. Remove `scan_url`. Verify with a URL test asserting `/img/goes-19/full-disk/tpw/20261211T100020Z/display.<v>.webp` and the page URL forms.
- [x] 5.2 Replace the `/img/{sat}/{sector}/{ts}/{key}/{filename}` route with `/img/{sat}/{sector}/{key}/{ts}/{filename}`. Keep the version-redirect, `realpath` containment and cache-header behavior. Verify that the existing image tests pass on the new paths: 404 for an unknown product, 404 for the escaping symlink, 302 for a stale version, and the cache headers. Also verify that the original route returns the grayscale TPW PNG byte-identical.
- [x] 5.3 Add a sector product index page at `/{sat}/{sector}/`, grouped as Bands, Composites and Derived, each with its newest thumbnail, time, age, an image-page link and a history link. Verify with a web test on `/goes-19/full-disk/` showing all three groups, and a 404 for an unknown sector.
- [x] 5.4 Add a product history page at `/{sat}/{sector}/{key}/` with `?date=` and `?page=`, replacing `history.html`. Verify with web tests: TPW history lists only TPW, the date filter works, a bad date returns 422, and an unknown product returns 404.
- [x] 5.5 Add a product image page at `/{sat}/{sector}/{key}/{ts}/`, replacing `detail.html`. It needs:
  - older and newer links for the same product
  - a grouped product switcher built from `nearest_images`, labeled with the time when it differs
  - the full-resolution link
  - the color scale for derived products that have a LUT (`/static/lut/<file>`, labeled "low" and "high")

  Delete the old `/{sat}/{sector}/{ts}/` route. Verify with web tests:
  - Band 13 page with its neighbors.
  - The switcher from band 13 leads to TPW at the shared time and to ACHA at its nearest time, with a time label.
  - TPW shows a color scale and band 13 doesn't.
  - A product missing at that time returns 404.
- [x] 5.6 Point the overview and the status panel links at the new builders: the overview entry goes to the image page and the sector heading to the sector index. Verify with a web test that the overview link for GOES-19 Full Disk resolves (200).
- [x] 5.7 Replace the JSON endpoints with:
  - `/api/latest` (same shape, new `page_url`)
  - `/api/{sat}/{sector}/products`
  - `/api/{sat}/{sector}/products/{key}`, with `?date=` and `?page=`
  - `/api/{sat}/{sector}/times/{ts}`

  Delete `/api/{sat}/{sector}/scans` and `/api/{sat}/{sector}/{ts}`. Verify with web tests for each endpoint, including that `times/` returns both band 13 and TPW at the shared timestamp.
- [x] 5.8 Update the README routes table and `ROUTE_EXAMPLES` in `tests/test_readme.py` for every added and removed route, and update the AGENTS.md "URLs never contain internal IDs" invariant to describe the product-first order. Verify that `uv run pytest tests/test_readme.py` passes.

## 6. Integration check

- [x] 6.1 Run the full suite. Verify that `uv run pytest` passes with no warnings introduced by this change.
- [x] 6.2 Run ingest against a copied subset of real data, not the live tree and not the running deployment: a few `IMAGES/GOES-19/Full Disk` scans plus the matching and L2-only `L2/` scans, including one ACHT or SST at 5424². Use a scratch cache and database, with `timeout` around `ingest --once`. Verify that every L2 file becomes ready, then screenshot the sector index, the TPW image page and the SST image page with headless Firefox (throwaway profile). Check that the colors match the earlier LUT preview and that there are no false-color fringes at the disk edge.
- [x] 6.3 Mark the TODO.md "L2 products" item done, with a pointer to this change. Verify by reading the diff.

## Workflow follow-up

- Archive the change after implementation and review, so that the `imagery-ingest` and `imagery-viewer` deltas merge into `openspec/specs/`.
