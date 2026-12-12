# Proposal

## Why

Two GOES-19 Full Disk composites show up as "789" and "7 13 15". SatDump names these presets after their band numbers (`abi_789.png`, `abi_7_13_15.png`), and the site shows a composite's file name with underscores turned into spaces. Every other composite has a readable name, so these two stand out and don't say what they show. Two others, "ABI False Color" and "ABI Split Window Difference", carry an "ABI " prefix. Every composite is an ABI composite, so the prefix adds nothing.

## What Changes

- The composite from `abi_789.png` (bands 7, 8 and 9 as R, G and B) is shown as **Shortwave IR + Water Vapor**.
- The composite from `abi_7_13_15.png` (bands 7, 13 and 15 as R, G and B) is shown as **Shortwave + Longwave IR**.
- A leading "ABI " is dropped from composite names, so `ABI False Color` becomes **False Color** and `ABI Split Window Difference` becomes **Split Window Difference**. The rule also covers SatDump presets this receiver doesn't produce yet (e.g. "ABI Visible False Color").
- Products that are already indexed get the new names too, not just newly ingested ones.
- URL keys stay unchanged (`789`, `7-13-15`, `abi-false-color`, `abi-split-window-difference`), so existing links and `SATDS_DEFAULT_PRODUCTS` values keep working.
- Composites still have no description, these included.

## Capabilities

### New Capabilities

None.

### Modified Capabilities

- `imagery-ingest`: "Product identification" defers to a new "Composite display names" requirement. It drops the "ABI " prefix and assigns names to the `789` and `7_13_15` presets; any other composite name is shown as before.

## Impact

- `src/sat_datasite/naming.py`: an "ABI " prefix rule and a composite display-name table, used by `parse_image_file`.
- `src/sat_datasite/db.py`: a new appended migration that renames existing rows.
- `tests/test_naming.py` and the DB/migration tests.
- `openspec/specs/imagery-viewer/spec.md` scenarios still say `ABI False Color` as an example product name. They're illustrative and unchanged here.
- No URL, API or derivative changes. Nothing needs regenerating.
