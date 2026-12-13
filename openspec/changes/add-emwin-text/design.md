# Design

## Context

See proposal.md for motivation and specs/ for requirements. Facts measured on the live folder on 2026-12-13 (99,711 files, 1.1 GB, about 4 days):

- Every product ID is exactly 8 characters: type (3), issuing office (3), suffix (2). The suffix is the state of the issuing office or centre, `US` for products with no state, or a country-like code for foreign bulletins.
- CT, DE, NH, NJ, RI and DC have no files under their own suffix. Their offices sit in a neighbouring state (`PHI` is `PA`, `BOX` is `MA`, `OKX` is `NY`, `LWX` is `MD`).
- 12,616 files pass the name filter of decision 1: about 3,200 a day across all states, about 95,000 at 30 days of retention. The largest is 157 KB. A further 591 have a catalogued type and a foreign suffix (`CN` 538, `CI` 36, `BA` 11, `FM` 6); these are readable Canadian and Caribbean statements, not data.
- Zone codes, parsed as decision 4 describes, in a sample of 3,000 of those files: 73% carry them. Of those, 38% name only the suffix state, 36% name it and others, and 26% do not name it at all (marine zones, and offices writing for a neighbouring state).
- A forecast discussion ends with a list of the zones under advisory, on indented lines such as `     GAZ132>136-149-364.`. These are not zone lines. Read as such, they made 130 of the development subset's discussions look zoned, and a discussion would then be shown or hidden by whichever hazards were active (found in task 7.3).
- The Day 4-8 Convective Outlook's first dotted line is `...DISCUSSION...`, a section label. One-word runs are not headlines.
- A zone line often changes state partway (`KSZ073-097-101-MOZ055>058-…`) or runs over several lines. A pattern that reads only the first code of each line loses a prefix in 8% of zoned bulletins.
- Zone prefixes seen that are not states: `AM`, `AN`, `GM`, `LC`, `LE`, `LH`, `LM`, `LO`, `LS`, `PH`, `PK`, `PM`, `PS`, `PZ`, `SL` (marine areas), `FM`, and a placeholder `XX`.
- Great Lakes marine forecasts have the suffix `US` and marine zone codes (`NSHGRBUS` has `LMZ`). National outlooks (`SWODY1US`, `HFFEP1US`) have none. The Weather Prediction Center's main discussions have the suffix `MD` (`PMDSPDMD`, `PMDEPDMD`).
- Listing the folder takes 32 ms and filtering names by type takes 23 ms. At 30 days (about 720,000 files) that is roughly 0.4 s per pass.
- Lines end CR CR LF. Non-ASCII bytes occur in under 1% of bulletins and were valid UTF-8 where seen. About 20 pairs share a product and KWIN timestamp and differ only in sequence number.
- Headline lines (`...TEXT...`) are reliable for some types and misleading for others: `AFD` yields `New AVIATION`, `OFF` yields a "Please refer to…" notice, `TOR`, `SVR`, `SMW` and `LSR` have none, and `ZFP` and `HWO` yield the first segment's hazard, which may be for a zone outside the configured regions.

Constraints from the existing code: only the ingest main process writes the database; web opens read connections; source files are served only through relpaths stored in the index after a `realpath` containment check; `naming.py` is the only module that knows SatDump's name formats; retention (`retention.py`) is the only code that deletes from the data directory, its selection is pure (no database), and it already expires `EMWIN/Text/` files, treating them as unindexed.

## Goals / Non-Goals

**Goals:**

- Keep the added per-pass cost of `EMWIN/Text/` to well under a second at 30 days of retention, with no file opened or stat'ed more than once in the normal case.
- Make a change of region settings take effect without re-reading files.

**Non-Goals:**

- A mapping from offices to the states they serve.
- Parsing VTEC, expiry times or any other bulletin structure beyond zone-code prefixes and a headline.
- Full-text search.
- Showing bulletins on the imagery overview or the receiver status panel.
- Marking a warning as expired or cancelled. The catalog shows each product's newest bulletin with its time and nothing more.

## Decisions

### 1. Two-stage filter: name first, region by body

The walk matches each `EMWIN/Text/` name against a new `EMWIN_TEXT_FILE_RE` in `naming.py`. A name is wanted when:

- its product ID is on the national list (any suffix), or
- its type is in the type catalog, its suffix is in `EMWIN_TEXT_US_SUFFIXES` (the 50 states, `DC`, `PR`, `GU`, `AS`, `VI`, `MP`, and `US`), and it is not `OFFN<nn>US`.

This is free of I/O. Only wanted names are stat'ed and, once settled, read to extract zone-code prefixes. A cheap pre-check (`name[name.rfind("-") + 1:][:3] in types`) runs before the regex, so the 87% of names with other types cost one slice and one set lookup.

**The name filter never depends on the region or national settings.** The only setting it sees is the whole-folder off switch (decision 6). A national bulletin is indexed and stored `hidden` while national products are off, so the delete guard never sees it as missing.

Alternatives:

- Filter on the state suffix alone. No reads at all, but it shows nothing for six states and misses the 26% of zoned bulletins that do not name their suffix state.
- Read every file. About 24,000 reads a day, most of them for data products that are out of scope.

### 2. Catalogs in `naming.py`

Three tables, next to `EMWIN_PRODUCTS`:

- `EMWIN_TEXT_TYPES`, type to (display name, subject, has-headline). Initial content, with headline types marked `*`:

  | Subject | Types |
  |---|---|
  | Watches, warnings & advisories | `TOR`, `SVR`, `SVS*`, `FFW`, `FFS`, `FFA`, `FLW`, `FLS*`, `WSW*`, `NPW*`, `SPS`, `CFW*`, `RFW`, `MWW*`, `SMW`, `MWS`, `SQW`, `AWW`, `LAE`, `HLS`, `SWO*` (mesoscale discussions, which carry zone codes) |
  | Forecasts | `ZFP`, `AFD`, `HWO`, `NOW`, `SFP`, `AFP`, `REC`, `TVL`, `FWS` |
  | Marine | `CWF`, `NSH`, `GLF`, `OFF`, `SRF`, `ICE` |
  | Reports & statements | `LSR`, `PNS*`, `RER*`, `DGT`, `ESF`, `RWS` |

  `FFW`, `FFS` and `HLS` were not in the four-day sample (no flash floods or tropical systems in December); they are included because they are the standard companions of types that were. `FWF`, `RFD` and `SMF` are left out as tabular: a fire weather forecast is a per-zone table, a fire danger statement an hourly grid, a smoke management forecast lists of values.

- `EMWIN_TEXT_NATIONAL`, product ID to display name: `SWODY1US`, `SWODY2US`, `SWODY3US`, `SWOD48US` (headline types, as `SWO`), `FWDDY1US`, `FWDDY2US`, `FWDD38US`, `NWXQP2US`, `NWXPREUS`, `NWXHSDUS`, `PMDSPDMD`, `PMDEPDMD`, `DAYDISUS`, `DAYTDFUS`, `DAYDSFUS`, the NWS high seas forecasts (`HFFEP1US`, `HFFEP2US`, `HFFEPIUS`, `HFFNP1US`, `HFFAT1US`, `HFFAT2US`), and the families `ALT*US` (space weather alerts), `TSU*US` and `TIB*US` (tsunami messages), matched by type and suffix.

  A product ID on this list is national and nothing else: it never takes the regional path, so `PMDSPDMD` is not shown to a Maryland deployment with national products off. Other IDs of the same types (`NWXCANUS`, a Canadian discussion; `DAYINDUS`, a table of indices) are never wanted.

- `EMWIN_TEXT_REGION_PREFIXES`, the known region codes: the state and territory codes plus the marine areas listed in Context. Used only for the startup warning about an unknown entry.

A regional product's display name is `<type name> (<office>)`, for example "Zone Forecast (IND)". Office names are not looked up: the 200 offices seen would need a table that this change does not otherwise use.

Names and subjects are resolved from the catalog when a page is rendered, as for EMWIN images, so editing a name needs no reindex. The product key is the lower-cased product ID and never depends on the catalog, so no re-keying step is needed.

### 3. A new table, `emwin_text`

```
id, product_id, key, type, office, suffix,
issued_time, seq, src_relpath UNIQUE, src_size, src_mtime_ns,
prefixes,        -- sorted zone-code prefixes found in the body, "NC,SC"; "" for none
headline,        -- NULL when the type has none or the body has none
status,          -- pending | ready | hidden | error
attempts, next_attempt_at, last_error,
UNIQUE (key, issued_time, seq)
INDEX (key, status, issued_time, seq)
INDEX (status, next_attempt_at)   -- the read step's queue
```

Added by one appended entry in `db.MIGRATIONS`. A separate table, not more columns on `emwin_images`: bulletins have no derivatives, no dimensions and no worker lifecycle, and a shared table would put up to 95,000 text rows in front of every image query.

`status = 'ready'` is the only path to visibility, as for products and images. `hidden` means read successfully but not matching the current settings. Storing `prefixes` for hidden rows is what lets a settings change apply without re-reading (decision 6).

### 4. Bulletins are read in the ingest main process

A read step, `read_text(limit)`, takes up to `TEXT_MAX_READS_PER_STEP` (500) due `pending` or `error` rows whose file is settled, newest first, and sets each to `ready`, `hidden` or `error` in one transaction. A read is at most 1 MiB of a local file plus a line scan, well under a millisecond.

- In `run_forever` it runs once per pass, after `walk_and_index` and before `fill`, so a backlog is spread over passes and never delays imagery jobs by more than one step.
- In `run_once` it repeats until it returns no work, before the existing `fill`/`collect` loop, so `ingest --once` still means "process until idle".

Alternative: run reads as jobs in the process pool. `JOB_TABLES` assumes a thumbnail and a display derivative per row, and pickling a job costs more than the read itself.

The step reads its batch of files first and opens the write transaction only for the updates, so a slow data mount never holds the lock that web's startup `migrate()` needs. A symlink in `EMWIN/Text/` is indexed without stat'ing its target (size and mtime 0), so not even an outside file's metadata is recorded. Before opening a file the step resolves it and checks that it stays inside the data directory, as serving does. A path that escapes becomes `error` without being opened, so nothing from outside the data root can reach `headline`. Failures (`OSError`, an escaping path, a file over 1 MiB) use the existing backoff formula and `retry_max_seconds` cap; there is no permanent-failure state, so such a row is rechecked at the cap interval and stays `error` while its cause lasts.

Zone codes are parsed line by line. A zone line starts, unindented, with `^[A-Z]{2}[CZ](?:\d{3}|ALL)[->]` and holds nothing but zone characters up to a final `-`; following lines matching `^[A-Z0-9>-]+-$` continue it until a line ending in `\d{6}-`. Every `([A-Z]{2})[CZ]` followed by three digits or `ALL` on those lines yields a prefix. This is the parser the Context figures were measured with. The body is decoded as UTF-8 with Latin-1 as the fallback, for both the scan and the page.

A headline is taken only for types marked in the catalog, so it never depends on the region settings and never needs recomputing.

### 5. Indexed bulletins are not stat'ed again

Each pass loads the `emwin_text` rows once (`src_relpath`, `status`, `id`: up to 95,000 short rows, estimated at 0.1 to 0.2 s; measured at 3.6 ms for 3,135 rows on the development subset, about 0.11 s at 95,000). The walk gets the set of relpaths that are `ready` or `hidden` and records those names as present without a stat; `WalkResult.text_files` holds a size and mtime only for names that were stat'ed. The same loaded rows serve the removal diff, so the table is read once per pass, not twice.

Without this, a pass would stat up to 95,000 files every 15 seconds.

The cost: a bulletin whose file is rewritten in place after it was read keeps its old `prefixes` and `headline`. Bulletins arrive whole and each has its own sequence number, so this was not observed. The page reads the live file, so the text shown is always current.

### 6. Visibility is recomputed at ingest start

`Ingestor.__init__` (next to `refresh_emwin_keys`) recomputes `ready`/`hidden` for every read row from `product_id`, `prefixes` and the current settings, in one transaction, and logs how many rows changed. It runs on every start: 95,000 rows of string work is well under a second, and that is simpler than storing a fingerprint of the settings.

The same pure function, `naming.emwin_text_visible(product_id, prefixes, regions, national)`, decides visibility when a bulletin is first read.

The same step deletes rows whose name is no longer wanted after a catalog edit. This is a removal outside the delete guard, and deliberately so: the guard protects against files that vanish, and here the files are still present and the code has stopped wanting them. `AGENTS.md` records it as the one exception, alongside prune.

Alternative: have web filter at query time from its own settings. Every query would need a per-row prefix test, and web and ingest could disagree on what is visible while one of them runs an older environment. One such disagreement remains and is accepted: the catalog page's "not enabled" message comes from web's settings.

When text indexing is off (no regions, national off) the walk does not list `EMWIN/Text/` and the startup step hides every row. The removal step skips the `EMWIN/Text` unit silently in that state: no rows are removed and no warning is logged. Rows stay hidden, so turning indexing back on needs no re-read; they leave through retention.

### 7. Text is served from the source file

The index holds no bulletin bodies. The bulletin page and `original.txt` resolve `src_relpath` under the data directory, apply the same `realpath` containment check as `/img/`, and read the file. The page normalises line endings (CR CR LF and CR LF to LF) and relies on Jinja autoescaping inside a `<pre>`. The original is sent as `text/plain; charset=utf-8` with `X-Content-Type-Options: nosniff`, since its content comes off a broadcast.

**This default was proposed during exploration and not explicitly confirmed.** The alternative is a body column: about 95,000 rows averaging 10 KB is close to 1 GB in SQLite at 30 days for all states, and far less for one state. Serving from source costs nothing to store, and a bulletin that retention has deleted is correctly gone.

### 8. No office-to-state table

A bulletin without zone codes matches on its suffix only. A New Jersey deployment lists `NJ` (zone-coded bulletins from `PHI` and `OKX`) and adds `PA` and `NY` if it wants those offices' discussions too. The README documents this, with the table of the six affected states and the list of marine prefixes.

**Also proposed during exploration and not explicitly confirmed.** The alternative, learning which states an office serves from the zone codes of its other bulletins, would make visibility depend on arrival order.

`US` is rejected as a region at startup. It is a suffix, not a zone prefix, and accepting it would show every unzoned `US`-suffixed bulletin whatever the national setting says.

### 9. Removal, delete guard and prune

- `EMWIN/Text` is added to `listed_emwin_dirs` when listed. Removal of text rows whose file is gone uses the same per-directory guard logic as `_update_emwin`, applied to `emwin_text` rows with `EMWIN/Text` as their unit, with the silent skip of decision 6 when indexing is off.
- `retention.select_expired` stays pure and keeps selecting every expired bulletin by name. `ExpiredFile.indexed` becomes `table`: `"emwin_images"`, `"emwin_text"` or `None`. For a bulletin it is `"emwin_text"` when `naming` says the name is wanted, and `None` otherwise, so the 87% of bulletins that are never indexed cost no database lookup. `_prune_file` deletes the row by `src_relpath` after the file.
- `_prune_orphaned_emwin_rows` gets a text counterpart for rows left by an interrupted prune.
- `_dir_has_rows` checks `emwin_text` as well as `emwin_images` for an `emwin` directory, so an empty `EMWIN/Text/` is not removed while rows refer to it.
- `PruneStats` and the prune log line gain a bulletin count.

### 10. Routes and URLs

```
/emwin/text/                              catalog
/emwin/text/{key}/                        history (?date=, ?page=)
/emwin/text/{key}/{id}/                   bulletin
/emwin/text/{key}/{id}/original.txt       source file
/api/emwin/text/products
/api/emwin/text/products/{key}
```

Registration order matters in two places:

- The four page routes go before `/emwin/{key}/` and `/emwin/{key}/{image_id}/`, which would otherwise take `text` as an image product key.
- The two API routes go before `/api/{sat}/{sector}/products` and `/api/{sat}/{sector}/products/{key}`, which would otherwise match them with satellite `emwin` and sector `text`.

An EMWIN image product with the raw ID `TEXT` would be shadowed by the first rule. `EMWIN_FILE_RE` does not forbid it; every ID seen has eight characters, so this is accepted.

URL builders go in `web/urls.py`. The bulletin ID uses `emwin_image_id`; parsing rejects an ID with no sequence number, which `parse_emwin_image_id` alone would accept as an LRIT ID. History and API pages use the existing `PAGE_SIZE` of 48.

Alternative: a top-level `/bulletins/`. It would need the same ordering care against `/{sat}/{sector}/`, and bulletins are EMWIN content.

The header gains an "EMWIN text" link on every page, next to "EMWIN".

## Risks / Trade-offs

- [The catalog misses a readable type] → Types absent from the catalog are invisible by design. The ingest log reports, once per start, the count of files per type among US-suffix names the name filter rejects (uncatalogued types, plus the few catalogued ones excluded by product ID), so a missing type is easy to spot. Hurricane-season products (`TCP`, `TCD`, `TWO`, `TCV`) and other out-of-season types were not in the December data and are not in the catalog; see Open Questions.
- [A suffix means two things] → `CA` is California and also appears on Caribbean and Central American data bulletins. All 51 catalogued-type `CA` IDs seen are California offices. A clash would show a stray foreign bulletin of a catalogued type to a California deployment.
- [The suffix is the issuing centre's state] → Unzoned products of a national centre match that centre's state: `OFFN04FL` shows for `FL`. Harmless, and occasionally surprising.
- [Placeholder zone codes] → A bulletin whose only zone codes use an unknown prefix (`XXZ059`) counts as zoned and loses its suffix fallback. One such office was seen, and its bulletins also carried real codes.
- [Marine forecasts need marine prefixes] → A Florida deployment sees no coastal waters forecast until it adds `AM` and `GM`. The README lists the marine prefixes; an unknown entry gets a startup warning.
- [Folder growth] → The name filter is linear in folder size: about 0.4 s per pass at 30 days, plus the row load of decision 5. This roughly doubles today's 0.5 s walk. Mitigation is retention, already in place; task 7.2 measures it.
- [A stale warning looks current] → A warning product's newest bulletin may be days old and long expired. The catalog shows its time; nothing else marks it.
- [Most urgent products have no headline] → Tornado and severe thunderstorm warnings list with a time only. Their text has no `...` headline line to take.
- [Web reads source files on each bulletin view] → One small local read per request, the same as serving an image original.

## Development and testing

Work against real data uses `SATDS_EMWIN_TEXT_REGIONS=GA,TN` with national products on, on a copied subset of `EMWIN/Text/` (task 7.2), never on the live folder. The settings alone do not bound the work: by decision 1 every wanted name is read whatever the regions are, so it is the subset that keeps a run small. Over the four days measured, Georgia and Tennessee offices issued 285 wanted bulletins and the national list 248. Unit tests keep their own fixture regions.

## Migration Plan

1. Deploy. `migrate()` adds `emwin_text`. With default settings, the first passes read every wanted name (about 12,600 today) at 500 per pass and show national products only.
2. Set `SATDS_EMWIN_TEXT_REGIONS` in `.env` and restart ingest. Regional bulletins already read appear at once.

Rollback: deploy the previous version. The extra table is ignored by older code; nothing in the data directory or cache changed.

## Open Questions

- Whether to show office names ("Indianapolis") instead of office IDs. It needs an office table and can be added later without changing keys or URLs.
- Which out-of-season types to add to the catalogs (National Hurricane Center advisories and outlooks, tropical watches, dust storm and extreme wind warnings). They can be added when their files can be inspected; a catalog addition needs no migration.
