"""Download of an imported Boltz structure (the gzipped store is unpacked on the fly)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.orm import Session

from app.deps import get_db
from core.boltz.summary import read_structure
from core.models import BoltzStructure

router = APIRouter(tags=["pages"])


@router.get("/boltz/structures/{structure_id}/download")
def boltz_structure_download(structure_id: int, db: Session = Depends(get_db)):
    structure = db.get(BoltzStructure, structure_id)
    if structure is None:
        raise HTTPException(404, "Structure not found")
    data = read_structure(structure)
    if data is None:
        raise HTTPException(
            404, "The structure file is not in the structure store (data/boltz_structures/, or AARS_BOLTZ_STRUCTURE_DIR)"
        )
    job = structure.prediction.job
    seed = structure.prediction.seed
    name = f"{job.job_name}{'' if seed is None else f'_seed-{seed}'}_model_{structure.model_index}.cif"
    return Response(
        data,
        media_type="chemical/x-cif",
        headers={"Content-Disposition": f'attachment; filename="{name}"'},
    )
