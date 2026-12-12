# Design

## Context

`naming.parse_image_file` builds a composite's `display_name` from its file name (`_` → space) and its `key` from `slugify` of the same text. Ingest writes both into `products` only when it inserts a row (`INSERT … ON CONFLICT DO NOTHING`). Re-walks and source rewrites never touch `display_name` again.

The real archive has about 545 `789` rows and 531 `7-13-15` rows (Full Disk only). Both presets are defined in SatDump's `abi.json` as plain `ch7, ch8, ch9` and `ch7, ch13, ch15` stacks with per-channel equalization. The archive's `ABI`-prefixed composites are `ABI False Color` (all three sectors) and `ABI Split Window Difference` (Full Disk). `abi.json` also defines `ABI Visible False Color` and `ABI False Color IR Merge`, which this receiver doesn't produce.

## Goals / Non-Goals

**Goals:**
- New and existing rows show the new names.
- Keys, URLs and derivatives stay as they are.

**Non-Goals:**
- Renaming any other composite.
- Giving composites descriptions.
- A general mechanism for re-syncing names when naming rules change.

## Decisions

**Display-name rules live in `naming.py` and apply only to `display_name`.** `parse_image_file` computes the shown name in two steps:
1. Look up the raw name (the text after `abi_`) in `COMPOSITE_NAMES = {"789": "Shortwave IR + Water Vapor", "7_13_15": "Shortwave + Longwave IR"}`.
2. If it's not there, turn underscores into spaces and drop a leading `"ABI "` when text remains.

The key is still `slugify` of the underscores-as-spaces raw text, so `abi-false-color`, `789` and `7-13-15` are unchanged. `naming.py` is the only module that knows SatDump's names.
- *Prefix as a rule, not table entries:* it also covers presets this receiver doesn't produce yet, and it stays as one line.
- *Alternative:* derive keys from the new names (`false-color`). Rejected: it breaks existing URLs and `SATDS_DEFAULT_PRODUCTS` (the README and `.env.example` both cite `abi-false-color`). Existing rows would also need key rewrites under the `(scan_id, key)` uniqueness constraint.
- The prefix match is case-sensitive (`"ABI "`), the same as SatDump's preset names.

**Rename existing rows with an appended migration (3).** It's data only, three statements:
- `UPDATE products SET display_name = 'Shortwave IR + Water Vapor' WHERE kind = 'composite' AND key = '789'`
- the same for `7-13-15`
- `UPDATE products SET display_name = substr(display_name, 5) WHERE kind = 'composite' AND substr(display_name, 1, 4) = 'ABI ' AND length(display_name) > 4`

The prefix check uses `substr`, not `LIKE`, because SQLite's `LIKE` ignores case and the Python rule doesn't. The migration runs once, under the existing `BEGIN IMMEDIATE` migration lock, in whichever process starts first.
- *Alternative:* have ingest update `display_name` whenever it differs from the parsed name. That's more general, but it adds a write path that runs on every walk to fix one-time renames.
- *Alternative:* map names at read time in the web layer. Rejected: `display_name` is used in SQL ordering (`PRODUCT_ORDER`, `MIN(p.display_name)`), so stored and shown names would disagree.

**The migration repeats the names as literals.** Migrations are frozen history and must not import the current table. A test checks that migrated rows equal what `parse_image_file` now produces for the same files, so drift is caught today. Note: `db._split_sql` splits on `;`, so the names must not contain one (they don't).

## Risks / Trade-offs

- [Sort order moves] Composites sort by `display_name`, so the renamed products move: `False Color` to the Fs, the numeric ones from the top to the Ss. → Expected; no action.
- [Rows inserted between deploy and migration] Not possible: both processes run `migrate()` before doing any work, and new rows already get new names from `naming.py`.
- [A future rename needs another migration] → Accepted; this is the pattern.

## Migration Plan

Deploy normally. On first start, migration 3 renames the existing rows.

Rollback: older code runs on a version-3 database (`migrate()` only applies the migrations it knows, and version 3 adds no schema). Existing rows keep the new names, and rows inserted afterward get the old ones. The product switcher then shows one name per key (`MIN(display_name)`), and a manual `UPDATE` restores consistency if ever needed. Derivatives and URLs are unaffected.
