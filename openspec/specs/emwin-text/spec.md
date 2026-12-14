# emwin-text Specification

## Purpose

Indexes and serves the human-readable text bulletins SatDump saves from EMWIN (forecasts, warnings, discussions and reports), limited to configured regions and national products, browsable by product and issuing office.

## Requirements

### Requirement: Bulletin discovery
The system SHALL discover files in `EMWIN/Text/` named `<X>_<…>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<priority>-<PRODUCTID>.txt` or `.TXT`, where `<PRODUCTID>` is eight letters or digits: a three-character type, a three-character issuing office and a two-character suffix. Only bulletins whose type is in the type catalog, or whose product ID is on the national list, SHALL be considered. Every other file SHALL be ignored without being opened. A missing `EMWIN/Text/` SHALL NOT be an error.

#### Scenario: Zone forecast discovered
- **WHEN** `EMWIN/Text/A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT` is fully written and `IN` is a configured region
- **THEN** it is indexed as a bulletin of product `ZFPINDIN`, type `ZFP`, office `IND`, issued at `2026-12-11T11:14:53Z`, with sequence number `428726`

#### Scenario: Data bulletin ignored
- **WHEN** `EMWIN/Text/` holds `A_SACA31KWBC102000_C_KWIN_20261210201002_385997-2-SAHOURLY.txt`
- **THEN** nothing is indexed for it and the file is not opened

#### Scenario: Tabular product ignored
- **WHEN** `EMWIN/Text/` holds bulletins of types `PFM`, `AFM`, `SFT`, `FWF`, `RFD`, `SMF`, `RWR`, `CLI` and `CF6` from a configured state
- **THEN** none of them is indexed

#### Scenario: Non-matching name
- **WHEN** `EMWIN/Text/` holds `notes.txt`
- **THEN** nothing is indexed for it and ingest continues without error

#### Scenario: No Text directory
- **WHEN** the data directory has `EMWIN/` but no `EMWIN/Text/`
- **THEN** ingest runs normally and logs no error about it

### Requirement: Foreign and excluded bulletins
A bulletin of a catalogued type SHALL be considered only when its suffix is a US state or territory code or `US`. The NAVTEX forecasts `OFFN<nn>US` SHALL be ignored. Ignored bulletins SHALL NOT be opened. This rule does not apply to product IDs on the national list.

#### Scenario: Canadian statement
- **WHEN** `EMWIN/Text/` holds a bulletin of product `SPSWXXCN`
- **THEN** nothing is indexed for it and the file is not opened

#### Scenario: NAVTEX forecast
- **WHEN** `EMWIN/Text/` holds a bulletin of product `OFFN01US`
- **THEN** nothing is indexed for it

### Requirement: Type catalog
Each allowed type SHALL have a display name and one subject: Watches, warnings & advisories, Forecasts, Marine, or Reports & statements. A product's display name SHALL combine the type's name with the issuing office. Types that are not in the catalog SHALL NOT be indexed, including types the catalog has never seen.

#### Scenario: Known type
- **WHEN** a bulletin of `ZFPINDIN` is indexed
- **THEN** its product is shown under Forecasts with a name that includes "Zone Forecast" and `IND`

#### Scenario: Unknown type
- **WHEN** `EMWIN/Text/` holds a bulletin of product `QQQINDIN` from a configured state
- **THEN** nothing is indexed for it

#### Scenario: Catalog edit takes effect at restart
- **WHEN** a type's display name or subject is changed in the catalog and the application restarts
- **THEN** pages show the new name and subject for bulletins already indexed

#### Scenario: Type removed from the catalog
- **WHEN** a type is removed from the catalog and ingest restarts, while its bulletin files are still in `EMWIN/Text/`
- **THEN** its bulletins are no longer shown, and no delete-guard warning is logged for them

### Requirement: Zone codes
The system SHALL find a bulletin's zone codes in its zone lines. A zone line starts at the beginning of a line with `<PP>Z<nnn>`, `<PP>C<nnn>`, `<PP>Z000` or `<PP>ZALL` followed by `-` or `>`; it continues over following lines until a line that ends with a six-digit time and `-`. Each of its lines is made only of letters, digits, `-` and `>` and ends with `-`. Every `<PP>Z` or `<PP>C` code on those lines counts, wherever it appears, and `<PP>` is its prefix.

#### Scenario: State changes mid-line
- **WHEN** a bulletin has the zone line `KSZ073-097-101-MOZ055>058-066>071-121200-`
- **THEN** its prefixes are `KS` and `MO`

#### Scenario: Zone line over several lines
- **WHEN** a zone line starts `TXC049-081-083-095-151-235-253-267-281-307-319-327-333-399-` and continues on the next line with `OKC441-451-102100-`
- **THEN** its prefixes are `TX` and `OK`

#### Scenario: All-zones form
- **WHEN** a bulletin has the zone line `LAZ000-130245-`
- **THEN** its prefix is `LA`

#### Scenario: Advisory list in a discussion
- **WHEN** a forecast discussion ends with an indented list such as `     GAZ132>136-149-364.` and has no zone line
- **THEN** it has no zone codes

#### Scenario: Codes in running text
- **WHEN** a bulletin's prose mentions `INZ047` in the middle of a sentence and it has no zone line
- **THEN** it has no zone codes

### Requirement: Region filter
A bulletin SHALL be shown only when it matches a configured region. A region is a two-letter zone-code prefix: a US state or territory, or a marine area. A bulletin with zone codes matches when any code's prefix is configured. A bulletin with no zone codes matches when its suffix is configured.

#### Scenario: Zone codes name a configured state
- **WHEN** `NC` is the only configured region and `...-SPSGSPSC.txt` has the zone line `NCZ033-048>050-052-053-059-110400-`
- **THEN** the bulletin is shown, although its suffix is `SC`

#### Scenario: Zone codes name other states only
- **WHEN** `SC` is the only configured region and the same bulletin has only `NCZ` zone codes
- **THEN** the bulletin is not shown

#### Scenario: Own office, state named mid-line
- **WHEN** `MO` is the only configured region and `...-HWOSGFMO.txt` has the zone line `KSZ073-097-101-MOZ055>058-066>071-121200-`
- **THEN** the bulletin is shown

#### Scenario: No zone codes, suffix matches
- **WHEN** `IN` is configured and `...-AFDINDIN.txt` has no zone codes
- **THEN** the bulletin is shown

#### Scenario: Marine area
- **WHEN** `LM` is configured and `...-NSHGRBUS.txt` has the zone line `LMZ521-522-541>543-121000-`
- **THEN** the bulletin is shown

#### Scenario: Marine forecast from a configured state
- **WHEN** `FL` is the only configured region and `...-CWFTAEFL.txt` has only `GMZ` zone codes
- **THEN** the bulletin is not shown

#### Scenario: Several segments
- **WHEN** `KY` is configured and a bulletin has one segment with `INZ` codes and a later one with `KYZ` codes
- **THEN** the bulletin is shown

### Requirement: National products
The system SHALL keep a list of national products, each a full product ID or a family of IDs sharing a type, with a display name. A product ID on the list MAY have any suffix. A bulletin SHALL be shown as a national product when its product ID is on that list, its body has no zone codes, and the national products setting is on. National products SHALL be shown under their own subject, National, whatever regions are configured.

#### Scenario: Convective outlook
- **WHEN** the national products setting is on and `...-SWODY1US.txt` has no zone codes
- **THEN** it is shown under National as the Day 1 Convective Outlook, with any or no regions configured

#### Scenario: National product with a state suffix
- **WHEN** the national products setting is on, `MD` is not configured and `...-PMDSPDMD.txt` has no zone codes
- **THEN** it is shown under National as the Short Range Forecast Discussion

#### Scenario: National products off
- **WHEN** the national products setting is off
- **THEN** `SWODY1US` bulletins are not shown

#### Scenario: National products off, suffix state configured
- **WHEN** the national products setting is off and `MD` is a configured region
- **THEN** `PMDSPDMD` bulletins are not shown

#### Scenario: Zone-coded bulletin with a US suffix
- **WHEN** the national products setting is on, `LA` is not configured and `...-SWOWKCUS.txt` has the zone line `LAZ000-130245-`
- **THEN** the bulletin is not shown

#### Scenario: US suffix not on the list
- **WHEN** the national products setting is on and `...-NWXCANUS.txt` exists
- **THEN** nothing is shown for it

### Requirement: Text indexing can be switched off
When no region is configured and the national products setting is off, the system SHALL NOT index any bulletin and SHALL NOT open any file in `EMWIN/Text/`, and it SHALL NOT log a warning about that folder on each pass. When no region is configured and the national products setting is on, only national products SHALL be shown.

#### Scenario: Nothing configured, national off
- **WHEN** the regions setting is unset and the national products setting is off
- **THEN** no bulletin is indexed, the text catalog says that text bulletins are not enabled, and passes log no warning about `EMWIN/Text`

#### Scenario: Default settings
- **WHEN** neither setting is given
- **THEN** national products are shown and no state or marine bulletin is

### Requirement: Setting changes apply to indexed bulletins
When the regions setting or the national products setting changes and ingest restarts, bulletins already in `EMWIN/Text/` SHALL be shown or hidden according to the new settings, without waiting for new bulletins to arrive. A bulletin hidden by the settings SHALL stay indexed while its file exists.

#### Scenario: Region added
- **WHEN** `OH` is added to the regions setting and ingest restarts
- **THEN** Ohio bulletins that arrived before the change are shown

#### Scenario: Region removed
- **WHEN** `OH` is removed from the regions setting and ingest restarts
- **THEN** bulletins that matched only `OH` are no longer shown and their pages return 404

#### Scenario: National products switched off and on again
- **WHEN** the national products setting is turned off with `IN` configured, ingest runs several passes, and the setting is turned on again
- **THEN** no delete-guard warning is logged while it is off, and the national bulletins that were shown before are shown again

### Requirement: Bulletin time and identity
A bulletin's time SHALL be the 14-digit timestamp after `KWIN`. Two bulletins of one product with the same timestamp and different sequence numbers SHALL be two separate bulletins; neither SHALL replace or hide the other. Within a product, bulletins SHALL be ordered by time, then by sequence number.

#### Scenario: Header time ignored
- **WHEN** a bulletin is named `A_FPUS53KIND111114_C_KWIN_20261211111453_428726-3-ZFPINDIN.TXT`
- **THEN** its time is `2026-12-11T11:14:53Z`

#### Scenario: Two bulletins at one timestamp
- **WHEN** two bulletins of one product share a KWIN timestamp and have sequence numbers `421236` and `421240`
- **THEN** both are listed, and the `421240` one is the newer in history and navigation

### Requirement: Only settled, readable bulletins become visible
A bulletin SHALL become visible only after its file has been unmodified for the settle interval and has been read in full. A file that cannot be read SHALL be retried with backoff and not shown meanwhile. A file larger than 1 MiB SHALL NOT be shown. A file whose resolved path is outside the data directory SHALL NOT be read or shown. A single run of `ingest --once` SHALL read every settled bulletin before it exits.

#### Scenario: File still being written
- **WHEN** a bulletin file was modified more recently than the settle interval
- **THEN** it is not visible yet, and it becomes visible in a later pass

#### Scenario: Unreadable file
- **WHEN** a bulletin file cannot be opened
- **THEN** it is not visible, other bulletins are unaffected, and it is tried again later

#### Scenario: Oversized file
- **WHEN** a file with a matching name is 5 MiB
- **THEN** it is not visible for as long as it stays that size

#### Scenario: Symlink escaping the data directory
- **WHEN** a matching name in `EMWIN/Text/` is a symlink to a file outside the data directory
- **THEN** the target is not read, and the bulletin appears in no catalog, history or API response

#### Scenario: One-shot ingest over a backlog
- **WHEN** `ingest --once` runs over 2,000 settled bulletins of catalogued types
- **THEN** all 2,000 have been read when it exits

### Requirement: Bulletin headline
For types the catalog marks as having headlines, the system SHALL record a bulletin's headline: the first line or run of lines that starts and ends with `...`, joined into one line, without the dots, cut to 200 characters. A run of a single word is a section label and is passed over. A bulletin of any other type, or with no such line, SHALL have no headline.

#### Scenario: Section label is not a headline
- **WHEN** a Day 4-8 outlook's only dotted line is `...DISCUSSION...`
- **THEN** it has no headline

#### Scenario: Headline over two lines
- **WHEN** a `WSW` bulletin contains `...WINTER WEATHER ADVISORY NOW IN EFFECT UNTIL 1 PM PST THIS` followed by `AFTERNOON...`
- **THEN** its headline is `WINTER WEATHER ADVISORY NOW IN EFFECT UNTIL 1 PM PST THIS AFTERNOON`

#### Scenario: Type without headlines
- **WHEN** an `AFD` bulletin contains the line `...New AVIATION...`
- **THEN** it has no headline

#### Scenario: No headline line
- **WHEN** a `PNS` bulletin has no line that starts and ends with `...`
- **THEN** it has no headline and its listings show none

### Requirement: Bulletin URLs
Bulletin pages SHALL be addressed by product key, then bulletin ID, never by internal database identifiers. The product key SHALL be the product ID in lower case. The bulletin ID SHALL be `<YYYYMMDD>T<hhmmss>Z-<seq>`, with the sequence number always included. No EMWIN image URL or imagery API URL SHALL change.

#### Scenario: Bulletin page URL
- **WHEN** a page links to the `ZFPINDIN` bulletin issued at `2026-12-11T11:14:53Z` with sequence `428726`
- **THEN** the link is `/emwin/text/zfpindin/20261211T111453Z-428726/`

#### Scenario: Index rebuilt
- **WHEN** the index is deleted and rebuilt from the same source files
- **THEN** previously issued bulletin URLs resolve to the same content

#### Scenario: Malformed bulletin ID
- **WHEN** a visitor requests `/emwin/text/zfpindin/not-a-time/` or `/emwin/text/zfpindin/20261211T111453Z/`
- **THEN** the response is 404

#### Scenario: EMWIN image pages unaffected
- **WHEN** a visitor opens `/emwin/radallak/` after this change
- **THEN** the page is the `RADALLAK` image history, as before

### Requirement: Text catalog page
The page `/emwin/text/` SHALL list every product that has a visible bulletin, with its display name, issuing office, and its newest bulletin's time and headline, linked to that bulletin. Products SHALL be grouped by subject in a fixed order: Watches, warnings & advisories, Forecasts, Marine, Reports & statements, National. Within a subject the order SHALL be local first, then by display name. A subject with no visible product is omitted. When nothing is visible, the page SHALL load and say so.

#### Scenario: Catalog with data
- **WHEN** visible bulletins exist for `ZFPINDIN` and `SWODY1US`
- **THEN** `/emwin/text/` shows the first under Forecasts and the second under National, each with its newest bulletin's time

#### Scenario: Order within a subject
- **WHEN** visible bulletins exist for `ZFPIWXIN`, `ZFPINDIN` and `AFDINDIN`, and no local office is configured
- **THEN** Forecasts lists the Area Forecast Discussion first, then the two Zone Forecasts with `IND` before `IWX`

#### Scenario: Local office first within a subject
- **WHEN** visible bulletins exist for `ZFPIWXIN`, `ZFPINDIN` and `AFDINDIN`, and the local office is `IWX`
- **THEN** Forecasts lists the `IWX` Zone Forecast first, then the Area Forecast Discussion, then the `IND` Zone Forecast

#### Scenario: Several local products in a subject
- **WHEN** visible bulletins exist for `ZFPINDIN`, `AFDINDIN` and `AFDIWXIN`, and the local office is `IND`
- **THEN** Forecasts lists the `IND` Area Forecast Discussion, then the `IND` Zone Forecast, then the `IWX` Area Forecast Discussion

#### Scenario: Local office does not move sections
- **WHEN** visible bulletins exist for `NPWINDIN` and `ZFPIWXIN`, and the local office is `IWX`
- **THEN** Watches, warnings & advisories still comes before Forecasts

#### Scenario: Empty catalog
- **WHEN** text indexing is enabled and no bulletin is visible
- **THEN** `/emwin/text/` returns 200 and states that no text bulletins have been ingested yet

### Requirement: Product history page
The page `/emwin/text/{key}/` SHALL list the product's visible bulletins, newest first, 48 to a page, each with its time and headline, with an optional UTC date filter. An unknown key, or one with no visible bulletin, SHALL return 404.

#### Scenario: Browse history by date
- **WHEN** a visitor opens `/emwin/text/afdindin/?date=2026-12-11`
- **THEN** only `AFDINDIN` bulletins from that UTC day are listed, newest first

#### Scenario: Second page
- **WHEN** a product has 50 visible bulletins and a visitor opens its history with `page=2`
- **THEN** the two oldest are listed

#### Scenario: Unknown product
- **WHEN** a visitor opens `/emwin/text/nosuchproduct/`
- **THEN** the response is 404

### Requirement: Bulletin page
The page `/emwin/text/{key}/{id}/` SHALL show the bulletin's text in a fixed-width font with its line breaks and column alignment kept, the product name, subject and time in UTC, a link to the unchanged original, and links to the product's next older and newer visible bulletins. Where there is none, it SHALL say so. Text SHALL be shown as text: markup in a bulletin SHALL NOT be interpreted.

#### Scenario: Line endings
- **WHEN** a bulletin's lines end with carriage return, carriage return, line feed
- **THEN** the page shows single-spaced lines with no stray characters

#### Scenario: Markup in a bulletin
- **WHEN** a bulletin's body contains `<script>alert(1)</script>`
- **THEN** the page shows those characters literally and runs nothing

#### Scenario: Non-ASCII bytes
- **WHEN** a bulletin contains bytes that are not valid UTF-8
- **THEN** the page still renders, showing every other character correctly

#### Scenario: Step between bulletins
- **WHEN** a visitor views a `ZFPINDIN` bulletin that has an older and a newer visible one
- **THEN** the page links to both

#### Scenario: Source file gone
- **WHEN** a bulletin's source file has been deleted but the index has not caught up
- **THEN** its page returns 404

### Requirement: Original bulletin serving
The system SHALL serve a bulletin's source file byte-for-byte at `/emwin/text/{key}/{id}/original.txt` as `text/plain; charset=utf-8` with `X-Content-Type-Options: nosniff`, cached for a day. It SHALL serve only a path recorded in the index, after checking that the resolved path stays inside the data directory. The bulletin page SHALL apply the same check before reading the file. When the source file is missing, unreadable or larger than 1 MiB, the page and the original SHALL both return 404.

#### Scenario: File grown past the limit
- **WHEN** an indexed bulletin's file has grown past 1 MiB since it was read
- **THEN** its page and its original both return 404

#### Scenario: Original
- **WHEN** a visitor follows the original link of a bulletin
- **THEN** the response is the source file byte-for-byte, served as `text/plain; charset=utf-8` with the `nosniff` header

#### Scenario: File replaced by an escaping symlink
- **WHEN** an indexed bulletin's file is replaced by a symlink pointing outside the data directory
- **THEN** its page and its original both return 404

### Requirement: Bulletin removal and delete guard
When an indexed bulletin's file disappears, the system SHALL remove the bulletin from the index. `EMWIN/Text/` is one guard unit, separate from imagery and from EMWIN image folders: its bulletins SHALL be kept, with a warning, when it could not be listed in the pass or when the removals would exceed the configured fraction of its indexed bulletins.

#### Scenario: One bulletin deleted
- **WHEN** one indexed bulletin file is deleted from `EMWIN/Text/`
- **THEN** that bulletin is gone from the site after the next pass

#### Scenario: Text folder unreadable
- **WHEN** `EMWIN/Text/` cannot be listed in a pass
- **THEN** no bulletin is removed and a warning names `EMWIN/Text`

#### Scenario: Bulk disappearance
- **WHEN** more than the configured fraction of indexed bulletins disappear in one pass
- **THEN** none is removed and a warning is logged

### Requirement: Bulletins and retention
A bulletin that retention deletes SHALL leave the index in the same step, without the delete guard. An index entry left by an interrupted prune SHALL be removed by the next prune. `EMWIN/Text/` SHALL NOT be removed as a stale empty directory while any bulletin is indexed.

#### Scenario: Retention expires bulletins
- **WHEN** a prune deletes every bulletin older than the retention period, more than the guard fraction of the indexed bulletins
- **THEN** those bulletins no longer appear on the site and no delete-guard warning is logged

#### Scenario: Row left behind by an interrupted prune
- **WHEN** an earlier prune deleted an expired bulletin's file but stopped before removing its index entry
- **THEN** the next prune removes the entry

#### Scenario: Empty Text folder with held rows
- **WHEN** `EMWIN/Text/` is empty and older than the retention period while the delete guard is holding its indexed bulletins
- **THEN** prune does not remove `EMWIN/Text/`

### Requirement: Text JSON API
The system SHALL provide `/api/emwin/text/products`, which lists each product that has a visible bulletin with its key, display name, type, office, subject, history URL, local flag, and newest bulletin's time, headline, page URL and original URL. It SHALL also provide `/api/emwin/text/products/{key}`, which returns one product's bulletins, paginated, with the same query parameters and page size as the history page.

#### Scenario: Product list
- **WHEN** a client requests `/api/emwin/text/products`
- **THEN** it receives JSON with one entry per product that has a visible bulletin, not an imagery product list

#### Scenario: Product bulletins
- **WHEN** a client requests `/api/emwin/text/products/afdindin?date=2026-12-11`
- **THEN** it receives that day's `AFDINDIN` bulletins, newest first, each with its bulletin ID, time, headline, page URL and original URL

#### Scenario: Unknown product
- **WHEN** a client requests `/api/emwin/text/products/nosuchproduct`
- **THEN** the response is 404

### Requirement: Navigation to text bulletins
Every page SHALL link to the text catalog, next to the links to the GOES imagery overview and the EMWIN image catalog.

#### Scenario: Navigate to text
- **WHEN** a visitor is on any imagery or EMWIN image page
- **THEN** a header link leads to `/emwin/text/`

### Requirement: Local office products
When a local office is configured, a product is local when its issuing office is that office and its subject is not National. On the text catalog page a local product's row SHALL be marked as local and highlighted. While text indexing is enabled, the page's introduction SHALL name the configured office. The local office SHALL NOT change which bulletins are visible.

#### Scenario: Local row highlighted
- **WHEN** the local office is `IWX` and visible bulletins exist for `ZFPIWXIN` and `ZFPINDIN`
- **THEN** the `ZFPIWXIN` row is marked as local and the `ZFPINDIN` row is not

#### Scenario: Introduction names the office
- **WHEN** the local office is `IWX` and text indexing is enabled
- **THEN** the introduction of `/emwin/text/` names `IWX` as the local office

#### Scenario: No local office
- **WHEN** no local office is configured
- **THEN** no row of `/emwin/text/` is marked as local and the introduction names no local office

#### Scenario: Text indexing off
- **WHEN** the local office is `IWX`, no region is configured and national products are off
- **THEN** `/emwin/text/` says that text bulletins are not enabled and names no local office

#### Scenario: Local office bulletin outside the configured regions
- **WHEN** the local office is `GSP`, the only configured region is `IN`, and `SPSGSPSC` has only hidden bulletins
- **THEN** `/emwin/text/` does not list `SPSGSPSC`

#### Scenario: National product with a matching designator
- **WHEN** the local office is `SPD` and a visible bulletin exists for the national product `PMDSPDMD`
- **THEN** its row under National is not marked as local and keeps its place

#### Scenario: Office with no visible product
- **WHEN** the local office is `XYZ` and no visible bulletin comes from that office
- **THEN** `/emwin/text/` returns 200, marks no row, and still names `XYZ` in its introduction

### Requirement: Local flag in the text API
Each entry of `/api/emwin/text/products`, and the product object of `/api/emwin/text/products/{key}`, SHALL carry a boolean `local` that is true when the product is a local office product. The list SHALL be ordered by subject, in the catalog's subject order, then by display name; the local office SHALL NOT change that order.

#### Scenario: Local flag in the list
- **WHEN** the local office is `IWX` and a client requests `/api/emwin/text/products`
- **THEN** the `ZFPIWXIN` entry has `local` true and every other entry has `local` false

#### Scenario: List order unchanged
- **WHEN** visible bulletins exist for `ZFPIWXIN`, `ZFPINDIN` and `AFDINDIN`, and the local office is `IWX`
- **THEN** `/api/emwin/text/products` lists `AFDINDIN`, then `ZFPINDIN`, then `ZFPIWXIN`

#### Scenario: Local flag on one product
- **WHEN** the local office is `IWX` and a client requests `/api/emwin/text/products/zfpiwxin`
- **THEN** the product object in the response has `local` true

#### Scenario: Local flag with no local office
- **WHEN** no local office is configured and a client requests `/api/emwin/text/products`
- **THEN** every entry has `local` false
