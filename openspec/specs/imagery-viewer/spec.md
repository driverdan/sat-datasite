# imagery-viewer Specification

## Purpose

Lets visitors view the latest GOES imagery and browse past scans by satellite, sector, product and time in a web browser, through stable and cacheable URLs.

## Requirements

### Requirement: Latest imagery overview
For each satellite and sector with visible products, the home page SHALL show the newest visible image of that sector's default product, or of the first available product in the configured fallback order. It SHALL show the scan time in UTC, how long ago that was, and link to that image's product image page.

#### Scenario: Overview with data
- **WHEN** a visitor opens `/` and products exist for GOES-19 Full Disk, GOES-19 Mesoscale 1 and GOES-18 Full Disk
- **THEN** the page shows one entry per satellite/sector, each with a thumbnail, scan time and age

#### Scenario: Newest scan lacks the default product
- **WHEN** the newest GOES-19 Full Disk scan has only bands 2, 8 and 9, and the default product is `ABI False Color`
- **THEN** the overview shows `ABI False Color` from the newest scan that has it, not a different product from the newest scan

#### Scenario: Derived products do not displace imagery
- **WHEN** the newest GOES-19 Full Disk timestamp holds only derived products and an older one holds the default product
- **THEN** the overview shows the default product from the older timestamp

#### Scenario: No data yet
- **WHEN** a visitor opens `/` and the index is empty or has not been created yet
- **THEN** the page loads successfully and states that no imagery has been ingested yet

### Requirement: Overview auto-refresh
The overview SHALL update its entries in the browser without a full page reload at least once per minute.

#### Scenario: New image appears
- **WHEN** a newer default-product image becomes visible while a visitor has `/` open
- **THEN** that entry shows the newer image within one minute without the visitor reloading

### Requirement: Full-resolution access
For each product the system SHALL serve the original full-resolution image file unchanged, from a link on the product image page.

#### Scenario: Open original
- **WHEN** a visitor follows the full-resolution link for a product
- **THEN** the response is the original PNG, byte-identical to the file in the data directory

#### Scenario: Original of a derived product
- **WHEN** a visitor follows the full-resolution link for a TPW image
- **THEN** the response is SatDump's grayscale PNG, unchanged

### Requirement: Stable, versioned URLs
Page and image URLs SHALL identify content by satellite, sector, product and scan time, in that order with the scan time last, never by internal database identifiers, so they stay valid after the index is rebuilt. Image URLs SHALL include a version that changes whenever the source file changes.

#### Scenario: Product-first URL
- **WHEN** a page links to the display image of TPW for GOES-19 Full Disk at `2026-12-11T14:00:20Z`
- **THEN** the URL has the form `/img/goes-19/full-disk/tpw/20261211T140020Z/display.<version>.webp`

#### Scenario: Index rebuilt
- **WHEN** the index and cache are deleted and rebuilt from the same source files
- **THEN** previously issued product page and image URLs resolve to the same content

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
The system SHALL provide read-only JSON endpoints for: the latest default-product image per satellite/sector; the products of a satellite/sector with each one's newest image; one product's images (paginated, newest first, optionally filtered by UTC date); and every visible product at one scan time, from both data roots. Each image SHALL include its versioned thumbnail, display and original URLs.

#### Scenario: Latest imagery via API
- **WHEN** a client requests the latest-imagery endpoint
- **THEN** it receives JSON with one entry per satellite/sector, each including scan time, product, page URL and image URLs

#### Scenario: Product history via API
- **WHEN** a client requests the images of `tpw` for GOES-19 Full Disk
- **THEN** it receives the visible TPW images newest first, each with scan time, page URL and image URLs, and whether more pages exist

#### Scenario: Everything at one time via API
- **WHEN** a client requests GOES-19 Full Disk at `2026-12-11T14:00:20Z`, and that time has band 13 under `IMAGES/` and TPW under `L2/`
- **THEN** the response lists both products

### Requirement: Sector product index
The sector page `/{sat}/{sector}/` SHALL list every product with visible images for that satellite and sector, grouped as Composites, Derived and Bands, in that order. Each entry SHALL show the product's name, its newest thumbnail with its UTC time and age, a link to that image's product image page, and a link to the product's history.

#### Scenario: Products grouped by kind
- **WHEN** a visitor opens `/goes-19/full-disk/` and the sector has bands 2 and 13, `ABI False Color` and TPW
- **THEN** the page shows Composites (ABI False Color), then Derived (TPW), then Bands (Band 2, Band 13), each with its newest thumbnail

#### Scenario: Missing kind
- **WHEN** a visitor opens a sector page whose sector has composites and bands but no derived products
- **THEN** the page shows Composites, then Bands, with no Derived heading

#### Scenario: Unknown sector
- **WHEN** a visitor opens a sector page for a satellite or sector that has no visible products
- **THEN** the response is 404

### Requirement: Product image page
The page `/{sat}/{sector}/{product}/{ts}/` SHALL show the satellite, sector, product name and description, and the UTC scan time, with that product's display image. A combination of product and time that is not visible SHALL return 404.

#### Scenario: View one image
- **WHEN** a visitor opens `/goes-19/full-disk/band-13/20261211T100020Z/`
- **THEN** the page shows Band 13 of GOES-19 Full Disk at 2026-12-11 10:00:20 UTC

#### Scenario: Product missing at that time
- **WHEN** a visitor opens the TPW page for a time that has no visible TPW image
- **THEN** the response is 404

### Requirement: Product time navigation
The product image page SHALL link to the nearest older and the nearest newer visible image of the same product, satellite and sector, showing each one's UTC time.

#### Scenario: Navigate across scan directories
- **WHEN** TPW is shown at 14:00 and the next older TPW image is at 12:50, with ACHA-only directories in between
- **THEN** the older link leads to the TPW image at 12:50

#### Scenario: Oldest image of the product
- **WHEN** no older visible image of that product exists for that satellite and sector
- **THEN** no older link is offered

### Requirement: Product switching
The product image page SHALL let the visitor switch to any other product of that satellite and sector, grouped as Composites, Derived and Bands, in that order. Each choice SHALL lead to that product's visible image nearest in time to the current one, preferring the older image on a tie, and SHALL show that image's time when it differs from the current one.

#### Scenario: Switcher group order
- **WHEN** a visitor views any product image of a sector that has bands, composites and derived products
- **THEN** the switcher lists the Composites group first, then Derived, then Bands

#### Scenario: Switch to a product at the same time
- **WHEN** a visitor viewing Band 13 at 14:00:20 selects Band 2, and Band 2 exists at 14:00:20
- **THEN** Band 2 at 14:00:20 is shown

#### Scenario: Switch to a product at a different time
- **WHEN** a visitor viewing Band 13 at 14:30:20 selects SST, and the nearest SST images are at 14:00:20 and 18:00:20
- **THEN** the choice is labeled with 14:00 UTC and leads to SST at 14:00:20

### Requirement: Product history browsing
The page `/{sat}/{sector}/{product}/` SHALL list that product's visible images for the satellite and sector, newest first and paginated, each as a thumbnail linking to its product image page. The list SHALL be filterable by UTC date.

#### Scenario: Browse one product
- **WHEN** a visitor opens `/goes-19/full-disk/tpw/`
- **THEN** only TPW images are listed, newest first, regardless of which scan directory each came from

#### Scenario: Filter by date
- **WHEN** a visitor filters the TPW history to 2026-12-10
- **THEN** only TPW images whose scan started on 2026-12-10 UTC are listed

#### Scenario: Unknown product
- **WHEN** a visitor opens the history of a product that has no visible images for that satellite and sector
- **THEN** the response is 404

### Requirement: Derived product color scale
The product image page for a derived product that has a color table SHALL show that table as a color scale, ordered from the lowest to the highest source value. The scale SHALL NOT be labeled with physical units, because the source data does not provide them.

#### Scenario: Color scale shown
- **WHEN** a visitor views a TPW image
- **THEN** the page shows the TPW color scale next to the image

#### Scenario: No scale for imagery
- **WHEN** a visitor views a band or composite image
- **THEN** no color scale is shown
