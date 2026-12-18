"""PDF downloads of the run reports (same figures as shown on the run page)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.deps import get_db
from core.reports import (
    BASELINE_VIEWS,
    FOLD,
    RunReport,
    build_plate_map,
    build_ranked,
    load_run_report,
    render_pdf,
    report_filename,
)

router = APIRouter(tags=["reports"])


def _report_or_404(db: Session, run_id: int) -> RunReport:
    report = load_run_report(db, run_id)
    if report is None:
        raise HTTPException(404, "Run not found")
    return report


def _pdf_response(report: RunReport, kind: str, figures: list) -> Response:
    data = render_pdf(
        figures,
        title=f"{report.run_date} {report.title_stem} {kind.replace('_', ' ')}",
        author=report.operator,
    )
    filename = report_filename(report, kind)
    return Response(
        content=data,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/runs/{run_id}/report.pdf")
def full_report(run_id: int, db: Session = Depends(get_db)):
    report = _report_or_404(db, run_id)
    figures = [build_plate_map(report)]
    if report.has_baseline_activity:
        figures += [build_plate_map(report, baseline=view) for view in BASELINE_VIEWS]
    return _pdf_response(report, "report", [*figures, build_ranked(report)])


@router.get("/runs/{run_id}/report/plate-map.pdf")
def plate_map_report(run_id: int, db: Session = Depends(get_db)):
    report = _report_or_404(db, run_id)
    return _pdf_response(report, "plate_map", [build_plate_map(report)])


@router.get("/runs/{run_id}/report/plate-map-no-ncaa.pdf")
def plate_map_no_ncaa_report(run_id: int, view: str = FOLD, db: Session = Depends(get_db)):
    """The plate map against the no-ncAA run: `view` = fold (default) or difference."""
    if view not in BASELINE_VIEWS:
        raise HTTPException(422, f"view must be one of: {', '.join(BASELINE_VIEWS)}")
    report = _report_or_404(db, run_id)
    if not report.has_baseline_activity:
        raise HTTPException(404, "This run has no activity relative to a no-ncAA run")
    return _pdf_response(report, f"plate_map_{view}_no_ncaa", [build_plate_map(report, baseline=view)])


@router.get("/runs/{run_id}/report/ranked.pdf")
def ranked_report(run_id: int, db: Session = Depends(get_db)):
    report = _report_or_404(db, run_id)
    return _pdf_response(report, "ranked", [build_ranked(report)])
