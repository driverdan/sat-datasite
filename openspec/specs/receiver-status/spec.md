# receiver-status Specification

## Purpose

Shows whether the SatDump receiver is currently decoding and how recently data was received for each satellite and sector, so problems with the station are visible at a glance.

## Requirements

### Requirement: Live decoder status
The system SHALL fetch the SatDump status endpoint at the configured URL and show the deframer and Viterbi lock state, the SNR and peak SNR, the Viterbi BER, and the frequency offset. The status SHALL refresh in the browser without a full page reload at least once every 30 seconds.

#### Scenario: Receiver locked
- **WHEN** the status endpoint reports `deframer_state` `SYNCED` and `viterbi_state` `SYNCED`
- **THEN** the status panel shows the receiver as locked with the current SNR and BER values

#### Scenario: Receiver not locked
- **WHEN** the status endpoint reports a deframer state other than `SYNCED`
- **THEN** the status panel shows the receiver as not locked

### Requirement: Status endpoint unavailable
If the SatDump status endpoint cannot be reached, times out, or returns invalid data, the system SHALL show the receiver status as unavailable. All other pages and images SHALL keep working.

#### Scenario: SatDump stopped
- **WHEN** the status endpoint refuses connections
- **THEN** the status panel shows "unavailable" within the request timeout, and the imagery pages still load

### Requirement: Data freshness
For each satellite and sector, the status panel SHALL show when an image file was last received. That is the newest modification time of any indexed source file for that satellite and sector, regardless of scan start time. A satellite/sector SHALL be flagged as stale when that time is older than a configurable threshold for it.

#### Scenario: Normal HRIT delivery delay
- **WHEN** the newest GOES-19 Full Disk scan started 45 minutes ago, but a file for it was received 5 minutes ago, and the Full Disk threshold is 90 minutes
- **THEN** GOES-19 Full Disk is not flagged stale, and its last-received time is shown as 5 minutes ago

#### Scenario: Stale feed
- **WHEN** no file for GOES-19 Full Disk has been received for longer than its threshold
- **THEN** that entry is marked stale in the status panel

### Requirement: Status JSON API
The system SHALL provide a JSON endpoint with the latest decoder status (or its unavailability) and the last-received time and stale flag for each satellite/sector. When EMWIN images are indexed, it SHALL also include the EMWIN last-received time, age, stale flag and threshold. It SHALL NOT expose the SatDump endpoint address to clients.

#### Scenario: Status via API
- **WHEN** a client requests the status endpoint
- **THEN** it receives JSON with lock state, SNR, BER, availability and per-sector last-received times and stale flags, and no internal host or port

#### Scenario: EMWIN status via API
- **WHEN** EMWIN images are indexed and a client requests the status endpoint
- **THEN** the JSON includes an EMWIN object with its last-received time, age in seconds, stale flag and threshold in minutes, separate from the satellite/sector feeds

### Requirement: EMWIN data freshness
The status panel SHALL show one EMWIN entry with the newest modification time of any indexed `EMWIN/` image file. It SHALL flag that entry as stale when that time is older than the EMWIN threshold. LRIT charts SHALL NOT count toward it.

#### Scenario: EMWIN stops arriving
- **WHEN** imagery keeps arriving but no `EMWIN/` image has been received for longer than the EMWIN threshold
- **THEN** the EMWIN entry is marked stale and the GOES entries are not

#### Scenario: No EMWIN data
- **WHEN** no EMWIN image has been indexed
- **THEN** the status panel shows no EMWIN entry
