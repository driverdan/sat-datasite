# Spec Delta

## ADDED Requirements

### Requirement: Text maximum age setting
The system SHALL read the maximum age of a text bulletin that states no end time from the environment variable `SATDS_EMWIN_TEXT_MAX_AGE_HOURS`, as a whole number of hours written in decimal digits (`36`). The default SHALL be 36, and an empty value means the default. The value `0` SHALL turn the limit off; any other value SHALL be from 1 to 8760. Surrounding spaces are ignored.

#### Scenario: Maximum age default
- **WHEN** the maximum age variable is not set, or is set to an empty value
- **THEN** the maximum age is 36 hours

#### Scenario: Maximum age set
- **WHEN** the maximum age variable is set to ` 24 `
- **THEN** the maximum age is 24 hours

#### Scenario: Limit off
- **WHEN** the maximum age variable is set to `0`
- **THEN** no bulletin expires because of its age

### Requirement: Text maximum age validation at web startup
Web SHALL exit at startup with a non-zero status and a message naming the maximum age setting when its value is not a whole number written in decimal digits, or is neither `0` nor from 1 to 8760. Ingest SHALL NOT fail or warn because of this setting, whatever its value.

#### Scenario: Not a whole number
- **WHEN** the maximum age variable is set to `a day`, `36h`, `-1`, `+5`, `1e2`, `1_000`, `nan`, `inf`, `1.5` or `36.0`, and web starts
- **THEN** web fails with an error naming the maximum age setting

#### Scenario: Out of range
- **WHEN** the maximum age variable is set to `8761` or `10000`, and web starts
- **THEN** web fails with an error naming the maximum age setting

#### Scenario: Ingest with a malformed maximum age
- **WHEN** the maximum age variable is set to `a day`, and ingest starts
- **THEN** ingest starts and runs as it would with the variable unset

#### Scenario: Smallest and largest values
- **WHEN** the maximum age variable is set to `1` or `8760`, and web starts
- **THEN** web starts
