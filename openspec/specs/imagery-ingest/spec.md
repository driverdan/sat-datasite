# imagery-ingest Specification

## Purpose

Discovers GOES image files written by SatDump, records their metadata in an index as they become fully written, and produces web-sized derivatives so imagery can be served to browsers efficiently.

## Requirements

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

### Requirement: Product identification
The system SHALL index each PNG in an `IMAGES/` scan directory as a product. A file named `G<NN>_<band>_<timestamp>.png` SHALL be a single ABI band, identified by band number. A file named `abi_<name>.png` SHALL be a composite named `<name>` with underscores shown as spaces, adjusted as "Composite display names" requires. Other files SHALL be ignored, including duplicates with a numeric suffix (`..._1.png`).

#### Scenario: Raw band identified
- **WHEN** a scan contains `G19_13_20261211T145020Z.png`
- **THEN** the scan has a product of kind band with band number 13

#### Scenario: Composite identified
- **WHEN** a scan contains `abi_Cloud_Top_IR.png`
- **THEN** the scan has a product of kind composite named `Cloud Top IR`

#### Scenario: Non-image and duplicate files ignored
- **WHEN** a scan contains `product.cbor` and `G19_7_20261210T170020Z_1.png` alongside `G19_7_20261210T170020Z.png`
- **THEN** only one band 7 product is indexed, from the file without the suffix, and nothing is indexed for `product.cbor`

### Requirement: Composite display names
A composite's shown name SHALL drop a leading `ABI ` when text remains after it. Presets named only by band numbers SHALL be shown under an assigned name: `789` as `Shortwave IR + Water Vapor` and `7_13_15` as `Shortwave + Longwave IR`. A composite's URL key SHALL stay derived from its file name, and composites SHALL have no description. Products indexed before this naming existed SHALL also be shown under the new names.

#### Scenario: ABI prefix dropped
- **WHEN** a scan contains `abi_ABI_False_Color.png` and `abi_ABI_Split_Window_Difference.png`
- **THEN** the scan has composites named `False Color` with key `abi-false-color` and `Split Window Difference` with key `abi-split-window-difference`

#### Scenario: Numeric composite named
- **WHEN** a scan contains `abi_789.png` and `abi_7_13_15.png`
- **THEN** the scan has composites named `Shortwave IR + Water Vapor` with key `789` and `Shortwave + Longwave IR` with key `7-13-15`, neither with a description

#### Scenario: Already indexed composites renamed
- **WHEN** the index holds `789`, `7-13-15` or `ABI `-prefixed composites from before this naming existed and the system starts
- **THEN** those composites are shown under their new names, at the same URLs

#### Scenario: Bare prefix kept
- **WHEN** a scan contains `abi_ABI.png`
- **THEN** the scan has a composite named `ABI`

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

### Requirement: Interrupted processing is recoverable
An interruption of ingest at any point, such as a stop, crash or out-of-memory kill, SHALL NOT leave a product visible with a missing or partially written derivative. Products that were in progress SHALL be processed again on the next run.

#### Scenario: Stopped mid-encode
- **WHEN** the ingest process is killed while writing a derivative and then restarted
- **THEN** that product is not visible until it is reprocessed, and afterwards its derivatives are complete and valid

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

### Requirement: Derived product identification
The system SHALL index each PNG in an `L2/` scan directory named `G<NN>_<NAME>_<timestamp>.png`, where `<NAME>` is letters only, as a product of kind derived identified by `<NAME>`. Known names SHALL get a descriptive label; unknown names SHALL still be indexed. Other files in `L2/` scan directories SHALL be ignored.

#### Scenario: Derived product identified
- **WHEN** an L2 scan contains `G19_TPW_20261211T140020Z.png`
- **THEN** a product of kind derived with key `tpw`, name `TPW` and description `Total Precipitable Water` is indexed

#### Scenario: Unknown derived product
- **WHEN** an L2 scan contains `G19_XYZ_20261211T140020Z.png` and `XYZ` is not a known derived product
- **THEN** a product of kind derived with key `xyz` and name `XYZ` is indexed with an empty description

#### Scenario: Kinds confined to their root
- **WHEN** an L2 scan contains `G19_13_20261211T140020Z.png`, or an `IMAGES/` scan contains `G19_TPW_20261211T140020Z.png`
- **THEN** neither file is indexed

#### Scenario: L2 metadata ignored
- **WHEN** an L2 scan contains `product.cbor`
- **THEN** nothing is indexed for it

### Requirement: Derived product colorization
The thumbnail and display derivatives of a known derived product SHALL be colorized with that product's color table, which maps each 8-bit source value to a color. Source value 0 means no data and SHALL be fully transparent. Colorization SHALL be applied at full resolution, before resizing, so that no derivative pixel has a color formed by blending source values. A derived product with no color table SHALL get grayscale derivatives.

#### Scenario: Known product colorized
- **WHEN** a TPW product is ingested
- **THEN** its thumbnail and display images are in color, using the TPW color table, and the original file is unchanged

#### Scenario: No-data pixels transparent
- **WHEN** a derived product's source pixels have value 0, such as space around the Earth disk or masked areas
- **THEN** the corresponding derivative pixels are fully transparent

#### Scenario: No blended colors at no-data edges
- **WHEN** a large derived product whose pixels are only 0 (no data) and 200, in adjacent areas, is downscaled for display
- **THEN** before lossy encoding, every display pixel that is at least half opaque has, within rounding, the color the table gives for 200, and no pixel of the written derivative has the color for an intermediate value such as 100

#### Scenario: Product without a color table
- **WHEN** a derived product with an unknown name is ingested
- **THEN** its derivatives are grayscale and it becomes visible like any other product
