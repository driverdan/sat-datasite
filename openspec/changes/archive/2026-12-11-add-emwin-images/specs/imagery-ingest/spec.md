# Spec Delta

## MODIFIED Requirements

### Requirement: Scan discovery
The system SHALL discover image scans under `IMAGES/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/` and, when it exists, under `L2/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/` in the configured data directory. It SHALL take the satellite, the sector and the UTC scan start time from the path. It SHALL ignore entries that do not match this layout, including the `Unknown` satellite directory and files directly under `IMAGES/` or `L2/`. A missing `L2/` directory SHALL NOT be an error.

#### Scenario: New full-disk scan discovered
- **WHEN** the directory `IMAGES/GOES-19/Full Disk/2026-12-11_14-50-20/` appears and contains a fully written image file
- **THEN** the index contains a scan with satellite `GOES-19`, sector `Full Disk`, and start time `2026-12-11T14:50:20Z`

#### Scenario: New L2 scan discovered
- **WHEN** the directory `L2/GOES-19/Full Disk/2026-12-11_14-10-20/` appears and contains a fully written `G19_ACHA_20261211T141020Z.png`
- **THEN** that product is indexed under satellite `GOES-19`, sector `Full Disk`, start time `2026-12-11T14:10:20Z`, alongside the imagery of that satellite and sector

#### Scenario: Same start time in both roots
- **WHEN** `IMAGES/GOES-19/Full Disk/2026-12-11_14-00-20/` holds band 13 and `L2/GOES-19/Full Disk/2026-12-11_14-00-20/` holds TPW
- **THEN** both products are indexed for GOES-19 Full Disk at `2026-12-11T14:00:20Z`, and neither replaces the other

#### Scenario: No L2 directory
- **WHEN** the data directory contains `IMAGES/` but no `L2/`
- **THEN** ingest runs normally and logs no error about `L2/`

#### Scenario: Non-conforming entries ignored
- **WHEN** `IMAGES/` contains a loose file such as `abc.lrit.gif`, an `Unknown/` directory, or a directory that does not match the layout
- **THEN** no scan is indexed for them and ingest continues without error

#### Scenario: LRIT charts are not scans
- **WHEN** `IMAGES/20261114230000-pac24_latestBW.lrit.gif` exists
- **THEN** no imagery scan or product is indexed for it; it is handled only as an EMWIN image
