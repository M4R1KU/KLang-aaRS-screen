"""Page data of the plate list and the plate page (layout, runs, the side panel of a well) and the well actions, for the SolidJS frontend."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, Form, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.deps import get_db
from app.routers.ui_common import organism_dict
from core.master_queries import synthetase_options, well_reporters
from core.models import Plate, PlateWell, Run, Substrate, Synthetase, WellMeasurement
from core.plate_editor import plate_color, plate_problems, wells_without_primary_reporter
from core.plate_reader import PlateReaderParseError, parse_control_rows
from core.plate_view import build_plate_view
from core.queries import run_analysis_states

router = APIRouter(prefix="/api/ui/plates", tags=["ui"])


@router.get("")
def plate_list(db: Session = Depends(get_db)):
    run_stats = {plate_id: (n, last) for plate_id, n, last in db.execute(select(Run.plate_id, func.count(Run.id), func.max(Run.run_date)).group_by(Run.plate_id))}
    plates = db.scalars(
        select(Plate).order_by(Plate.name).options(selectinload(Plate.wells).selectinload(PlateWell.synthetase).selectinload(Synthetase.parent_scaffold))
    ).all()
    return [
        {
            "id": p.id, "name": p.name, "abbreviation": p.abbreviation, "color": plate_color(p.color), "show_in_upload": bool(p.show_in_upload), "owner": p.owner, "is_cryostock": bool(p.is_cryostock), "format": p.format,
            "n_runs": run_stats.get(p.id, (0, None))[0], "last_run": run_stats.get(p.id, (0, None))[1], "n_wells": len(p.wells), "problems": plate_problems(p),  # why no run can be uploaded yet
            # the layout in miniature: row by row, [kind, colour of the organism or null]
            "cells": [[[c.kind, c.color] for c in row] for row in build_plate_view(p.wells).rows],
        }
        for p in plates
    ]


@router.get("/{plate_id}")
def plate_page(plate_id: int, db: Session = Depends(get_db)):
    plate = _load_plate(db, plate_id)
    view = build_plate_view(plate.wells)
    runs = db.scalars(select(Run).where(Run.plate_id == plate_id).options(selectinload(Run.substrate)).order_by(Run.run_date.desc())).all()
    states = run_analysis_states(db, [r.id for r in runs])
    return {
        "id": plate.id,
        "name": plate.name,
        "abbreviation": plate.abbreviation,
        "color": plate_color(plate.color),
        "show_in_upload": bool(plate.show_in_upload),
        "owner": plate.owner,
        "format": plate.format,
        "is_cryostock": bool(plate.is_cryostock),
        "notes": plate.notes,
        "problems": plate_problems(plate),
        "no_primary_reporter": wells_without_primary_reporter(plate, db),
        "grid": [
            [
                {"well": c.well, "kind": c.kind, "label": c.label, "color": c.color, "text_color": c.text_color, "faded": c.faded, "title": c.title}
                for c in row
            ]
            for row in view.rows
        ],
        "legend": {
            "organisms": [{"label": e.label, "count": e.count, "organism": organism_dict(e.organism), "color": organism_dict(e.organism)["color"] if e.organism else "#D9D5D2"} for e in view.organisms],
            "kinds": [{"label": e.label, "count": e.count, "kind": e.kind} for e in view.kinds],
            "faded": view.faded,
        },
        "runs": [
            {
                "id": r.id, "run_date": r.run_date, "condition_label": r.condition_label, "substrate": r.substrate.abbreviation if r.substrate else None,
                "media": r.media, "incubation_time": r.incubation_time, "operator": r.operator, "source_filename": r.source_filename, "analysis": states.get(r.id),
            }
            for r in runs
        ],
    }


@router.get("/{plate_id}/wells/{well}")
def well_panel(plate_id: int, well: str, db: Session = Depends(get_db)):
    """The side panel of one well."""
    well = well.upper()
    if not WELL_NAME.match(well):
        raise HTTPException(404, "Not a well of a 96-well plate")
    panel = _well_panel(db, _load_plate(db, plate_id), well)
    row, synthetase = panel["row"], panel["synthetase"]
    return {
        "well": well,
        "row": None if row is None else {"role": row.role, "control_rows": row.control_rows, "control_label": row.control_label},
        "synthetase": None if synthetase is None else {
            "id": synthetase.id, "name": synthetase.name, "is_wildtype": bool(synthetase.is_wildtype), "alias_names": synthetase.alias_names,
            "organism": organism_dict(synthetase.organism), "scaffold_name": synthetase.scaffold_name, "scaffold_variant": synthetase.scaffold_variant,
            "oligomeric_state": synthetase.oligomeric_state, "mutation_string": synthetase.mutation_string,
            "sequence_length": synthetase.sequence.length if synthetase.sequence else None, "lab_comments": synthetase.lab_comments,
        },
        "reporters": [{k: v for k, v in r.items() if k != "boxes"} for r in panel["reporters"]],  # the storage boxes are not shown
        "measurements": panel["measurements"],
        "can_remove": panel["can_remove"],
        "roles": list(panel["roles"]),
    }


@router.post("/{plate_id}/wells")
def set_well(plate_id: int, well: str = Form(...), role: str = Form(...), control_rows: str = Form(""), db: Session = Depends(get_db)):
    """Set the role (and the rows a control serves) of a well of the plate; a well that is not there yet is added
    (without a synthetase: the layout decides which synthetase sits where)."""
    plate = db.get(Plate, plate_id)
    if plate is None:
        raise HTTPException(404, "Plate not found")
    well = well.strip().upper()
    rows_text = blank_to_none(control_rows)
    if plate.format == 96 and not WELL_NAME.match(well):
        raise HTTPException(400, f"'{well}' is not a well of a 96-well plate (A1 to H12).")
    if role not in WELL_ROLES:
        raise HTTPException(400, f"Unknown role '{role}'.")
    try:
        parse_control_rows(rows_text)  # only to validate the text
    except PlateReaderParseError as exc:
        raise HTTPException(400, str(exc)) from exc
    if rows_text and role not in ("path_control", "wt_control"):
        raise HTTPException(400, "Rows can only be set for path-control and wild-type control wells.")
    existing = db.scalar(select(PlateWell).where(PlateWell.plate_id == plate_id, PlateWell.well == well))
    if existing is None and role not in NEW_WELL_ROLES:
        raise HTTPException(400, f"A new well cannot be a '{role}' well (it has no synthetase).")
    if existing is not None and role == "assigned_construct" and existing.synthetase_id is None:
        raise HTTPException(400, "A well without a synthetase cannot be a construct well.")
    if existing is None:
        db.add(PlateWell(plate_id=plate_id, well=well, role=role, control_rows=rows_text))
    else:
        existing.role = role
        existing.control_rows = rows_text if role in ("path_control", "wt_control") else None
    db.commit()
    return {"well": well}


@router.post("/{plate_id}/wells/{well}/delete")
def delete_well(plate_id: int, well: str, db: Session = Depends(get_db)):
    """Remove a well that is not part of the plate layout and that has no measurement."""
    row = db.scalar(select(PlateWell).where(PlateWell.plate_id == plate_id, PlateWell.well == well))
    if row is None:
        raise HTTPException(404, "Well not found")
    if row.synthetase_id is not None or row.control_label is not None:
        raise HTTPException(400, f"{well} is part of the plate layout and cannot be removed here.")
    if db.scalar(select(WellMeasurement.id).where(WellMeasurement.plate_well_id == row.id).limit(1)) is not None:
        raise HTTPException(400, f"{well} has measurements and cannot be removed.")
    db.delete(row)
    db.commit()
    return {"well": well}


# ─────────────────────────────────────────────────────────────────
# helpers (they were part of the Jinja pages)
# ─────────────────────────────────────────────────────────────────


WELL_ROLES = ("wt_control", "assigned_construct", "path_control", "unmeasured", "blank", "other")


NEW_WELL_ROLES = ("path_control", "wt_control", "unmeasured", "blank", "other")  # a new well has no synthetase


WELL_NAME = re.compile(r"^[A-H](?:[1-9]|1[0-2])$")


def blank_to_none(value: str | None) -> str | None:
    """A form field: stripped, empty text becomes None."""
    value = (value or "").strip()
    return value or None


def _load_plate(db: Session, plate_id: int) -> Plate:
    plate = db.get(
        Plate,
        plate_id,
        options=[selectinload(Plate.wells).selectinload(PlateWell.synthetase).selectinload(Synthetase.parent_scaffold)],
    )
    if plate is None:
        raise HTTPException(404, "Plate not found")
    return plate


def _well_panel(db: Session, plate: Plate, well: str, **extra) -> dict:
    """What the side panel shows about one position of the plate: the well (None = not in the layout yet), its synthetase,
    reporters and measurements, and which roles it can be given."""
    row = next((w for w in plate.wells if w.well == well), None)
    synthetase = db.get(Synthetase, row.synthetase_id, options=synthetase_options()) if row is not None and row.synthetase_id else None
    measurements, has_measurement_rows = [], False
    if row is not None:
        rows = db.execute(
            select(WellMeasurement, Run, Substrate)
            .join(Run, Run.id == WellMeasurement.run_id)
            .outerjoin(Substrate, Substrate.id == Run.substrate_id)
            .where(WellMeasurement.plate_well_id == row.id)
            .order_by(Run.run_date.desc(), Run.id.desc())
        ).all()
        has_measurement_rows = bool(rows)
        # a run that has no value for the well (an unmeasured well has a row in every run) is not a measurement
        states = run_analysis_states(db, [run.id for _, run, _ in rows])
        measurements = [
            {
                "run_id": run.id,
                "analysis": states.get(run.id),
                "run_date": run.run_date,
                "substrate": substrate.abbreviation or substrate.full_name if substrate else None,
                "media": run.media,
                "relative_to_wt": m.relative_to_wt,
                "relative_to_no_ncaa": m.relative_to_no_ncaa,
            }
            for m, run, substrate in rows
            if m.relative_to_wt is not None
        ]
    return {
        "plate": plate,
        "well": well,
        "row": row,
        "synthetase": synthetase,
        "reporters": well_reporters(db, [row.id]).get(row.id, []) if row is not None else [],
        "measurements": measurements,
        "can_remove": row is not None and row.synthetase_id is None and row.control_label is None and not has_measurement_rows,
        "roles": WELL_ROLES if synthetase is not None else NEW_WELL_ROLES,
        **extra,
    }
