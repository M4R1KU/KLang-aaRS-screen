"""Generic charts for the dashboard, drawn with the report Figure primitives (inline SVG; they could be PDFs too).

Every function returns a Figure in PDF points (bottom-left origin). The charts know nothing about Boltz: the dashboard
view decides what to plot. Colours come from the report palette (teal for magnitude, coral for warnings).

Text sizes are the same in every chart (TITLE, LABEL, TICK). `svg` makes a figure fill the width it is given (half the page
when two charts sit side by side, the whole width in a single column, or for a wide one), so the text scales with it: about
PX_PER_POINT pixels per point on a wide page, a little less in a narrow half, a little more in a single column.
"""

from __future__ import annotations

import math
from typing import Sequence

from core.reports.figure import Figure
from core.reports.palette import PALETTE

WIDTH, HEIGHT = 510, 280  # a chart of the two-column grid, in points: half the page at the common scale
TITLE, LABEL, TICK = 8, 7, 6  # chart title, axis label, tick / row / column labels and everything else
PX_PER_POINT = 1.6  # the natural displayed size of a figure point (1 pt of text = 1.6 px)
PAGE_PX = 1640  # the widest the page's main column gets: the 2000 px of the pages less their padding, the filter sidebar and its gap (style.css .dash-layout)
FULL_WIDTH = PAGE_PX / PX_PER_POINT  # width in points of a figure that fills the page at the common scale
CHAR_WIDTH = 0.58 * TICK  # average width of a tick-size character, to leave room for labels
AXIS, GRID = PALETTE["mid_grey"], PALETTE["light_grey"]
BAR, WARN = PALETTE["teal"], PALETTE["coral"]
INK, MUTED = PALETTE["black"], PALETTE["dark_grey"]


def svg(figure: Figure) -> str:
    """The figure as inline SVG, as wide as its container (the height follows from the aspect ratio)."""
    return figure.to_svg(css_class="dash-figure", style="width:100%")


def label_room(labels: Sequence[str], minimum: float = 30, maximum: float = 200) -> float:
    """Points needed to write the longest of the labels at tick size."""
    longest = max((len(label) for label in labels), default=0)
    return min(max(longest * CHAR_WIDTH + 8, minimum), maximum)


def y_axis_room(ticks: Sequence[float]) -> float:
    """Points to the left of the plot for the y tick labels, the gap and the rotated axis label."""
    longest = max((len(format_number(tick)) for tick in ticks), default=1)
    return max(longest * CHAR_WIDTH + 3 + LABEL + 8, 34)


def format_number(value: float) -> str:
    text = f"{value:.3g}" if abs(value) < 1000 else f"{value:.0f}"
    return text


def log_ticks(low: float, high: float) -> list[float]:
    """Ticks at 1, 2 and 5 times each power of ten between low and high (just the powers of ten if that is more than 12)."""
    decades = range(math.floor(math.log10(low)), math.ceil(math.log10(high)) + 1)
    ticks = [round(m * 10.0 ** k, 10) for k in decades for m in (1, 2, 5) if low <= round(m * 10.0 ** k, 10) <= high]
    return ticks if len(ticks) <= 12 else [t for t in ticks if str(t).lstrip("0.").startswith("1")]


def log_range(values: Sequence[float], padding: float = 1.25) -> tuple[float, float]:
    """The range of the positive values with some room (a factor) at both ends; a single value gets a decade."""
    low, high = min(values) / padding, max(values) * padding
    return (low, high) if high / low > 2 else (low / 3, high * 3)


def nice_ticks(low: float, high: float, target: int = 5) -> list[float]:
    """Round tick values (1, 2, 5 x 10^k steps) covering low..high."""
    if high <= low:
        return [low]
    raw = (high - low) / max(target, 1)
    magnitude = 10 ** math.floor(math.log10(raw))
    step = next(m * magnitude for m in (1, 2, 5, 10) if m * magnitude >= raw)
    first = math.ceil(low / step - 1e-9) * step
    ticks, value = [], first
    while value <= high + step * 1e-9:
        ticks.append(round(value, 10))
        value += step
    return ticks


class Frame:
    """The plotting area of a figure: maps data values to figure points and draws the axes."""

    def __init__(self, figure: Figure, x_range: tuple[float, float], y_range: tuple[float, float],
                 margins: tuple[float, float, float, float] = (38, 30, 16, 26), x_log: bool = False):
        left, bottom, right, top = margins  # distance from the left, bottom, right and top edge
        self.figure = figure
        self.x0, self.x1 = left, figure.width - right
        self.y0, self.y1 = bottom, figure.height - top
        self.x_range, self.y_range = x_range, y_range
        self.x_log = x_log  # the x axis is logarithmic: x_range and the values are positive

    def x(self, value: float) -> float:
        low, high = self.x_range
        if self.x_log:
            low, high, value = math.log10(low), math.log10(high), math.log10(value)
        return self.x0 + (value - low) / ((high - low) or 1) * (self.x1 - self.x0)

    def y(self, value: float) -> float:
        low, high = self.y_range
        return self.y0 + (value - low) / ((high - low) or 1) * (self.y1 - self.y0)

    def draw_y_axis(self, ticks: Sequence[float], label: str = "") -> None:
        for tick in ticks:
            self.figure.line(self.x0, self.y(tick), self.x1, self.y(tick), GRID, 0.3)
            self.figure.text(self.x0 - 3, self.y(tick) - 2, format_number(tick), TICK, color=MUTED, anchor="end")
        if label:
            self.figure.text(8, (self.y0 + self.y1) / 2, label, LABEL, color=MUTED, anchor="middle", rotate=90)

    def draw_x_axis(self, ticks: Sequence[float], label: str = "") -> None:
        self.figure.line(self.x0, self.y0, self.x1, self.y0, AXIS, 0.5)
        for tick in ticks:
            self.figure.line(self.x(tick), self.y0, self.x(tick), self.y0 - 2, AXIS, 0.5)
            self.figure.text(self.x(tick), self.y0 - 9, format_number(tick), TICK, color=MUTED, anchor="middle")
        if label:
            self.figure.text((self.x0 + self.x1) / 2, 3, label, LABEL, color=MUTED, anchor="middle")


def _blank(title: str, message: str = "no data for these filters", width: float = WIDTH, height: float = HEIGHT) -> Figure:
    figure = Figure(width, height, title)
    figure.text(6, height - 11, title, TITLE, bold=True, color=INK)
    figure.text(width / 2, height / 2, message, TITLE, color=MUTED, anchor="middle")
    return figure


def histogram(values: Sequence[float], *, title: str, xlabel: str, bins: int = 30,
              value_range: tuple[float, float] | None = None, color: str = BAR,
              groups: Sequence[int] | None = None, group_colors: Sequence[str] = (), group_labels: Sequence[str] = ()) -> Figure:
    """Counts of `values` in equal bins; values outside `value_range` fall into the first / last bin. With `groups` (the group of every value, an index into
    `group_colors` / `group_labels`) every bar is stacked by group, in the colour of each."""
    if not values:
        return _blank(title)
    low, high = value_range or (min(values), max(values))
    if high <= low:
        low, high = low - 0.5, high + 0.5
    width = (high - low) / bins
    counts = [0] * bins
    stacked = [[0] * len(group_colors) for _ in range(bins)] if groups is not None else None
    for k, value in enumerate(values):
        b = min(max(int((value - low) / width), 0), bins - 1)
        counts[b] += 1
        if stacked is not None:
            stacked[b][groups[k]] += 1
    top = max(counts)
    figure = Figure(WIDTH, HEIGHT, title)
    figure.text(6, HEIGHT - 11, title, TITLE, bold=True, color=INK)
    y_ticks = nice_ticks(0, top)
    frame = Frame(figure, (low, high), (0, top * 1.05), margins=(y_axis_room(y_ticks), 30, 16, 26))
    frame.draw_y_axis(y_ticks, "count")
    for i, count in enumerate(counts):
        if count:
            left, right = frame.x(low + i * width), frame.x(low + (i + 1) * width)
            span = f"{format_number(low + i * width)} to {format_number(low + (i + 1) * width)}"
            if stacked is None:
                figure.rect(left + 0.2, frame.y0, right - left - 0.4, frame.y(count) - frame.y0, fill=color, title=f"{span}: {count}")
                continue
            below = 0
            for g, n in enumerate(stacked[i]):
                if n:
                    figure.rect(left + 0.2, frame.y(below), right - left - 0.4, frame.y(below + n) - frame.y(below), fill=group_colors[g], title=f"{span}, {group_labels[g]}: {n}")
                    below += n
    frame.draw_x_axis(nice_ticks(low, high), xlabel)
    return figure


def columns(labels: Sequence[str], values: Sequence[float], *, title: str, ylabel: str,
            colors: Sequence[str] | None = None, label_every: int = 1, width: float = WIDTH,
            stacks: Sequence[Sequence[float]] | None = None, stack_colors: Sequence[str] = (), stack_labels: Sequence[str] = ()) -> Figure:
    """Vertical bars, one per label; every `label_every`-th label is written under its bar. With `stacks` (`stacks[i][g]` = the part of bar i that is in group g) the bars
    are stacked by group, in the colour of each."""
    if not labels or not any(values):
        return _blank(title, width=width)
    top = max(values)
    figure = Figure(width, HEIGHT, title)
    figure.text(6, HEIGHT - 11, title, TITLE, bold=True, color=INK)
    y_ticks = nice_ticks(0, top)
    slanted = len(labels) > 6
    longest = max(len(label) for label in labels[::label_every])
    bottom = 12 + (longest * CHAR_WIDTH * 0.75 + TICK if slanted else TICK + 6)  # room for the (slanted) x labels, clear of the axis
    frame = Frame(figure, (0, len(labels)), (0, top * 1.1), margins=(y_axis_room(y_ticks), bottom, 16, 26))
    frame.draw_y_axis(y_ticks, ylabel)
    figure.line(frame.x0, frame.y0, frame.x1, frame.y0, AXIS, 0.5)
    slot = (frame.x1 - frame.x0) / len(labels)
    for i, (label, value) in enumerate(zip(labels, values)):
        left = frame.x0 + i * slot + slot * 0.1
        if value and stacks is not None:
            below = 0
            for g, n in enumerate(stacks[i]):
                if n:
                    figure.rect(left, frame.y(below), slot * 0.8, frame.y(below + n) - frame.y(below), fill=stack_colors[g], title=f"{label}, {stack_labels[g]}: {format_number(n)}")
                    below += n
        elif value:
            figure.rect(left, frame.y0, slot * 0.8, frame.y(value) - frame.y0, fill=(colors[i] if colors else BAR),
                        title=f"{label}: {format_number(value)}")
        if i % label_every == 0:
            figure.text(left + slot * 0.4, frame.y0 - (6 if slanted else 9), label, TICK, color=MUTED,
                        anchor="end" if slanted else "middle", rotate=45 if slanted else 0)
    return figure


def padded_range(values: Sequence[float], padding: float = 0.08) -> tuple[float, float]:
    """The range of the values with some room at both ends (a single value gets a unit-sized range)."""
    low, high = min(values), max(values)
    margin = (high - low) * padding or 0.5
    return low - margin, high + margin


def dot_rows(rows: Sequence[tuple], *, title: str, xlabel: str,
             x_range: tuple[float, float] | None = None, width: float = 480) -> Figure:
    """One row per (label, values, link[, colour]): a dot for every value (in the colour of the row when it has one) and a line from the smallest to the largest.
    The x axis covers the values unless `x_range` is given."""
    if not rows:
        return _blank(title, width=width)
    x_range = x_range or padded_range([value for row in rows for value in row[1]])
    row_height = 9
    height = 62 + row_height * len(rows)
    figure = Figure(width, height, title)
    figure.text(6, height - 11, title, TITLE, bold=True, color=INK)
    frame = Frame(figure, x_range, (0, len(rows)), margins=(label_room([row[0] for row in rows]), 30, 16, 32))
    frame.draw_x_axis(nice_ticks(*x_range), xlabel)
    for tick in nice_ticks(*x_range):
        figure.line(frame.x(tick), frame.y0, frame.x(tick), frame.y1, GRID, 0.3)
    for i, row in enumerate(rows):
        label, values, href = row[:3]
        dot = row[3] if len(row) > 3 and row[3] else BAR
        y = frame.y1 - (i + 0.5) * row_height
        figure.text(frame.x0 - 4, y - 2, label, TICK, color=INK, anchor="end", href=href)
        figure.line(frame.x(min(values)), y, frame.x(max(values)), y, AXIS, 0.6)
        for value in values:
            figure.circle(frame.x(value), y, 1.7, fill=dot, stroke=PALETTE["white"], stroke_width=0.3,
                          title=f"{label}: {format_number(value)}")
    return figure


def scatter(points: Sequence[tuple], *, title: str, xlabel: str, ylabel: str,
            x_range: tuple[float, float], y_range: tuple[float, float], note: str = "",
            width: float = WIDTH, height: float = HEIGHT, x_log: bool = False) -> Figure:
    """Dots at (x, y); the third element of a point is its tooltip and the optional fourth its colour. With `x_log` the x axis is logarithmic: x_range is
    between powers of ten and the points must have positive x."""
    if not points:
        return _blank(title, width=width, height=height)
    figure = Figure(width, height, title)
    figure.text(6, height - 11, title, TITLE, bold=True, color=INK)
    y_ticks = nice_ticks(*y_range)
    frame = Frame(figure, x_range, y_range, margins=(y_axis_room(y_ticks), 32, 16, 28), x_log=x_log)
    frame.draw_y_axis(y_ticks, ylabel)
    x_ticks = log_ticks(*x_range) if x_log else nice_ticks(*x_range)
    frame.draw_x_axis(x_ticks, xlabel)
    if x_log:
        for tick in x_ticks:
            figure.line(frame.x(tick), frame.y0, frame.x(tick), frame.y1, GRID, 0.3)
    for point in points:
        x, y, tip = point[:3]
        figure.circle(frame.x(min(max(x, x_range[0]), x_range[1])), frame.y(min(max(y, y_range[0]), y_range[1])), 1.3 if len(points) <= 1500 else 1.0,
                      fill=(point[3] if len(point) > 3 and point[3] else BAR), title=tip if len(points) <= 1500 else None)
    if note:
        figure.text(frame.x1, height - 11, note, TICK, color=MUTED, anchor="end")
    return figure
