# Spec Delta

## MODIFIED Requirements

### Requirement: Web derivatives
For each ingested product the system SHALL generate a thumbnail and a display-size image in the configured cache directory. Each derivative SHALL have its longest edge no larger than the configured size for that variant, and no larger than the original. The system SHALL never create, modify or move files in the data directory, and SHALL delete from it only as the retention capability specifies, when a retention period is configured.

#### Scenario: Large source downscaled
- **WHEN** a 5424×5424 full-disk PNG is ingested
- **THEN** its thumbnail and display images have their longest edges at the configured thumbnail and display sizes, and the original is unchanged

#### Scenario: Small source not upscaled
- **WHEN** a 500×500 Mesoscale PNG is ingested and the display size is larger than 500
- **THEN** the display image is no larger than 500×500

#### Scenario: Read-only source
- **WHEN** the data directory is mounted read-only and no retention period is configured
- **THEN** ingest runs without errors

#### Scenario: Writable source with retention off
- **WHEN** the data directory is writable, no retention period is configured, and ingest processes the whole archive
- **THEN** no file or directory in the data directory is created, changed or deleted
