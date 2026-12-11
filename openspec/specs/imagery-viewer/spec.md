# imagery-viewer Specification

## Purpose

Lets visitors view the latest GOES imagery and browse past scans by satellite, sector, product and time in a web browser, through stable and cacheable URLs.

## Requirements

### Requirement: Latest imagery overview
For each satellite and sector with visible products, the home page SHALL show the newest visible image of that sector's default product, or of the first available product in the configured fallback order. It SHALL show the scan time in UTC, how long ago that was, and link to that scan's detail page with that product selected.

#### Scenario: Overview with data
- **WHEN** a visitor opens `/` and products exist for GOES-19 Full Disk, GOES-19 Mesoscale 1 and GOES-18 Full Disk
- **THEN** the page shows one entry per satellite/sector, each with a thumbnail, scan time and age

#### Scenario: Newest scan lacks the default product
- **WHEN** the newest GOES-19 Full Disk scan has only bands 2, 8 and 9, and the default product is `ABI False Color`
- **THEN** the overview shows `ABI False Color` from the newest scan that has it, not a different product from the newest scan

#### Scenario: No data yet
- **WHEN** a visitor opens `/` and the index is empty or has not been created yet
- **THEN** the page loads successfully and states that no imagery has been ingested yet

### Requirement: Overview auto-refresh
The overview SHALL update its entries in the browser without a full page reload at least once per minute.

#### Scenario: New image appears
- **WHEN** a newer default-product image becomes visible while a visitor has `/` open
- **THEN** that entry shows the newer image within one minute without the visitor reloading

### Requirement: Scan detail
The scan detail page SHALL show the scan's satellite, sector and UTC time, and list all of its visible products by name (band number plus description for bands, name for composites). It SHALL show the selected product's display image and let the visitor switch products.

#### Scenario: Switch product
- **WHEN** a visitor on a scan detail page selects product `Band 13`
- **THEN** the display image for band 13 of that scan is shown

### Requirement: Product-aware navigation
The scan detail page SHALL link to the nearest older and the nearest newer scan of the same satellite and sector that contain the selected product. It SHALL skip scans that lack that product.

#### Scenario: Navigate past a partial scan
- **WHEN** band 13 is selected and the next older Mesoscale 1 scan contains only band 2
- **THEN** the older-scan link leads to the nearest older scan that contains band 13

#### Scenario: Oldest scan with the product
- **WHEN** no older scan of that satellite and sector contains the selected product
- **THEN** no older-scan link is offered

### Requirement: Full-resolution access
For each product the system SHALL serve the original full-resolution image file unchanged, from a link on the scan detail page.

#### Scenario: Open original
- **WHEN** a visitor follows the full-resolution link for a product
- **THEN** the response is the original PNG, byte-identical to the file in the data directory

### Requirement: Scan history browsing
The system SHALL provide a paginated, newest-first list of scans for a given satellite and sector. It SHALL be filterable by UTC date and by product, in which case only scans containing that product are shown and each thumbnail shows it.

#### Scenario: Browse by date
- **WHEN** a visitor browses GOES-19 Full Disk filtered to 2026-12-10
- **THEN** only scans that started on 2026-12-10 UTC are listed, newest first

#### Scenario: Filter by product
- **WHEN** a visitor filters the list to `Nighttime Microphysics`
- **THEN** only scans that contain that product are listed, and each thumbnail shows that product

### Requirement: Stable, versioned URLs
Page and image URLs SHALL identify content by satellite, sector, scan time and product, never by internal database identifiers, so they stay valid after the index is rebuilt. Image URLs SHALL include a version that changes whenever the source file changes.

#### Scenario: Index rebuilt
- **WHEN** the index and cache are deleted and rebuilt from the same source files
- **THEN** previously issued scan page and image URLs resolve to the same content

#### Scenario: Source replaced
- **WHEN** a product's source file is rewritten with a new modification time
- **THEN** the URLs issued for that product's images differ from those issued before

### Requirement: Path safety for served files
Image-serving endpoints SHALL serve only files of indexed, visible products or their derivatives, located inside the data or cache directory. Unknown satellites, sectors, scans, products or variants SHALL return 404, as SHALL any indexed file whose real path is outside those directories.

#### Scenario: Unknown product
- **WHEN** a request names a scan or product that is not indexed
- **THEN** the response is 404

#### Scenario: Path escapes the data directory
- **WHEN** an indexed product's file resolves, through a symlink, to a location outside the data directory
- **THEN** the response is 404 and the file is not served

### Requirement: Image caching headers
Responses for versioned derivative and original image URLs SHALL include caching headers. They SHALL be cacheable for at least one day.

#### Scenario: Cached thumbnail
- **WHEN** a browser requests a thumbnail
- **THEN** the response includes a `Cache-Control` header with `max-age` of at least 86400

### Requirement: JSON API for imagery
The system SHALL provide read-only JSON endpoints for: the latest default-product image per satellite/sector; scans for a satellite/sector (paginated, newest first, optionally filtered by product); and a scan's products with versioned thumbnail, display and original URLs.

#### Scenario: Latest imagery via API
- **WHEN** a client requests the latest-imagery endpoint
- **THEN** it receives JSON with one entry per satellite/sector, each including scan time, product and image URLs
