# Spec Delta

## MODIFIED Requirements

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
