# Spec Delta

## ADDED Requirements

### Requirement: Versioned URLs without internal identifiers
Page and image URLs SHALL identify content by satellite, sector, product and scan time, in that order with the scan time last, never by internal database identifiers. Image URLs SHALL include a version that changes whenever the source file changes.

#### Scenario: Product-first URL
- **WHEN** a page links to the display image of TPW for GOES-19 Full Disk at `2026-12-11T14:00:20Z`
- **THEN** the URL has the form `/img/goes-19/full-disk/tpw/20261211T140020Z/display.<version>.webp`

#### Scenario: Source replaced
- **WHEN** a product's source file is rewritten with a new modification time
- **THEN** the URLs issued for that product's images differ from those issued before

#### Scenario: Fresh installation
- **WHEN** a fresh installation indexes the same SatDump output as an earlier one
- **THEN** product page and image URLs issued by the earlier one resolve to the same content

## MODIFIED Requirements

### Requirement: Full-resolution access
For each product the system SHALL serve the original full-resolution image file unchanged, from a link on the product image page.

#### Scenario: Open original
- **WHEN** a visitor follows the full-resolution link for a product
- **THEN** the response is the original PNG, byte-identical to the file in the SatDump directory

#### Scenario: Original of a derived product
- **WHEN** a visitor follows the full-resolution link for a TPW image
- **THEN** the response is SatDump's grayscale PNG, unchanged

### Requirement: Path safety for served files
Image-serving endpoints SHALL serve only files of indexed, visible products or their derivatives, located inside the SatDump or data directory. Unknown satellites, sectors, scans, products or variants SHALL return 404, as SHALL any indexed file whose real path is outside those directories.

#### Scenario: Unknown product
- **WHEN** a request names a scan or product that is not indexed
- **THEN** the response is 404

#### Scenario: Path escapes the data directory
- **WHEN** an indexed product's file resolves, through a symlink, to a location outside the SatDump directory
- **THEN** the response is 404 and the file is not served

## REMOVED Requirements

### Requirement: Stable, versioned URLs
**Reason**: Replaced by "Versioned URLs without internal identifiers", which is the same with the "Index rebuilt" scenario reworded as "Fresh installation". The index is permanent and is never deleted and rebuilt.
**Migration**: None. No URL changes.
