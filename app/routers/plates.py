"""API: plates and their wells (the layout is fixed, the roles of the wells are the app's)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.deps import get_db
from app.schemas import PlateDetail, PlateOut
from core.master_queries import well_reporters
from core.models import Plate, PlateWell

router = APIRouter(prefix="/api/plates", tags=["plates"])


@router.get("", response_model=list[PlateOut])
def list_plates(db: Session = Depends(get_db)):
    return db.scalars(select(Plate).order_by(Plate.name)).all()


@router.get("/{plate_id}", response_model=PlateDetail)
def get_plate(plate_id: int, db: Session = Depends(get_db)):
    plate = db.get(Plate, plate_id, options=[selectinload(Plate.wells).selectinload(PlateWell.synthetase)])
    if plate is None:
        raise HTTPException(404, "Plate not found")
    reporters = well_reporters(db, [w.id for w in plate.wells])
    return {
        "id": plate.id,
        "name": plate.name,
        "abbreviation": plate.abbreviation,
        "is_cryostock": plate.is_cryostock,
        "format": plate.format,
        "color": plate.color,
        "show_in_upload": bool(plate.show_in_upload),
        "owner": plate.owner,
        "created_at": plate.created_at,
        "notes": plate.notes,
        "wells": [
            {
                "id": w.id,
                "well": w.well,
                "role": w.role,
                "control_rows": w.control_rows,
                "control_label": w.control_label,
                "synthetase": w.synthetase,
                "reporters": reporters.get(w.id, []),
            }
            for w in sorted(plate.wells, key=lambda w: (w.well[0], int(w.well[1:])))
        ],
    }
