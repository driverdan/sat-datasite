# Spec Delta

## ADDED Requirements

### Requirement: EMWIN image URL form
EMWIN pages and image URLs SHALL identify an image by product key, then image ID, never by internal database identifiers. An EMWIN image ID SHALL be `<YYYYMMDD>T<hhmmss>Z-<seq>`, with the sequence number always included. An LRIT image ID SHALL be `<YYYYMMDD>T<hhmmss>Z`. Image URLs SHALL carry a version that changes when the source file changes.

#### Scenario: EMWIN image page URL
- **WHEN** a page links to the `RADALLAK` image issued at `2026-11-20T21:15:29Z` with sequence `002141`
- **THEN** the link is `/emwin/radallak/20261120T211529Z-002141/`

#### Scenario: Malformed image ID
- **WHEN** a visitor requests `/emwin/radallak/not-a-time/`
- **THEN** the response is 404

#### Scenario: Fresh installation
- **WHEN** a fresh installation indexes the same SatDump output as an earlier one
- **THEN** EMWIN page and image URLs issued by the earlier one resolve to the same content

## MODIFIED Requirements

### Requirement: EMWIN image discovery
The system SHALL discover image files in each subdirectory of `EMWIN/` in the SatDump directory whose names match SatDump's EMWIN form `Z_<TTAAii><CCCC><DDHHMM>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<priority>-<PRODUCTID>.<GIF|JPG|PNG>`. It SHALL NOT index any other file as an image, including the text bulletins in `EMWIN/Text/`, which the text bulletin capability handles on its own. A missing `EMWIN/` directory SHALL NOT be an error.

#### Scenario: Radar image discovered
- **WHEN** `EMWIN/NWS/Z_QABA00KWBC200915_C_KWIN_20261120211529_002141-3-RADALLAK.GIF` is fully written
- **THEN** it is indexed as an image of product `RADALLAK`, issued at `2026-11-20T21:15:29Z`, with sequence number `002141`

#### Scenario: Text bulletins and stray files ignored
- **WHEN** `EMWIN/Text/` holds `.txt` and `.TXT` bulletins and `EMWIN/NWS/` holds a file that does not match the form
- **THEN** none of them is indexed as an image, none appears in the EMWIN image catalog, and ingest continues without error

#### Scenario: No EMWIN directory
- **WHEN** the SatDump directory contains `IMAGES/` but no `EMWIN/`
- **THEN** ingest runs normally and logs no error about `EMWIN/`

### Requirement: EMWIN image serving
The system SHALL serve EMWIN derivatives and originals only from paths recorded in the index, after checking that the resolved path stays inside the data or SatDump directory. Derivatives SHALL be cached as immutable for a year. Originals SHALL be cached for a day, with a content type that matches the file. A request for an out-of-date version SHALL redirect to the current one.

#### Scenario: Symlink escaping the data directory
- **WHEN** an EMWIN source file is a symlink pointing outside the SatDump directory
- **THEN** requesting its original returns 404

#### Scenario: Stale version
- **WHEN** a client requests a derivative with a version that no longer matches the source file
- **THEN** the response redirects (302) to the current version's URL

## REMOVED Requirements

### Requirement: EMWIN image URLs
**Reason**: Replaced by "EMWIN image URL form", which is the same with the "Index rebuilt" scenario reworded as "Fresh installation". The index is permanent and is never deleted and rebuilt.
**Migration**: None. No URL changes.
