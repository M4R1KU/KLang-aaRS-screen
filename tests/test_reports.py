"""Run reports (core/reports): every run loads, its plate maps and ranked chart build and render to SVG and PDF; the control wells
are labelled from control_label. AARS_DB_PATH = scratch copy of a database of the current schema."""
import os
import xml.etree.ElementTree as ET
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)



from sqlalchemy import select
from sqlalchemy.orm import Session

from core.db import engine
from core.models import Run
from core.reports import BASELINE_VIEWS, build_plate_map, build_ranked, load_run_report, render_pdf

with Session(engine) as s:
    run_ids = list(s.scalars(select(Run.id).order_by(Run.id)))
    check("the copy has runs", len(run_ids) > 10, len(run_ids))
    failures, labels, with_baseline = [], set(), 0
    for run_id in run_ids:
        try:
            report = load_run_report(s, run_id)
            figures = [build_plate_map(report)]
            if report.has_baseline_activity:
                with_baseline += 1
                figures += [build_plate_map(report, baseline=view) for view in BASELINE_VIEWS]
            figures.append(build_ranked(report))
            for figure in figures:
                ET.fromstring(figure.to_svg())
            pdf = render_pdf(figures, title=f"run {run_id}", author=report.operator)
            assert pdf.startswith(b"%PDF")
            labels |= {w.sample for w in report.wells.values() if w.role == "wt_control"}
        except Exception as exc:  # noqa: BLE001
            failures.append((run_id, repr(exc)[:150]))
    check(f"all {len(run_ids)} runs: report, plate maps, ranked chart, SVG and PDF", not failures, failures[:3])
    check("some runs have the maps against the no-ncAA run", with_baseline > 0, with_baseline)
    check("wild-type control wells are labelled from control_label, not a synthetase", labels == {"sfGFP ctrl"}, labels)

finish()
