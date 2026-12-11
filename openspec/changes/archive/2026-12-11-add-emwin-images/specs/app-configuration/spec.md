# Spec Delta

## MODIFIED Requirements

### Requirement: Environment-based configuration
The system SHALL read its settings from environment variables, each with a documented default. The settings are: data directory, cache directory, database path, SatDump status URL, listen host and port, ingest poll interval, file settle interval, decode retry backoff cap, ingest worker count, thumbnail and display sizes, default product fallback order, bulk-removal safety fraction, per-sector staleness thresholds, and the EMWIN staleness threshold.

#### Scenario: Defaults
- **WHEN** the container starts with no settings overridden
- **THEN** it uses the documented defaults: data directory `/data`, cache directory `/cache`, database `/cache/index.sqlite3`

#### Scenario: Override data path
- **WHEN** the data directory variable is set to `/srv/satdump`
- **THEN** scans are discovered under `/srv/satdump/IMAGES/`

#### Scenario: EMWIN threshold default
- **WHEN** the EMWIN staleness threshold is not set
- **THEN** the EMWIN feed is flagged stale after 45 minutes without a new `EMWIN/` image
