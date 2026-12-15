# Spec Delta

## ADDED Requirements

### Requirement: Bulletin URL form
Bulletin pages SHALL be addressed by product key, then bulletin ID, never by internal database identifiers. The product key SHALL be the product ID in lower case. The bulletin ID SHALL be `<YYYYMMDD>T<hhmmss>Z-<seq>`, with the sequence number always included. No EMWIN image URL or imagery API URL SHALL change.

#### Scenario: Bulletin page URL
- **WHEN** a page links to the `ZFPINDIN` bulletin issued at `2026-12-11T11:14:53Z` with sequence `428726`
- **THEN** the link is `/emwin/text/zfpindin/20261211T111453Z-428726/`

#### Scenario: Malformed bulletin ID
- **WHEN** a visitor requests `/emwin/text/zfpindin/not-a-time/` or `/emwin/text/zfpindin/20261211T111453Z/`
- **THEN** the response is 404

#### Scenario: EMWIN image pages unaffected
- **WHEN** a visitor opens `/emwin/radallak/` after this change
- **THEN** the page is the `RADALLAK` image history, as before

#### Scenario: Fresh installation
- **WHEN** a fresh installation indexes the same SatDump output as an earlier one
- **THEN** bulletin URLs issued by the earlier one resolve to the same content

## MODIFIED Requirements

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
- **WHEN** the SatDump directory has `EMWIN/` but no `EMWIN/Text/`
- **THEN** ingest runs normally and logs no error about it

### Requirement: Only settled, readable bulletins become visible
A bulletin SHALL become visible only after its file has been unmodified for the settle interval and has been read in full. A file that cannot be read SHALL be retried with backoff and not shown meanwhile. A file larger than 1 MiB SHALL NOT be shown. A file whose resolved path is outside the SatDump directory SHALL NOT be read or shown. A single run of `ingest --once` SHALL read every settled bulletin before it exits.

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
- **WHEN** a matching name in `EMWIN/Text/` is a symlink to a file outside the SatDump directory
- **THEN** the target is not read, and the bulletin appears in no catalog, history or API response

#### Scenario: One-shot ingest over a backlog
- **WHEN** `ingest --once` runs over 2,000 settled bulletins of catalogued types
- **THEN** all 2,000 have been read when it exits

### Requirement: Original bulletin serving
The system SHALL serve a bulletin's source file byte-for-byte at `/emwin/text/{key}/{id}/original.txt` as `text/plain; charset=utf-8` with `X-Content-Type-Options: nosniff`, cached for a day. It SHALL serve only a path recorded in the index, after checking that the resolved path stays inside the SatDump directory. The bulletin page SHALL apply the same check before reading the file. When the source file is missing, unreadable or larger than 1 MiB, the page and the original SHALL both return 404.

#### Scenario: File grown past the limit
- **WHEN** an indexed bulletin's file has grown past 1 MiB since it was read
- **THEN** its page and its original both return 404

#### Scenario: Original
- **WHEN** a visitor follows the original link of a bulletin
- **THEN** the response is the source file byte-for-byte, served as `text/plain; charset=utf-8` with the `nosniff` header

#### Scenario: File replaced by an escaping symlink
- **WHEN** an indexed bulletin's file is replaced by a symlink pointing outside the SatDump directory
- **THEN** its page and its original both return 404

## REMOVED Requirements

### Requirement: Bulletin URLs
**Reason**: Replaced by "Bulletin URL form", which is the same with the "Index rebuilt" scenario reworded as "Fresh installation". The index is permanent and is never deleted and rebuilt.
**Migration**: None. No URL changes.
