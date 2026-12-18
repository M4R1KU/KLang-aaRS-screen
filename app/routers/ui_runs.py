"""Page data of the run page and the upload form, and the run actions (analysis set, delete, upload), for the SolidJS frontend."""

from __future__ import annotations

import io

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session, contains_eager, selectinload

from app.deps import get_db
from core.appsettings import get
from app.routers.runs import run_detail_dict
from core.models import Plate, PlateWell, Run, Substrate, Synthetase, WellMeasurement
from core.plate_editor import plate_color, plate_problems
from core.plate_view import build_plate_view
from core.queries import run_analysis_states
from core.reports import BASELINE_VIEWS, build_plate_map, build_ranked, load_run_report
from core.run_ingest import (
    DEFAULT_INCUBATION,
    DEFAULT_MEDIA,
    INCUBATION_TIMES,
    DEFAULT_PLATE_READER,
    MEDIA,
    NO_NCAA_LABEL,
    PLATE_READERS,
    BaselineError,
    RunIngestError,
    baseline_candidates,
    find_baseline_run,
    ingest_plate_reader_run,
    set_run_baseline,
)

router = APIRouter(prefix="/api/ui/runs", tags=["ui"])


@router.get("")
def run_list(
    q: str | None = None,
    plate: str | None = None,
    kind: str | None = None,
    media: str | None = None,
    plate_reader: str | None = None,
    analysis: str | None = None,
    db: Session = Depends(get_db),
):
    """The runs for the table of the runs page, newest first. `q` searches the plate, substrate, condition, file name and operator; `kind` = "ncaa" (runs with a substrate) or
    "baseline" (no-ncAA runs); `analysis` = "all" / "partial" / "none": whether the construct wells of the run are in the analysis set."""
    stmt = select(Run).join(Plate, Plate.id == Run.plate_id).outerjoin(Substrate, Substrate.id == Run.substrate_id).options(contains_eager(Run.plate), contains_eager(Run.substrate))
    if q and q.strip():
        like = f"%{q.strip()}%"
        stmt = stmt.where(
            Plate.name.ilike(like) | Run.condition_label.ilike(like) | Run.source_filename.ilike(like) | Run.operator.ilike(like)
            | Substrate.abbreviation.ilike(like) | Substrate.full_name.ilike(like)
        )
    if plate and plate.isdigit():
        stmt = stmt.where(Run.plate_id == int(plate))
    if kind == "ncaa":
        stmt = stmt.where(Run.substrate_id.is_not(None))
    elif kind == "baseline":
        stmt = stmt.where(Run.substrate_id.is_(None))
    if media:
        stmt = stmt.where(Run.media == media)
    if plate_reader:
        stmt = stmt.where(Run.plate_reader == plate_reader)
    runs = db.scalars(stmt.order_by(Run.run_date.desc(), Run.id.desc())).all()

    ids = [r.id for r in runs]
    states = run_analysis_states(db, ids)
    if analysis in ("all", "partial", "none"):
        runs = [r for r in runs if states.get(r.id, "none") == analysis]  # a run without construct measurements counts as "none"
        ids = [r.id for r in runs]
    # per run: how many construct wells were measured and the best of them relative to the wild type
    constructs: dict[int, dict] = {}
    for run_id, name, relative in db.execute(
        select(WellMeasurement.run_id, Synthetase.name, WellMeasurement.relative_to_wt)
        .join(PlateWell, PlateWell.id == WellMeasurement.plate_well_id)
        .join(Synthetase, Synthetase.id == PlateWell.synthetase_id)
        .where(WellMeasurement.run_id.in_(ids), PlateWell.role == "assigned_construct")
    ):
        entry = constructs.setdefault(run_id, {"n": 0, "best": None, "best_name": None})
        entry["n"] += 1
        if relative is not None and (entry["best"] is None or relative > entry["best"]):
            entry["best"], entry["best_name"] = relative, name
    return {
        "total": db.scalar(select(func.count()).select_from(Run)),
        "plates": [{"id": pid, "name": name, "color": plate_color(color)} for pid, name, color in db.execute(select(Plate.id, Plate.name, Plate.color).where(Plate.id.in_(select(Run.plate_id))).order_by(Plate.name))],
        "media_options": list(db.scalars(select(Run.media).distinct().order_by(Run.media))),
        "plate_reader_options": list(db.scalars(select(Run.plate_reader).distinct().order_by(Run.plate_reader))),
        "items": [
            {
                "id": r.id,
                "run_date": r.run_date,
                "plate_id": r.plate_id,
                "plate_name": r.plate.name,
                "plate_color": plate_color(r.plate.color),
                "substrate_id": r.substrate_id,
                "substrate_label": None if r.substrate is None else r.substrate.abbreviation or r.substrate.full_name,
                "condition_label": r.condition_label,
                "ncaa_concentration_mm": r.ncaa_concentration_mm,
                "media": r.media,
                "incubation_time": r.incubation_time,
                "plate_reader": r.plate_reader,
                "operator": r.operator,
                "source_filename": r.source_filename,
                "n_constructs": constructs.get(r.id, {}).get("n", 0),
                "best_relative_to_wt": constructs.get(r.id, {}).get("best"),
                "best_synthetase": constructs.get(r.id, {}).get("best_name"),
                "analysis": states.get(r.id),
            }
            for r in runs
        ],
    }


@router.get("/upload-form")
def upload_form(db: Session = Depends(get_db)):
    """What the upload form offers: the plates (with a miniature of their layout), the media, the incubation times and the plate
    readers, and the no-ncAA runs a new run can be normalized against (the form shows those of the chosen plate and plate reader)."""
    control_runs = db.scalars(select(Run).where(Run.substrate_id.is_(None)).order_by(Run.plate_id, Run.run_date.desc(), Run.id.desc())).all()
    plates = db.scalars(
        select(Plate).where(Plate.show_in_upload == 1).order_by(Plate.name).options(selectinload(Plate.wells).selectinload(PlateWell.synthetase).selectinload(Synthetase.parent_scaffold))
    ).all()
    run_stats = {plate_id: (n, last) for plate_id, n, last in db.execute(select(Run.plate_id, func.count(Run.id), func.max(Run.run_date)).group_by(Run.plate_id))}
    return {
        "plates": [
            {
                "id": p.id,
                "name": p.name,
                "abbreviation": p.abbreviation,
                "color": plate_color(p.color),
                "n_wells": len(p.wells),
                "problems": plate_problems(p),  # why a run cannot be uploaded to the plate yet (empty = ready)
                "n_runs": run_stats.get(p.id, (0, None))[0],
                "last_run": run_stats.get(p.id, (0, None))[1],
                # the layout in miniature: row by row, [kind, colour of the organism or null]
                "cells": [[[c.kind, c.color] for c in row] for row in build_plate_view(p.wells).rows],
            }
            for p in plates
        ],
        "media_options": list(MEDIA),
        "default_media": get("upload.media"),
        "plate_reader_options": list(PLATE_READERS),
        "default_plate_reader": get("upload.plate_reader"),
        "incubation_options": list(INCUBATION_TIMES),
        "default_incubation": get("upload.incubation_time"),
        "default_ncaa_concentration_mm": get("upload.ncaa_concentration_mm"),
        "control_runs": [_control_run_dict(r) for r in control_runs],
    }


def _control_run_dict(run: Run) -> dict:
    """A no-ncAA run as an option of the baseline pickers."""
    return {
        "id": run.id,
        "plate_id": run.plate_id,
        "run_date": run.run_date,
        "media": run.media,
        "incubation_time": run.incubation_time,
        "plate_reader": run.plate_reader,
        "source_filename": run.source_filename,
    }


@router.post("/upload")
async def upload(
    plate_id: int = Form(...),
    substrate_id: str = Form(""),
    condition_label: str = Form(...),
    run_date: str = Form(...),
    operator: str = Form(""),
    culture_volume_ul: str = Form(""),
    diluent_volume_ul: str = Form(""),
    ncaa_concentration_mm: str = Form(""),
    media: str = Form(DEFAULT_MEDIA),
    incubation_time: str = Form(DEFAULT_INCUBATION),
    plate_reader: str = Form(DEFAULT_PLATE_READER),
    layout_mirrored: str = Form(""),
    include_in_analysis: str = Form(""),  # a checkbox: absent when unchecked
    allow_unusual_path: str = Form(""),  # a checkbox: absent when unchecked
    baseline_choice: str = Form("auto"),  # what to normalize against: "auto" (the plate's most recent no-ncAA run, stored on the run), "existing" (baseline_run_id) or "upload" (control_file)
    baseline_run_id: str = Form(""),
    control_file: UploadFile | None = File(None),  # the no-ncAA run to store first and normalize against ("upload")
    control_run_date: str = Form(""),
    control_layout_mirrored: str = Form(""),  # a checkbox: absent when unchecked
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    contents = await file.read()
    is_ncaa_run = bool(substrate_id)
    if baseline_choice not in ("auto", "existing", "upload"):
        raise HTTPException(400, f"unknown baseline choice '{baseline_choice}'")
    if baseline_choice != "auto" and not is_ncaa_run:
        raise HTTPException(400, "A run without a substrate is a baseline itself: leave the choice at the automatic one")
    if baseline_choice == "existing" and not baseline_run_id:
        raise HTTPException(400, "Choose the no-ncAA run to normalize against")
    if baseline_choice == "upload" and (control_file is None or not control_file.filename):
        raise HTTPException(400, "Choose the xlsx file of the no-ncAA run to upload and normalize against")
    if baseline_choice == "upload" and not control_run_date:
        raise HTTPException(400, "Enter the date of the no-ncAA run to upload")
    common = dict(
        plate_id=plate_id,
        operator=operator or None,
        culture_volume_ul=float(culture_volume_ul) if culture_volume_ul else None,
        diluent_volume_ul=float(diluent_volume_ul) if diluent_volume_ul else None,
        media=media or DEFAULT_MEDIA,
        incubation_time=incubation_time or DEFAULT_INCUBATION,
        plate_reader=plate_reader or DEFAULT_PLATE_READER,
        include_in_analysis=bool(include_in_analysis),
        allow_unusual_path=bool(allow_unusual_path),
        commit=False,  # the no-ncAA run (if uploaded) and this run are stored together or not at all
    )
    try:
        control = None
        if baseline_choice == "upload":
            control = ingest_plate_reader_run(
                db,
                **common,
                substrate_id=None,
                condition_label=NO_NCAA_LABEL,
                run_date=control_run_date,
                layout_mirrored=bool(control_layout_mirrored),
                filename=control_file.filename,
                file_bytes=io.BytesIO(await control_file.read()),
            )
        result = ingest_plate_reader_run(
            db,
            **common,
            substrate_id=int(substrate_id) if substrate_id else None,
            condition_label=condition_label,
            run_date=run_date,
            ncaa_concentration_mm=float(ncaa_concentration_mm) if ncaa_concentration_mm else None,
            layout_mirrored=bool(layout_mirrored),
            baseline_run_id=control.run.id if control is not None else (int(baseline_run_id) if baseline_choice == "existing" else None),
            filename=file.filename,
            file_bytes=io.BytesIO(contents),
        )
        db.commit()
    except (RunIngestError, ValueError) as exc:  # a bad file, plate or number (RunIngestError is a ValueError)
        db.rollback()
        prefix = "The no-ncAA run: " if control is None and baseline_choice == "upload" else ""
        raise HTTPException(400, f"{prefix}{exc}") from exc
    db.refresh(result.run)
    run = result.run
    baseline = find_baseline_run(db, run)
    return {
        "run": {
            "id": run.id,
            "plate_name": run.plate.name,
            "plate_reader": run.plate_reader,
            "path_length_cm_used": run.path_length_cm_used,
            "wt_gfp_per_od600_1cm": run.wt_gfp_per_od600_1cm,
            "notes": run.notes,
            "od_normalized": any(m.od600_mean is not None for m in run.measurements),
        },
        "baseline": None if baseline is None else {"id": baseline.id, "run_date": baseline.run_date, "uploaded": control is not None, "chosen": baseline_choice == "existing"},
        "wells_measured": result.wells_measured,
        # only when the rows differ (a path control limited to some rows): else the one path length says it all
        "path_by_row": list(result.path_used_by_row_cm.items()) if len(set(result.path_used_by_row_cm.values())) > 1 else None,
        "wt_by_row": list(result.wt_by_row.items()) if len(set(result.wt_by_row.values())) > 1 else None,
    }


@router.get("/{run_id}")
def run_page(run_id: int, db: Session = Depends(get_db)):
    run = db.get(
        Run,
        run_id,
        options=[selectinload(Run.measurements).selectinload(WellMeasurement.plate_well).selectinload(PlateWell.synthetase), selectinload(Run.plate)],
    )
    if run is None:
        raise HTTPException(404, "Run not found")
    detail = run_detail_dict(run)
    report = load_run_report(db, run_id)
    measurements = []
    for m in detail["measurements"]:
        synthetase = m["synthetase"]
        measurements.append({**{k: v for k, v in m.items() if k != "reads"}, "synthetase": None if synthetase is None else {"id": synthetase.id, "name": synthetase.name}})
    return {
        "run": {k: v for k, v in detail.items() if k != "measurements"},
        "plate_name": run.plate.name,
        "plate_color": plate_color(run.plate.color),
        "measurements": measurements,
        "plate_map_svg": build_plate_map(report).to_svg(),
        "incubation_options": list(INCUBATION_TIMES),
        "baseline_run_id": report.baseline_run_id,
        "baseline_label": report.baseline_label,
        # the no-ncAA runs the run can be normalized against: those of the plate that the same plate reader measured, and its current baseline
        # (also when another reader measured it: runs stored before the reader was checked); empty for a no-ncAA run, which is a baseline itself
        "baseline_options": [_control_run_dict(r) for r in _baseline_options(db, run)],
        "baseline_maps": {view: build_plate_map(report, baseline=view).to_svg() for view in BASELINE_VIEWS} if report.has_baseline_activity else None,
        "ranked_svg": build_ranked(report).to_svg(),
        "analysis_state": run_analysis_states(db, [run_id]).get(run_id),
    }


def _baseline_options(db: Session, run: Run) -> list[Run]:
    options = baseline_candidates(db, run)
    current = find_baseline_run(db, run)
    if current is not None and current.id not in {r.id for r in options}:
        options.append(current)
    return options


@router.post("/{run_id}/baseline")
def set_baseline(run_id: int, baseline_run_id: int = Form(...), db: Session = Depends(get_db)):
    """Choose the no-ncAA run the run is normalized against and recalculate its values."""
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    try:
        set_run_baseline(db, run, baseline_run_id)
    except (BaselineError, ValueError) as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    db.commit()
    return {"baseline_run_id": run.baseline_run_id}


@router.post("/{run_id}/incubation")
def set_incubation_time(run_id: int, incubation_time: str = Form(...), db: Session = Depends(get_db)):
    """Set the incubation time of the run (one of the two brackets). Nothing is recalculated: the baseline of the run stays as it is."""
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    if incubation_time not in INCUBATION_TIMES:
        raise HTTPException(400, f"incubation_time must be one of {', '.join(INCUBATION_TIMES)} (got '{incubation_time}')")
    run.incubation_time = incubation_time
    db.commit()
    return {"incubation_time": run.incubation_time}


@router.post("/{run_id}/analysis")
def set_analysis(run_id: int, included: int = Form(...), db: Session = Depends(get_db)):
    """Set in_analysis_set on every assigned_construct measurement of the run."""
    if db.get(Run, run_id) is None:
        raise HTTPException(404, "Run not found")
    ids = db.scalars(
        select(WellMeasurement.id)
        .join(PlateWell, PlateWell.id == WellMeasurement.plate_well_id)
        .where(WellMeasurement.run_id == run_id, PlateWell.role == "assigned_construct")
    ).all()
    if ids:
        db.execute(update(WellMeasurement).where(WellMeasurement.id.in_(ids)).values(in_analysis_set=1 if included else 0))
    db.commit()
    return {"analysis_state": run_analysis_states(db, [run_id]).get(run_id)}


@router.post("/{run_id}/measurements/{measurement_id}/analysis")
def set_measurement_analysis(run_id: int, measurement_id: int, included: int = Form(...), db: Session = Depends(get_db)):
    measurement = db.get(WellMeasurement, measurement_id)
    if measurement is None or measurement.run_id != run_id:
        raise HTTPException(404, "Measurement not found")
    measurement.in_analysis_set = 1 if included else 0
    db.commit()
    return {"in_analysis_set": bool(measurement.in_analysis_set), "analysis_state": run_analysis_states(db, [run_id]).get(run_id)}


@router.post("/{run_id}/delete")
def delete_run(run_id: int, db: Session = Depends(get_db)):
    run = db.get(Run, run_id)
    if run is None:
        raise HTTPException(404, "Run not found")
    dependents = db.scalars(select(Run.id).where(Run.baseline_run_id == run_id).order_by(Run.id)).all()
    if dependents:  # they would be left without a baseline: the choice of another one is the user's
        raise HTTPException(
            409,
            f"Run {run_id} is the chosen no-ncAA run of run{'s' if len(dependents) > 1 else ''} {', '.join(map(str, dependents))}: "
            "choose another no-ncAA run to normalize against there first.",
        )
    plate_id = run.plate_id
    db.delete(run)  # measurements and their reads cascade
    db.commit()
    return {"plate_id": plate_id}
