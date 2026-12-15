# emwin-images Specification

## Purpose
Indexes and serves the finished weather images SatDump saves from EMWIN and as LRIT charts (NWS radar, satellite imagery, analysis and forecast charts), browsable by subject and product in their own section of the site.

## Requirements

### Requirement: EMWIN image discovery
The system SHALL discover image files in each subdirectory of `EMWIN/` in the SatDump directory whose names match SatDump's EMWIN form `Z_<TTAAii><CCCC><DDHHMM>_C_KWIN_<YYYYMMDDhhmmss>_<seq>-<priority>-<PRODUCTID>.<GIF|JPG|PNG>`. It SHALL NOT index any other file as an image, including the text bulletins in `EMWIN/Text/`, which the text bulletin capability handles on its own. A missing `EMWIN/` directory SHALL NOT be an error.

#### Scenario: Radar image discovered
- **WHEN** `EMWIN/NWS/Z_QABA00KWBC200915_C_KWIN_20261120211529_002141-3-RADALLAK.GIF` is fully written
- **THEN** it is indexed as an image of product `RADALLAK`, issued at `2026-11-20T21:15:29Z`, with sequence number `002141`

#### Scenario: Text bulletins and stray files ignored
- **WHEN** `EMWIN/Text/` holds `.txt` and `.TXT` bulletins and `EMWIN/NWS/` holds a file that does not match the form
- **THEN** none of them is indexed as an image, none appears in the EMWIN image catalog, and ingest continues without error

#### Scenario: No EMWIN directory
- **WHEN** the SatDump directory contains `IMAGES/` but no `EMWIN/`
- **THEN** ingest runs normally and logs no error about `EMWIN/`

### Requirement: LRIT chart discovery
The system SHALL index files directly under `IMAGES/` named `<YYYYMMDDhhmmss>-<name>.lrit.gif`, where `<name>` starts with a letter or digit and holds only letters, digits and underscores, as images of the chart `<name>`, issued at that UTC time. Loose files under `IMAGES/` that don't match this form SHALL be ignored.

#### Scenario: LRIT chart discovered
- **WHEN** `IMAGES/20261114230000-pac24_latestBW.lrit.gif` is fully written
- **THEN** it is indexed as an image of chart `pac24_latestBW` issued at `2026-11-14T23:00:00Z`

#### Scenario: Non-matching loose file
- **WHEN** `IMAGES/abc.lrit.gif` exists
- **THEN** nothing is indexed for it

### Requirement: Image time from the KWIN timestamp
An EMWIN image's time SHALL be the 14-digit timestamp after `KWIN`. The WMO `DDHHMM` field SHALL NOT be used: it repeats every 12 hours.

#### Scenario: Header time disagrees
- **WHEN** a file is named `Z_EIPQ00KWBC010700_C_KWIN_20261201190033_751553-4-GMS008JA.GIF`
- **THEN** the image time is `2026-12-01T19:00:33Z`, not 07:00

### Requirement: Distinct images at the same timestamp
Two EMWIN files with the same product and KWIN timestamp but different sequence numbers SHALL be indexed as two separate images. Neither SHALL replace or hide the other. Within a product, images SHALL be ordered by time, then by sequence number.

#### Scenario: Colliding radar images
- **WHEN** `..._20261120211529_002138-3-RADALLAK.GIF` and `..._20261120211529_002141-3-RADALLAK.GIF` both exist
- **THEN** `RADALLAK` has two images at `2026-11-20T21:15:29Z`, and the `002141` one is newer in history and navigation

### Requirement: Product and subject catalog
Each EMWIN product ID and LRIT chart name SHALL map to a product with a URL key, a display name and one subject: Radar, Satellite, Surface analysis, Marine, Hazards & outlooks, or Precipitation forecasts. Unknown IDs SHALL map to subject Other, using the raw ID as the display name. Several IDs MAY map to one product.

#### Scenario: Known product
- **WHEN** an image of `RADALLAK` is indexed
- **THEN** its product key is `radallak`, its subject is Radar, and it has a human-readable display name

#### Scenario: Several IDs, one product
- **WHEN** images of `IMGFNT00`, `IMGFNT06`, `IMGFNT12` and `IMGFNT18` are indexed
- **THEN** they all belong to one surface analysis product, and its history lists them together in time order

#### Scenario: Unknown product
- **WHEN** an image of an unlisted product ID `ABCDEFUS` is indexed
- **THEN** it is shown under subject Other as `ABCDEFUS` with key `abcdefus`

#### Scenario: LRIT chart key
- **WHEN** an image of LRIT chart `pac24_latestBW` is indexed
- **THEN** its key starts with `lrit-`, so it cannot equal any EMWIN product key

#### Scenario: Unknown LRIT variants stay apart
- **WHEN** images of unlisted LRIT charts `foo_latest` and `foo_latestBW` are indexed with the same timestamp
- **THEN** they are two products with different keys, both under Other, and both images are indexed

#### Scenario: Catalog edit takes effect without reprocessing
- **WHEN** a product's display name or subject is changed in the catalog and the application restarts
- **THEN** pages show the new name and subject for existing images, and no image is reprocessed

### Requirement: EMWIN image processing
EMWIN and LRIT images SHALL follow the same rules as imagery products. An image is processed only after its file has been unmodified for the settle interval. It becomes visible only after its thumbnail and display derivatives are fully written. Files that fail to decode are retried with backoff and never shown. A changed source file is reprocessed.

#### Scenario: Truncated GIF
- **WHEN** an EMWIN GIF is truncated
- **THEN** it is never visible, and the other images of its product are unaffected

#### Scenario: Palette image with transparency
- **WHEN** an EMWIN image is a palette GIF or an RGBA PNG
- **THEN** its derivatives keep its colors and transparency

#### Scenario: Palette charts stay sharp
- **WHEN** an EMWIN or LRIT source is a palette image
- **THEN** its display derivative is encoded losslessly, so it decodes to the same pixels as the source

### Requirement: EMWIN removal and delete guard
When an indexed EMWIN or LRIT file disappears, the system SHALL remove the image and its derivatives. The guard unit is a directory: each `EMWIN/` subfolder, and `IMAGES/` for LRIT charts. It SHALL keep a unit's images, with a warning, when that unit was not listed in the pass, or when its removals would exceed the configured fraction of that unit's indexed images. Imagery products are checked separately.

#### Scenario: Old radar image deleted
- **WHEN** one indexed `RADALLAK` file is deleted from `EMWIN/NWS/`
- **THEN** that image and its derivatives are removed in the next pass

#### Scenario: EMWIN folder disappears
- **WHEN** `EMWIN/GOES/` is missing or can't be listed while `EMWIN/NWS/` can
- **THEN** no images from `EMWIN/GOES/` are removed, and a warning names `EMWIN/GOES`

#### Scenario: Empty IMAGES directory
- **WHEN** `IMAGES/` is listed successfully but is empty while LRIT charts are indexed
- **THEN** no LRIT chart is removed, and a warning is logged

#### Scenario: Bulk deletion in one folder
- **WHEN** more than the configured fraction of the images indexed from `EMWIN/Himawari/` disappear in one pass, even though that is a small share of all EMWIN images
- **THEN** none of the `EMWIN/Himawari/` images is removed, a warning is logged, and removals in other folders proceed

### Requirement: EMWIN image URL form
EMWIN pages and image URLs SHALL identify an image by product key, then image ID, never by internal database identifiers. An EMWIN image ID SHALL be `<YYYYMMDD>T<hhmmss>Z-<seq>`, with the sequence number always included. An LRIT image ID SHALL be `<YYYYMMDD>T<hhmmss>Z`. Image URLs SHALL carry a version that changes when the source file changes.

#### Scenario: EMWIN image page URL
- **WHEN** a page links to the `RADALLAK` image issued at `2026-11-20T21:15:29Z` with sequence `002141`
- **THEN** the link is `/emwin/radallak/20261120T211529Z-002141/`

#### Scenario: Malformed image ID
- **WHEN** a visitor requests `/emwin/radallak/not-a-time/`
- **THEN** the response is 404

#### Scenario: Fresh installation
- **WHEN** a fresh installation indexes the same SatDump output as an earlier one
- **THEN** EMWIN page and image URLs issued by the earlier one resolve to the same content

### Requirement: EMWIN catalog page
The page `/emwin/` SHALL list every product that has a visible image, with its newest image's thumbnail, display name and time. Products SHALL be grouped by subject in a fixed order, with Other last; a subject with no visible products is omitted. When nothing is indexed yet, the page SHALL load and say so.

#### Scenario: Catalog with data
- **WHEN** visible images exist for `RADALLAK` and `G10FDIUS`
- **THEN** `/emwin/` shows `RADALLAK` under Radar and `G10FDIUS` under Satellite, each with its newest thumbnail

#### Scenario: Empty catalog
- **WHEN** no EMWIN or LRIT image is visible
- **THEN** `/emwin/` returns 200 and states that no EMWIN images have been ingested yet

### Requirement: EMWIN product history
The page `/emwin/{key}/` SHALL list the product's visible images, newest first, paginated, with an optional UTC date filter. An unknown key, or one with no visible images, SHALL return 404.

#### Scenario: Browse history by date
- **WHEN** a visitor opens `/emwin/radallak/?date=2026-11-20`
- **THEN** only `RADALLAK` images from that UTC day are listed, newest first

#### Scenario: Unknown product
- **WHEN** a visitor opens `/emwin/nosuchproduct/`
- **THEN** the response is 404

### Requirement: EMWIN image page
The page `/emwin/{key}/{id}/` SHALL show the image's display derivative, product name, subject and time in UTC, a link to the unchanged original, and links to the product's next older and newer visible images. Where there is none, it SHALL say so.

#### Scenario: Step to the newer image at the same timestamp
- **WHEN** a visitor views the `002138` `RADALLAK` image at `2026-11-20T21:15:29Z`
- **THEN** the newer link points to the `002141` image with the same timestamp

#### Scenario: Original image
- **WHEN** a visitor follows the original link for a GIF image
- **THEN** the response is the source file byte-for-byte, served as `image/gif`

### Requirement: EMWIN image serving
The system SHALL serve EMWIN derivatives and originals only from paths recorded in the index, after checking that the resolved path stays inside the data or SatDump directory. Derivatives SHALL be cached as immutable for a year. Originals SHALL be cached for a day, with a content type that matches the file. A request for an out-of-date version SHALL redirect to the current one.

#### Scenario: Symlink escaping the SatDump directory
- **WHEN** an EMWIN source file is a symlink pointing outside the SatDump directory
- **THEN** requesting its original returns 404

#### Scenario: Stale version
- **WHEN** a client requests a derivative with a version that no longer matches the source file
- **THEN** the response redirects (302) to the current version's URL

### Requirement: EMWIN JSON API
The system SHALL provide `/api/emwin/products`, which lists each product with its key, display name, subject, history URL, and newest image's time, page URL and image URLs. It SHALL also provide `/api/emwin/products/{key}`, which returns one product's images, paginated, with the same query parameters as the history page.

#### Scenario: Product list
- **WHEN** a client requests `/api/emwin/products`
- **THEN** it receives JSON with one entry per product that has a visible image, including the newest image's thumbnail, display and original URLs

#### Scenario: Product images
- **WHEN** a client requests `/api/emwin/products/radallak?date=2026-11-20`
- **THEN** it receives that day's `RADALLAK` images, newest first, each with its image ID, time, page URL and image URLs

### Requirement: Site navigation between sections
Every page SHALL link to both the GOES imagery overview and the EMWIN catalog.

#### Scenario: Navigate to EMWIN
- **WHEN** a visitor is on any GOES imagery page
- **THEN** a header link leads to `/emwin/`
