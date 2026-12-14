# Spec Delta

## ADDED Requirements

### Requirement: Bulletin end time
The system SHALL record a bulletin's end time: the day, hour and minute (`DDHHMM`, UTC) that finish its zone line, on the date with that day of the month nearest to the bulletin's date and time. A time that is not a valid day, hour and minute, or whose nearest date is more than 10 days from the bulletin's time, SHALL be ignored; the line's zone codes still count. Of several zone lines the latest end time SHALL be taken. A bulletin with no usable time SHALL have no end time.

#### Scenario: End time later the same day
- **WHEN** a bulletin issued at `2026-12-10T09:01:04Z` has the zone line `TNZ012>017-035>038-101200-`
- **THEN** its end time is `2026-12-10T12:00:00Z`

#### Scenario: End time in the next month
- **WHEN** a bulletin issued at `2026-12-31T22:00:00Z` has a zone line ending `-010600-`
- **THEN** its end time is `2027-01-01T06:00:00Z`

#### Scenario: End time just before the bulletin's time
- **WHEN** a bulletin issued at `2026-12-11T00:05:00Z` has a zone line ending `-102359-`
- **THEN** its end time is `2026-12-10T23:59:00Z`, not a date in January

#### Scenario: Several segments
- **WHEN** a bulletin issued on 2026-12-11 has one zone line ending `-112100-` and a later one ending `-121200-`
- **THEN** its end time is `2026-12-12T12:00:00Z`

#### Scenario: Zone line over several lines
- **WHEN** a bulletin issued at `2026-12-11T11:14:53Z` has a zone line that starts `TXC049-081-083-` and finishes on the next line with `OKC441-451-112100-`
- **THEN** its end time is `2026-12-11T21:00:00Z`

#### Scenario: No zone line
- **WHEN** a forecast discussion has no zone line
- **THEN** it has no end time

#### Scenario: Impossible time
- **WHEN** a bulletin's only zone line ends `-322500-`
- **THEN** it has no end time, it is shown as a bulletin with no end time is, and its zone codes still count for the region filter

#### Scenario: Day that the nearest months lack
- **WHEN** a bulletin issued at `2027-02-27T10:00:00Z` has only a zone line ending `-301200-`
- **THEN** it has no end time: the nearest 30th is in January, more than 10 days away

#### Scenario: End time far from the bulletin's time
- **WHEN** a bulletin issued at `2026-12-01T10:00:00Z` has only a zone line ending `-201200-`
- **THEN** it has no end time, and it is never expired

#### Scenario: End time within ten days
- **WHEN** a bulletin issued at `2026-12-01T10:00:00Z` has a zone line ending `-081200-`
- **THEN** its end time is `2026-12-08T12:00:00Z`

#### Scenario: One bad time among several segments
- **WHEN** a bulletin issued on 2026-12-11 has one zone line ending `-322500-` and another ending `-121200-`
- **THEN** its end time is `2026-12-12T12:00:00Z`

### Requirement: Expired bulletins
A bulletin SHALL be expired when it has an end time and that time is not later than the current time. A bulletin with no end time SHALL never be expired. The rule SHALL be the same for every bulletin type. Expiry SHALL NOT change whether a bulletin is visible: an expired bulletin keeps its page, its original and its place in its product's history. Expiry SHALL take effect as time passes, without a restart and without a new bulletin arriving.

#### Scenario: Past its end time
- **WHEN** the time is `2026-12-13T00:00:00Z` and a bulletin's end time is `2026-12-10T12:00:00Z`
- **THEN** the bulletin is expired

#### Scenario: Before its end time
- **WHEN** the time is `2026-12-10T11:59:00Z` and a bulletin's end time is `2026-12-10T12:00:00Z`
- **THEN** the bulletin is not expired

#### Scenario: No end time
- **WHEN** a forecast discussion with no end time is 40 days old
- **THEN** it is not expired

#### Scenario: Report type treated like a warning
- **WHEN** a Public Information Statement and a Special Weather Statement both have an end time one hour in the past
- **THEN** both are expired

#### Scenario: Expiry is not retention
- **WHEN** a bulletin is expired and younger than the retention period
- **THEN** its file and its index entry are kept, and retention treats it as any other bulletin

#### Scenario: Expired bulletin's page
- **WHEN** a visitor opens the page or the original of an expired bulletin
- **THEN** both are served, as for any visible bulletin

#### Scenario: Expires while the site is running
- **WHEN** a product's newest bulletin passes its end time while ingest and web keep running and nothing new arrives
- **THEN** the next load of `/emwin/text/` no longer lists the product

### Requirement: Bulletins read by an earlier version are read again
After an upgrade that changes what is recorded from a bulletin, already-read bulletins SHALL be read again, once, without operator action. Until then a bulletin SHALL keep its visibility and SHALL be treated as having no end time. A bulletin whose file cannot be read again SHALL be handled as any unreadable bulletin. New bulletins SHALL be read first, then already-read ones, newest first. A single run of `ingest --once` SHALL finish this for every bulletin that can be read.

#### Scenario: Upgrade over an existing index
- **WHEN** the application is upgraded over an index of bulletins read by the earlier version and ingest runs until idle
- **THEN** every bulletin with a zone-line time has its end time, and each is as visible as it was before

#### Scenario: During the catch-up
- **WHEN** ingest has started on the upgraded index and has not yet read a bulletin again
- **THEN** that bulletin is still listed, and its history and page still load

#### Scenario: New bulletins come first
- **WHEN** new bulletins arrive while older ones are still waiting to be read again
- **THEN** the new bulletins become visible no later than they would with nothing waiting

#### Scenario: File unreadable at the second read
- **WHEN** a visible bulletin's file cannot be opened when it is read again
- **THEN** that bulletin is not visible until a later read succeeds, and the other bulletins are still read again

#### Scenario: Bulletins that could never be read
- **WHEN** the index holds an oversized bulletin and `ingest --once` runs on the upgraded index
- **THEN** the run ends, and the oversized bulletin is still not shown

#### Scenario: Catch-up happens once
- **WHEN** every indexed bulletin has been read by the upgraded version and ingest restarts
- **THEN** no bulletin is read again

### Requirement: Expired products leave the catalog
A product whose newest visible bulletin is expired SHALL NOT be listed on `/emwin/text/`, even when an older bulletin of the product has a later end time. When visible bulletins exist and every product's newest bulletin is expired, the page SHALL state that no bulletin is current, and SHALL NOT state that nothing has been ingested. Where another requirement says the catalog or the API product list shows a product that has a visible bulletin, that holds for a product this rule leaves listed.

#### Scenario: Product with an expired newest bulletin
- **WHEN** the newest visible `SPSMRXTN` bulletin ended three days ago and the newest visible `ZFPMRXTN` bulletin ends in six hours
- **THEN** `/emwin/text/` lists the Zone Forecast and does not list the Special Weather Statement

#### Scenario: Newest bulletin has no end time
- **WHEN** the newest visible `AFDINDIN` bulletin has no end time and is three days old
- **THEN** `/emwin/text/` lists it

#### Scenario: Older bulletin still within its end time
- **WHEN** the newest visible `NPWINDIN` bulletin is expired and an older one of the same product has an end time in the future
- **THEN** `/emwin/text/` does not list `NPWINDIN`

#### Scenario: Subject with only expired products
- **WHEN** every product under Reports & statements has an expired newest bulletin and Forecasts has a current one
- **THEN** `/emwin/text/` shows Forecasts and has no Reports & statements section

#### Scenario: Every product expired
- **WHEN** text indexing is enabled, visible bulletins exist and every product's newest bulletin is expired
- **THEN** `/emwin/text/` returns 200 and states that no bulletin is current, not that nothing has been ingested

### Requirement: End time on the bulletin page
The page `/emwin/text/{key}/{id}/` SHALL show the bulletin's end time in UTC when it has one. When the bulletin is expired, the page SHALL say so near the top, and SHALL still show the full text.

#### Scenario: Expired bulletin
- **WHEN** a visitor opens a bulletin whose end time was `2026-12-10T12:00:00Z` three days later
- **THEN** the page shows the full text, that end time, and a notice that the bulletin has expired

#### Scenario: Bulletin still in effect
- **WHEN** a visitor opens a bulletin whose end time is six hours away
- **THEN** the page shows the end time and no expired notice

#### Scenario: Bulletin with no end time
- **WHEN** a visitor opens a forecast discussion with no end time
- **THEN** the page shows no end time and no expired notice

### Requirement: End time in the text API
Every bulletin object of the text JSON API SHALL carry `expires_time`: the end time in ISO 8601 UTC, or null when the bulletin has none. `/api/emwin/text/products` SHALL leave out the products the catalog page leaves out. `/api/emwin/text/products/{key}` SHALL return a product's bulletins whether or not they are expired.

#### Scenario: Expired product left out of the list
- **WHEN** the newest visible `SPSMRXTN` bulletin is expired and a client requests `/api/emwin/text/products`
- **THEN** the list has no `spsmrxtn` entry

#### Scenario: Expired product by key
- **WHEN** every visible `SPSMRXTN` bulletin is expired and a client requests `/api/emwin/text/products/spsmrxtn`
- **THEN** the response is 200 with those bulletins, each with its `expires_time`

#### Scenario: End time field
- **WHEN** a client requests the bulletins of a product that has one with end time `2026-12-12T04:00:00Z` and one with none
- **THEN** the first has `"expires_time": "2026-12-12T04:00:00Z"` and the second has `"expires_time": null`

## MODIFIED Requirements

### Requirement: Text catalog page
The page `/emwin/text/` SHALL list every product whose newest visible bulletin is not expired, with its display name, issuing office, and that bulletin's time and headline, linked to it. Products SHALL be grouped by subject in a fixed order: Watches, warnings & advisories, Forecasts, Marine, Reports & statements, National. Within a subject the order SHALL be local first, then by display name. A subject with no listed product is omitted. When nothing is listed, the page SHALL load and say so.

#### Scenario: Catalog with data
- **WHEN** visible bulletins exist for `ZFPINDIN` and `SWODY1US`
- **THEN** `/emwin/text/` shows the first under Forecasts and the second under National, each with its newest bulletin's time

#### Scenario: Order within a subject
- **WHEN** visible bulletins exist for `ZFPIWXIN`, `ZFPINDIN` and `AFDINDIN`, and no local office is configured
- **THEN** Forecasts lists the Area Forecast Discussion first, then the two Zone Forecasts with `IND` before `IWX`

#### Scenario: Local office first within a subject
- **WHEN** visible bulletins exist for `ZFPIWXIN`, `ZFPINDIN` and `AFDINDIN`, and the local office is `IWX`
- **THEN** Forecasts lists the `IWX` Zone Forecast first, then the Area Forecast Discussion, then the `IND` Zone Forecast

#### Scenario: Several local products in a subject
- **WHEN** visible bulletins exist for `ZFPINDIN`, `AFDINDIN` and `AFDIWXIN`, and the local office is `IND`
- **THEN** Forecasts lists the `IND` Area Forecast Discussion, then the `IND` Zone Forecast, then the `IWX` Area Forecast Discussion

#### Scenario: Local office does not move sections
- **WHEN** visible bulletins exist for `NPWINDIN` and `ZFPIWXIN`, and the local office is `IWX`
- **THEN** Watches, warnings & advisories still comes before Forecasts

#### Scenario: Empty catalog
- **WHEN** text indexing is enabled and no bulletin is visible
- **THEN** `/emwin/text/` returns 200 and states that no text bulletins have been ingested yet

### Requirement: Product history page
The page `/emwin/text/{key}/` SHALL list the product's visible bulletins, newest first, 48 to a page, each with its time and headline, with an optional UTC date filter. An expired bulletin SHALL be listed and marked as expired. An unknown key, or one with no visible bulletin, SHALL return 404.

#### Scenario: Browse history by date
- **WHEN** a visitor opens `/emwin/text/afdindin/?date=2026-12-11`
- **THEN** only `AFDINDIN` bulletins from that UTC day are listed, newest first

#### Scenario: Second page
- **WHEN** a product has 50 visible bulletins and a visitor opens its history with `page=2`
- **THEN** the two oldest are listed

#### Scenario: Unknown product
- **WHEN** a visitor opens `/emwin/text/nosuchproduct/`
- **THEN** the response is 404

#### Scenario: Product not in the catalog
- **WHEN** every visible `SPSMRXTN` bulletin is expired and a visitor opens `/emwin/text/spsmrxtn/`
- **THEN** the page returns 200 and lists them, each marked as expired

#### Scenario: Mixed history
- **WHEN** a product has one bulletin past its end time, one before its end time and one with no end time
- **THEN** only the first is marked as expired

### Requirement: Text JSON API
The system SHALL provide `/api/emwin/text/products`, which lists each product whose newest visible bulletin is not expired with its key, display name, type, office, subject, history URL, local flag, and newest bulletin's time, headline, page URL and original URL. It SHALL also provide `/api/emwin/text/products/{key}`, which returns one product's bulletins, paginated, with the same query parameters and page size as the history page.

#### Scenario: Product list
- **WHEN** a client requests `/api/emwin/text/products`
- **THEN** it receives JSON with one entry per product whose newest visible bulletin is not expired, not an imagery product list

#### Scenario: Product bulletins
- **WHEN** a client requests `/api/emwin/text/products/afdindin?date=2026-12-11`
- **THEN** it receives that day's `AFDINDIN` bulletins, newest first, each with its bulletin ID, time, headline, page URL and original URL

#### Scenario: Unknown product
- **WHEN** a client requests `/api/emwin/text/products/nosuchproduct`
- **THEN** the response is 404
