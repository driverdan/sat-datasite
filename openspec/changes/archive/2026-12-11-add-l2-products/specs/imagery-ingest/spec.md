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

### Requirement: Product identification
The system SHALL index each PNG in an `IMAGES/` scan directory as a product. A file named `G<NN>_<band>_<timestamp>.png` SHALL be a single ABI band, identified by band number. A file named `abi_<name>.png` SHALL be a composite named `<name>` with underscores shown as spaces. Other files SHALL be ignored, including duplicates with a numeric suffix (`..._1.png`).

#### Scenario: Raw band identified
- **WHEN** a scan contains `G19_13_20261211T145020Z.png`
- **THEN** the scan has a product of kind band with band number 13

#### Scenario: Composite identified
- **WHEN** a scan contains `abi_ABI_False_Color.png`
- **THEN** the scan has a product of kind composite named `ABI False Color`

#### Scenario: Non-image and duplicate files ignored
- **WHEN** a scan contains `product.cbor` and `G19_7_20261210T170020Z_1.png` alongside `G19_7_20261210T170020Z.png`
- **THEN** only one band 7 product is indexed, from the file without the suffix, and nothing is indexed for `product.cbor`

### Requirement: Protection against a missing or empty data mount
The system SHALL NOT remove any index entries from a root (`IMAGES/` or `L2/`) during a pass in which that root, or the satellite or sector directory holding them in that root, is missing or cannot be listed. It SHALL also skip removal and log a warning when the pass would remove more than a configurable fraction of indexed products.

#### Scenario: Empty mount with populated index
- **WHEN** the data directory is replaced by an empty directory while the index holds thousands of products
- **THEN** no products or derivatives are removed, and a warning is logged

#### Scenario: L2 directory disappears
- **WHEN** `L2/` is missing or unreadable during a pass while the index holds derived products, and `IMAGES/` lists normally
- **THEN** no derived products are removed, and imagery removals proceed as usual

#### Scenario: Normal retention below the threshold
- **WHEN** a pass finds that 1% of indexed products have been deleted at the source and the configured fraction is higher
- **THEN** those products and their derivatives are removed

## ADDED Requirements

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
