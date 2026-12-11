# app-configuration Specification

## Purpose

Defines how the application is configured and deployed: environment-variable settings with defaults, and a containerized deployment that mounts SatDump output read-only and keeps its index and cache on a persistent volume.

## Requirements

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

### Requirement: Configuration validation at startup
The system SHALL validate its configuration at startup. It SHALL exit with a non-zero status and a message naming the bad setting if: the data directory does not exist or is unreadable; it contains no `IMAGES/` directory (ingest only); or the cache directory or database location is not writable.

#### Scenario: Missing data directory
- **WHEN** the configured data directory does not exist
- **THEN** startup fails with an error naming the data directory setting

#### Scenario: Data directory without IMAGES
- **WHEN** the data directory exists but contains no `IMAGES/` directory
- **THEN** ingest refuses to start, with an error naming the data directory setting

### Requirement: Container deployment
The project SHALL provide a container image and a Compose configuration that run the web server and the ingest worker as non-root. The data directory SHALL be mounted read-only from a required host path, and startup SHALL fail rather than mount an empty directory when that path is missing. The cache and database SHALL be on a persistent volume.

#### Scenario: Start with Compose
- **WHEN** the user sets the host data path and runs `docker compose up`
- **THEN** the web app is reachable on the configured port and the ingest worker begins indexing

#### Scenario: Host data path missing
- **WHEN** the configured host data path does not exist
- **THEN** the containers do not start with an empty data mount

#### Scenario: Restart keeps state
- **WHEN** the containers are recreated
- **THEN** previously indexed scans and derivatives are still available without reprocessing

### Requirement: Independent start order
The web server and the ingest worker SHALL each start correctly whichever starts first. The database schema SHALL be created or upgraded exactly once, even when both start at the same time.

#### Scenario: Web starts before ingest
- **WHEN** the web server starts before the ingest worker has created the database
- **THEN** pages load and show that no imagery has been ingested yet

#### Scenario: Simultaneous start
- **WHEN** both processes start at the same moment against a new volume
- **THEN** the schema is created once and neither process fails

### Requirement: Health checks
The web server SHALL expose a health endpoint that returns success when it can read the index. The ingest worker SHALL report healthy only while it has completed a pass within a configured multiple of the poll interval. The container configuration SHALL use these as per-service health checks.

#### Scenario: Web healthy
- **WHEN** the web server is running and the database is readable
- **THEN** the health endpoint returns HTTP 200

#### Scenario: Ingest stalled
- **WHEN** the ingest worker has not completed a pass for longer than the configured multiple of the poll interval
- **THEN** the ingest container reports unhealthy
