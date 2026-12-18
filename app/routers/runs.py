from __future__ import annotations

import io

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.deps import get_db
from app.schemas import RunDetail, RunOut, RunUploadResult
from core.models import PlateWell, Run, WellMeasurement
from core.run_ingest import DEFAULT_INCUBATION, DEFAULT_MEDIA, DEFAULT_PLATE_READER, RunIngestError, ingest_plate_reader_run

router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("", response_model=list[RunOut])
def list_runs(
    plate_id: int | None = None,
    substrate_id: int | None = None,
    db: Session = Depends(get_db),
):
    stmt = select(Run)
    if plate_id is not None:
        stmt = stmt.where(Run.plate_id == plate_id)
    if substrate_id is not None:
        stmt = stmt.where(Run.substrate_id == substrate_id)
    stmt = stmt.order_by(Run.run_date.desc(), Run.id.desc())
    return db.scalars(stmt).all()


@router.get("/{run_id}", response_model=RunDetail)
def get_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(
        Run,
        run_id,
        options=[
            selectinload(Run.measurements).selectinload(WellMeasurement.plate_well).selectinload(PlateWell.synthetase),
            selectinload(Run.measurements).selectinload(WellMeasurement.reads),
        ],
    )
    if run is None:
        raise HTTPException(404, "Run not found")
    return run_detail_dict(run)


def run_detail_dict(run: Run) -> dict:
    measurements = []
    for m in run.measurements:
        measurements.append(
            {
                "id": m.id,
                "well": m.plate_well.well,
                "role": m.plate_well.role,
                "control_label": m.plate_well.control_label,
                "synthetase": m.plate_well.synthetase,
                "gfp_mean_rfu": m.gfp_mean_rfu,
                "gfp_sd_rfu": m.gfp_sd_rfu,
                "od600_mean": m.od600_mean,
                "od600_sd": m.od600_sd,
                "od600_1cm": m.od600_1cm,
                "gfp_per_od600_1cm": m.gfp_per_od600_1cm,
                "relative_to_wt": m.relative_to_wt,
                "relative_to_no_ncaa": m.relative_to_no_ncaa,
                "relative_to_wt_minus_no_ncaa": m.relative_to_wt_minus_no_ncaa,
                "gfp_partially_saturated": bool(m.gfp_partially_saturated),
                "in_analysis_set": bool(m.in_analysis_set),
                "comment": m.comment,
                "reads": [
                    {
                        "read_kind": r.read_kind,
                        "values": r.values,
                        "over_flags": r.over_flags,
                    }
                    for r in sorted(m.reads, key=lambda r: r.read_kind)
                ],
            }
        )
    measurements.sort(key=lambda m: (m["well"][0], int(m["well"][1:])))
    return {
        "id": run.id,
        "plate_id": run.plate_id,
        "substrate_id": run.substrate_id,
        "condition_label": run.condition_label,
        "run_date": run.run_date,
        "operator": run.operator,
        "source_filename": run.source_filename,
        "stored_filename": run.stored_filename,
        "path_length_cm_used": run.path_length_cm_used,
        "wt_gfp_per_od600_1cm": run.wt_gfp_per_od600_1cm,
        "culture_volume_ul": run.culture_volume_ul,
        "diluent_volume_ul": run.diluent_volume_ul,
        "dilution_factor": run.dilution_factor,
        "ncaa_concentration_mm": run.ncaa_concentration_mm,
        "media": run.media,
        "incubation_time": run.incubation_time,
        "plate_reader": run.plate_reader,
        "notes": run.notes,
        "baseline_run_id": run.baseline_run_id,
        "od_normalized": any(m["od600_mean"] is not None for m in measurements),
        "imported_at": run.imported_at,
        "measurements": measurements,
    }


@router.post("", response_model=RunUploadResult, status_code=201)
async def upload_run(
    plate_id: int = Form(...),
    substrate_id: int | None = Form(None),
    condition_label: str = Form(...),
    run_date: str = Form(...),
    operator: str | None = Form(None),
    culture_volume_ul: float | None = Form(None),
    diluent_volume_ul: float | None = Form(None),
    ncaa_concentration_mm: float | None = Form(None),  # stored as given
    media: str = Form(DEFAULT_MEDIA),  # "14 aa AI" (default), "2xYT" or "TB"
    incubation_time: str = Form(DEFAULT_INCUBATION),  # "16-32 h" (default) or "32-54 h": the expression time with the ncAA; the automatic baseline has the same one
    plate_reader: str = Form(DEFAULT_PLATE_READER),  # "Spark" (default: Tecan "Result sheet" export) or "VarioSkan" (absorbance sheet, then fluorescence sheet)
    layout_mirrored: bool = Form(False),
    include_in_analysis: bool = Form(True),  # start the assigned_construct measurements with the flag set
    allow_unusual_path: bool = Form(False),  # store the run although its path length is outside 0.25-1 cm (96-well plates)
    baseline_run_id: int | None = Form(None),  # the no-ncAA run (same plate, same plate reader) to normalize against; none: the plate's most recent one
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    contents = await file.read()
    try:
        result = ingest_plate_reader_run(
            db,
            plate_id=plate_id,
            substrate_id=substrate_id,
            condition_label=condition_label,
            run_date=run_date,
            operator=operator,
            culture_volume_ul=culture_volume_ul,
            diluent_volume_ul=diluent_volume_ul,
            ncaa_concentration_mm=ncaa_concentration_mm,
            media=media,
            incubation_time=incubation_time,
            plate_reader=plate_reader,
            layout_mirrored=layout_mirrored,
            include_in_analysis=include_in_analysis,
            allow_unusual_path=allow_unusual_path,
            baseline_run_id=baseline_run_id,
            filename=file.filename,
            file_bytes=io.BytesIO(contents),
        )
    except RunIngestError as exc:
        status = 404 if "not found" in str(exc) else 422
        raise HTTPException(status, str(exc)) from exc

    return RunUploadResult(
        run=result.run,
        wells_measured=result.wells_measured,
        path_before_cm=result.path_before_cm,
        path_after_cm=result.path_after_cm,
        path_used_by_row_cm=result.path_used_by_row_cm,
        wt_by_row=result.wt_by_row,
    )
