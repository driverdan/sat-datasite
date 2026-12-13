# Spec Delta

## ADDED Requirements

### Requirement: EMWIN text settings
The system SHALL read two more settings from environment variables. The text regions setting is a comma-separated list of two-letter region codes, empty by default; letter case, spaces around entries and empty entries are ignored. The national text products setting is a boolean, on by default; an empty value means the default.

#### Scenario: Text regions default
- **WHEN** the text regions variable is not set, or is set to an empty value
- **THEN** no region is configured

#### Scenario: Text regions set
- **WHEN** the text regions variable is set to `in, OH,lm`
- **THEN** the configured regions are `IN`, `OH` and `LM`

#### Scenario: Empty entries
- **WHEN** the text regions variable is set to `IN,,OH,`
- **THEN** the configured regions are `IN` and `OH`

#### Scenario: National text products default
- **WHEN** the national text products variable is not set, or is set to an empty value
- **THEN** national text products are shown

#### Scenario: National text products off
- **WHEN** the national text products variable is set to `false`
- **THEN** national text products are not shown

### Requirement: Text regions validation at startup
The system SHALL exit at startup with a non-zero status and a message naming the text regions setting when an entry of that setting is not exactly two letters, or is `US`. An entry that is well formed but is not a known US state, territory or marine area prefix SHALL NOT stop startup; ingest SHALL log a warning naming it.

#### Scenario: Malformed text region
- **WHEN** the text regions variable is set to `IN,Ohio` or `IN,4X`
- **THEN** startup fails with an error naming the text regions setting

#### Scenario: US is not a region
- **WHEN** the text regions variable is set to `IN,US`
- **THEN** startup fails with an error that names the text regions setting and points to the national products setting

#### Scenario: Unknown prefix
- **WHEN** the text regions variable is set to `IN,IM`
- **THEN** ingest starts and logs a warning that `IM` is not a known region

#### Scenario: Well-formed regions
- **WHEN** the text regions variable is set to `IN,OH,LM`
- **THEN** startup proceeds with no warning about regions
