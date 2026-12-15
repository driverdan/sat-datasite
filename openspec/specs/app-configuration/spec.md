# app-configuration Specification

## Purpose

Defines how the application is configured and deployed: environment-variable settings with defaults, and a containerized deployment that mounts SatDump output read-write (so that retention can delete from it) and keeps the system's own permanent data, the index and the derivatives, in a required host directory.

## Requirements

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
