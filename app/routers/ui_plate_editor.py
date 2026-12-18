"""The plate editor: page data of a plate's layout for editing, saving the layout and the plate's properties, making and deleting plates, and the lookups the editor needs
(synthetases by name). The rules (which role fits which well, what a measured well keeps) are in ``core/plate_editor.py``."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.deps import get_db
from app.routers.ui_common import organism_dict
from core import paths, plate_editor as editor
from core.models import ReporterPlasmid, Run, Synthetase
from core.models import Plate

router = APIRouter(prefix="/api/ui/plate-editor", tags=["ui"])


class WellIn(BaseModel):
    well: str
    role: str
    synthetase_id: int | None = None
    control_label: str | None = None
    control_rows: str | None = None
    reporters: dict[int, int] = Field(default_factory=dict)  # slot -> reporter plasmid id


class PlateIn(BaseModel):
    name: str
    abbreviation: str | None = None
    notes: str | None = None
    is_cryostock: bool = False
    owner: str | None = None  # who the plate belongs to; a new plate without one gets the initials of the user, an edited one keeps its owner ("" clears it)
    show_in_upload: bool | None = None  # False: the upload form does not offer the plate; a new plate without it is offered, an edited one keeps its setting
    color: str | None = None  # "#rrggbb"; a new plate without one gets the next colour of the palette, an edited one keeps its colour


class LayoutIn(PlateIn):
    wells: list[WellIn]


class NewPlateIn(PlateIn):
    copy_from: int | None = None


def _synthetase_dict(s: Synthetase) -> dict:
    organism = organism_dict(s.organism)
    return {"id": s.id, "name": s.name, "organism": organism["name"] if organism else None, "color": organism["color"] if organism else None, "text_color": organism["text_color"] if organism else None}


@router.get("/lookup/synthetases")
def find_synthetases(q: str = "", db: Session = Depends(get_db)):
    """The synthetases whose name contains `q` (30 at most), for the editor's synthetase field."""
    stmt = select(Synthetase).options(selectinload(Synthetase.parent_scaffold)).order_by(Synthetase.name).limit(30)
    if q.strip():
        stmt = stmt.where(Synthetase.name.ilike(f"%{q.strip()}%"))
    return [_synthetase_dict(s) for s in db.scalars(stmt)]


class NamesIn(BaseModel):
    names: list[str]


@router.post("/lookup/resolve")
def resolve_names(body: NamesIn, db: Session = Depends(get_db)):
    """Synthetases by their exact names (a synthetase is found by name; case is ignored only when that leaves one): name -> synthetase, or null."""
    wanted = [n.strip() for n in body.names if n.strip()]
    found = db.scalars(select(Synthetase).options(selectinload(Synthetase.parent_scaffold)).where(func.lower(Synthetase.name).in_({n.lower() for n in wanted}))).all()
    by_lower: dict[str, list[Synthetase]] = {}
    for s in found:
        by_lower.setdefault(s.name.lower(), []).append(s)
    result = {}
    for name in wanted:
        matches = by_lower.get(name.lower(), [])
        exact = [s for s in matches if s.name == name]
        pick = exact[0] if exact else matches[0] if len(matches) == 1 else None
        result[name] = _synthetase_dict(pick) if pick is not None else None
    return result


class ReportersIn(BaseModel):
    synthetase_ids: list[int]
    exclude_plate_id: int | None = None
    wild_type: bool = False  # also the reporters of the wild-type control wells of the other plates


@router.post("/lookup/reporters")
def reporters_elsewhere(body: ReportersIn, db: Session = Depends(get_db)):
    """The reporters each synthetase was screened with on other plates (one entry per different combination, with the plates that have it), for filling a plate's reporters in."""
    found = editor.reporters_on_other_plates(db, body.synthetase_ids, body.exclude_plate_id, wild_type=body.wild_type)
    return {"synthetases": {str(sid): options for sid, options in found.items() if sid != editor.WILD_TYPE_KEY}, "wild_type": found.get(editor.WILD_TYPE_KEY, [])}


@router.get("/palette")
def palette(db: Session = Depends(get_db)):
    """The colours a plate is offered, the one a new plate starts with (the first that no plate has) and the owner it starts with (the initials of the user)."""
    return {"palette": list(editor.PLATE_COLORS), "next": editor.next_plate_color(db), "owner": paths.user_config().initials or ""}


@router.post("")
def new_plate(body: NewPlateIn, db: Session = Depends(get_db)):
    try:
        plate = editor.create_plate(db, body.name, body.abbreviation, body.notes, is_cryostock=body.is_cryostock, copy_from=body.copy_from, color=body.color, show_in_upload=body.show_in_upload is not False,
                                   owner=body.owner if body.owner is not None else (paths.user_config().initials or None))
        db.commit()
    except editor.PlateEditError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    return {"id": plate.id}


@router.get("/{plate_id}")
def editor_page(plate_id: int, db: Session = Depends(get_db)):
    try:
        plate = editor.load_plate(db, plate_id)
    except editor.PlateEditError as exc:
        raise HTTPException(404, str(exc)) from exc
    return _page(db, plate)


@router.post("/{plate_id}")
def save_layout(plate_id: int, body: LayoutIn, db: Session = Depends(get_db)):
    """Save the plate's properties and its whole layout (the wells of the body are the layout; the others are removed). Nothing is saved when anything is refused."""
    try:
        plate = editor.load_plate(db, plate_id)
        editor.update_plate(db, plate, body.name, body.abbreviation, body.notes, body.is_cryostock, body.color, body.show_in_upload, body.owner)
        editor.apply_layout(db, plate, [editor.WellSpec(w.well, w.role, w.synthetase_id, w.control_label, w.control_rows, w.reporters) for w in body.wells])
        db.commit()
    except editor.PlateEditError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    db.expire_all()
    return _page(db, editor.load_plate(db, plate_id))


@router.post("/{plate_id}/delete")
def remove_plate(plate_id: int, db: Session = Depends(get_db)):
    try:
        editor.delete_plate(db, editor.load_plate(db, plate_id))
        db.commit()
    except editor.PlateEditError as exc:
        db.rollback()
        raise HTTPException(400, str(exc)) from exc
    return {"id": plate_id}


def _page(db: Session, plate: Plate) -> dict:
    measured = editor.measured_wells(db, plate.id)
    n_runs = db.scalar(select(func.count(Run.id)).where(Run.plate_id == plate.id)) or 0
    wells = {}
    for w in plate.wells:
        wells[w.well] = {
            "role": w.role,
            "synthetase": _synthetase_dict(w.synthetase) if w.synthetase is not None else None,
            "control_label": w.control_label,
            "control_rows": w.control_rows,
            "reporters": {str(r.slot): r.reporter_plasmid_id for r in w.reporters},
            "measured": w.well in measured,  # its synthetase stays, and it stays in the layout
        }
    reporters = db.execute(select(ReporterPlasmid.id, ReporterPlasmid.name).order_by(ReporterPlasmid.name)).all()
    return {
        "plate": {"id": plate.id, "name": plate.name, "abbreviation": plate.abbreviation, "notes": plate.notes, "is_cryostock": bool(plate.is_cryostock), "format": plate.format, "n_runs": n_runs, "color": plate.color or editor.next_plate_color(db), "show_in_upload": bool(plate.show_in_upload), "owner": plate.owner},
        "default_owner": paths.user_config().initials or None,
        "palette": list(editor.PLATE_COLORS),
        "wells": wells,
        "reporters": [{"id": i, "name": n} for i, n in reporters],
        "roles_with_synthetase": list(editor.ROLES_WITH_SYNTHETASE),
        "roles_without_synthetase": list(editor.ROLES_WITHOUT_SYNTHETASE),
        "problems": editor.plate_problems(plate),
        "no_primary_reporter": editor.wells_without_primary_reporter(plate, db),  # warned about, not a reason to refuse an upload
    }
