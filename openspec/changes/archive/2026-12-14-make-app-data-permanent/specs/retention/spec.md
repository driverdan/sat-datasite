# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Deletion stays inside the data directory`
- TO: `### Requirement: Deletion stays inside the SatDump directory`

## MODIFIED Requirements

### Requirement: Retention is opt-in
The system SHALL delete nothing from the SatDump directory unless a retention period is configured. When a period of N days is configured, the ingest worker SHALL prune expired output as described in this capability. The web server SHALL never create, modify or delete anything in the SatDump directory.

#### Scenario: No period configured
- **WHEN** the retention period is not set and the SatDump directory holds scans that are a year old
- **THEN** no file or directory in the SatDump directory is deleted

#### Scenario: Period configured
- **WHEN** the retention period is 30 days and a prune runs
- **THEN** output older than 30 days is deleted and newer output is kept

### Requirement: Reference time
Age SHALL be measured against the earlier of the system clock and the start time of the newest imagery scan in `IMAGES/`. When `IMAGES/` cannot be listed, nothing SHALL be pruned and the prune SHALL stay due. When `IMAGES/` holds no scan, nothing SHALL be pruned and the prune SHALL count as completed.

#### Scenario: Clock is far ahead
- **WHEN** the system clock reads one year ahead and the newest imagery scan started 10 minutes of real time ago
- **THEN** only output more than the retention period older than that newest scan is deleted

#### Scenario: Receiver has been down
- **WHEN** the newest imagery scan is 40 days old and the period is 30 days
- **THEN** output from the 30 days before that newest scan is kept

#### Scenario: Scan directory dated in the future
- **WHEN** a scan directory carries a start time one year ahead of the system clock
- **THEN** the system clock is the reference time

#### Scenario: IMAGES cannot be listed
- **WHEN** `IMAGES/` is missing or unreadable when a prune is due
- **THEN** nothing is deleted anywhere in the SatDump directory, and the prune is tried again on a later pass

#### Scenario: Archive with no scans yet
- **WHEN** `IMAGES/` lists normally but holds no scan directory, and EMWIN files exist
- **THEN** nothing is deleted, and the next prune is due a day later

#### Scenario: One-shot run with IMAGES unlistable
- **WHEN** `ingest --once` runs with a prune due and `IMAGES/` cannot be listed
- **THEN** nothing is deleted and the command exits instead of waiting

### Requirement: Deletion stays inside the SatDump directory
Prune SHALL never delete a file or directory outside the SatDump directory. It SHALL NOT follow symbolic links at any level: it does not look inside a root, satellite, sector, EMWIN or scan directory that is a link, and a link inside an expired scan directory, or an expired file that is a link, is removed as a link.

#### Scenario: Link that points outside the data directory
- **WHEN** an expired scan directory contains a symbolic link to a file outside the SatDump directory
- **THEN** the link is removed with the directory and the file it points to is untouched

#### Scenario: Linked sector directory
- **WHEN** a sector directory is a symbolic link to a directory outside the SatDump directory that holds directories named like expired scans
- **THEN** nothing behind the link is deleted, and the link itself is kept

#### Scenario: Linked EMWIN folder
- **WHEN** an `EMWIN/` folder is a symbolic link to a directory holding files named like expired EMWIN images
- **THEN** none of those files is deleted

### Requirement: The index follows prune without the delete guard
When prune deletes a source file, it SHALL remove that file's index entry and derivatives in the same step, however large a share of the index that is. A scan with no remaining products SHALL be removed, and a derivatives directory left empty by removing derivatives SHALL be removed too. The protection against a missing or empty SatDump mount SHALL keep applying, unchanged, to every source file that disappears for any other reason.

#### Scenario: Prune removes more than the guard fraction
- **WHEN** a prune expires 40% of the indexed products and the bulk-removal safety fraction is 10%
- **THEN** those products no longer appear in the viewer, their derivatives are deleted, and no delete-guard warning is logged

#### Scenario: No empty cache directories left behind
- **WHEN** a prune removes every product of a scan
- **THEN** the directory that held that scan's derivatives no longer exists

#### Scenario: Small EMWIN folder
- **WHEN** a prune expires half of the indexed images of `EMWIN/Meteosat/`
- **THEN** those images are removed from the index and their derivatives are deleted

#### Scenario: Empty mount after prune is enabled
- **WHEN** retention is enabled and the SatDump directory is replaced by an empty directory
- **THEN** nothing is pruned, no index entries are removed, and the delete-guard warning is logged as before

#### Scenario: Row left behind by an interrupted prune
- **WHEN** an earlier prune deleted an expired EMWIN image but stopped before removing its index entry, in a folder small enough that the delete guard holds that one entry
- **THEN** the next prune removes the entry and its derivatives

#### Scenario: Pruned product is being processed
- **WHEN** a product is pruned while a worker is generating its derivatives
- **THEN** the worker's output is discarded and the product does not reappear
