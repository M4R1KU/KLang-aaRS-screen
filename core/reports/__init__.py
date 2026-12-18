"""Publication-style run reports (plate map + ranked chart).

Each figure is built once as vector primitives (`Figure`) and rendered to
inline SVG for the web view and to PDF for download, so both are identical.
"""

from __future__ import annotations

import re

from core.reports.data import RunReport, load_run_report
from core.reports.figure import Figure
from core.reports.pdf import render_pdf
from core.reports.plate_map import BASELINE_VIEWS, DIFFERENCE, FOLD, build_plate_map
from core.reports.ranked import build_ranked

__all__ = [
    "BASELINE_VIEWS",
    "DIFFERENCE",
    "FOLD",
    "Figure",
    "RunReport",
    "build_plate_map",
    "build_ranked",
    "load_run_report",
    "render_pdf",
    "report_filename",
]


def report_filename(report: RunReport, kind: str) -> str:
    """e.g. 2026-09-18_Kan_plate_1_+BocK_plate_map.pdf"""
    stem = f"{report.run_date}_{report.plate_name}_{report.condition_label}_{kind}"
    return re.sub(r"[^A-Za-z0-9+.-]+", "_", stem).strip("_") + ".pdf"
