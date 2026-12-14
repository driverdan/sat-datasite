# Spec Delta

## ADDED Requirements

### Requirement: Local office products
When a local office is configured, a product is local when its issuing office is that office and its subject is not National. On the text catalog page a local product's row SHALL be marked as local and highlighted. While text indexing is enabled, the page's introduction SHALL name the configured office. The local office SHALL NOT change which bulletins are visible.

#### Scenario: Local row highlighted
- **WHEN** the local office is `IWX` and visible bulletins exist for `ZFPIWXIN` and `ZFPINDIN`
- **THEN** the `ZFPIWXIN` row is marked as local and the `ZFPINDIN` row is not

#### Scenario: Introduction names the office
- **WHEN** the local office is `IWX` and text indexing is enabled
- **THEN** the introduction of `/emwin/text/` names `IWX` as the local office

#### Scenario: No local office
- **WHEN** no local office is configured
- **THEN** no row of `/emwin/text/` is marked as local and the introduction names no local office

#### Scenario: Text indexing off
- **WHEN** the local office is `IWX`, no region is configured and national products are off
- **THEN** `/emwin/text/` says that text bulletins are not enabled and names no local office

#### Scenario: Local office bulletin outside the configured regions
- **WHEN** the local office is `GSP`, the only configured region is `IN`, and `SPSGSPSC` has only hidden bulletins
- **THEN** `/emwin/text/` does not list `SPSGSPSC`

#### Scenario: National product with a matching designator
- **WHEN** the local office is `SPD` and a visible bulletin exists for the national product `PMDSPDMD`
- **THEN** its row under National is not marked as local and keeps its place

#### Scenario: Office with no visible product
- **WHEN** the local office is `XYZ` and no visible bulletin comes from that office
- **THEN** `/emwin/text/` returns 200, marks no row, and still names `XYZ` in its introduction

### Requirement: Local flag in the text API
Each entry of `/api/emwin/text/products`, and the product object of `/api/emwin/text/products/{key}`, SHALL carry a boolean `local` that is true when the product is a local office product. The list SHALL be ordered by subject, in the catalog's subject order, then by display name; the local office SHALL NOT change that order.

#### Scenario: Local flag in the list
- **WHEN** the local office is `IWX` and a client requests `/api/emwin/text/products`
- **THEN** the `ZFPIWXIN` entry has `local` true and every other entry has `local` false

#### Scenario: List order unchanged
- **WHEN** visible bulletins exist for `ZFPIWXIN`, `ZFPINDIN` and `AFDINDIN`, and the local office is `IWX`
- **THEN** `/api/emwin/text/products` lists `AFDINDIN`, then `ZFPINDIN`, then `ZFPIWXIN`

#### Scenario: Local flag on one product
- **WHEN** the local office is `IWX` and a client requests `/api/emwin/text/products/zfpiwxin`
- **THEN** the product object in the response has `local` true

#### Scenario: Local flag with no local office
- **WHEN** no local office is configured and a client requests `/api/emwin/text/products`
- **THEN** every entry has `local` false

## MODIFIED Requirements

### Requirement: Text catalog page
The page `/emwin/text/` SHALL list every product that has a visible bulletin, with its display name, issuing office, and its newest bulletin's time and headline, linked to that bulletin. Products SHALL be grouped by subject in a fixed order: Watches, warnings & advisories, Forecasts, Marine, Reports & statements, National. Within a subject the order SHALL be local first, then by display name. A subject with no visible product is omitted. When nothing is visible, the page SHALL load and say so.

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

### Requirement: Text JSON API
The system SHALL provide `/api/emwin/text/products`, which lists each product that has a visible bulletin with its key, display name, type, office, subject, history URL, local flag, and newest bulletin's time, headline, page URL and original URL. It SHALL also provide `/api/emwin/text/products/{key}`, which returns one product's bulletins, paginated, with the same query parameters and page size as the history page.

#### Scenario: Product list
- **WHEN** a client requests `/api/emwin/text/products`
- **THEN** it receives JSON with one entry per product that has a visible bulletin, not an imagery product list

#### Scenario: Product bulletins
- **WHEN** a client requests `/api/emwin/text/products/afdindin?date=2026-12-11`
- **THEN** it receives that day's `AFDINDIN` bulletins, newest first, each with its bulletin ID, time, headline, page URL and original URL

#### Scenario: Unknown product
- **WHEN** a client requests `/api/emwin/text/products/nosuchproduct`
- **THEN** the response is 404
