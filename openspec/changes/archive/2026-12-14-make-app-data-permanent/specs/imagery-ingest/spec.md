# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Protection against a missing or empty data mount`
- TO: `### Requirement: Protection against a missing or empty SatDump mount`

## MODIFIED Requirements

### Requirement: Scan discovery
The system SHALL discover image scans under `IMAGES/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/` and, when it exists, under `L2/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/` in the configured SatDump directory. It SHALL take the satellite, the sector and the UTC scan start time from the path. It SHALL ignore entries that do not match this layout, including the `Unknown` satellite directory and files directly under `IMAGES/` or `L2/`. A missing `L2/` directory SHALL NOT be an error.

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
- **WHEN** the SatDump directory contains `IMAGES/` but no `L2/`
- **THEN** ingest runs normally and logs no error about `L2/`

#### Scenario: Non-conforming entries ignored
- **WHEN** `IMAGES/` contains a loose file such as `abc.lrit.gif`, an `Unknown/` directory, or a directory that does not match the layout
- **THEN** no scan is indexed for them and ingest continues without error

#### Scenario: LRIT charts are not scans
- **WHEN** `IMAGES/20261114230000-pac24_latestBW.lrit.gif` exists
- **THEN** no imagery scan or product is indexed for it; it is handled only as an EMWIN image

### Requirement: Web derivatives
For each ingested product the system SHALL generate a thumbnail and a display-size image in the configured data directory. Each derivative SHALL have its longest edge no larger than the configured size for that variant, and no larger than the original. The system SHALL never create, modify or move files in the SatDump directory, and SHALL delete from it only as the retention capability specifies, when a retention period is configured.

#### Scenario: Large source downscaled
- **WHEN** a 5424×5424 full-disk PNG is ingested
- **THEN** its thumbnail and display images have their longest edges at the configured thumbnail and display sizes, and the original is unchanged

#### Scenario: Small source not upscaled
- **WHEN** a 500×500 Mesoscale PNG is ingested and the display size is larger than 500
- **THEN** the display image is no larger than 500×500

#### Scenario: Read-only source
- **WHEN** the SatDump directory is mounted read-only and no retention period is configured
- **THEN** ingest runs without errors

#### Scenario: Writable source with retention off
- **WHEN** the SatDump directory is writable, no retention period is configured, and ingest processes the whole archive
- **THEN** no file or directory in the SatDump directory is created, changed or deleted

### Requirement: Archive backfill
On startup the system SHALL index files that exist in the SatDump directory but are not yet in the index, newest scan first, while still picking up new files as they arrive. Restarting SHALL NOT reprocess products that are already indexed and unchanged.

#### Scenario: First run on existing archive
- **WHEN** the app starts with an empty index and a SatDump directory holding weeks of scans
- **THEN** the newest scans become viewable first, and older scans are indexed progressively

#### Scenario: Restart
- **WHEN** the app is restarted after a completed backfill
- **THEN** no derivatives of unchanged products are regenerated, and only new or changed files are processed

### Requirement: Removal of deleted sources
When a product's source file no longer exists, the system SHALL remove it from the index and delete its derivatives. A scan with no remaining products SHALL be removed.

#### Scenario: Source deleted by external retention
- **WHEN** an old scan directory is deleted from the SatDump directory
- **THEN** on a later pass the scan no longer appears in the viewer and its derivatives are removed

### Requirement: Protection against a missing or empty SatDump mount
The system SHALL NOT remove any index entries from a root (`IMAGES/` or `L2/`) during a pass in which that root, or the satellite or sector directory holding them in that root, is missing or cannot be listed. It SHALL also skip removal and log a warning when the pass would remove more than a configurable fraction of indexed products.

#### Scenario: Empty mount with populated index
- **WHEN** the SatDump directory is replaced by an empty directory while the index holds thousands of products
- **THEN** no products or derivatives are removed, and a warning is logged

#### Scenario: L2 directory disappears
- **WHEN** `L2/` is missing or unreadable during a pass while the index holds derived products, and `IMAGES/` lists normally
- **THEN** no derived products are removed, and imagery removals proceed as usual

#### Scenario: Normal retention below the threshold
- **WHEN** a pass finds that 1% of indexed products have been deleted at the source and the configured fraction is higher
- **THEN** those products and their derivatives are removed
