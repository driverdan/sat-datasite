# Spec Delta

## ADDED Requirements

### Requirement: Application data is permanent
The index and the derivatives are permanent data. The system SHALL keep them across restarts, upgrades and recreated containers. An index entry or derivative in use SHALL be deleted only when its source file is pruned, removed or replaced, or when a release stops indexing that kind of file. Files left over from interrupted work MAY be deleted.

#### Scenario: Upgrade
- **WHEN** the containers are replaced by those of a newer version, with the same data directory
- **THEN** every indexed image is still viewable and no derivative of an unchanged source is generated again

#### Scenario: Compose project removed with its volumes
- **WHEN** the user runs `docker compose down -v` and then `docker compose up -d`
- **THEN** the index and derivatives are as they were before

#### Scenario: Source pruned
- **WHEN** prune deletes an expired source file
- **THEN** its index entry and derivatives are deleted with it, as the retention capability specifies

### Requirement: SatDump directory and data directory are kept apart
The web server and the ingest worker SHALL refuse to start, before creating or changing any file, when the data directory and the SatDump directory are the same or one is inside the other, when the data directory or the database's directory holds an `IMAGES/` directory, or when the database location is inside the SatDump directory. Symbolic links SHALL be resolved first. The error SHALL name the setting to correct.

#### Scenario: Configuration from before the rename
- **WHEN** `SATDS_DATA_DIR` still names the SatDump output, which holds `IMAGES/`
- **THEN** startup fails with an error that names `SATDS_DATA_DIR` and `SATDS_SATDUMP_DIR`, and nothing is created in that directory

#### Scenario: Data directory inside the SatDump directory
- **WHEN** the SatDump directory is `/srv/satdump` and the data directory is `/srv/satdump/app`, which does not exist
- **THEN** startup fails with an error naming both settings, and `/srv/satdump/app` is not created

#### Scenario: SatDump directory inside the data directory
- **WHEN** the data directory is `/srv` and the SatDump directory is `/srv/satdump`
- **THEN** startup fails with an error naming both settings

#### Scenario: Same directory through a link
- **WHEN** the data directory is a symbolic link to the SatDump directory
- **THEN** startup fails with an error naming both settings

#### Scenario: Database in the SatDump directory
- **WHEN** the database path is inside the SatDump directory and the data directory is elsewhere
- **THEN** startup fails with an error naming the database path setting, and no database is created

#### Scenario: Neighboring directories
- **WHEN** the SatDump directory is `/srv/satdump` and the data directory is `/srv/satdump-data`
- **THEN** startup proceeds

## MODIFIED Requirements

### Requirement: Environment-based configuration
The system SHALL read its settings from environment variables, each with a documented default. The settings are: SatDump directory, data directory, database path, SatDump status URL, listen host and port, ingest poll interval, file settle interval, decode retry backoff cap, ingest worker count, thumbnail and display sizes, default product fallback order, bulk-removal safety fraction, per-sector staleness thresholds, the EMWIN staleness threshold, and the retention period in days.

#### Scenario: Defaults
- **WHEN** the container starts with no settings overridden
- **THEN** it uses the documented defaults: SatDump directory `/satdump`, data directory `/data`, database `/data/index.sqlite3`

#### Scenario: Override SatDump path
- **WHEN** `SATDS_SATDUMP_DIR` is set to `/srv/satdump`
- **THEN** scans are discovered under `/srv/satdump/IMAGES/`

#### Scenario: Override data path
- **WHEN** `SATDS_DATA_DIR` is set to `/srv/sat-datasite`
- **THEN** derivatives are written under `/srv/sat-datasite/derivatives/`

#### Scenario: EMWIN threshold default
- **WHEN** the EMWIN staleness threshold is not set
- **THEN** the EMWIN feed is flagged stale after 45 minutes without a new `EMWIN/` image

#### Scenario: Retention off by default
- **WHEN** the retention period variable is not set, or is set to an empty value
- **THEN** retention is off and nothing is deleted from the SatDump directory

#### Scenario: Retention period set
- **WHEN** the retention period variable is set to `30`
- **THEN** output older than 30 days is pruned

### Requirement: Configuration validation at startup
The system SHALL validate its configuration at startup. It SHALL exit with a non-zero status and a message naming the bad setting if: the SatDump directory does not exist or is unreadable; it contains no `IMAGES/` directory (ingest only); the data directory or database location is not writable; the retention period is set to anything other than a number of days from 1 to 36500; or the retention period is set and the SatDump directory is not writable (ingest only).

#### Scenario: Missing data directory
- **WHEN** the configured SatDump directory does not exist
- **THEN** startup fails with an error naming the SatDump directory setting

#### Scenario: Data directory without IMAGES
- **WHEN** the SatDump directory exists but contains no `IMAGES/` directory
- **THEN** ingest refuses to start, with an error naming the SatDump directory setting

#### Scenario: Data directory not writable
- **WHEN** the data directory cannot be written to
- **THEN** startup fails with an error naming the data directory setting

#### Scenario: Retention on a read-only data directory
- **WHEN** a retention period is set and the SatDump directory is mounted read-only
- **THEN** ingest refuses to start, with an error naming the retention period setting

#### Scenario: Retention period too short
- **WHEN** the retention period is set to `0`, `0.5` or `nan`
- **THEN** startup fails with an error naming the retention period setting

#### Scenario: Retention period too long
- **WHEN** the retention period is set to `10000000`
- **THEN** startup fails with an error naming the retention period setting

#### Scenario: Web with retention on a read-only data directory
- **WHEN** a retention period is set and the web server starts with a read-only SatDump directory
- **THEN** the web server starts normally

### Requirement: Container deployment
The project SHALL provide a container image and a Compose configuration that run the web server and the ingest worker as non-root. The SatDump directory and the data directory SHALL each be mounted from a required host path, through mount definitions shared by both services. The SatDump directory SHALL be mounted read-write so that the ingest worker can prune it. Startup SHALL fail, rather than mount an empty directory, when either host path is not set or does not exist.

#### Scenario: Start with Compose
- **WHEN** the user sets both host paths and runs `docker compose up`
- **THEN** the web app is reachable on the configured port and the ingest worker begins indexing

#### Scenario: Host SatDump path missing
- **WHEN** the configured host path of the SatDump output does not exist
- **THEN** the containers do not start with an empty SatDump mount

#### Scenario: Host data path missing
- **WHEN** the host path of the data directory is not set, or does not exist
- **THEN** Compose refuses to start the containers and does not create the directory

#### Scenario: Restart keeps state
- **WHEN** the containers are recreated
- **THEN** previously indexed scans and derivatives are still available without reprocessing

#### Scenario: Retention enabled with Compose
- **WHEN** the user sets the retention period in `.env` and runs `docker compose up`
- **THEN** the ingest worker starts and can delete expired output from the mounted SatDump directory

### Requirement: Independent start order
The web server and the ingest worker SHALL each start correctly whichever starts first. The database schema SHALL be created or upgraded exactly once, even when both start at the same time.

#### Scenario: Web starts before ingest
- **WHEN** the web server starts before the ingest worker has created the database
- **THEN** pages load and show that no imagery has been ingested yet

#### Scenario: Simultaneous start
- **WHEN** both processes start at the same moment against an empty data directory
- **THEN** the schema is created once and neither process fails
