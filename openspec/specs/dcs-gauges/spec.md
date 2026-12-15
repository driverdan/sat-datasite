# dcs-gauges Specification

## Purpose

Indexes the DCS gauge messages SatDump saves from tracked data collection platforms (river, lake and rain gauges) and shows each station's current value and its daily history over the last 30 days.

## Requirements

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

#### Scenario: SatDump directory untouched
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

#### Scenario: Symlink escaping the SatDump directory
- **WHEN** a name ending in `.dcs.json` is a symlink to a file outside the SatDump directory
- **THEN** the target is not read and nothing from it is shown

#### Scenario: One-shot ingest over a backlog
- **WHEN** `ingest --once` runs over 1,400 settled message files
- **THEN** all 1,400 have been read when it exits

### Requirement: Station of a message
A message's station SHALL be the platform address in its header, eight hexadecimal digits, compared without regard to case. The station's name SHALL be the description in the platform details of its newest message that has one, with runs of spaces collapsed; a station with none SHALL be named by its address.

#### Scenario: Station from the header
- **WHEN** a message has corrected address `244412c2`, carrier start `2026-12-11 10:09:30.277` and description `TENNESSEE RIVER AT CHATTANOOGA`
- **THEN** it is a message of station `244412c2`, named "TENNESSEE RIVER AT CHATTANOOGA", sent at `2026-12-11T10:09:30Z`

#### Scenario: Repeated spaces in a name
- **WHEN** a station's description is `TENNESSEE RIVER AT  HUNTER MUSEUM AT CHATTANOOGA`
- **THEN** its name is shown with single spaces

### Requirement: Message time
A message's time SHALL be the carrier start time in its header, in UTC. When the header's message end time is more than five minutes after the carrier start, the carrier start is wrong and the time SHALL be the message end time. The time in the file name SHALL NOT be used.

#### Scenario: Carrier start an hour early
- **WHEN** a message's carrier start is `2026-11-24 14:31:03.284` and its message end is `2026-11-24 15:31:06.770`
- **THEN** the message's time is `2026-11-24T15:31:06Z`, and a first group starting `:PC 1 #15` has its newest reading at 15:30 UTC

#### Scenario: Normal message length
- **WHEN** a message's carrier start is `2026-12-11 10:09:30.277` and its message end is `2026-12-11 10:09:33.962`
- **THEN** the message's time is `2026-12-11T10:09:30Z`

### Requirement: Readings come from the message text
Readings SHALL be taken from the message's text, not from the values SatDump decoded from it. Only the first group of the text SHALL be read, in the form `:<code> <age> #<interval> <value> …`: a two-letter code, the age of the newest value in minutes, the spacing of the values in minutes, and one or more decimal numbers, newest first, up to the next `:`. Later groups SHALL be ignored.

#### Scenario: Water level message
- **WHEN** a message's text is `:HG 9 #15 13.55 13.53 13.51 13.50 13.49 13.48 13.46 13.45 :VB 9 #15 13.06 :AC 9 #15 1.21 :BL 12.83 N35o3'22.78"W85o18'24.60" :PWR 7.8/0.0`
- **THEN** it gives eight `HG` readings, 13.55 the newest and 13.45 the oldest, and nothing for `VB`, `AC`, `BL` or `PWR`

#### Scenario: Decoded values disagree with the text
- **WHEN** a message's decoded values list the station's coordinates under "Voltage - battery" and label the first series differently from the text
- **THEN** the readings and their code are those of the text

#### Scenario: Text in another form
- **WHEN** a message's text does not start with a group in that form, or a value in the first group is not a number
- **THEN** the message gives no readings

### Requirement: Reading times
The newest reading of a message SHALL be timed at the message's time with its seconds dropped, minus the age the group states. Each following value SHALL be one interval earlier than the one before it.

#### Scenario: Age and interval
- **WHEN** a message sent at `2026-12-11T10:09:30Z` starts `:HG 9 #15 13.55 13.53 13.51`
- **THEN** the readings are 13.55 at 10:00, 13.53 at 09:45 and 13.51 at 09:30 UTC on 2026-12-11

### Requirement: Messages that give no readings
A message SHALL give no readings when it is a missed-message notice, when the file, the file header or the message failed its CRC, or when the message's header reports parity errors or a missing end of transmission. Such a message SHALL still count as a message of its station.

#### Scenario: Missed message
- **WHEN** a file holds a "Missed Message" block for station `244ea01e`
- **THEN** no reading comes from it and no error is logged for it

#### Scenario: Parity errors
- **WHEN** a message's header reports parity errors and its text holds readable numbers
- **THEN** none of those numbers is shown

#### Scenario: Message cut off
- **WHEN** a message's header reports no end of transmission and its text ends `13.46 13.4`
- **THEN** no reading comes from it, and readings of those times from earlier messages are kept

### Requirement: Overlapping messages
Readings of the same station at the same time from several messages SHALL count as one reading. When they differ, the value from the message sent last SHALL be used. A reading that a missed message would have carried SHALL be taken from any other message that carries it.

#### Scenario: Consecutive messages overlap
- **WHEN** the 09:09 and 10:09 messages of a station both carry its readings from 08:15 to 09:00
- **THEN** the station has one reading at each of those times

#### Scenario: One message missed
- **WHEN** the 10:09 message of a station was not received and the 09:09 and 11:09 messages were
- **THEN** the station has a reading every 15 minutes from 07:15 to 11:00

### Requirement: Measures
A station's series SHALL be the code of its newest message that gives readings; readings with another code SHALL NOT be used. The code SHALL decide the unit and the kind: `HG` and `HK` are levels in feet, `PC` is a counter in inches, and any other code is a level with no unit.

#### Scenario: Rain gauge
- **WHEN** a station's messages start `:PC 1 #15 10.82 10.82`
- **THEN** it is shown in inches, as a counter

#### Scenario: Unknown code
- **WHEN** a station's messages start `:TW 5 #60 11.2 11.3`
- **THEN** it is shown as a level with no unit

### Requirement: Measure names
The name of what a station measures SHALL be the name of the first sensor in the platform details of its newest message that gives readings, without the units in brackets at its end. When the platform details name no sensor, the name SHALL be "River stage" for `HG`, "Lake level" for `HK`, "Precipitation" for `PC`, and the code itself for any other code.

#### Scenario: Name from the platform details
- **WHEN** a station's messages start `:HK 3 #15` and its platform details list the first sensor as `Height, river stage (FT, M)`
- **THEN** the measure is shown as "Height, river stage"

#### Scenario: No sensor listed
- **WHEN** a station's messages start `:PC 1 #15` and its platform details list no sensor
- **THEN** the measure is shown as "Precipitation"

#### Scenario: Unknown code and no sensor listed
- **WHEN** a station's messages start `:TW 5 #60` and its platform details list no sensor
- **THEN** the measure is shown as "TW"

### Requirement: Thirty-day window
The gauge page and JSON endpoint SHALL cover 30 UTC days: the current day and the 29 before it. They SHALL list every station with a message in that window, ordered by name and then address. A message timed after the request SHALL NOT be used. A station whose messages in the window give no readings SHALL be listed with a note saying so, and with no current value and no chart.

#### Scenario: Window bounds
- **WHEN** the page is requested at 2026-12-11T12:00Z
- **THEN** it covers 2026-11-12 to 2026-12-11

#### Scenario: Message from the future
- **WHEN** the only messages of a station are timed a day after the request
- **THEN** the station is not listed, and no reading is shown with a negative age

#### Scenario: Station no longer received
- **WHEN** a station's newest message is 31 days old
- **THEN** the station is not listed

#### Scenario: Station with unreadable messages
- **WHEN** every message of a station in the window has text in another form
- **THEN** the station is listed by name with a note that its messages hold no readings the site can show

### Requirement: Current value of a level
For a level, the current value SHALL be the station's latest reading in the window, shown with its unit, the time of the reading and its age.

#### Scenario: Latest level
- **WHEN** a river gauge's latest reading is 13.55 at 2026-12-11T10:00Z and the page is requested at 12:00Z
- **THEN** its current value is 13.55 ft, with that time and an age of 2 hours

### Requirement: Current value of a counter
For a counter, the current value SHALL be the increase over the 24 hours before the latest reading: the latest reading minus the reading 24 hours earlier. The counter's own value SHALL NOT be shown as the current value. When any reading from the earlier one to the latest is lower than the reading before it, the increase SHALL be shown as not available.

#### Scenario: Reading 24 hours earlier exists
- **WHEN** a rain gauge reads 10.82 at 2026-12-11T10:30Z and 10.73 at 2026-12-10T10:30Z
- **THEN** its current value is 0.09 in over 24 hours, and 10.82 is not shown as the current value

#### Scenario: Counter reset
- **WHEN** the counter reads 10.82, then 0.00, then 0.05 within the 24 hours
- **THEN** the increase is shown as not available

#### Scenario: Reset hidden by later rain
- **WHEN** the counter reads 10.00 24 hours before the latest reading, then 0.00, and 12.00 at the latest reading
- **THEN** the increase is shown as not available, not as 2.00 in

### Requirement: Counter with no reading 24 hours earlier
When a counter has no reading 24 hours before its latest one, the nearest earlier reading SHALL be used if it is at most 36 hours before the latest, and the real span SHALL be stated with the increase. When there is none within 36 hours, the increase SHALL be shown as not available, with the time of the latest reading.

#### Scenario: Gap 24 hours earlier
- **WHEN** the latest reading is at 10:30Z and the nearest reading at or before 10:30Z the day before is from 07:30Z that day
- **THEN** the increase since that reading is shown as an increase over 27 hours

#### Scenario: No reading within 36 hours
- **WHEN** the nearest reading before the 24-hour mark is 40 hours before the latest reading
- **THEN** the increase is shown as not available, with the time of the latest reading

### Requirement: Daily values of a level
For a level, a day's value SHALL be the last reading timed within that UTC day. A day with no reading SHALL have no value. The current day's value SHALL be the latest reading so far.

#### Scenario: Last reading of the day
- **WHEN** a station's readings on 2026-12-07 run from 00:00 to 18:45 UTC, with 6.24 at 09:15 and 3.67 at 18:45
- **THEN** the value for 2026-12-07 is 3.67

#### Scenario: Reading carried by the next day's message
- **WHEN** a message sent at 00:09 UTC on 2026-12-08 carries a reading timed 23:45 on 2026-12-07
- **THEN** that reading counts for 2026-12-07

#### Scenario: Day with no reading
- **WHEN** no reading of a station is timed on 2026-11-30
- **THEN** 2026-11-30 has no value for that station

### Requirement: Daily values of a counter
For a counter, a day's value SHALL be its last reading minus the last reading of the nearest earlier day that has one, wherever that day is. The value SHALL carry the times of both readings. When the earlier day is not the day before, the value SHALL be marked as covering every day in between as well. A day SHALL have no value when it has no reading, when no earlier reading exists, or when any reading from the earlier one to the day's last is lower than the reading before it.

#### Scenario: Consecutive days
- **WHEN** a rain gauge's last reading is 9.94 on 2026-12-05 and 10.56 on 2026-12-06
- **THEN** the value for 2026-12-06 is 0.62 in, covering one day

#### Scenario: Rain during a gap
- **WHEN** the last reading on 2026-12-05 is 9.94 at 18:00, no message arrives until 08:00 on 2026-12-06, and the last reading that day is 10.56
- **THEN** the value for 2026-12-06 is 0.62 in

#### Scenario: Days that end early
- **WHEN** the last reading on 2026-12-06 is at 16:30 and the last reading on 2026-12-07 is at 17:30
- **THEN** the value for 2026-12-07 covers one day and carries both times, 2026-12-06 16:30 and 2026-12-07 17:30

#### Scenario: Reset hidden by later rain
- **WHEN** the last reading on 2026-12-08 is 10.00, the counter reads 0.00 during 2026-12-09, and the last reading that day is 12.00
- **THEN** 2026-12-09 has no value

#### Scenario: Day with no reading
- **WHEN** the last reading is 8.10 on 2026-11-29 and 8.45 on 2026-12-01, and 2026-11-30 has no reading
- **THEN** 2026-11-30 has no value, and 2026-12-01 has 0.35 in marked as covering two days

#### Scenario: Earlier reading is before the window
- **WHEN** the first day of the window with a reading is 2026-11-14 and the station's last reading before it is from 2026-11-10
- **THEN** the value for 2026-11-14 is the increase since that reading, marked as covering four days

#### Scenario: Counter reset
- **WHEN** the counter goes from 10.82 to 0.00 during 2026-12-09 and reads 0.05 at the end of that day
- **THEN** 2026-12-09 has no value, and 2026-12-10 has the increase from 0.05

### Requirement: Gauge page
The system SHALL serve a page at `/dcs/`. Its first part SHALL show the current value of every listed station, with the station's name and what is measured. Below that it SHALL show one chart per station. When no station is listed, the page SHALL say that no gauge data has been received. Station names SHALL be shown as text, never as markup.

#### Scenario: Current values first
- **WHEN** a visitor opens `/dcs/` with five stations listed
- **THEN** the five current values come before the first chart

#### Scenario: No stations
- **WHEN** no station has a message in the window
- **THEN** the page says that no gauge data has been received and shows no chart

#### Scenario: Markup in a station name
- **WHEN** a station's description is `<b>X</b>`
- **THEN** the page shows those characters as text

### Requirement: Daily charts
Each chart SHALL cover the 30 days of the window, with dates on its horizontal axis marked as UTC, and SHALL show at most one value per day. Each point and bar SHALL state its date, value, unit and reading time.

#### Scenario: One point per day
- **WHEN** a river gauge has 96 readings on each of the last 30 days
- **THEN** its chart shows 30 points, each the day's last reading

#### Scenario: Short history
- **WHEN** a station's first message is 20 days old
- **THEN** its chart still covers 30 days, and the first 10 are empty

#### Scenario: Text of a point
- **WHEN** a river gauge's value for 2026-12-07 is 3.67, read at 18:45 UTC
- **THEN** the point for that day states 2026-12-07, 3.67 ft and 18:45 UTC

### Requirement: Level charts
A level SHALL be drawn as daily points joined by a line. The line SHALL NOT be drawn across a day with no value. The vertical scale SHALL be fitted to the values shown, not started at zero.

#### Scenario: Missing day
- **WHEN** a river gauge has no value on 2026-11-30 and has values on the days around it
- **THEN** the line ends at 2026-11-29 and starts again at 2026-12-01

#### Scenario: Scale
- **WHEN** a river gauge's daily values lie between 13.10 and 13.60
- **THEN** the vertical scale spans about that range and does not start at zero

#### Scenario: Same value every day
- **WHEN** a gauge's daily values are all 3.90
- **THEN** the chart is drawn, with the points on one level

### Requirement: Counter charts
A counter SHALL be drawn as one bar per daily value, from zero. Each bar's text SHALL state the times of both readings its value lies between. A value covering several days SHALL be drawn as one bar spanning those days, looking different from a one-day bar, and its text SHALL state the number of days.

#### Scenario: Multi-day bar
- **WHEN** a rain gauge's value for 2026-12-01 covers two days
- **THEN** its bar spans 2026-11-30 and 2026-12-01 and is drawn differently from the one-day bars

#### Scenario: Value covering days before the window
- **WHEN** a value covers days before the first day of the window
- **THEN** its bar starts at the left edge of the chart, and its text states the full number of days

#### Scenario: Text of a bar
- **WHEN** a rain gauge's value for 2026-12-07 is 1.22 in, between readings at 16:30 UTC on 2026-12-06 and 17:30 UTC on 2026-12-07
- **THEN** the bar states 1.22 in and both of those times

#### Scenario: No rain
- **WHEN** every daily value of a rain gauge is 0.00
- **THEN** the chart is drawn with its axes and no visible bars

### Requirement: Gauge JSON API
The system SHALL provide `/api/dcs/stations`, which returns the window's first and last date and, for each listed station: its address, name, latitude and longitude, code, measure name, unit, whether it is a level or a counter, its current value with the time of the reading (and for a counter the span in hours, with a null value when not available), and its daily values, each with its date, value, reading time and the number of days it covers, and for a counter the time of the earlier reading.

#### Scenario: Station list
- **WHEN** a client requests `/api/dcs/stations` with five stations listed
- **THEN** it receives JSON with five stations and the window's dates, not an imagery product list

#### Scenario: Page and API agree
- **WHEN** the page and the API are requested at the same time
- **THEN** each station's current value and daily values are the same in both

#### Scenario: No stations
- **WHEN** no station has a message in the window
- **THEN** the response is 200 with an empty station list

### Requirement: Messages read by an earlier version are read again
When an upgrade changes what is recorded from a message, every message read before it SHALL be read again, once, without any action by the operator. The messages already read SHALL stay in use until their turn comes. New messages SHALL be read first.

#### Scenario: Upgrade that changes the reading rules
- **WHEN** ingest starts after such an upgrade, with 1,400 messages read by the earlier version
- **THEN** all 1,400 are read again over the following passes, and the gauge page shows values throughout

#### Scenario: New message during the catch-up
- **WHEN** a new message file settles while older ones wait to be read again
- **THEN** the new one is read in the next pass, before the older ones

#### Scenario: Nothing to do
- **WHEN** every message was read by the current version
- **THEN** no file is opened again

### Requirement: Message removal and delete guard
When an indexed message's file disappears, the system SHALL remove the message from the index. `DCS/` is one guard unit, separate from imagery and from every EMWIN folder: its messages SHALL be kept, with a warning, when it could not be listed in the pass or when the removals would exceed the configured fraction of its indexed messages.

#### Scenario: One file deleted
- **WHEN** one indexed message file is deleted from `DCS/`
- **THEN** its readings are no longer used after the next pass, unless another message carries them

#### Scenario: DCS folder unreadable
- **WHEN** `DCS/` cannot be listed in a pass, or no longer exists, while messages are indexed
- **THEN** no message is removed and a warning names `DCS`

#### Scenario: Bulk disappearance
- **WHEN** more than the configured fraction of indexed messages disappear in one pass
- **THEN** none is removed and a warning is logged

### Requirement: Navigation to gauges
Every page SHALL link to the gauge page, next to the links to the GOES imagery overview, the EMWIN image catalog and the text catalog.

#### Scenario: Navigate to gauges
- **WHEN** a visitor is on any imagery, EMWIN or text page
- **THEN** a header link leads to `/dcs/`
