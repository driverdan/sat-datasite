# Spec Delta

## MODIFIED Requirements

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

## ADDED Requirements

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
