# retention Specification

## Purpose

Keeps the SatDump output directory from growing without bound by deleting output older than a configured period, together with the index entries and derivatives that depend on it.

## Requirements

### Requirement: Retention is opt-in
The system SHALL delete nothing from the SatDump directory unless a retention period is configured. When a period of N days is configured, the ingest worker SHALL prune expired output as described in this capability. The web server SHALL never create, modify or delete anything in the SatDump directory.

#### Scenario: No period configured
- **WHEN** the retention period is not set and the SatDump directory holds scans that are a year old
- **THEN** no file or directory in the SatDump directory is deleted

#### Scenario: Period configured
- **WHEN** the retention period is 30 days and a prune runs
- **THEN** output older than 30 days is deleted and newer output is kept

### Requirement: Age comes from names
The age of a scan directory or file SHALL be taken from the time in its name, never from its modification time: the start time of a scan directory, the KWIN timestamp of an EMWIN image or text bulletin, and the leading timestamp of an LRIT chart. It is expired when that time is more than the retention period before the reference time. Empty directories without a time in their name are covered by their own requirement.

#### Scenario: Late file in an old scan
- **WHEN** a scan directory started 31 days before the reference time, one of its files was written yesterday, and the period is 30 days
- **THEN** the whole scan directory is expired

#### Scenario: EMWIN image time
- **WHEN** an EMWIN image has a KWIN timestamp 31 days before the reference time and a WMO day-hour-minute field that suggests a later time
- **THEN** it is expired, because only the KWIN timestamp counts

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

### Requirement: What prune deletes
Prune SHALL delete expired scan directories under `IMAGES/<satellite>/<sector>/` and `L2/<satellite>/<sector>/` whole, with every file in them, including scan directories that are already empty. It SHALL delete expired EMWIN image files, LRIT chart files and `EMWIN/Text/` bulletin files one by one. Apart from stale empty directories, it SHALL NOT delete anything else: nothing under `DCS/` or `Admin Messages/`, and no file or non-empty directory whose name does not parse to a time.

#### Scenario: Scan directory with unindexed files
- **WHEN** an expired scan directory holds band files, `product.cbor` and a `_1.png` duplicate
- **THEN** the directory and all of its files are deleted

#### Scenario: Empty scan directory
- **WHEN** a scan directory with an expired start time holds no files
- **THEN** it is deleted

#### Scenario: Last scan of a sector
- **WHEN** every scan directory of `IMAGES/GOES-19/Mesoscale 2/` is expired
- **THEN** the scan directories are deleted in that prune, and the now-empty `Mesoscale 2/` directory remains for the time being

#### Scenario: Text bulletins
- **WHEN** `EMWIN/Text/` holds bulletins older and newer than the period
- **THEN** only the older ones are deleted

#### Scenario: Unrecognized entries
- **WHEN** a sector directory holds a non-empty directory whose name is not a scan start time, and `IMAGES/` holds a loose file that is not an LRIT chart
- **THEN** neither is deleted, whatever its modification time

#### Scenario: DCS and admin messages
- **WHEN** `DCS/` and `Admin Messages/` hold files older than the period
- **THEN** they are not deleted

### Requirement: Stale empty directories are removed
Prune SHALL remove a directory below `IMAGES/`, `L2/` or `EMWIN/` whose name carries no time when it is empty, its modification time is more than the retention period before the reference time, and no index entry refers to it. This covers satellite, sector and EMWIN folders and unrecognized directories such as `IMAGES/Unknown/`. `IMAGES/`, `L2/` and `EMWIN/` themselves SHALL never be removed. A directory that gains an entry before it is removed SHALL be left in place.

#### Scenario: Sector that stopped receiving
- **WHEN** `IMAGES/GOES-18/Full Disk/` has been empty and unchanged for longer than the retention period
- **THEN** it is removed

#### Scenario: Satellite directory emptied by that removal
- **WHEN** removing a sector directory leaves `IMAGES/GOES-18/` empty
- **THEN** `GOES-18/` stays until it too has been unchanged for longer than the retention period, and is then removed

#### Scenario: Recently emptied sector
- **WHEN** a sector directory became empty in today's prune
- **THEN** it is kept, because its modification time is recent

#### Scenario: Empty unrecognized directory
- **WHEN** `IMAGES/Unknown/` is empty and has been unchanged for longer than the retention period
- **THEN** it is removed

#### Scenario: Empty directory with index entries
- **WHEN** a sector directory is empty and old, but products of that sector are still in the index because the delete guard held their removal
- **THEN** the directory is kept

#### Scenario: Root directories
- **WHEN** `L2/` is empty and has been unchanged for longer than the retention period
- **THEN** it is not removed

### Requirement: Deletion stays inside the SatDump directory
Prune SHALL never delete a file or directory outside the SatDump directory. It SHALL NOT follow symbolic links at any level: it does not look inside a root, satellite, sector, EMWIN or scan directory that is a link, and a link inside an expired scan directory, or an expired file that is a link, is removed as a link.

#### Scenario: Link that points outside the SatDump directory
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

#### Scenario: No empty derivatives directories left behind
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

### Requirement: Daily schedule
With retention enabled, a prune SHALL start on the first ingest pass at least 24 hours after the previous prune completed, or on the first pass when none has completed. A prune completes when every expired entry has been deleted or has failed to delete. The time of the last completed prune SHALL survive restarts. `ingest --once` SHALL run a due prune to completion before it exits.

#### Scenario: First start with retention enabled
- **WHEN** ingest starts with a retention period configured and no prune has ever completed
- **THEN** a prune runs on the first pass

#### Scenario: Restart within the day
- **WHEN** ingest restarts two hours after a completed prune
- **THEN** no prune runs until 24 hours after that prune completed

#### Scenario: Interrupted prune
- **WHEN** ingest is stopped while a prune is under way
- **THEN** the prune counts as not completed and resumes on the first pass after restart

### Requirement: A backlog is pruned in steps
A single ingest pass SHALL delete only a bounded number of scan directories and a bounded number of files. When more is expired, the rest SHALL be deleted on the following passes, without waiting a day, and new files SHALL keep being indexed and processed in between.

#### Scenario: Retention enabled on a long archive
- **WHEN** retention is set to 30 days on an archive that holds 120 days of output
- **THEN** the expired output is deleted over several consecutive passes, and scans received meanwhile become viewable as usual

### Requirement: Entries that cannot be deleted
When an expired file or directory cannot be deleted, the system SHALL log a warning naming it, keep the index entries of the source files that still exist, and continue with the remaining entries. The prune SHALL still complete, and the entry SHALL be tried again at the next daily prune, not before.

#### Scenario: One undeletable scan directory
- **WHEN** one expired scan directory cannot be deleted because of its permissions and the others can
- **THEN** the others are deleted, that scan's products stay in the index and viewable, and a warning names the directory

#### Scenario: Unreadable scan directory
- **WHEN** an expired scan directory cannot be read at all, so that it is unknown whether its files exist
- **THEN** all of its products stay in the index

#### Scenario: Failure does not keep prune running
- **WHEN** an expired scan directory cannot be deleted and everything else expired has been deleted
- **THEN** the prune counts as completed, later passes that day do not retry it, and `ingest --once` exits

#### Scenario: More failures than one pass may delete
- **WHEN** the number of undeletable expired files exceeds the per-pass limit
- **THEN** the prune still completes after trying each of them once

### Requirement: Prune is logged
Every pass in which prune deletes something SHALL log a summary with the cutoff time and the number of scan directories, files, empty directories, index entries and derivatives removed, and the number of failures. A due prune that finds nothing expired SHALL still log that it ran.

#### Scenario: Daily prune over two passes
- **WHEN** a daily prune needs two passes
- **THEN** the log shows a summary for each pass with the cutoff time and that pass's counts

#### Scenario: Nothing expired
- **WHEN** a prune is due and nothing is older than the period
- **THEN** the log shows that the prune ran and deleted nothing
