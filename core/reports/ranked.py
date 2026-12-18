"""Ranked horizontal-bar view of relative activity (one figure per run)."""

from __future__ import annotations

import math

from core.reports.data import RunReport, WellReport
from core.reports.figure import FIGURE_HEIGHT, FIGURE_WIDTH, MM, Figure
from core.reports.palette import PALETTE, bar_color

MAX_ROW_HEIGHT = 6 * MM


def _well_sort_key(well: str) -> tuple[str, int]:
    return well[0], int(well[1:])


def ranked_records(report: RunReport) -> list[WellReport]:
    records = [w for w in report.wells.values() if w.role == "assigned_construct" and w.relative_to_wt is not None]
    records.sort(key=lambda w: (-(w.relative_to_wt if w.relative_to_wt is not None else -1), _well_sort_key(w.well)))
    return records


def axis_ticks(x_max: float) -> tuple[list[float], int]:
    """Round tick values (0, 0.2, ... 1.0) and their decimal places."""
    step = 5.0
    for candidate in (0.1, 0.2, 0.25, 0.5, 1.0, 2.0, 5.0):
        if x_max / candidate <= 6:
            step = candidate
            break
    count = int(x_max / step + 1e-9)
    decimals = 2 if step == 0.25 else (1 if step < 1 else 0)
    return [round(i * step, 10) for i in range(count + 1)], decimals


def _footnotes(report: RunReport) -> list[str]:
    reads = f"{report.reads_per_well} same-well reads" if report.reads_per_well else "same-well reads"
    shaking = f" after {report.shaking_s:g} s shaking" if report.shaking_s is not None else ""
    lines = [f"n = 1 independent measurement; {reads}{shaking} (finite reads retained when OVER occurred)."]
    parts = []
    c, d = report.culture_volume_ul, report.diluent_volume_ul
    if c is not None and d is not None:
        parts.append(f"{c:g} uL culture + {d:g} uL diluent.")
        if c > 0:
            parts.append(f"Dilution factor {(c + d) / c:g} cancels in GFP/OD and WT normalization.")
    if report.path_length_cm is not None:
        parts.append(f"Path = {report.path_length_cm:.4f} cm.")
    if not report.od_normalized:
        parts.append("Not OD normalized: the plain fluorescence is used.")
    if parts:
        lines.append(" ".join(parts))
    return lines


def build_ranked(report: RunReport) -> Figure:
    width, height = FIGURE_WIDTH, FIGURE_HEIGHT
    fig = Figure(width, height, title=f"{report.title_stem} aaRS screen")
    black, dark_grey = PALETTE["black"], PALETTE["dark_grey"]
    light_grey, row_grey, ref = PALETTE["light_grey"], PALETTE["row_grey"], PALETTE["coral"]
    bar = bar_color(report.substrate_abbreviation, report.has_substrate)

    fig.text(3 * MM, height - 8 * MM, f"{report.title_stem} aaRS screen", size=10, bold=True, color=black)
    fig.text(
        3 * MM,
        height - 13 * MM,
        "GFP/OD600 (1-cm path), relative to same-plate sfGFP WT; ranked horizontal view",
        color=dark_grey,
    )

    records = ranked_records(report)
    if not records:
        fig.text(width / 2, height / 2, "No ranked constructs in this run.", size=8, color=dark_grey, anchor="middle")
        return fig

    count = len(records)
    panel_count = 3 if count > 60 else 2
    per_panel = math.ceil(count / panel_count)
    outer, gap = 3 * MM, 2 * MM
    panel_width = (width - 2 * outer - (panel_count - 1) * gap) / panel_count
    top = height - 21 * MM
    bottom = 22.5 * MM
    row_h = min((top - bottom) / per_panel, MAX_ROW_HEIGHT)
    plot_bottom = top - per_panel * row_h
    x_max = max(1.05, max((r.relative_to_wt or 0) for r in records) * 1.08)

    for p in range(panel_count):
        panel = records[p * per_panel : (p + 1) * per_panel]
        if not panel:
            continue
        px = outer + p * (panel_width + gap)
        label_width = 27 * MM if panel_count == 3 else 35 * MM
        plot_left = px + label_width
        plot_right = px + panel_width - 6 * MM
        plot_width = plot_right - plot_left

        fig.text(px + 0.5 * MM, height - 18 * MM, f"Ranks {p * per_panel + 1}-{p * per_panel + len(panel)}", bold=True, color=black)
        # stripes first so they never cover the gridlines or the WT line
        for i in range(1, len(panel), 2):
            fig.rect(px, top - (i + 1) * row_h, panel_width, row_h, fill=row_grey)
        ticks, decimals = axis_ticks(x_max)
        for tick in ticks:
            tx = plot_left + plot_width * tick / x_max
            fig.line(tx, plot_bottom, tx, top, light_grey, 0.25)
            fig.text(tx, plot_bottom - 3.5 * MM, f"{tick:.{decimals}f}", color=dark_grey, anchor="middle")
        wt_x = plot_left + plot_width / x_max
        fig.line(wt_x, plot_bottom, wt_x, top, ref, 0.8, dash=(2.3, 1.8))

        for i, record in enumerate(panel):
            y = top - (i + 0.5) * row_h
            rank = p * per_panel + i + 1
            fig.text(
                plot_left - 1.0 * MM,
                y - 1.7,
                f"{rank} {record.sample} {record.well}",
                color=black,
                anchor="end",
                href=f"/synthetases/{record.synthetase_id}" if record.synthetase_id else None,
            )
            value = record.relative_to_wt or 0
            bw = max(0.45 * MM, value / x_max * plot_width)
            bh = min(2.6 * MM, row_h * 0.55)
            tip = f"{record.well} · {record.sample}: {value:.3f}"
            if record.gfp_partially_saturated:
                n = record.valid_gfp_reads_n
                tip += f"\nGFP partially saturated ({n} finite reads used)" if n is not None else "\nGFP partially saturated"
            fig.rect(plot_left, y - bh / 2, bw, bh, fill=bar, title=tip)
            marker = "*" if record.gfp_partially_saturated else ""
            fig.text(min(plot_left + bw + 0.8 * MM, px + panel_width - 9 * MM), y - 1.6, f"{value:.3f}{marker}", color=black)

    fig.text(width / 2, plot_bottom - 7.0 * MM, "Relative GFP/OD600", bold=True, color=black, anchor="middle")
    lines = _footnotes(report)
    if any(r.gfp_partially_saturated for r in records):
        lines.append("* GFP partially saturated: OVER reads excluded, value from the remaining finite reads.")
    for i, line in enumerate(lines):
        fig.text(3 * MM, 8 * MM - i * 3.5 * MM, line, color=dark_grey)
    return fig
