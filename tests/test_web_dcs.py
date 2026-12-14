"""The gauge page and its JSON endpoint (change add-dcs-gauges, tasks 3.2 to 3.4)."""

import html
import re

import pytest
from fastapi.testclient import TestClient

from sat_datasite import db
from sat_datasite.web import urls
from sat_datasite.web.app import create_app
from tests import dbseed
from tests.conftest import (
    DCS_CREEK,
    DCS_CREEK_NAME,
    DCS_FRIAR,
    DCS_FRIAR_NAME,
    DCS_FUTURE,
    DCS_HUNTER,
    DCS_LISTED,
    DCS_RAIN,
    DCS_RAIN_DAYS,
    DCS_RAIN_NAME,
    DCS_RIVER,
    DCS_RIVER_DAYS,
    DCS_RIVER_NAME,
    NOW,
    RETAIN_NOW,
    add_dcs_messages,
    dcs_doc,
    dcs_name,
    write_dcs,
)
from tests.test_web import FakeStatus, ingest


def app_client(settings, now=RETAIN_NOW):
    return TestClient(create_app(settings, status_client=FakeStatus(), clock=lambda: now))


@pytest.fixture
def dcs_client(settings, tree):
    add_dcs_messages(tree)
    ingest(settings)
    with app_client(settings) as c:
        yield c


def stations(client) -> dict[str, dict]:
    return {s["address"]: s for s in client.get("/api/dcs/stations").json()["stations"]}


def seeded(settings, seed, now=RETAIN_NOW):
    """A client over an index seeded by ``seed(conn)``, with no files behind it."""
    conn = db.connect(settings.db_path)
    db.migrate(conn)
    seed(conn)
    conn.commit()
    conn.close()
    return app_client(settings, now)


# ------------------------------------------------------------------ urls


def test_url_builders():
    assert urls.dcs_url() == "/dcs/"
    assert urls.dcs_api_url() == "/api/dcs/stations"


# ------------------------------------------------------------------ window and listing


def test_window_bounds(dcs_client):
    body = dcs_client.get(urls.dcs_api_url()).json()
    assert body["window"] == {"start": "2026-11-12", "end": "2026-12-11", "days": 30}


def test_listed_stations_in_name_order(dcs_client):
    body = dcs_client.get("/api/dcs/stations").json()
    assert [s["address"] for s in body["stations"]] == DCS_LISTED
    assert [s["name"] for s in body["stations"]] == [
        DCS_RAIN_NAME,
        DCS_FRIAR_NAME,
        DCS_CREEK_NAME,
        DCS_RIVER_NAME,
    ]


def test_station_no_longer_received_is_not_listed(dcs_client):
    assert DCS_HUNTER not in stations(dcs_client)  # newest message is 31 days old


def test_message_from_the_future_is_not_used(dcs_client):
    assert DCS_FUTURE not in stations(dcs_client)


def test_before_every_message_nothing_is_listed(settings, tree):
    add_dcs_messages(tree)
    ingest(settings)
    with app_client(settings, NOW) as c:
        assert c.get("/api/dcs/stations").json()["stations"] == []
        page = c.get("/dcs/")
        assert page.status_code == 200
        assert "No gauge data has been received" in page.text
        assert "<svg" not in page.text
        assert " ago" not in page.text.split("<main>")[1]  # no reading, so no age at all


def test_no_dcs_rows_gives_an_empty_list(settings):
    ingest(settings)  # the plain tree has no DCS/
    with app_client(settings) as client:
        body = client.get("/api/dcs/stations")
        assert body.status_code == 200
        assert body.json()["stations"] == []
        assert "No gauge data has been received" in client.get("/dcs/").text


def test_no_database_gives_an_empty_page(tmp_path, tree):
    from tests.conftest import make_settings

    with app_client(make_settings(tmp_path, tree.root)) as c:
        assert c.get("/api/dcs/stations").json()["stations"] == []
        assert c.get("/dcs/").status_code == 200


def test_station_with_unreadable_messages_is_listed_with_a_note(dcs_client):
    for address in (DCS_FRIAR, DCS_CREEK):
        s = stations(dcs_client)[address]
        assert (s["code"], s["measure"], s["unit"], s["kind"]) == (None, None, None, None)
        assert s["current"] is None and s["days"] == []
    page = dcs_client.get("/dcs/").text
    row = re.search(rf'<tr data-station="{DCS_FRIAR}">(.*?)</tr>', page, re.S).group(1)
    assert DCS_FRIAR_NAME in row
    assert "No readings the site can show" in row
    assert f'id="gauge-{DCS_FRIAR}"' not in page  # and no chart


# ------------------------------------------------------------------ measures


def test_measure_names_units_and_kinds(dcs_client):
    river, rain = stations(dcs_client)[DCS_RIVER], stations(dcs_client)[DCS_RAIN]
    assert (river["code"], river["measure"], river["unit"], river["kind"]) == (
        "HG",
        "Height, river stage",
        "ft",
        "level",
    )
    assert (rain["code"], rain["measure"], rain["unit"], rain["kind"]) == (
        "PC",
        "Precipitation, accumulator",
        "in",
        "counter",
    )
    assert (river["lat"], river["lon"]) == (35.0561, -85.3067)


def test_measure_name_comes_from_the_platform_details_not_the_code(settings):
    def seed(conn):
        dbseed.add_dcs(
            conn, "244eb368", "2026-12-11T10:18:00Z", [13.58], code="HK", age=3,
            measure="Height, river stage",
        )  # fmt: skip
        dbseed.add_dcs(conn, "aaaaaaaa", "2026-12-11T10:18:00Z", [1.0], code="PC", measure=None)
        dbseed.add_dcs(conn, "bbbbbbbb", "2026-12-11T10:18:00Z", [11.2], code="TW", measure=None)
        dbseed.add_dcs(conn, "cccccccc", "2026-12-11T10:18:00Z", [2.0], code="HK", measure=None)

    with seeded(settings, seed) as c:
        s = stations(c)
    assert (s["244eb368"]["measure"], s["244eb368"]["unit"]) == ("Height, river stage", "ft")
    assert (s["aaaaaaaa"]["measure"], s["aaaaaaaa"]["kind"]) == ("Precipitation", "counter")
    assert (s["bbbbbbbb"]["measure"], s["bbbbbbbb"]["unit"], s["bbbbbbbb"]["kind"]) == (
        "TW",
        "",
        "level",
    )
    assert s["cccccccc"]["measure"] == "Lake level"


def test_series_is_the_code_of_the_newest_message(settings):
    def seed(conn):
        dbseed.add_dcs(conn, DCS_RIVER, "2026-12-10T10:09:30Z", [5.0], code="HG")
        dbseed.add_dcs(conn, DCS_RIVER, "2026-12-11T10:09:30Z", [7.0], code="HK")

    with seeded(settings, seed) as c:
        s = stations(c)[DCS_RIVER]
    assert s["code"] == "HK"
    assert [(d["date"], d["value"]) for d in s["days"]] == [("2026-12-11", 7.0)]


def test_counter_baseline_is_the_newest_earlier_message_of_the_same_code(settings):
    def seed(conn):
        dbseed.add_dcs(conn, DCS_RAIN, "2026-11-09T10:31:03Z", [5.0], code="PC", age=1)
        dbseed.add_dcs(conn, DCS_RAIN, "2026-11-10T10:31:03Z", [99.0], code="HG", age=1)
        dbseed.add_dcs(conn, DCS_RAIN, "2026-11-14T10:31:03Z", [5.5], code="PC", age=1)

    with seeded(settings, seed) as c:
        days = stations(c)[DCS_RAIN]["days"]
    assert [(d["date"], d["value"], d["days"]) for d in days] == [("2026-11-14", 0.5, 5)]


def test_station_named_by_its_address_when_no_message_names_it(settings):
    def seed(conn):
        dbseed.add_dcs(conn, DCS_RIVER, "2026-12-11T10:09:30Z", [5.0], name=None)

    with seeded(settings, seed) as c:
        assert stations(c)[DCS_RIVER]["name"] == DCS_RIVER


# ------------------------------------------------------------------ current values


def test_current_value_of_a_level(dcs_client):
    current = stations(dcs_client)[DCS_RIVER]["current"]
    # Not 99.99 (parity errors, sent later) and not 13.60 (cut off, sent later).
    assert current == {"value": 13.55, "time": "2026-12-11T10:00:00Z"}
    page = dcs_client.get("/dcs/").text
    row = re.search(rf'<tr data-station="{DCS_RIVER}"[^>]*>(.*?)</tr>', page, re.S).group(1)
    assert "<strong>13.55 ft</strong>" in row
    assert 'datetime="2026-12-11T10:00:00Z">2026-12-11 10:00:00 UTC' in row
    assert "2.0 h ago" in row
    assert "99.99" not in page and "13.60" not in page and "77.77" not in page


def test_current_value_of_a_counter_is_its_increase(dcs_client):
    current = stations(dcs_client)[DCS_RAIN]["current"]
    assert current == {
        "value": 0.09,
        "time": "2026-12-11T10:30:00Z",
        "hours": 24.0,
        "from_time": "2026-12-10T10:30:00Z",
    }
    page = dcs_client.get("/dcs/").text
    row = re.search(rf'<tr data-station="{DCS_RAIN}"[^>]*>(.*?)</tr>', page, re.S).group(1)
    assert "<strong>0.09 in</strong>" in row
    assert "over 24 h" in row
    assert "6.82" not in page  # the counter's own value is shown nowhere


def counter_client(settings, *messages):
    def seed(conn):
        for sent, value in messages:
            dbseed.add_dcs(conn, DCS_RAIN, sent, [value], code="PC", age=1)

    return seeded(settings, seed)


def test_counter_gap_24_hours_earlier_states_the_real_span(settings):
    with counter_client(
        settings, ("2026-12-10T07:31:03Z", 10.00), ("2026-12-11T10:31:03Z", 10.40)
    ) as c:
        current = stations(c)[DCS_RAIN]["current"]
        assert (current["value"], current["hours"]) == (0.4, 27.0)
        assert current["from_time"] == "2026-12-10T07:30:00Z"
        assert "over 27 h" in c.get("/dcs/").text


def test_counter_with_no_reading_within_36_hours_is_not_available(settings):
    with counter_client(
        settings, ("2026-12-09T18:31:03Z", 10.00), ("2026-12-11T10:31:03Z", 10.40)
    ) as c:
        current = stations(c)[DCS_RAIN]["current"]
        assert current == {
            "value": None,
            "time": "2026-12-11T10:30:00Z",
            "hours": None,
            "from_time": None,
        }
        page = c.get("/dcs/").text
        row = re.search(rf'<tr data-station="{DCS_RAIN}"[^>]*>(.*?)</tr>', page, re.S).group(1)
        assert "not available" in row
        assert 'datetime="2026-12-11T10:30:00Z"' in row
        assert "10.40" not in page


def test_counter_reset_is_not_available(settings):
    with counter_client(
        settings,
        ("2026-12-10T10:31:03Z", 10.00),
        ("2026-12-10T20:31:03Z", 0.00),
        ("2026-12-11T10:31:03Z", 12.00),
    ) as c:
        s = stations(c)[DCS_RAIN]
    assert s["current"]["value"] is None  # not 2.00
    # The 10th has no earlier day. The 11th counts from the 10th's last reading, which is
    # the one after the reset, so nothing went down inside its span.
    assert [(d["date"], d["value"]) for d in s["days"]] == [("2026-12-11", 12.0)]


# ------------------------------------------------------------------ daily values


def test_daily_values_of_a_level(dcs_client):
    days = stations(dcs_client)[DCS_RIVER]["days"]
    assert [(d["date"], d["value"], d["time"]) for d in days] == DCS_RIVER_DAYS
    assert all(d["days"] == 1 and "from_time" not in d for d in days)
    assert "2026-12-08" not in {d["date"] for d in days}  # a day with no reading


def test_daily_values_of_a_counter(dcs_client):
    days = stations(dcs_client)[DCS_RAIN]["days"]
    assert [(d["date"], d["value"], d["days"]) for d in days] == DCS_RAIN_DAYS
    first = days[0]  # its earlier reading is from before the window
    assert first["from_time"] == "2026-11-10T10:30:00Z"
    assert first["time"] == "2026-11-14T10:30:00Z"
    assert days[-1]["from_time"] == "2026-12-10T10:30:00Z"


def test_removed_file_takes_its_readings_away(settings, tree):
    add_dcs_messages(tree)
    ingest(settings)
    (tree.root / "DCS" / dcs_name("2026-12-11 10:09:30")).unlink()
    ingest(settings)
    with app_client(settings) as c:
        # The 08:09 message is now the newest with readings.
        assert stations(c)[DCS_RIVER]["current"] == {
            "value": 13.44,
            "time": "2026-12-11T08:00:00Z",
        }


# ------------------------------------------------------------------ the page


def test_current_values_come_before_the_first_chart(dcs_client):
    r = dcs_client.get("/dcs/")
    assert r.status_code == 200
    page = r.text
    table_end = page.index("</table>")
    assert page.index("Current values") < table_end < page.index("<svg")
    rows = re.findall(r'<tr data-station="([0-9a-f]{8})"', page[:table_end])
    assert rows == DCS_LISTED
    # One chart per station that has readings, in the same order.
    assert re.findall(r'<section class="gauge" id="gauge-([0-9a-f]{8})"', page) == [
        DCS_RAIN,
        DCS_RIVER,
    ]
    assert page.count("<svg") == 2


def chart_of(page: str, address: str) -> str:
    return re.search(rf'id="gauge-{address}".*?</svg>', page, re.S).group(0)


def test_page_and_api_agree(dcs_client):
    page = dcs_client.get("/dcs/").text
    api = stations(dcs_client)
    river = chart_of(page, DCS_RIVER)
    titles = [html.unescape(t) for t in re.findall(r"<title>(.*?)</title>", river)]
    assert titles == [
        f"{d['date']}: {d['value']:.2f} ft at {d['time'][11:16]} UTC"
        for d in api[DCS_RIVER]["days"]
    ]
    rain = chart_of(page, DCS_RAIN)
    titles = [html.unescape(t) for t in re.findall(r"<title>(.*?)</title>", rain)]
    assert len(titles) == len(api[DCS_RAIN]["days"])
    for title, d in zip(titles, api[DCS_RAIN]["days"], strict=True):
        assert f"{d['date']}" in title and f": {d['value']:.2f} in, from " in title
        assert f"to {d['time'][:10]} {d['time'][11:16]} UTC" in title
        assert f"from {d['from_time'][:10]} {d['from_time'][11:16]}" in title


def test_level_chart_has_one_point_per_day_and_breaks_at_the_missing_day(dcs_client):
    river = chart_of(dcs_client.get("/dcs/").text, DCS_RIVER)
    assert re.findall(r'<circle class="chart-point" data-day="([^"]+)"', river) == [
        d[0] for d in DCS_RIVER_DAYS
    ]
    # 12-06 and 12-07 are joined, 12-09 to 12-11 are joined, and nothing crosses 12-08.
    lines = re.findall(r'<polyline class="chart-line" points="([^"]+)"', river)
    assert [len(p.split()) for p in lines] == [2, 3]
    assert 'role="img"' in river and f'aria-label="{DCS_RIVER_NAME}: Height, river stage' in river
    assert ">UTC</text>" in river and ">Dec 11</text>" in river


def test_counter_chart_bars(dcs_client):
    rain = chart_of(dcs_client.get("/dcs/").text, DCS_RAIN)
    bars = re.findall(r'<rect class="chart-bar( multi)?" data-day="([^"]+)"', rain)
    assert [(day, bool(multi)) for multi, day in bars] == [
        (day, days > 1) for day, _value, days in DCS_RAIN_DAYS
    ]
    assert "2026-11-11 to 2026-11-14 (4 days): 0.50 in" in rain
    assert "2026-12-09 to 2026-12-10 (2 days): 0.61 in" in rain
    assert "<polyline" not in rain and "<circle" not in rain


def test_markup_in_a_station_name_is_shown_as_text(settings, tree):
    sent = "2026-12-11 10:09:30"
    write_dcs(tree, dcs_name(sent), dcs_doc(DCS_RIVER, sent, description="<b>X</b> & <script>"))
    ingest(settings)
    with app_client(settings) as c:
        assert stations(c)[DCS_RIVER]["name"] == "<b>X</b> & <script>"
        page = c.get("/dcs/").text
    assert "<b>X</b>" not in page and "<script>" not in page.split("<main>")[1]
    assert page.count("&lt;b&gt;X&lt;/b&gt; &amp; &lt;script&gt;") == 3  # row, heading, label


# ------------------------------------------------------------------ navigation


def test_every_section_links_to_the_gauge_page(dcs_client):
    for url in ("/", "/emwin/", "/emwin/text/", "/dcs/", "/goes-19/full-disk/"):
        r = dcs_client.get(url)
        assert r.status_code == 200, url
        assert 'href="/dcs/"' in r.text, url
