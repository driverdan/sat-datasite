# Spec Delta

## MODIFIED Requirements

### Requirement: Environment-based configuration
The system SHALL read its settings from environment variables, each with a documented default. The settings are: data directory, cache directory, database path, SatDump status URL, listen host and port, ingest poll interval, file settle interval, decode retry backoff cap, ingest worker count, thumbnail and display sizes, default product fallback order, bulk-removal safety fraction, per-sector staleness thresholds, the EMWIN staleness threshold, and the retention period in days.

#### Scenario: Defaults
- **WHEN** the container starts with no settings overridden
- **THEN** it uses the documented defaults: data directory `/data`, cache directory `/cache`, database `/cache/index.sqlite3`

#### Scenario: Override data path
- **WHEN** the data directory variable is set to `/srv/satdump`
- **THEN** scans are discovered under `/srv/satdump/IMAGES/`

#### Scenario: EMWIN threshold default
- **WHEN** the EMWIN staleness threshold is not set
- **THEN** the EMWIN feed is flagged stale after 45 minutes without a new `EMWIN/` image

#### Scenario: Retention off by default
- **WHEN** the retention period variable is not set, or is set to an empty value
- **THEN** retention is off and nothing is deleted from the data directory

#### Scenario: Retention period set
- **WHEN** the retention period variable is set to `30`
- **THEN** output older than 30 days is pruned

### Requirement: Configuration validation at startup
The system SHALL validate its configuration at startup. It SHALL exit with a non-zero status and a message naming the bad setting if: the data directory does not exist or is unreadable; it contains no `IMAGES/` directory (ingest only); the cache directory or database location is not writable; the retention period is set to anything other than a number of days from 1 to 36500; or the retention period is set and the data directory is not writable (ingest only).

#### Scenario: Missing data directory
- **WHEN** the configured data directory does not exist
- **THEN** startup fails with an error naming the data directory setting

#### Scenario: Data directory without IMAGES
- **WHEN** the data directory exists but contains no `IMAGES/` directory
- **THEN** ingest refuses to start, with an error naming the data directory setting

#### Scenario: Retention on a read-only data directory
- **WHEN** a retention period is set and the data directory is mounted read-only
- **THEN** ingest refuses to start, with an error naming the retention period setting

#### Scenario: Retention period too short
- **WHEN** the retention period is set to `0`, `0.5` or `nan`
- **THEN** startup fails with an error naming the retention period setting

#### Scenario: Retention period too long
- **WHEN** the retention period is set to `10000000`
- **THEN** startup fails with an error naming the retention period setting

#### Scenario: Web with retention on a read-only data directory
- **WHEN** a retention period is set and the web server starts with a read-only data directory
- **THEN** the web server starts normally

### Requirement: Container deployment
The project SHALL provide a container image and a Compose configuration that run the web server and the ingest worker as non-root. The data directory SHALL be mounted from a required host path through one mount definition shared by both services, read-write so that the ingest worker can prune it, and startup SHALL fail rather than mount an empty directory when that path is missing. The cache and database SHALL be on a persistent volume.

#### Scenario: Start with Compose
- **WHEN** the user sets the host data path and runs `docker compose up`
- **THEN** the web app is reachable on the configured port and the ingest worker begins indexing

#### Scenario: Host data path missing
- **WHEN** the configured host data path does not exist
- **THEN** the containers do not start with an empty data mount

#### Scenario: Restart keeps state
- **WHEN** the containers are recreated
- **THEN** previously indexed scans and derivatives are still available without reprocessing

#### Scenario: Retention enabled with Compose
- **WHEN** the user sets the retention period in `.env` and runs `docker compose up`
- **THEN** the ingest worker starts and can delete expired output from the mounted data directory
