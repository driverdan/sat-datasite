# Spec Delta

## MODIFIED Requirements

### Requirement: EMWIN image discovery
The system SHALL discover image files in each subdirectory of `EMWIN/` in the data directory whose names match SatDump's EMWIN form `Z_<TTAAii><CCCC><DDHHMM>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<priority>-<PRODUCTID>.<GIF|JPG|PNG>`. It SHALL NOT index any other file as an image, including the text bulletins in `EMWIN/Text/`, which the text bulletin capability handles on its own. A missing `EMWIN/` directory SHALL NOT be an error.

#### Scenario: Radar image discovered
- **WHEN** `EMWIN/NWS/Z_QABA00KWBC200915_C_KWIN_20261120211529_002141-3-RADALLAK.GIF` is fully written
- **THEN** it is indexed as an image of product `RADALLAK`, issued at `2026-11-20T21:15:29Z`, with sequence number `002141`

#### Scenario: Text bulletins and stray files ignored
- **WHEN** `EMWIN/Text/` holds `.txt` and `.TXT` bulletins and `EMWIN/NWS/` holds a file that does not match the form
- **THEN** none of them is indexed as an image, none appears in the EMWIN image catalog, and ingest continues without error

#### Scenario: No EMWIN directory
- **WHEN** the data directory contains `IMAGES/` but no `EMWIN/`
- **THEN** ingest runs normally and logs no error about `EMWIN/`
