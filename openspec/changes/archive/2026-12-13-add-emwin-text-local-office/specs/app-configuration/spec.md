# Spec Delta

## ADDED Requirements

### Requirement: Local office setting
The system SHALL read a local office setting from the environment variable `SATDS_EMWIN_TEXT_LOCAL_OFFICE`: one NWS forecast office code of three letters. It is unset by default, and an empty value means unset. Letter case and surrounding spaces are ignored. A four-letter value that starts with `K` SHALL be read as its last three letters.

#### Scenario: Local office default
- **WHEN** the local office variable is not set, or is set to an empty value
- **THEN** no local office is configured

#### Scenario: Local office set
- **WHEN** the local office variable is set to ` mrx `
- **THEN** the configured local office is `MRX`

#### Scenario: Four-letter identifier
- **WHEN** the local office variable is set to `KMRX`
- **THEN** the configured local office is `MRX`

### Requirement: Local office validation at web startup
Web SHALL exit at startup with a non-zero status and a message naming the local office setting when its value, after the reading rules above, is not exactly three letters. Ingest SHALL NOT fail or warn because of this setting, whatever its value. A well-formed code SHALL NOT be checked against any list of offices.

#### Scenario: Malformed local office
- **WHEN** the local office variable is set to `Knoxville`, `MR`, `DY1` or `MRX,OHX`, and web starts
- **THEN** web fails with an error naming the local office setting

#### Scenario: Four-letter identifier without a leading K
- **WHEN** the local office variable is set to `TJSJ`, and web starts
- **THEN** web fails with an error that names the local office setting and asks for the three-letter office code

#### Scenario: Ingest with a malformed local office
- **WHEN** the local office variable is set to `Knoxville`, and ingest starts
- **THEN** ingest starts and runs as it would with the variable unset

#### Scenario: Office that issues nothing
- **WHEN** the local office variable is set to `XYZ`, and web starts
- **THEN** web starts
