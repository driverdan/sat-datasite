# Spec Delta

## MODIFIED Requirements

### Requirement: Message discovery
The system SHALL discover the files directly in `DCS/` whose names end in `.dcs.json`. Every other file there SHALL be ignored without being opened. A missing `DCS/` SHALL NOT be an error. The system SHALL NOT create, change or delete anything under `DCS/`.

#### Scenario: Message file discovered
- **WHEN** `DCS/pH-26345100943-A.dcs.json` is fully written
- **THEN** it is indexed as one message

#### Scenario: Non-matching name
- **WHEN** `DCS/` holds `notes.txt`
- **THEN** nothing is indexed for it and ingest continues without error

#### Scenario: No DCS directory
- **WHEN** the SatDump directory has no `DCS/`
- **THEN** ingest runs normally, logs no error about it, and `/dcs/` says that no gauge data has been received

#### Scenario: Data directory untouched
- **WHEN** ingest has read every file in `DCS/` and the gauge page and JSON endpoint have been requested
- **THEN** every file and directory under `DCS/` is as it was

### Requirement: Only settled, readable files are used
A file SHALL be used only after it has been unmodified for the settle interval and has been read in full. A file that cannot be read, is not valid JSON, or names no station or time SHALL be retried with backoff and not used meanwhile. A file larger than 1 MiB SHALL NOT be used. A file whose resolved path is outside the SatDump directory SHALL NOT be read. A single run of `ingest --once` SHALL read every settled file before it exits.

#### Scenario: File still being written
- **WHEN** a message file was modified more recently than the settle interval
- **THEN** its readings are not shown yet, and they are shown after a later pass

#### Scenario: Truncated file
- **WHEN** a message file holds half of a JSON document
- **THEN** nothing from it is shown, other messages are unaffected, and it is tried again later

#### Scenario: Symlink escaping the data directory
- **WHEN** a name ending in `.dcs.json` is a symlink to a file outside the SatDump directory
- **THEN** the target is not read and nothing from it is shown

#### Scenario: One-shot ingest over a backlog
- **WHEN** `ingest --once` runs over 1,400 settled message files
- **THEN** all 1,400 have been read when it exits
