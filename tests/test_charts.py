"""Chart geometry (spec dcs-gauges: "Daily charts", "Level charts", "Counter charts")."""

from datetime import UTC, date, datetime, timedelta

from sat_datasite.dcs import DailyValue
from sat_datasite.web import charts

DAYS = [date(2026, 11, 12) + timedelta(days=n) for n in range(30)]
SLOT = charts.PLOT_WIDTH / 30


def at(text: str) -> datetime:
    return datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=UTC)


def level(day: str, value: float, clock: str = "23:45") -> DailyValue:
    return DailyValue(date.fromisoformat(day), value, at(f"{day} {clock}"))


def bar(day: str, value: float, days: int = 1, start: str | None = None, clock="23:45"):
    d = date.fromisoformat(day)
    start = start or f"{d - timedelta(days=days)} 23:45"
    return DailyValue(d, value, at(f"{day} {clock}"), days=days, from_time=at(start))


def xs(chart) -> list[float]:
    return [p["x"] for p in chart["points"]]


# ---------------------------------------------------------------- daily charts


def test_one_point_per_day_over_thirty_days():
    values = [level(d.isoformat(), 13.0 + i / 100) for i, d in enumerate(DAYS)]
    chart = charts.level_chart(DAYS, values, "ft")
    assert len(chart["points"]) == 30
    assert len(chart["segments"]) == 1
    assert xs(chart) == sorted(xs(chart))
    assert chart["left"] < xs(chart)[0] and xs(chart)[-1] < chart["right"]


def test_short_history_leaves_the_first_days_empty():
    values = [level(d.isoformat(), 2.0) for d in DAYS[10:]]
    chart = charts.level_chart(DAYS, values)
    assert len(chart["points"]) == 20
    assert chart["points"][0]["x"] == round(charts.LEFT + 10.5 * SLOT, 1)
    # The axis still covers all 30 days: its last tick is the last day.
    assert chart["x_ticks"][-1] == {
        "x": round(charts.LEFT + 29.5 * SLOT, 1),
        "label": "Dec 11",
    }


def test_date_ticks_every_seventh_day_counted_back_from_the_last():
    chart = charts.level_chart(DAYS, [])
    assert [t["label"] for t in chart["x_ticks"]] == [
        "Nov 13",
        "Nov 20",
        "Nov 27",
        "Dec 4",
        "Dec 11",
    ]


def test_text_of_a_point():
    chart = charts.level_chart(DAYS, [level("2026-12-07", 3.67, "18:45")], "ft")
    assert chart["points"][0]["title"] == "2026-12-07: 3.67 ft at 18:45 UTC"
    assert chart["points"][0]["day"] == "2026-12-07"


def test_text_without_a_unit():
    chart = charts.level_chart(DAYS, [level("2026-12-07", 3.5, "18:45")])
    assert chart["points"][0]["title"] == "2026-12-07: 3.50 at 18:45 UTC"


def test_values_outside_the_days_are_left_out():
    chart = charts.level_chart(DAYS, [level("2026-11-11", 1.0), level("2026-11-12", 2.0)])
    assert [p["day"] for p in chart["points"]] == ["2026-11-12"]


def test_chart_with_no_values_still_has_its_axes():
    for chart in (charts.level_chart(DAYS, []), charts.counter_chart(DAYS, [])):
        assert len(chart["y_ticks"]) == 4 and len(chart["x_ticks"]) == 5
        assert chart["points"] == [] and chart["bars"] == [] and chart["segments"] == []


# ---------------------------------------------------------------- level charts


def test_line_breaks_at_a_missing_day():
    values = [
        level("2026-11-28", 1.0),
        level("2026-11-29", 1.1),
        level("2026-12-01", 1.2),
        level("2026-12-02", 1.3),
    ]
    chart = charts.level_chart(DAYS, values)
    assert len(chart["points"]) == 4
    first, second = (s.split() for s in chart["segments"])
    p = chart["points"]
    assert first == [f"{p[0]['x']},{p[0]['y']}", f"{p[1]['x']},{p[1]['y']}"]
    assert second == [f"{p[2]['x']},{p[2]['y']}", f"{p[3]['x']},{p[3]['y']}"]


def test_isolated_day_is_a_point_with_no_line():
    values = [level("2026-11-28", 1.0), level("2026-11-30", 1.1), level("2026-12-02", 1.3)]
    chart = charts.level_chart(DAYS, values)
    assert len(chart["points"]) == 3
    assert chart["segments"] == []


def test_level_scale_is_fitted_not_from_zero():
    values = [level("2026-12-01", 13.10), level("2026-12-02", 13.60)]
    chart = charts.level_chart(DAYS, values)
    assert 13.0 < chart["low"] < 13.10 and 13.60 < chart["high"] < 13.7
    labels = [float(t["label"]) for t in chart["y_ticks"]]
    assert labels == sorted(labels) and labels[0] > 13.0
    low, high = chart["points"]
    assert low["y"] > high["y"]  # the higher value is drawn higher up
    assert chart["top"] < high["y"] and low["y"] < chart["bottom"]


def test_same_value_every_day_is_drawn_on_one_level():
    values = [level(d.isoformat(), 3.90) for d in DAYS]
    chart = charts.level_chart(DAYS, values)
    assert len({p["y"] for p in chart["points"]}) == 1
    assert chart["top"] < chart["points"][0]["y"] < chart["bottom"]
    assert (chart["low"], chart["high"]) == (3.80, 4.00)


def test_narrow_range_keeps_distinct_axis_labels():
    values = [level("2026-12-01", 4.98), level("2026-12-02", 4.99)]
    chart = charts.level_chart(DAYS, values)
    labels = [t["label"] for t in chart["y_ticks"]]
    assert len(set(labels)) == len(labels)
    assert round(chart["high"] - chart["low"], 6) == charts.LEVEL_MIN_SPAN


# ---------------------------------------------------------------- counter charts


def test_one_day_bar_stands_on_zero():
    chart = charts.counter_chart(DAYS, [bar("2026-12-06", 0.62), bar("2026-12-07", 0.31)], "in")
    tall, short = chart["bars"]
    assert not tall["multi"]
    assert tall["y"] + tall["height"] == chart["bottom"] == short["y"] + short["height"]
    assert tall["height"] == charts.PLOT_HEIGHT  # the largest value fills the scale
    assert round(short["height"] / tall["height"], 2) == 0.5
    assert tall["width"] == round(SLOT - 2 * charts.BAR_GAP, 1)
    assert tall["x"] == round(charts.LEFT + 24 * SLOT + charts.BAR_GAP, 1)


def test_text_of_a_bar_states_both_reading_times():
    value = bar("2026-12-07", 1.22, start="2026-12-06 16:30", clock="17:30")
    chart = charts.counter_chart(DAYS, [value], "in")
    assert chart["bars"][0]["title"] == (
        "2026-12-07: 1.22 in, from 2026-12-06 16:30 to 2026-12-07 17:30 UTC"
    )


def test_multi_day_bar_spans_its_days_and_is_marked():
    chart = charts.counter_chart(DAYS, [bar("2026-12-01", 0.35, days=2), bar("2026-12-02", 0.1)])
    wide, narrow = chart["bars"]
    assert wide["multi"] and not narrow["multi"]
    assert wide["x"] == round(charts.LEFT + 18 * SLOT + charts.BAR_GAP, 1)  # from 2026-11-30
    assert wide["width"] == round(2 * SLOT - 2 * charts.BAR_GAP, 1)
    assert wide["x"] + wide["width"] < narrow["x"]
    assert wide["title"].startswith("2026-11-30 to 2026-12-01 (2 days): 0.35, from ")


def test_bar_covering_days_before_the_window_starts_at_the_left_edge():
    value = bar("2026-11-14", 0.5, days=4, start="2026-11-10 10:30")
    chart = charts.counter_chart(DAYS, [value], "in")
    (b,) = chart["bars"]
    assert b["x"] == charts.LEFT + charts.BAR_GAP
    assert b["width"] == round(3 * SLOT - 2 * charts.BAR_GAP, 1)  # Nov 12, 13 and 14
    assert b["multi"]
    assert "2026-11-11 to 2026-11-14 (4 days): 0.50 in" in b["title"]
    assert "from 2026-11-10 10:30" in b["title"]


def test_no_rain_gives_axes_and_no_visible_bars():
    chart = charts.counter_chart(DAYS, [bar(d.isoformat(), 0.0) for d in DAYS[1:]], "in")
    assert len(chart["bars"]) == 29
    assert all(b["height"] == 0 for b in chart["bars"])
    assert [t["label"] for t in chart["y_ticks"]][0] == "0.00"
    assert chart["high"] == charts.COUNTER_MIN_TOP
