# Spec Delta

## ADDED Requirements

### Requirement: Maximum age for bulletins with no end time
A bulletin with no end time SHALL be expired when its time, the KWIN timestamp, plus the configured maximum age, 36 hours by default, is not later than the current time. The limit SHALL be the same for every bulletin type, and SHALL apply to a bulletin whose stated end time is unusable. It SHALL NOT apply to a bulletin that has an end time. When the limit is turned off, a bulletin with no end time SHALL never be expired. A bulletin expired this way SHALL be treated as any expired bulletin.

#### Scenario: Older than the limit
- **WHEN** the time is `2026-12-14T02:00:00Z` and a Local Storm Report with no end time was issued at `2026-12-11T14:08:00Z`
- **THEN** the bulletin is expired

#### Scenario: Younger than the limit
- **WHEN** the time is `2026-12-13T02:07:00Z` and a bulletin with no end time was issued at `2026-12-11T14:08:00Z`
- **THEN** the bulletin is not expired

#### Scenario: Exactly at the limit
- **WHEN** the time is `2026-12-13T02:08:00Z` and a bulletin with no end time was issued at `2026-12-11T14:08:00Z`
- **THEN** the bulletin is expired

#### Scenario: End time later than the limit
- **WHEN** a bulletin issued 40 hours ago has an end time 6 hours from now
- **THEN** the bulletin is not expired

#### Scenario: End time sooner than the limit
- **WHEN** a bulletin issued 3 hours ago has an end time 1 hour in the past
- **THEN** the bulletin is expired

#### Scenario: Unusable end time
- **WHEN** a bulletin issued 40 hours ago has only a zone line ending `-322500-`
- **THEN** the bulletin is expired

#### Scenario: National product
- **WHEN** the newest visible `TIBSPNUS` bulletin has no end time and was issued 60 hours ago
- **THEN** `/emwin/text/` and `/api/emwin/text/products` do not list `TIBSPNUS`, and `/emwin/text/tibspnus/` returns 200

#### Scenario: Once-a-day product between issues
- **WHEN** a product with no end time is issued once a day and its newest bulletin is 25 hours old
- **THEN** `/emwin/text/` lists the product

#### Scenario: Shorter limit configured
- **WHEN** the maximum age is set to 24 hours and a product's newest bulletin has no end time and is 25 hours old
- **THEN** `/emwin/text/` does not list the product

#### Scenario: Limit turned off
- **WHEN** the maximum age is set to `0` and a product's newest bulletin has no end time and is 40 days old
- **THEN** `/emwin/text/` lists the product, and that bulletin's page shows no expired notice

#### Scenario: Older bulletin still within its end time
- **WHEN** a product's newest visible bulletin has no end time and is 40 hours old, and an older one of the same product has an end time in the future
- **THEN** `/emwin/text/` does not list the product

#### Scenario: End time not exposed for an aged bulletin
- **WHEN** a client requests the bulletins of a product whose only bulletin has no end time and is 60 hours old
- **THEN** that bulletin is returned with `"expires_time": null`

#### Scenario: Setting change needs no ingest
- **WHEN** the maximum age is changed and web restarts, while ingest keeps running
- **THEN** the catalog follows the new limit on its next load

## MODIFIED Requirements

### Requirement: Expired bulletins
A bulletin SHALL be expired when it has an end time and that time is not later than the current time. A bulletin with no end time SHALL be expired once it reaches the configured maximum age. The rule SHALL be the same for every bulletin type. Expiry SHALL NOT change whether a bulletin is visible: an expired bulletin keeps its page, its original and its place in its product's history. Expiry SHALL take effect as time passes, without a restart and without a new bulletin arriving.

#### Scenario: Past its end time
- **WHEN** the time is `2026-12-13T00:00:00Z` and a bulletin's end time is `2026-12-10T12:00:00Z`
- **THEN** the bulletin is expired

#### Scenario: Before its end time
- **WHEN** the time is `2026-12-10T11:59:00Z` and a bulletin's end time is `2026-12-10T12:00:00Z`
- **THEN** the bulletin is not expired

#### Scenario: No end time
- **WHEN** a forecast discussion with no end time is 40 days old
- **THEN** it is expired

#### Scenario: No end time, issued today
- **WHEN** a forecast discussion with no end time is 6 hours old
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

#### Scenario: Reaches the age limit while the site is running
- **WHEN** a product's newest bulletin has no end time and reaches the maximum age while ingest and web keep running and nothing new arrives
- **THEN** the next load of `/emwin/text/` no longer lists the product

### Requirement: Expired products leave the catalog
A product whose newest visible bulletin is expired SHALL NOT be listed on `/emwin/text/`, even when an older bulletin of the product has a later end time. When visible bulletins exist and every product's newest bulletin is expired, the page SHALL state that no bulletin is current, and SHALL NOT state that nothing has been ingested. Where another requirement says the catalog or the API product list shows a product that has a visible bulletin, that holds for a product this rule leaves listed.

#### Scenario: Product with an expired newest bulletin
- **WHEN** the newest visible `SPSMRXTN` bulletin ended three days ago and the newest visible `ZFPMRXTN` bulletin ends in six hours
- **THEN** `/emwin/text/` lists the Zone Forecast and does not list the Special Weather Statement

#### Scenario: Newest bulletin has no end time
- **WHEN** the newest visible `AFDINDIN` bulletin has no end time and is three days old
- **THEN** `/emwin/text/` does not list it

#### Scenario: Newest bulletin has no end time and is recent
- **WHEN** the newest visible `AFDINDIN` bulletin has no end time and is six hours old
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
The page `/emwin/text/{key}/{id}/` SHALL show the bulletin's end time in UTC when it has one. When the bulletin is expired, the page SHALL say so near the top, and SHALL still show the full text. For a bulletin expired by its age, the notice SHALL say that the bulletin states no end time and name the maximum age, and the page SHALL show no end time.

#### Scenario: Expired bulletin
- **WHEN** a visitor opens a bulletin whose end time was `2026-12-10T12:00:00Z` three days later
- **THEN** the page shows the full text, that end time, and a notice that the bulletin has expired

#### Scenario: Bulletin still in effect
- **WHEN** a visitor opens a bulletin whose end time is six hours away
- **THEN** the page shows the end time and no expired notice

#### Scenario: Bulletin with no end time
- **WHEN** a visitor opens a forecast discussion with no end time that is six hours old
- **THEN** the page shows no end time and no expired notice

#### Scenario: Bulletin with no end time, past the age limit
- **WHEN** a visitor opens a Local Storm Report with no end time that is three days old
- **THEN** the page shows the full text, no end time, and a notice that the bulletin states no end time and is more than 36 hours old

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
- **THEN** it has no end time, and it expires only by the maximum age

#### Scenario: End time within ten days
- **WHEN** a bulletin issued at `2026-12-01T10:00:00Z` has a zone line ending `-081200-`
- **THEN** its end time is `2026-12-08T12:00:00Z`

#### Scenario: One bad time among several segments
- **WHEN** a bulletin issued on 2026-12-11 has one zone line ending `-322500-` and another ending `-121200-`
- **THEN** its end time is `2026-12-12T12:00:00Z`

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
- **WHEN** a product has one bulletin past its end time, one before its end time and one with no end time that is six hours old
- **THEN** only the first is marked as expired

#### Scenario: Aged bulletin in the history
- **WHEN** a product has a bulletin with no end time that is three days old
- **THEN** its history lists that bulletin, marked as expired
