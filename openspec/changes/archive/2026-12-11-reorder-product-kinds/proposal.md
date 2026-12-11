# Proposal

## Why

The sector page (for example GOES-19 Full Disk) and the product switcher list Bands first, so visitors scroll past every single-band image before reaching the composites, which are the products most people open. Leading with Composites, then Derived, then Bands puts the most-viewed products first.

## What Changes

- The sector page `/{sat}/{sector}/` groups products as Composites, Derived, Bands, in that order (was Bands, Composites, Derived).
- The product switcher on the product image page `/{sat}/{sector}/{product}/{ts}/` uses the same order.
- Ordering inside each group is unchanged: composites by name, derived by code, bands by number.
- The group order still comes from the single kind tuple `KINDS` in `naming.py`, which both pages already share through `grouped()`.
- Not changed: the SQL row order (`db.KIND_RANK`) used for flat, ungrouped lists, and the overview's default-product fallback.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `imagery-viewer`: the "Sector product index" and "Product switching" requirements change their group order from Bands, Composites, Derived to Composites, Derived, Bands.

## Impact

- `src/sat_datasite/naming.py`: reorder `KINDS`.
- `tests/test_web.py`: the sector heading-order assertion, plus a new check of the switcher's group order.
- `README.md`: the `GET /{sat}/{sector}/` route description.
- No URL, database, migration or ingest changes.
