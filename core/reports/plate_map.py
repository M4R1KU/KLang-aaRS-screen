"""96-well relative-activity plate maps (per run): the activity relative to the sfGFP WT, and the activity relative to the
plate's no-ncAA run as a fold change or as a difference."""

from __future__ import annotations

import math

from core.reports.data import RunReport, WellReport
from core.reports.figure import FIGURE_HEIGHT, FIGURE_WIDTH, MM, Figure
from core.reports.palette import PALETTE, activity_color, text_color_on

ROWS = "ABCDEFGH"
COLS = range(1, 13)

# The two maps against the plate's no-ncAA run (the `baseline` of build_plate_map).
FOLD, DIFFERENCE = "fold", "difference"
BASELINE_VIEWS = (DIFFERENCE, FOLD)  # the first is the default view of the run page

# The fold change over the no-ncAA run is drawn on a log scale from 1x (no change, white) to FOLD_MAX (darkest).
FOLD_MAX = 100.0
FOLD_TICKS = (1, 3, 10, 30, 100)


def _fold_position(fold: float) -> float:
    """Position of a fold change on the 0-1 colour scale (log; at or below 1x it is 0, at or above FOLD_MAX it is 1)."""
    return max(0.0, min(1.0, math.log10(max(fold, 1.0)) / math.log10(FOLD_MAX)))


def _fold_text(fold: float) -> str:
    """A fold change in as few characters as keep it readable inside a well."""
    return f"{fold:.2f}" if fold < 10 else f"{fold:.1f}" if fold < 100 else f"{fold:.0f}"


def _value(record: WellReport | None, baseline: str | None) -> float | None:
    """The number a well is drawn with in the map of `baseline` (None = the activity relative to the WT)."""
    if record is None:
        return None
    if baseline == FOLD:
        return record.relative_to_no_ncaa
    if baseline == DIFFERENCE:
        return record.relative_to_wt_minus_no_ncaa
    return record.relative_to_wt


def _label_lines(label: str) -> list[str]:
    if " " in label and len(label) > 6:  # e.g. the control label "sfGFP ctrl"
        left, right = label.split(" ", 1)
        return [left, right]
    if "-" in label and len(label) > 6:
        left, right = label.split("-", 1)
        return [left + "-", right]
    return [label]


def _tooltip(well: str, record: WellReport | None, baseline: str | None, *, per_1cm: bool = True, od_normalized: bool = True) -> str:
    """`per_1cm`: the run has a path length (a Spark run); without one (VarioSkan) GFP/OD600 is over the raw OD600.
    `od_normalized` False: the run had no absorbance, the value is the plain fluorescence."""
    if record is None:
        return well
    lines = [f"{well}" + (f" · {record.sample}" if record.sample else "")]
    if record.role == "path_control":
        lines.append("path-length control")
    elif record.relative_to_wt is not None:
        if baseline == FOLD and record.relative_to_no_ncaa is not None:
            lines.append(f"over no-ncAA run: {record.relative_to_no_ncaa:.2f}x")
        if baseline == DIFFERENCE and record.relative_to_wt_minus_no_ncaa is not None:
            lines.append(f"minus no-ncAA run: {record.relative_to_wt_minus_no_ncaa:.3f}")
        lines.append(f"relative to WT: {record.relative_to_wt:.3f}")
        if record.gfp_per_od600_1cm is not None:
            if od_normalized:
                lines.append(f"GFP/OD600 ({'1 cm' if per_1cm else 'raw OD600'}): {record.gfp_per_od600_1cm:.2f}")
            else:
                lines.append(f"GFP (plain RFU, not OD normalized): {record.gfp_per_od600_1cm:.2f}")
        if record.gfp_partially_saturated:
            lines.append("GFP partially saturated (OVER reads excluded)")
    return "\n".join(lines)


def _footer(report: RunReport) -> str:
    parts = []
    if report.path_length_cm is not None:
        parts.append(f"path = {report.path_length_cm:.4f} cm")
    if not report.od_normalized:
        parts.append("not OD normalized (plain fluorescence)")
    if report.culture_volume_ul is not None and report.diluent_volume_ul is not None:
        parts.append(
            f"{report.culture_volume_ul:g} uL culture + {report.diluent_volume_ul:g} uL diluent; "
            "ratio unchanged by dilution"
        )
    return " | ".join(parts)


def build_plate_map(report: RunReport, *, baseline: str | None = None) -> Figure:
    """The plate map of the activity relative to the sfGFP WT or, with `baseline`, of the activity against the same well in
    the plate's no-ncAA run: FOLD (the ratio, relative_to_no_ncaa) or DIFFERENCE (relative_to_wt_minus_no_ncaa)."""
    if baseline not in (None, *BASELINE_VIEWS):
        raise ValueError(f"unknown baseline view {baseline!r}")
    width, height = FIGURE_WIDTH, FIGURE_HEIGHT
    kind = {
        None: "relative activity map",
        FOLD: "activity relative to no-ncAA map",
        DIFFERENCE: "activity minus no-ncAA map",
    }[baseline]
    fig = Figure(width, height, title=f"{report.title_stem} {kind}")
    black, dark_grey = PALETTE["black"], PALETTE["dark_grey"]
    light_grey, path_grey = PALETTE["light_grey"], PALETTE["path_grey"]

    fig.text(2 * MM, height - 8 * MM, f"{report.title_stem} {kind}", size=10, bold=True, color=black)
    run_of = f" of {report.baseline_label}" if report.baseline_label else ""
    if baseline == FOLD:
        subtitle = (
            f"Relative GFP/OD600 over the same well in the no-ncAA run{run_of}"
            "; 1x = no change; fixed log 1-100x teal scale; values outside are printed and color-clipped"
        )
    elif baseline == DIFFERENCE:
        subtitle = (
            f"Relative GFP/OD600 minus the same well in the no-ncAA run{run_of}"
            "; 0 = no change; fixed 0-1 teal scale; values outside are printed and color-clipped"
        )
    else:
        subtitle = "Relative GFP/OD600; sfGFP WT = 1.00; fixed 0-1 teal scale; values >1 are printed and color-clipped"
    fig.text(2 * MM, height - 13 * MM, subtitle, color=dark_grey)
    if any(w.gfp_partially_saturated for w in report.wells.values()):
        fig.circle(width - 30 * MM, height - 12.2 * MM, 1.0 * MM, fill=PALETTE["light_coral"], stroke=PALETTE["coral"], stroke_width=0.3)
        fig.text(width - 28 * MM, height - 13 * MM, "partially saturated GFP", color=dark_grey)

    x0, y0 = 22 * MM, 115 * MM
    x_pitch, y_pitch = 13.1 * MM, 12.4 * MM
    radius = 5.7 * MM

    for ci, col in enumerate(COLS):
        fig.text(x0 + ci * x_pitch, y0 + 8 * MM, str(col), bold=True, color=black, anchor="middle")
    for ri, row_name in enumerate(ROWS):
        fig.text(x0 - 8 * MM, y0 - ri * y_pitch - 2.0, row_name, bold=True, color=black, anchor="middle")

    for ri, row_name in enumerate(ROWS):
        for ci, col in enumerate(COLS):
            well = f"{row_name}{col}"
            record = report.wells.get(well)
            x, y = x0 + ci * x_pitch, y0 - ri * y_pitch
            value = _value(record, baseline)
            label = number = ""
            if record is not None and record.role == "path_control":
                # Nominally empty path-length wells stay unlabeled in the figure.
                fill, stroke = path_grey, light_grey
            elif record is None or record.role == "unmeasured" or value is None:
                fill, stroke = PALETTE["white"], light_grey
            else:
                fill, stroke = activity_color(_fold_position(value) if baseline == FOLD else value), dark_grey
                label, number = record.sample or "", _fold_text(value) if baseline == FOLD else f"{value:.3f}"
            href = f"/synthetases/{record.synthetase_id}" if record and record.synthetase_id and label else None
            fig.circle(x, y, radius, fill=fill, stroke=stroke, stroke_width=0.35, title=_tooltip(well, record, baseline, per_1cm=report.path_length_cm is not None, od_normalized=report.od_normalized), href=href)
            if not label:
                continue
            color = text_color_on(fill)
            lines = _label_lines(label)
            if len(lines) == 2:
                fig.text(x, y + 2.2 * MM, lines[0], bold=True, color=color, anchor="middle")
                fig.text(x, y - 0.1 * MM, lines[1], bold=True, color=color, anchor="middle")
            else:
                fig.text(x, y + 1.1 * MM, lines[0], bold=True, color=color, anchor="middle")
            fig.text(x, y - (3.0 if len(lines) == 2 else 2.4) * MM, number, color=color, anchor="middle")
            if record.gfp_partially_saturated:
                fig.circle(x + 4.2 * MM, y + 4.0 * MM, 1.0 * MM, fill=PALETTE["light_coral"], stroke=PALETTE["coral"], stroke_width=0.3)

    # colour bar: fixed scale (0-1, or 1-100x on a log axis)
    bar_x, bar_y, bar_w, bar_h = 43 * MM, 12 * MM, 96 * MM, 3 * MM
    steps = 100
    for i in range(steps):
        fig.rect(bar_x + i * bar_w / steps, bar_y, bar_w / steps + 0.2, bar_h, fill=activity_color(i / (steps - 1)))
    if baseline == FOLD:
        ticks = [(_fold_position(t), f"{t}x") for t in FOLD_TICKS]
    else:
        ticks = [(i / 5, f"{i / 5:.1f}") for i in range(6)]
    for position, text in ticks:
        fig.text(bar_x + position * bar_w, bar_y - 3.3 * MM, text, color=black, anchor="middle")
    bar_title = {None: "Relative GFP/OD600", FOLD: "Fold change over no-ncAA", DIFFERENCE: "Relative GFP/OD600 minus no-ncAA"}[baseline]
    fig.text(bar_x + bar_w / 2, bar_y + 5 * MM, bar_title, bold=True, color=black, anchor="middle")
    fig.text(width - 2 * MM, 2 * MM, _footer(report), color=dark_grey, anchor="end")
    return fig
