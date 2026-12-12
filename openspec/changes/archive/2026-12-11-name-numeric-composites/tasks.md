# Tasks

## 1. Naming

- [x] 1.1 Add `COMPOSITE_NAMES` to `src/sat_datasite/naming.py` (`"789"` → `Shortwave IR + Water Vapor`, `"7_13_15"` → `Shortwave + Longwave IR`, keyed by the raw name after `abi_`). In `parse_image_file`, use the mapped name as `display_name` and keep the key derived from the raw name. Verify with a new `tests/test_naming.py` test: `abi_789.png` gives `("composite", "Shortwave IR + Water Vapor", "789", "")` for kind, display name, key and description, and `abi_7_13_15.png` gives `("composite", "Shortwave + Longwave IR", "7-13-15", "")`.
- [x] 1.2 In `parse_image_file`, drop a leading case-sensitive `"ABI "` from unmapped composite names when text remains. Update `test_composite`: `abi_ABI_False_Color.png` gives `("composite", "False Color", "abi-false-color", None)`, `abi_ABI_Split_Window_Difference.png` gives `Split Window Difference` with key `abi-split-window-difference`, and `abi_ABI.png` keeps `ABI`. Verify that test passes.
- [x] 1.3 Verify `test_derived_keys_never_collide_with_imagery_keys` still passes, and add an assertion there (or a sibling test) that every `REAL_COMPOSITES` key equals `slugify` of its underscores-as-spaces raw name, so no key moved. Update the `tests/conftest.py` docstring line that says `ABI False Color` to `False Color`.

## 2. Existing rows

- [x] 2.1 Append migration 3 to `db.MIGRATIONS` with a comment that it's data-only: the two `UPDATE products SET display_name = … WHERE kind = 'composite' AND key = …` statements for `789` and `7-13-15`, and the `substr`-based `ABI ` prefix `UPDATE` from design.md. Don't edit migrations 1–2.
- [x] 2.2 Add `test_migration_3_renames_composites` to `tests/test_db.py`, following `test_migration_2_upgrades_a_version_1_database`. Build a version-2 database holding composites with the old names (`789`, `7 13 15`, `ABI False Color`, `ABI Split Window Difference`), one lowercase `abi lowercase`, and `Cloud Top IR`. Run `migrate()`, then assert:
  - each old-named row now equals `parse_image_file(...).display_name` for its source file;
  - `abi lowercase` and `Cloud Top IR` are unchanged;
  - keys are untouched;
  - `schema_version` is `[1, 2, 3]`.

  Verify `test_migrate_is_idempotent` and the concurrent-migrate tests still pass.

## 3. Integration

- [x] 3.1 Run `uv run pytest` (full suite) and `openspec validate name-numeric-composites --strict`; both pass.
- [x] 3.2 Against a copy of the live index (not the deployment's volume), run `migrate()`. Check `SELECT key, display_name, COUNT(*) FROM products WHERE kind = 'composite' GROUP BY 1,2`: one row per key, no `ABI ` prefixes, and the two numeric keys carry their new names. Render the Full Disk sector page with headless Firefox and confirm `False Color`, `Split Window Difference`, `Shortwave IR + Water Vapor` and `Shortwave + Longwave IR` appear in the composite list.

## Workflow follow-up

- Archive the change after review; `imagery-ingest` picks up the modified "Product identification" and the new "Composite display names" requirement.
