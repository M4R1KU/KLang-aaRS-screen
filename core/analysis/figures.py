"""The figures of the analysis page, drawn with the report Figure primitives (inline SVG) and the dashboard's chart helpers.

Like ``core.dashboard.charts`` these know nothing about the data: they get numbers and draw them. Sizes are in figure points; the
text sizes are the dashboard's (TITLE, LABEL, TICK) so the labels look the same everywhere.
"""

from __future__ import annotations

import colorsys
from dataclasses import dataclass
from typing import Sequence

from core.dashboard.charts import (
    AXIS, GRID, INK, LABEL, MUTED, TICK, TITLE, Frame, _blank, format_number, nice_ticks, padded_range, y_axis_room,
)
from core.reports.figure import Figure
from core.reports.palette import PALETTE, interpolate

# low to high activity: coral, teal, dark teal (distinct from white at the low end, unlike the heat map's scale)
POINT_SCALE = (PALETTE["coral"], PALETTE["teal"], PALETTE["dark_teal"])


def point_color(t: float) -> str:
    """The colour at position t (0 to 1) of POINT_SCALE."""
    t = min(max(t, 0.0), 1.0)
    first, second, third = POINT_SCALE
    return interpolate(first, second, t * 2) if t < 0.5 else interpolate(second, third, (t - 0.5) * 2)


# one colour per category (the substrates): the 20 colours of the Tableau 20 set, the strong ones first so that the substrates
# that come first are the easiest to tell apart; a 21st category starts again
CATEGORY_COLORS = (
    "#1f77b4", "#ff7f0e", "#2ca02c", "#d62728", "#9467bd", "#8c564b", "#e377c2", "#7f7f7f", "#bcbd22", "#17becf",
    "#aec7e8", "#ffbb78", "#98df8a", "#ff9896", "#c5b0d5", "#c49c94", "#f7b6d2", "#c7c7c7", "#dbdb8d", "#9edae5",
)


def category_color(index: int) -> str:
    """The colour of the index-th category (0, 1, 2, ...)."""
    return CATEGORY_COLORS[index % len(CATEGORY_COLORS)]


def distinct_color(index: int) -> str:
    """A colour for the index-th of very many categories (the synthetases): the hue goes round by the golden angle, so
    neighbouring indexes are far apart, and the saturation and lightness cycle through three levels each."""
    hue = (index * 137.508) % 360.0
    saturation = (0.75, 0.9, 0.6)[index % 3]
    lightness = (0.42, 0.55, 0.36)[(index // 3) % 3]
    red, green, blue = colorsys.hls_to_rgb(hue / 360.0, lightness, saturation)
    return f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"


def diverging_color(value: float, limit: float) -> str:
    """White at 0, teal for positive and coral for negative values, full colour at +-limit."""
    t = min(abs(value) / (limit or 1), 1.0)
    return interpolate(PALETTE["white"], PALETTE["teal"] if value >= 0 else PALETTE["coral"], t)


@dataclass
class Dot:
    x: float
    y: float
    fill: str
    tip: str
    href: str | None = None


@dataclass
class Arrow:
    dx: float
    dy: float
    label: str


def score_plot(
    dots: Sequence[Dot], *, title: str, xlabel: str, ylabel: str, width: float, height: float, arrows: Sequence[Arrow] = (),
    scale: tuple[str, float, float, Sequence[tuple[float, str]]] | None = None,
) -> Figure:
    """The pairs on two components. `arrows`: loadings drawn from the origin (already in the plot's units). `scale`: (label, low, high,
    [(value, tick text)]) of the colour bar when the dots are coloured by a number on POINT_SCALE."""
    if not dots:
        return _blank(title, width=width, height=height)
    figure = Figure(width, height, title)
    figure.text(6, height - 11, title, TITLE, bold=True, color=INK)
    xs, ys = [d.x for d in dots] + [a.dx for a in arrows], [d.y for d in dots] + [a.dy for a in arrows]
    x_range, y_range = padded_range(xs, 0.05), padded_range(ys, 0.05)
    y_ticks, x_ticks = nice_ticks(*y_range), nice_ticks(*x_range)
    frame = Frame(figure, x_range, y_range, margins=(y_axis_room(y_ticks), 32, 14, 34))
    frame.draw_y_axis(y_ticks, ylabel)
    frame.draw_x_axis(x_ticks, xlabel)
    for tick in x_ticks:
        figure.line(frame.x(tick), frame.y0, frame.x(tick), frame.y1, GRID, 0.3)
    if x_range[0] < 0 < x_range[1]:
        figure.line(frame.x(0), frame.y0, frame.x(0), frame.y1, AXIS, 0.4)
    if y_range[0] < 0 < y_range[1]:
        figure.line(frame.x0, frame.y(0), frame.x1, frame.y(0), AXIS, 0.4)
    radius = 1.5 if len(dots) <= 800 else 1.2 if len(dots) <= 2500 else 1.0
    for dot in dots:
        figure.circle(frame.x(dot.x), frame.y(dot.y), radius, fill=dot.fill, stroke=PALETTE["white"], stroke_width=0.15,
                      title=dot.tip, href=dot.href)
    for arrow in arrows:
        figure.line(frame.x(0), frame.y(0), frame.x(arrow.dx), frame.y(arrow.dy), INK, 0.6)
        tip = frame.x(arrow.dx)
        right = arrow.dx >= 0 and tip < frame.x1 - 90  # a label that would run out of the plot is written to the left of its tip
        figure.text(tip + (2 if right else -2), frame.y(arrow.dy) - 2, arrow.label, TICK, color=INK, bold=True,
                    anchor="start" if right else "end")
    if scale:
        _colour_bar(figure, scale, x=frame.x1 - 150, y=height - 14)
    return figure


def _colour_bar(figure: Figure, scale: tuple[str, float, float, Sequence[tuple[float, str]]], x: float, y: float) -> None:
    label, low, high, ticks = scale
    steps, step_width = 30, 4.0
    for k in range(steps):
        figure.rect(x + k * step_width, y - 3, step_width, 5, fill=point_color(k / (steps - 1)))
    for value, text in ticks:
        position = x + (value - low) / ((high - low) or 1) * steps * step_width
        figure.text(position, y - 10, text, TICK, color=MUTED, anchor="middle")
    figure.text(x - 4, y - 3, label, TICK, color=MUTED, anchor="end")


def scree(explained: Sequence[float], *, title: str, width: float, height: float, shown: int = 12) -> Figure:
    """Bars: the share of the variance of each component; line: the share of the first k together."""
    if not len(explained):
        return _blank(title, width=width, height=height)
    values = [float(v) * 100 for v in explained[:shown]]
    cumulative, total = [], 0.0
    for value in values:
        total += value
        cumulative.append(total)
    figure = Figure(width, height, title)
    figure.text(6, height - 11, title, TITLE, bold=True, color=INK)
    y_ticks = nice_ticks(0, 100, 5)
    frame = Frame(figure, (0, len(values)), (0, 100), margins=(y_axis_room(y_ticks), 32, 14, 28))
    frame.draw_y_axis(y_ticks, "% of the variance")
    figure.line(frame.x0, frame.y0, frame.x1, frame.y0, AXIS, 0.5)
    slot = (frame.x1 - frame.x0) / len(values)
    previous = None
    for i, (value, together) in enumerate(zip(values, cumulative)):
        left = frame.x0 + i * slot + slot * 0.15
        figure.rect(left, frame.y0, slot * 0.7, frame.y(value) - frame.y0, fill=PALETTE["teal"], title=f"PC{i + 1}: {value:.1f} % (together {together:.1f} %)")
        figure.text(left + slot * 0.35, frame.y0 - 9, str(i + 1), TICK, color=MUTED, anchor="middle")
        point = (left + slot * 0.35, frame.y(together))
        if previous:
            figure.line(*previous, *point, PALETTE["coral"], 0.8)
        figure.circle(*point, 1.3, fill=PALETTE["coral"], title=f"PC1 to PC{i + 1}: {together:.1f} %")
        previous = point
    figure.text((frame.x0 + frame.x1) / 2, 3, "principal component", LABEL, color=MUTED, anchor="middle")
    return figure


def loading_heatmap(
    row_labels: Sequence[str], column_labels: Sequence[str], values: Sequence[Sequence[float]], *, title: str, width: float,
    row_links: Sequence[str | None] = (), cell: float = 9,
) -> Figure:
    """Features (rows) by components (columns): the loadings, coral for negative and teal for positive, the number in each cell."""
    if not row_labels or not column_labels:
        return _blank(title, width=width)
    left = min(max(max(len(label) for label in row_labels) * 0.58 * TICK + 8, 60), 200)
    cell_w = min((width - left - 12) / len(column_labels), 80)
    height = 56 + cell * len(row_labels)
    figure = Figure(width, height, title)
    figure.text(6, height - 11, title, TITLE, bold=True, color=INK)
    top = height - 36
    limit = max(abs(v) for row in values for v in row) or 1
    for j, label in enumerate(column_labels):
        figure.text(left + (j + 0.5) * cell_w, top + 3, label, TICK, color=INK, anchor="middle", bold=True)
    for i, label in enumerate(row_labels):
        y = top - (i + 1) * cell
        figure.text(left - 3, y + cell / 2 - 2, label, TICK, color=INK, anchor="end", href=row_links[i] if row_links else None)
        for j, value in enumerate(values[i]):
            figure.rect(left + j * cell_w, y, cell_w - 0.4, cell - 0.4, fill=diverging_color(value, limit),
                        title=f"{label}, {column_labels[j].split()[0]}: {value:+.3f}")
            figure.text(left + (j + 0.5) * cell_w, y + cell / 2 - 2, f"{value:+.2f}".replace("+0.", "+.").replace("-0.", "-."), TICK - 0.5,
                        color=INK, anchor="middle")
    figure.text(left, 6, f"colour scale: coral = negative, teal = positive, full colour at +-{format_number(limit)}", TICK, color=MUTED)
    return figure
