# imagery-ingest Specification

## Purpose

Discovers GOES image files written by SatDump, records their metadata in an index as they become fully written, and produces web-sized derivatives so imagery can be served to browsers efficiently.

## Requirements

### Requirement: Scan discovery
The system SHALL discover image scans under `IMAGES/<satellite>/<sector>/<YYYY-MM-DD_HH-MM-SS>/` in the configured data directory. It SHALL take the satellite, the sector and the UTC scan start time from the path. It SHALL ignore entries that do not match this layout, including the `Unknown` satellite directory and files directly under `IMAGES/`.

#### Scenario: New full-disk scan discovered
- **WHEN** the directory `IMAGES/GOES-19/Full Disk/2026-12-11_14-50-20/` appears and contains a fully written image file
- **THEN** the index contains a scan with satellite `GOES-19`, sector `Full Disk`, and start time `2026-12-11T14:50:20Z`

#### Scenario: Non-conforming entries ignored
- **WHEN** `IMAGES/` contains a loose file such as `abc.lrit.gif`, an `Unknown/` directory, or a directory that does not match the layout
- **THEN** no scan is indexed for them and ingest continues without error

### Requirement: Product identification
The system SHALL index each PNG in a scan directory as a product. A file named `G<NN>_<band>_<timestamp>.png` SHALL be a single ABI band, identified by band number. A file named `abi_<name>.png` SHALL be a composite named `<name>` with underscores shown as spaces. Other files SHALL be ignored, including duplicates with a numeric suffix (`..._1.png`).

#### Scenario: Raw band identified
- **WHEN** a scan contains `G19_13_20261211T145020Z.png`
- **THEN** the scan has a product of kind band with band number 13

#### Scenario: Composite identified
- **WHEN** a scan contains `abi_ABI_False_Color.png`
- **THEN** the scan has a product of kind composite named `ABI False Color`

#### Scenario: Non-image and duplicate files ignored
- **WHEN** a scan contains `product.cbor` and `G19_7_20261210T170020Z_1.png` alongside `G19_7_20261210T170020Z.png`
- **THEN** only one band 7 product is indexed, from the file without the suffix, and nothing is indexed for `product.cbor`

### Requirement: Only fully written files become visible
A product SHALL NOT become visible to viewers until its source file's modification time is older than a configurable settle interval and the file decodes as a valid image. A file that fails to decode SHALL be retried with backoff, capped at a configurable maximum interval. A failure SHALL NOT stop ingest of other files.

#### Scenario: File still being written
- **WHEN** a PNG was modified within the settle interval
- **THEN** it is not visible yet and is checked again on a later pass

#### Scenario: Corrupt file
- **WHEN** a settled PNG fails to decode
- **THEN** the failure is logged, the product is not shown, it is retried no more often than the backoff allows, and other products in the scan are ingested normally

### Requirement: Late and changed files
Every ingest pass SHALL detect new and changed product files in all known scan directories, however long after the scan started they appear. Late files SHALL be added to the existing scan. A product whose source file changes in size or modification time SHALL have its derivatives regenerated.

#### Scenario: Late product added
- **WHEN** a composite appears in a scan directory 7 hours after the scan's first file
- **THEN** the composite is added to that same scan without creating a duplicate scan

#### Scenario: Partial scan
- **WHEN** a scan directory only ever receives some of the usual products
- **THEN** the scan stays in the index with the products it has

#### Scenario: Replaced source
- **WHEN** a ready product's source file is rewritten with a new modification time
- **THEN** new derivatives are generated from it and the old derivatives are removed

### Requirement: Web derivatives
For each ingested product the system SHALL generate a thumbnail and a display-size image in the configured cache directory. Each derivative SHALL have its longest edge no larger than the configured size for that variant, and no larger than the original. The system SHALL never write to, move or delete files in the data directory.

#### Scenario: Large source downscaled
- **WHEN** a 5424×5424 full-disk PNG is ingested
- **THEN** its thumbnail and display images have their longest edges at the configured thumbnail and display sizes, and the original is unchanged

#### Scenario: Small source not upscaled
- **WHEN** a 500×500 Mesoscale PNG is ingested and the display size is larger than 500
- **THEN** the display image is no larger than 500×500

#### Scenario: Read-only source
- **WHEN** the data directory is mounted read-only
- **THEN** ingest runs without errors

### Requirement: Interrupted processing is recoverable
An interruption of ingest at any point, such as a stop, crash or out-of-memory kill, SHALL NOT leave a product visible with a missing or partially written derivative. Products that were in progress SHALL be processed again on the next run.

#### Scenario: Stopped mid-encode
- **WHEN** the ingest process is killed while writing a derivative and then restarted
- **THEN** that product is not visible until it is reprocessed, and afterwards its derivatives are complete and valid

### Requirement: Archive backfill
On startup the system SHALL index files that exist in the data directory but are not yet in the index, newest scan first, while still picking up new files as they arrive. Restarting SHALL NOT reprocess products that are already indexed and unchanged.

#### Scenario: First run on existing archive
- **WHEN** the app starts with an empty index and a data directory holding weeks of scans
- **THEN** the newest scans become viewable first, and older scans are indexed progressively

#### Scenario: Restart
- **WHEN** the app is restarted after a completed backfill
- **THEN** no derivatives of unchanged products are regenerated, and only new or changed files are processed

### Requirement: Removal of deleted sources
When a product's source file no longer exists, the system SHALL remove it from the index and delete its derivatives. A scan with no remaining products SHALL be removed.

#### Scenario: Source deleted by external retention
- **WHEN** an old scan directory is deleted from the data directory
- **THEN** on a later pass the scan no longer appears in the viewer and its cached derivatives are removed

### Requirement: Protection against a missing or empty data mount
The system SHALL NOT remove any index entries during a pass in which `IMAGES/`, or the satellite or sector directory holding them, is missing or cannot be listed. It SHALL also skip removal and log a warning when the pass would remove more than a configurable fraction of indexed products.

#### Scenario: Empty mount with populated index
- **WHEN** the data directory is replaced by an empty directory while the index holds thousands of products
- **THEN** no products or derivatives are removed, and a warning is logged

#### Scenario: Normal retention below the threshold
- **WHEN** a pass finds that 1% of indexed products have been deleted at the source and the configured fraction is higher
- **THEN** those products and their derivatives are removed
