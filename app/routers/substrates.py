"""API: substrates (read-only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db
from app.schemas import SubstrateDetail, SubstrateOut
from core.master_queries import intended_links, substrate_literature, substrate_options
from core.models import Run, Substrate, WellMeasurement

router = APIRouter(prefix="/api/substrates", tags=["substrates"])


def substrate_out(s: Substrate) -> dict:
    return {
        "id": s.id,
        "abbreviation": s.abbreviation,
        "full_name": s.full_name,
        "cas_number": s.cas_number,
        "smiles": s.smiles,
        "smiles_ncaa_amp": s.smiles_ncaa_amp,
        "derived_from": s.derived_from,
        "molecular_weight": s.molecular_weight,
        "ordering_tier": s.inventory.ordering_tier if s.inventory else None,
    }


@router.get("", response_model=list[SubstrateOut])
def list_substrates(
    q: str | None = None,
    tried: bool | None = None,
    limit: int = 500,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    stmt = select(Substrate)
    if q:
        stmt = stmt.where(Substrate.full_name.ilike(f"%{q}%") | Substrate.abbreviation.ilike(f"%{q}%"))
    if tried is not None:  # tried = a run with this substrate has measurements
        measured = select(Run.substrate_id).join(WellMeasurement, WellMeasurement.run_id == Run.id).where(Run.substrate_id.isnot(None))
        stmt = stmt.where(Substrate.id.in_(measured) if tried else Substrate.id.not_in(measured))
    stmt = stmt.options(*substrate_options()).order_by(Substrate.full_name).offset(offset).limit(limit)
    return [substrate_out(s) for s in db.scalars(stmt)]


@router.get("/{substrate_id}", response_model=SubstrateDetail)
def get_substrate(substrate_id: int, db: Session = Depends(get_db)):
    substrate = db.get(Substrate, substrate_id, options=substrate_options())
    if substrate is None:
        raise HTTPException(404, "Substrate not found")
    return {
        **substrate_out(substrate),
        "aliases": substrate.alias_names,
        "cas_alternatives": [c.cas_number for c in substrate.cas_alternatives],
        "alpha_configuration": substrate.alpha_configuration,
        "structure_image_path": substrate.structure_image_path,
        "pubchem_url": substrate.pubchem_url,
        "supplier_offers": substrate.supplier_offers,
        "inventory": substrate.inventory,
        "literature": substrate_literature(db, substrate_id),
        "intended_for": intended_links(db, substrate_id=substrate_id),
    }
