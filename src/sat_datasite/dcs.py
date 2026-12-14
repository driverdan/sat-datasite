"""DCS gauge messages: reading SatDump's JSON, and the arithmetic behind the gauge page.

Pure functions: no database, no web, no file access (change add-dcs-gauges).

- ``parse_message`` turns one ``DCS/*.dcs.json`` file into a ``Message``. Readings come from
  the message text (``data_ascii``), never from SatDump's ``data_values``, which put the
  station coordinates under "Voltage - battery" for every station that sends them.
- ``merge``, ``daily_levels``, ``daily_increases`` and ``increase_24h`` work on a series, a
  map from reading time to value.
- ``summarize`` builds what the page and the JSON endpoint show, from index rows.
"""

from __future__ import annotations

import json
import re
from bisect import bisect_right
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta

from .naming import DCS_COUNTER, dcs_measure, format_iso, parse_iso

KIND_DATA = "data"
KIND_MISSED = "missed"
KIND_OTHER = "other"

# The page covers this many UTC days: the current one and the ones before it.
WINDOW_DAYS = 30
# A counter's current value is its increase over this many hours before the latest reading...
CHANGE_HOURS = 24
# ...or, with no reading that long ago, since the nearest earlier one within this many hours.
CHANGE_MAX_HOURS = 36
# A transmit window is 10 s. A message end further than this after the carrier start means
# the carrier start is wrong: six messages of 2026-11-24 have it exactly an hour early,
# while their file name and file date agree with the message end.
DCS_MAX_MESSAGE_SECONDS = 300

BLOCK_MESSAGE = "DCS Message"
BLOCK_MISSED = "Missed Message"

_ADDRESS_RE = re.compile(r"[0-9A-Fa-f]{8}")
# The first group: ``:<code> <age> #<interval> <value>...``, values newest first, ending at
# the next group or the end of the text. Strict on purpose: a value that is not a number
# fails the whole message, since a wrong number would be shown as the current river level.
# A message cut off inside a number still fits; the ``no_eot`` flag is what stops that one.
_GROUP_RE = re.compile(
    r":([A-Z]{2}) (\d{1,5}) #(\d{1,5})((?: -?\d{1,9}(?:\.\d{1,9})?)+)(?: :|\s*\Z)"
)
_UNITS_RE = re.compile(r"\s*\([^()]*\)\s*$")
_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f-\x9f\u200e\u200f\u202a-\u202e\u2066-\u2069]")
_NAME_MAX = 200
_MIN_YEAR, _MAX_YEAR = 1990, 2200
_MAX_VALUES = 1000
# Differences of two-decimal readings, without the float noise (10.56 - 9.94).
_DECIMALS = 4


@dataclass(frozen=True)
class Message:
    """What ingest records from one message file."""

    kind: str
    address: str
    time: str  # ISO UTC: the message time, or a missed message's window end
    station_name: str | None = None
    measure_name: str | None = None
    lat: float | None = None
    lon: float | None = None
    code: str | None = None
    newest_time: str | None = None  # ISO UTC, time of the first value
    interval_minutes: int | None = None
    readings: tuple[float, ...] | None = None  # newest first
    blocks: int = 1  # blocks in the file; only the first is read


def _text(value, limit: int = _NAME_MAX) -> str | None:
    """A broadcast string as one line of plain text, or None when there is nothing in it."""
    if not isinstance(value, str):
        return None
    text = " ".join(_CONTROL_RE.sub(" ", value).split())[:limit].strip()
    return text or None


def _coordinate(value, limit: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    # Compared before it is converted: JSON allows an integer too large for a float, and
    # NaN fails both comparisons.
    return float(value) if -limit <= value <= limit else None


def _time(value) -> datetime | None:
    """``2026-12-14 18:18:00.288`` as a UTC time, to the second."""
    if not isinstance(value, str):
        return None
    try:
        when = datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=UTC)
    except ValueError:
        return None
    # A year outside this range is not a message time. It would also break the date
    # arithmetic (year 1 minus an age) and the ISO form, which needs four digits.
    return when if _MIN_YEAR <= when.year <= _MAX_YEAR else None


def _measure_name(dcp: Mapping) -> str | None:
    sensors = dcp.get("pe_info")
    if not isinstance(sensors, list) or not sensors or not isinstance(sensors[0], dict):
        return None
    # Shortened before the pattern runs: on a megabyte of spaces it would take minutes.
    name = _text(sensors[0].get("name"))
    return _text(_UNITS_RE.sub("", name)) if name else None


def parse_message(raw: bytes) -> Message:
    """One message file's content. Raises ValueError when it names no station or time.

    Only the first block is read (no file seen has more). A block that is neither a usable
    data message nor a missed-message notice is ``other``: it counts for its station and
    gives no readings.
    """
    doc = json.loads(raw)
    blocks = doc.get("blocks") if isinstance(doc, dict) else None
    if not isinstance(blocks, list) or not blocks or not isinstance(blocks[0], dict):
        raise ValueError("no message block")
    block = blocks[0]
    header = block.get("header")
    if not isinstance(header, dict):
        raise ValueError("no message header")
    missed = block.get("type") == BLOCK_MISSED

    address = header.get("platform_address" if missed else "corrected_address")
    if not isinstance(address, str) or not _ADDRESS_RE.fullmatch(address):
        raise ValueError("no platform address")
    if missed:
        when = _time(header.get("window_end"))
    else:
        when = _time(header.get("carrier_start"))
        end = _time(header.get("message_end"))
        if when and end and (end - when).total_seconds() > DCS_MAX_MESSAGE_SECONDS:
            when = end
    if when is None:
        raise ValueError("no message time")

    dcp = block.get("dcp") if isinstance(block.get("dcp"), dict) else {}
    common = dict(
        address=address.lower(),
        time=format_iso(when),
        station_name=_text(dcp.get("description")),
        measure_name=_measure_name(dcp),
        lat=_coordinate(dcp.get("lat"), 90),
        lon=_coordinate(dcp.get("lon"), 180),
        blocks=len(blocks),
    )
    if missed:
        return Message(kind=KIND_MISSED, **common)

    text = block.get("data_ascii")
    usable = (
        block.get("type") == BLOCK_MESSAGE
        and doc.get("header_crc_pass") is True
        and doc.get("file_crc_pass") is True
        and header.get("crc_pass") is True
        and header.get("parity_errors") is not True
        and header.get("no_eot") is not True
        and isinstance(text, str)
    )
    group = _GROUP_RE.match(text) if usable else None
    if group is None:
        return Message(kind=KIND_OTHER, **common)
    code, age, interval = group.group(1), int(group.group(2)), int(group.group(3))
    values = tuple(float(v) for v in group.group(4).split())
    if interval < 1 or len(values) > _MAX_VALUES:
        return Message(kind=KIND_OTHER, **common)
    newest = when.replace(second=0) - timedelta(minutes=age)
    return Message(
        kind=KIND_DATA,
        code=code,
        newest_time=format_iso(newest),
        interval_minutes=interval,
        readings=values,
        **common,
    )


# ---------------------------------------------------------------- series arithmetic


@dataclass(frozen=True)
class Group:
    """The readings of one message, ready to merge."""

    sent: datetime
    code: str
    newest: datetime
    interval_minutes: int
    values: Sequence[float]  # newest first


@dataclass(frozen=True)
class DailyValue:
    day: date
    value: float
    time: datetime  # the reading the value is taken from (a counter's later reading)
    days: int = 1  # how many days the value covers
    from_time: datetime | None = None  # a counter's earlier reading


@dataclass(frozen=True)
class Change:
    """A counter's increase up to its latest reading; ``value`` is None when not available."""

    value: float | None
    time: datetime
    hours: float | None = None
    from_time: datetime | None = None


Series = dict[datetime, float]


def merge(groups: Iterable[Group], code: str) -> Series:
    """One reading per time from overlapping messages; the message sent last wins."""
    series: Series = {}
    for g in sorted((g for g in groups if g.code == code), key=lambda g: g.sent):
        step = timedelta(minutes=g.interval_minutes)
        for i, value in enumerate(g.values):
            series[g.newest - step * i] = value
    return series


def window_days(now: datetime, days: int = WINDOW_DAYS) -> list[date]:
    """The UTC days the page covers, oldest first, ending with the current one."""
    today = now.astimezone(UTC).date()
    return [today - timedelta(days=n) for n in range(days - 1, -1, -1)]


def _last_of_day(series: Series) -> dict[date, datetime]:
    last: dict[date, datetime] = {}
    for t in series:
        d = t.date()
        if d not in last or t > last[d]:
            last[d] = t
    return last


def daily_levels(series: Series, days: Sequence[date]) -> list[DailyValue]:
    """Each day's last reading; a day with no reading has no entry."""
    last = _last_of_day(series)
    return [DailyValue(d, series[last[d]], last[d]) for d in days if d in last]


def _decreases(times: Sequence[datetime], series: Series) -> list[int]:
    """Running count of readings lower than the one before them, per index of ``times``."""
    counts = [0] * len(times)
    for i in range(1, len(times)):
        counts[i] = counts[i - 1] + (series[times[i]] < series[times[i - 1]])
    return counts


def daily_increases(series: Series, days: Sequence[date]) -> list[DailyValue]:
    """Each day's last reading minus the last reading of the nearest earlier day that has one.

    That day may be before ``days``: ``series`` should hold the station's last reading from
    before the window. A day has no entry when it has no reading, when nothing earlier is
    known, or when the counter went down anywhere between the two readings (a reset: a drop
    followed by rain would otherwise give a plausible wrong number).
    """
    times = sorted(series)
    index = {t: i for i, t in enumerate(times)}
    drops = _decreases(times, series)
    last = _last_of_day(series)
    known = sorted(last)
    out = []
    for d in days:
        if d not in last:
            continue
        at = known.index(d)
        if at == 0:
            continue
        earlier = known[at - 1]
        start, end = last[earlier], last[d]
        if drops[index[end]] - drops[index[start]]:
            continue
        out.append(
            DailyValue(
                d,
                round(series[end] - series[start], _DECIMALS),
                end,
                days=(d - earlier).days,
                from_time=start,
            )
        )
    return out


def increase_24h(series: Series) -> Change | None:
    """A counter's increase over the 24 hours before its latest reading; None with no readings.

    With no reading exactly 24 hours earlier, the nearest earlier one counts if it is within
    36 hours of the latest, and ``hours`` says how long the span really is.
    """
    if not series:
        return None
    times = sorted(series)
    latest = times[-1]
    at = bisect_right(times, latest - timedelta(hours=CHANGE_HOURS)) - 1
    if at < 0 or latest - times[at] > timedelta(hours=CHANGE_MAX_HOURS):
        return Change(None, latest)
    drops = _decreases(times, series)
    if drops[-1] - drops[at]:
        return Change(None, latest)
    start = times[at]
    return Change(
        round(series[latest] - series[start], _DECIMALS),
        latest,
        hours=round((latest - start).total_seconds() / 3600, 2),
        from_time=start,
    )


# ---------------------------------------------------------------- the page's stations


def station_codes(rows: Iterable[Mapping]) -> dict[str, str]:
    """Each station's series: the code of its newest message that gives readings."""
    codes: dict[str, str] = {}
    for row in sorted(rows, key=lambda r: r["carrier_time"]):
        if row["kind"] == KIND_DATA:
            codes[row["address"]] = row["code"]
    return codes


def _group(row: Mapping) -> Group:
    return Group(
        sent=parse_iso(row["carrier_time"]),
        code=row["code"],
        newest=parse_iso(row["newest_time"]),
        interval_minutes=row["interval_minutes"],
        values=json.loads(row["readings"]),
    )


def _newest_with(rows: Sequence[Mapping], column: str):
    """``column`` of the newest row that has it; ``rows`` are oldest first."""
    for row in reversed(rows):
        if row[column] is not None:
            return row[column]
    return None


def summarize(
    rows: Iterable[Mapping], baselines: Mapping[str, Mapping | None], now: datetime
) -> list[dict]:
    """Every station with a message in the window, as the page and the JSON endpoint show it.

    ``rows`` are the index rows of the window, of any kind. ``baselines`` gives, per address,
    the station's newest data row of its current code from before the window (or None): the
    earlier reading a counter's first daily value needs. ``station_codes`` says which code
    that is. A station whose rows give no readings is listed with
    ``code`` None, no current value and no daily values.
    """
    days = window_days(now)
    by_address: dict[str, list[Mapping]] = {}
    for row in sorted(rows, key=lambda r: r["carrier_time"]):
        by_address.setdefault(row["address"], []).append(row)
    stations = []
    for address, msgs in by_address.items():
        station = {
            "address": address,
            "name": _newest_with(msgs, "station_name") or address,
            "lat": _newest_with(msgs, "lat"),
            "lon": _newest_with(msgs, "lon"),
            "code": None,
            "measure": None,
            "unit": None,
            "kind": None,
            "current": None,
            "days": [],
        }
        stations.append(station)
        data = [m for m in msgs if m["kind"] == KIND_DATA]
        if not data:
            continue
        code = data[-1]["code"]
        fallback, unit, kind = dcs_measure(code)
        station.update(code=code, measure=data[-1]["measure_name"] or fallback, unit=unit)
        station["kind"] = kind
        groups = [_group(m) for m in data]
        baseline = baselines.get(address)
        if kind == DCS_COUNTER and baseline is not None:
            groups.append(_group(baseline))
        series = merge(groups, code)
        if kind == DCS_COUNTER:
            station["current"] = increase_24h(series)
            station["days"] = daily_increases(series, days)
        else:
            latest = max(series)
            station["current"] = Change(series[latest], latest)
            station["days"] = daily_levels(series, days)
    stations.sort(key=lambda s: (s["name"].casefold(), s["address"]))
    return stations
