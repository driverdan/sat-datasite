"""DCS message parsing and series arithmetic (spec dcs-gauges). No database, no web."""

import json
from datetime import UTC, date, datetime, timedelta

import pytest

from sat_datasite import dcs
from sat_datasite.dcs import Group
from tests.conftest import DCS_RIVER, DCS_RIVER_TEXT, dcs_doc, dcs_missed_doc

SENT = "2026-12-11 10:09:30"


def parse(doc) -> dcs.Message:
    return dcs.parse_message(json.dumps(doc).encode())


def at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


# ---------------------------------------------------------------- station and time


def test_station_from_the_header():
    m = parse(dcs_doc("244412C2", SENT))
    assert m.kind == "data"
    assert m.address == DCS_RIVER  # compared without regard to case
    assert m.station_name == "TENNESSEE RIVER AT CHATTANOOGA"
    assert m.time == "2026-12-11T10:09:30Z"
    assert (m.lat, m.lon) == (35.0561, -85.3067)


def test_repeated_spaces_in_a_name():
    m = parse(dcs_doc(DCS_RIVER, SENT, description="TENNESSEE RIVER AT  HUNTER MUSEUM\tAT X"))
    assert m.station_name == "TENNESSEE RIVER AT HUNTER MUSEUM AT X"


def test_no_description_gives_no_name():
    assert parse(dcs_doc(DCS_RIVER, SENT, description=None)).station_name is None
    assert parse(dcs_doc(DCS_RIVER, SENT, description="  ")).station_name is None


def test_carrier_start_an_hour_early():
    m = parse(
        dcs_doc(
            "244661a6",
            "2026-11-24 14:31:03",
            ":PC 1 #15 6.52 6.52 :BL 12.80",
            end="2026-11-24 15:31:06",
        )
    )
    assert m.time == "2026-11-24T15:31:06Z"
    assert m.newest_time == "2026-11-24T15:30:00Z"


def test_normal_message_length():
    m = parse(dcs_doc(DCS_RIVER, SENT, end="2026-12-11 10:09:33"))
    assert m.time == "2026-12-11T10:09:30Z"


def test_message_with_no_end_time_uses_the_carrier_start():
    doc = dcs_doc(DCS_RIVER, SENT)
    del doc["blocks"][0]["header"]["message_end"]
    assert parse(doc).time == "2026-12-11T10:09:30Z"


def test_file_name_time_is_not_used():
    doc = dcs_doc(DCS_RIVER, SENT)
    doc["name"] = "pH-26001000000-A.dcs"
    assert parse(doc).time == "2026-12-11T10:09:30Z"


# ---------------------------------------------------------------- readings from the text


def test_water_level_message():
    m = parse(dcs_doc(DCS_RIVER, SENT, DCS_RIVER_TEXT))
    assert m.code == "HG"
    assert m.readings == (13.55, 13.53, 13.51, 13.50, 13.49, 13.48, 13.46, 13.45)
    assert m.interval_minutes == 15


def test_decoded_values_are_ignored():
    # dcs_doc's data_values name another series with 99.99 and put coordinates under battery.
    m = parse(dcs_doc(DCS_RIVER, SENT))
    assert 99.99 not in m.readings
    assert m.code == "HG"


def test_reading_times():
    m = parse(dcs_doc(DCS_RIVER, SENT, ":HG 9 #15 13.55 13.53 13.51"))
    assert m.newest_time == "2026-12-11T10:00:00Z"
    series = dcs.merge([group(m)], "HG")
    assert series == {
        at("2026-12-11 10:00"): 13.55,
        at("2026-12-11 09:45"): 13.53,
        at("2026-12-11 09:30"): 13.51,
    }


def test_seconds_are_dropped_not_rounded():
    m = parse(dcs_doc(DCS_RIVER, "2026-12-11 14:43:30", ":HG 13 #15 2.62"))
    assert m.newest_time == "2026-12-11T14:30:00Z"


@pytest.mark.parametrize(
    "text",
    [
        "HG 9 #15 13.55",  # no leading colon
        ":HG 9 15 13.55",  # no interval mark
        ":HG 9 #15",  # no values
        ":HG 9 #15 13.55 M 13.51 :BL 12.8",  # a value that is not a number
        ":HG 9 #15 13.55 13.5x",
        ":HG 9 #0 13.55",  # no interval
        ":hg 9 #15 13.55",
        ":HGX 9 #15 13.55",
        "",
        "\x02\x7f binary",
    ],
)
def test_text_in_another_form_gives_no_readings(text):
    m = parse(dcs_doc(DCS_RIVER, SENT, text))
    assert m.kind == "other"
    assert m.readings is None and m.code is None
    assert m.address == DCS_RIVER  # it still counts as a message of its station


def test_first_group_alone_and_negative_values():
    m = parse(dcs_doc(DCS_RIVER, SENT, ":HG 0 #60 -1.25 0 3"))
    assert m.kind == "data"
    assert m.readings == (-1.25, 0.0, 3.0)
    assert m.interval_minutes == 60


def test_text_that_is_not_a_string():
    doc = dcs_doc(DCS_RIVER, SENT)
    doc["blocks"][0]["data_ascii"] = None
    assert parse(doc).kind == "other"


# ---------------------------------------------------------------- messages with no readings


def test_missed_message():
    m = parse(dcs_missed_doc("244ea01e", "2026-12-08 22:17:50"))
    assert m.kind == "missed"
    assert m.address == "244ea01e"
    assert m.time == "2026-12-08T22:17:50Z"
    assert m.readings is None
    assert m.station_name == "SOUTH CHICKAMAUGA CREEK NEAR CHATTANOOGA"


@pytest.mark.parametrize(
    "kwargs",
    [
        {"parity_errors": True},
        {"no_eot": True},
        {"crc_pass": False},
        {"file_crc": False},
        {"header_crc": False},
    ],
)
def test_failed_checks_give_no_readings(kwargs):
    m = parse(dcs_doc(DCS_RIVER, SENT, **kwargs))
    assert m.kind == "other"
    assert m.readings is None
    assert m.address == DCS_RIVER


def test_message_cut_off():
    m = parse(dcs_doc(DCS_RIVER, SENT, ":HG 9 #15 13.55 13.46 13.4", no_eot=True))
    assert m.kind == "other"


def test_unknown_block_type_is_other():
    doc = dcs_doc(DCS_RIVER, SENT)
    doc["blocks"][0]["type"] = "Something New"
    assert parse(doc).kind == "other"


def test_only_the_first_block_is_read():
    doc = dcs_doc(DCS_RIVER, SENT)
    doc["blocks"].append(dcs_doc("17ef6514", SENT, ":HG 1 #15 2.62")["blocks"][0])
    m = parse(doc)
    assert m.address == DCS_RIVER
    assert m.blocks == 2


@pytest.mark.parametrize(
    "raw",
    [
        json.dumps(dcs_doc(DCS_RIVER, SENT)).encode()[:300],  # half a document
        b"",
        b"[]",
        b'{"blocks": []}',
        b'{"blocks": ["x"]}',
        b'{"blocks": [{"type": "DCS Message"}]}',
        b"\xff\xfe\x00",
    ],
)
def test_unusable_files_raise(raw):
    with pytest.raises(ValueError):
        dcs.parse_message(raw)


def test_no_address_or_time_raises():
    doc = dcs_doc("nothex!!", SENT)
    with pytest.raises(ValueError, match="address"):
        parse(doc)
    doc = dcs_doc(DCS_RIVER, SENT)
    del doc["blocks"][0]["header"]["corrected_address"]
    with pytest.raises(ValueError, match="address"):
        parse(doc)
    doc = dcs_doc(DCS_RIVER, SENT)
    doc["blocks"][0]["header"]["carrier_start"] = "yesterday"
    with pytest.raises(ValueError, match="time"):
        parse(doc)


def test_hostile_numbers_do_not_escape_as_other_exceptions():
    """Broadcast content: a number JSON allows must not raise anything but ValueError."""
    doc = dcs_doc(DCS_RIVER, SENT)
    doc["blocks"][0]["dcp"]["lat"] = 10**400  # too large for a float
    doc["blocks"][0]["dcp"]["lon"] = float("nan")
    m = dcs.parse_message(json.dumps(doc).encode())
    assert m.kind == "data" and (m.lat, m.lon) == (None, None)
    doc["blocks"][0]["dcp"]["lat"] = True
    assert parse(doc).lat is None


@pytest.mark.parametrize(
    "stamp", ["0001-01-01 00:00:30", "0190-01-01 00:00:30", "9999-12-31 23:59:59"]
)
def test_message_time_outside_a_sane_range_raises(stamp):
    # Year 1 minus an age overflows the date; year 190 has no four-digit ISO form.
    doc = dcs_doc(DCS_RIVER, SENT)
    doc["blocks"][0]["header"].update(carrier_start=f"{stamp}.277", message_end=f"{stamp}.962")
    with pytest.raises(ValueError, match="time"):
        parse(doc)


def test_very_long_sensor_name_is_cut_before_the_pattern_runs():
    m = parse(dcs_doc(DCS_RIVER, SENT, sensor=" " * 300_000 + "Stage (FT)" + " " * 300_000 + "x"))
    assert m.measure_name == "Stage (FT) x"


# ---------------------------------------------------------------- measure names


@pytest.mark.parametrize(
    ("sensor", "expected"),
    [
        ("Height, river stage (FT, M)", "Height, river stage"),
        ("Precipitation, accumulator (IN, MM)", "Precipitation, accumulator"),
        ("Height, river stage", "Height, river stage"),
        ("(FT, M)", None),
        (None, None),  # empty pe_info
    ],
)
def test_measure_name_from_the_platform_details(sensor, expected):
    assert parse(dcs_doc(DCS_RIVER, SENT, sensor=sensor)).measure_name == expected


def test_markup_in_names_is_kept_as_text():
    m = parse(dcs_doc(DCS_RIVER, SENT, description="<b>X</b>\x00\u202e"))
    assert m.station_name == "<b>X</b>"


# ---------------------------------------------------------------- merging


def group(m: dcs.Message) -> Group:
    return dcs._group(
        {
            "carrier_time": m.time,
            "code": m.code,
            "newest_time": m.newest_time,
            "interval_minutes": m.interval_minutes,
            "readings": json.dumps(m.readings),
        }
    )


def hourly(sent: str, values: str, code: str = "HG", age: int = 9) -> Group:
    return group(parse(dcs_doc(DCS_RIVER, sent, f":{code} {age} #15 {values} :BL 12.8")))


def test_consecutive_messages_overlap():
    a = hourly("2026-12-11 09:09:30", "13.4 13.3 13.2 13.1 13.0 12.9 12.8 12.7")
    b = hourly("2026-12-11 10:09:30", "13.8 13.7 13.6 13.5 13.4 13.3 13.2 13.1")
    series = dcs.merge([a, b], "HG")
    assert len(series) == 12  # 07:15 to 10:00, the shared hour counted once
    assert series[at("2026-12-11 09:00")] == 13.4
    assert series[at("2026-12-11 08:15")] == 13.1


def test_one_message_missed():
    a = hourly("2026-12-11 09:09:30", "8 7 6 5 4 3 2 1")
    c = hourly("2026-12-11 11:09:30", "16 15 14 13 12 11 10 9")
    series = dcs.merge([c, a], "HG")
    assert sorted(series) == [at("2026-12-11 07:15") + timedelta(minutes=15 * i) for i in range(16)]
    assert [series[t] for t in sorted(series)] == [float(v) for v in range(1, 17)]


def test_message_sent_last_wins_a_disagreement():
    old = hourly("2026-12-11 09:09:30", "5.00")
    new = hourly("2026-12-11 10:09:30", "9 9 9 9 5.55")
    for order in ([old, new], [new, old]):
        assert dcs.merge(order, "HG")[at("2026-12-11 09:00")] == 5.55


def test_readings_with_another_code_are_not_used():
    hg = hourly("2026-12-11 09:09:30", "5.00")
    hk = hourly("2026-12-11 10:09:30", "7.00", code="HK")
    assert dcs.merge([hg, hk], "HK") == {at("2026-12-11 10:00"): 7.0}


# ---------------------------------------------------------------- daily values of a level


def test_window_days():
    days = dcs.window_days(datetime(2026, 12, 11, 12, 0, tzinfo=UTC))
    assert len(days) == 30
    assert (days[0], days[-1]) == (date(2026, 11, 12), date(2026, 12, 11))
    assert dcs.window_days(datetime(2026, 12, 11, 23, 59, 59, tzinfo=UTC))[-1] == days[-1]
    assert dcs.window_days(datetime(2026, 12, 12, 0, 0, tzinfo=UTC))[-1] == date(2026, 12, 12)


DAYS = dcs.window_days(datetime(2026, 12, 11, 12, 0, tzinfo=UTC))


def test_last_reading_of_the_day():
    series = {
        at("2026-12-07 00:00"): 2.5,
        at("2026-12-07 09:15"): 6.24,
        at("2026-12-07 18:45"): 3.67,
    }
    (value,) = dcs.daily_levels(series, DAYS)
    assert (value.day, value.value) == (date(2026, 12, 7), 3.67)
    assert value.time == at("2026-12-07 18:45")
    assert value.days == 1 and value.from_time is None


def test_reading_carried_by_the_next_days_message():
    # Sent at 00:09 on the 8th; its second value is timed 23:45 on the 7th.
    g = hourly("2026-12-08 00:09:30", "4.0 3.9")
    values = dcs.daily_levels(dcs.merge([g], "HG"), DAYS)
    assert [(v.day, v.value) for v in values] == [
        (date(2026, 12, 7), 3.9),
        (date(2026, 12, 8), 4.0),
    ]


def test_level_day_with_no_reading():
    series = {at("2026-11-29 12:00"): 1.0, at("2026-12-01 12:00"): 2.0}
    assert [v.day for v in dcs.daily_levels(series, DAYS)] == [
        date(2026, 11, 29),
        date(2026, 12, 1),
    ]


def test_level_readings_outside_the_window_are_left_out():
    series = {at("2026-11-11 23:45"): 1.0, at("2026-11-12 00:00"): 2.0}
    assert [v.day for v in dcs.daily_levels(series, DAYS)] == [date(2026, 11, 12)]


# ---------------------------------------------------------------- daily values of a counter


def test_counter_consecutive_days():
    series = {at("2026-12-05 23:45"): 9.94, at("2026-12-06 23:45"): 10.56}
    (value,) = dcs.daily_increases(series, DAYS)
    assert (value.day, value.value, value.days) == (date(2026, 12, 6), 0.62, 1)


def test_counter_rain_during_a_gap():
    series = {
        at("2026-12-05 18:00"): 9.94,
        at("2026-12-06 08:00"): 10.40,
        at("2026-12-06 20:00"): 10.56,
    }
    (value,) = dcs.daily_increases(series, DAYS)
    assert (value.day, value.value) == (date(2026, 12, 6), 0.62)


def test_counter_days_that_end_early():
    series = {at("2026-12-06 16:30"): 9.00, at("2026-12-07 17:30"): 10.22}
    (value,) = dcs.daily_increases(series, DAYS)
    assert value.days == 1
    assert value.from_time == at("2026-12-06 16:30")
    assert value.time == at("2026-12-07 17:30")
    assert value.value == 1.22


def test_counter_day_with_no_reading():
    series = {at("2026-11-29 23:45"): 8.10, at("2026-12-01 23:45"): 8.45}
    (value,) = dcs.daily_increases(series, DAYS)
    assert (value.day, value.value, value.days) == (date(2026, 12, 1), 0.35, 2)


def test_counter_earlier_reading_is_before_the_window():
    series = {at("2026-11-10 12:00"): 5.00, at("2026-11-14 12:00"): 5.50}
    (value,) = dcs.daily_increases(series, DAYS)
    assert (value.day, value.value, value.days) == (date(2026, 11, 14), 0.5, 4)
    assert value.from_time == at("2026-11-10 12:00")


def test_counter_with_no_earlier_reading_has_no_value():
    series = {at("2026-12-01 00:00"): 5.00, at("2026-12-01 23:45"): 9.00}
    assert dcs.daily_increases(series, DAYS) == []


def test_counter_reset():
    series = {
        at("2026-12-08 23:45"): 10.82,
        at("2026-12-09 12:00"): 0.00,
        at("2026-12-09 23:45"): 0.05,
        at("2026-12-10 23:45"): 0.30,
    }
    values = dcs.daily_increases(series, DAYS)
    assert [(v.day, v.value) for v in values] == [(date(2026, 12, 10), 0.25)]


def test_counter_reset_hidden_by_later_rain():
    series = {
        at("2026-12-08 23:45"): 10.00,
        at("2026-12-09 12:00"): 0.00,
        at("2026-12-09 23:45"): 12.00,
    }
    assert dcs.daily_increases(series, DAYS) == []


def test_counter_no_float_noise():
    series = {at("2026-12-05 23:45"): 9.94, at("2026-12-06 23:45"): 10.56}
    assert repr(dcs.daily_increases(series, DAYS)[0].value) == "0.62"


# ---------------------------------------------------------------- current value of a counter


def test_reading_24_hours_earlier_exists():
    series = {
        at("2026-12-10 10:15"): 10.70,
        at("2026-12-10 10:30"): 10.73,
        at("2026-12-10 10:45"): 10.75,
        at("2026-12-11 10:30"): 10.82,
    }
    change = dcs.increase_24h(series)
    assert (change.value, change.hours) == (0.09, 24.0)
    assert change.time == at("2026-12-11 10:30")
    assert change.from_time == at("2026-12-10 10:30")


def test_gap_24_hours_earlier():
    series = {at("2026-12-10 07:30"): 10.00, at("2026-12-11 10:30"): 10.40}
    change = dcs.increase_24h(series)
    assert (change.value, change.hours) == (0.4, 27.0)


def test_nearest_earlier_reading_exactly_36_hours_back_counts():
    series = {at("2026-12-09 22:30"): 10.00, at("2026-12-11 10:30"): 10.40}
    assert dcs.increase_24h(series).hours == 36.0


def test_no_reading_within_36_hours():
    series = {at("2026-12-09 18:30"): 10.00, at("2026-12-11 10:30"): 10.40}
    change = dcs.increase_24h(series)
    assert change.value is None and change.hours is None
    assert change.time == at("2026-12-11 10:30")


def test_only_recent_readings():
    series = {at("2026-12-11 09:30"): 10.00, at("2026-12-11 10:30"): 10.40}
    assert dcs.increase_24h(series).value is None
    assert dcs.increase_24h({}) is None


def test_current_counter_reset():
    series = {
        at("2026-12-10 10:30"): 10.82,
        at("2026-12-10 20:00"): 0.00,
        at("2026-12-11 10:30"): 0.05,
    }
    assert dcs.increase_24h(series).value is None


def test_current_reset_hidden_by_later_rain():
    series = {
        at("2026-12-10 10:30"): 10.00,
        at("2026-12-10 20:00"): 0.00,
        at("2026-12-11 10:30"): 12.00,
    }
    assert dcs.increase_24h(series).value is None


def test_drop_before_the_compared_span_does_not_matter():
    series = {
        at("2026-12-09 10:30"): 50.00,
        at("2026-12-10 10:30"): 1.00,
        at("2026-12-11 10:30"): 1.50,
    }
    assert dcs.increase_24h(series).value == 0.5
