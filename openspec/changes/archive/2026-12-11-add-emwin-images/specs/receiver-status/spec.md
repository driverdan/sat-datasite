# Spec Delta

## MODIFIED Requirements

### Requirement: Status JSON API
The system SHALL provide a JSON endpoint with the latest decoder status (or its unavailability) and the last-received time and stale flag for each satellite/sector. When EMWIN images are indexed, it SHALL also include the EMWIN last-received time, age, stale flag and threshold. It SHALL NOT expose the SatDump endpoint address to clients.

#### Scenario: Status via API
- **WHEN** a client requests the status endpoint
- **THEN** it receives JSON with lock state, SNR, BER, availability and per-sector last-received times and stale flags, and no internal host or port

#### Scenario: EMWIN status via API
- **WHEN** EMWIN images are indexed and a client requests the status endpoint
- **THEN** the JSON includes an EMWIN object with its last-received time, age in seconds, stale flag and threshold in minutes, separate from the satellite/sector feeds

## ADDED Requirements

### Requirement: EMWIN data freshness
The status panel SHALL show one EMWIN entry with the newest modification time of any indexed `EMWIN/` image file. It SHALL flag that entry as stale when that time is older than the EMWIN threshold. LRIT charts SHALL NOT count toward it.

#### Scenario: EMWIN stops arriving
- **WHEN** imagery keeps arriving but no `EMWIN/` image has been received for longer than the EMWIN threshold
- **THEN** the EMWIN entry is marked stale and the GOES entries are not

#### Scenario: No EMWIN data
- **WHEN** no EMWIN image has been indexed
- **THEN** the status panel shows no EMWIN entry
