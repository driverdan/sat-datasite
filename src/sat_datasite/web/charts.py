"""Geometry of the daily charts: coordinates for an inline SVG, computed here, not in a template.

A chart covers a fixed run of days, one slot per day, and shows at most one value a day:
either a level (points joined by a line that breaks at a day with no value) or a counter
(bars from zero; a value covering several days is one wider bar). The functions return
plain dicts for the template; nothing here knows what the values measure.

A value is any object with ``day`` (a date), ``value`` and ``time`` (the reading the value
is taken from), and for a counter ``days`` (how many days it covers) and ``from_time`` (the
earlier reading).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime

WIDTH = 720
HEIGHT = 220
LEFT, RIGHT, TOP, BOTTOM = 52, 12, 12, 30
PLOT_WIDTH = WIDTH - LEFT - RIGHT
PLOT_HEIGHT = HEIGHT - TOP - BOTTOM
# A level's scale is padded by this share of its range, and is never narrower than
# LEVEL_MIN_SPAN: with labels of two decimals, a narrower one would repeat them.
LEVEL_PAD = 0.05
LEVEL_MIN_SPAN = 0.2
# A counter's scale reaches at least this, so a chart of zeros still has an axis.
COUNTER_MIN_TOP = 0.1
Y_TICKS = 4
TICK_EVERY_DAYS = 7
BAR_GAP = 2.0


def _number(value: float) -> str:
    return f"{value:.2f}"


def _clock(t: datetime) -> str:
    return f"{t:%H:%M} UTC"


def _moment(t: datetime) -> str:
    return f"{t:%Y-%m-%d %H:%M}"


def _unit(unit: str) -> str:
    return f" {unit}" if unit else ""


def _frame(days: Sequence[date], low: float, high: float) -> dict:
    """What every chart has: its size, the plot area, and both axes' ticks."""
    slot = PLOT_WIDTH / len(days)
    span = high - low
    y_ticks = []
    for i in range(Y_TICKS):
        value = low + span * i / (Y_TICKS - 1)
        y_ticks.append(
            {"y": round(TOP + PLOT_HEIGHT * (1 - i / (Y_TICKS - 1)), 1), "label": _number(value)}
        )
    last = len(days) - 1
    x_ticks = [
        {"x": round(LEFT + (i + 0.5) * slot, 1), "label": f"{days[i]:%b} {days[i].day}"}
        for i in range(last, -1, -TICK_EVERY_DAYS)
    ]
    return {
        "width": WIDTH,
        "height": HEIGHT,
        "left": LEFT,
        "right": WIDTH - RIGHT,
        "top": TOP,
        "bottom": HEIGHT - BOTTOM,
        "low": low,
        "high": high,
        "y_ticks": y_ticks,
        "x_ticks": sorted(x_ticks, key=lambda t: t["x"]),
        "segments": [],
        "points": [],
        "bars": [],
    }


def level_chart(days: Sequence[date], values: Sequence, unit: str = "") -> dict:
    """Daily points joined by a line, on a scale fitted to the values (not from zero)."""
    index = {d: i for i, d in enumerate(days)}
    shown = sorted((v for v in values if v.day in index), key=lambda v: v.day)
    if shown:
        low, high = min(v.value for v in shown), max(v.value for v in shown)
        pad = max((high - low) * LEVEL_PAD, (LEVEL_MIN_SPAN - (high - low)) / 2)
        low, high = low - pad, high + pad
    else:
        low, high = 0.0, 1.0
    chart = _frame(days, low, high)
    slot = PLOT_WIDTH / len(days)
    run: list[str] = []
    previous = None
    for v in shown:
        i = index[v.day]
        x = round(LEFT + (i + 0.5) * slot, 1)
        y = round(TOP + PLOT_HEIGHT * (1 - (v.value - low) / (high - low)), 1)
        chart["points"].append(
            {
                "x": x,
                "y": y,
                "day": v.day.isoformat(),
                "title": f"{v.day.isoformat()}: {_number(v.value)}{_unit(unit)} "
                f"at {_clock(v.time)}",
            }
        )
        # The line stops at a day with no value and starts again after it.
        if previous is not None and i != previous + 1:
            if len(run) > 1:
                chart["segments"].append(" ".join(run))
            run = []
        run.append(f"{x},{y}")
        previous = i
    if len(run) > 1:
        chart["segments"].append(" ".join(run))
    return chart


def counter_chart(days: Sequence[date], values: Sequence, unit: str = "") -> dict:
    """One bar per value, from zero. A value covering several days spans them (``multi``)."""
    index = {d: i for i, d in enumerate(days)}
    shown = sorted((v for v in values if v.day in index), key=lambda v: v.day)
    top = max([v.value for v in shown] + [0.0]) or COUNTER_MIN_TOP
    chart = _frame(days, 0.0, top)
    slot = PLOT_WIDTH / len(days)
    for v in shown:
        end = index[v.day]
        start = max(0, end - v.days + 1)  # clipped at the chart's left edge
        height = round(PLOT_HEIGHT * max(v.value, 0.0) / top, 1)
        multi = v.days > 1
        if multi:
            first = v.day.fromordinal(v.day.toordinal() - v.days + 1)
            when = f"{first.isoformat()} to {v.day.isoformat()} ({v.days} days)"
        else:
            when = v.day.isoformat()
        chart["bars"].append(
            {
                "x": round(LEFT + start * slot + BAR_GAP, 1),
                "y": round(TOP + PLOT_HEIGHT - height, 1),
                "width": round((end - start + 1) * slot - 2 * BAR_GAP, 1),
                "height": height,
                "multi": multi,
                "day": v.day.isoformat(),
                "title": f"{when}: {_number(v.value)}{_unit(unit)}, "
                f"from {_moment(v.from_time)} to {_moment(v.time)} UTC",
            }
        )
    return chart
