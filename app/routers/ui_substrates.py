"""Page data of the substrate list and the substrate page for the SolidJS frontend."""

from __future__ import annotations

import re

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db
from app.routers.ui_common import boltz_pair_dict, reference_dict
from core.boltz.summary import best_measured, pair_summaries
from core.master_queries import intended_links, substrate_activity_calls, substrate_literature, substrate_options
from core.plate_editor import plate_color
from core.models import Plate, PlateWell, Run, Substrate, SubstrateInventory, Synthetase, WellMeasurement
from core.queries import run_analysis_states
from core.structures import molecular_formula

router = APIRouter(prefix="/api/ui/substrates", tags=["ui"])


@router.get("")
def substrate_list(
    q: str | None = None,
    tried: str | None = None,
    ordering_tier: str | None = None,
    db: Session = Depends(get_db),
):
    substrates, tried_plates = _filtered_substrates(db, q, tried, ordering_tier)
    items = []
    for s in substrates:
        offer = s.first_offer
        items.append(
            {
                "id": s.id,
                "abbreviation": s.abbreviation,
                "full_name": s.full_name,
                "structure_image_path": s.structure_image_path,
                "derived_from": s.derived_from,
                "cas_number": s.cas_number,
                "price_chf_per_g": offer.price_chf_per_g if offer else None,
                "ordering_tier": s.inventory.ordering_tier if s.inventory else None,
                "plates": tried_plates.get(s.id, []),
            }
        )
    return {"total": db.query(Substrate).count(), "ordering_tiers": _ordering_tiers(db), "items": items}


@router.get("/options")
def substrate_choices(q: str | None = None, db: Session = Depends(get_db)):
    """The substrates for the combobox of the upload page (30 at most)."""
    stmt = select(Substrate)
    if q:
        stmt = stmt.where(Substrate.full_name.ilike(f"%{q}%") | Substrate.abbreviation.ilike(f"%{q}%"))
    return [{"id": s.id, "label": s.abbreviation or s.full_name, "abbreviation": s.abbreviation, "full_name": s.full_name} for s in db.scalars(stmt.order_by(Substrate.full_name).limit(30))]


@router.get("/{substrate_id}")
def substrate_page(substrate_id: int, db: Session = Depends(get_db)):
    substrate = db.get(Substrate, substrate_id, options=substrate_options())
    if substrate is None:
        raise HTTPException(404, "Substrate not found")
    rows = db.execute(
        select(PlateWell.synthetase_id, Synthetase.name, WellMeasurement.relative_to_wt, Run.id, Run.run_date, Plate.name, Run.media)
        .join(WellMeasurement, WellMeasurement.plate_well_id == PlateWell.id)
        .join(Run, Run.id == WellMeasurement.run_id)
        .join(Synthetase, Synthetase.id == PlateWell.synthetase_id)
        .join(Plate, Plate.id == Run.plate_id)
        .where(Run.substrate_id == substrate_id)
        .where(PlateWell.role == "assigned_construct")
        .order_by(WellMeasurement.relative_to_wt.desc())
    ).all()
    analysis = run_analysis_states(db, sorted({r[3] for r in rows}))
    results = [
        {"synthetase_id": r[0], "synthetase_name": r[1], "relative_to_wt": r[2], "run_id": r[3], "analysis": analysis.get(r[3]), "run_date": r[4], "plate_name": r[5], "media": r[6]}
        for r in rows
    ]
    inventory = substrate.inventory
    return {
        "id": substrate.id,
        "abbreviation": substrate.abbreviation,
        "full_name": substrate.full_name,
        "label": substrate.label,
        "cas_number": substrate.cas_number,
        "structure_image_path": substrate.structure_image_path,
        "smiles": substrate.smiles,
        "smiles_ncaa_amp": substrate.smiles_ncaa_amp,
        "alpha_configuration": substrate.alpha_configuration,
        "derived_from": substrate.derived_from,
        "molecular_weight": substrate.molecular_weight,
        "molecular_formula": molecular_formula(substrate.smiles),
        "aliases": substrate.alias_names,
        "cas_alternatives": [c.cas_number for c in substrate.cas_alternatives],
        "pubchem_url": substrate.pubchem_url,
        "supplier_offers": [
            {
                "vendor": o.vendor, "vendor_url": o.vendor_url, "vendor_catalogue_number": o.vendor_catalogue_number,
                "pack_size_mg": o.pack_size_mg, "price_chf_per_g": o.price_chf_per_g, "price_chf_for_pack": o.price_chf_for_pack,
            }
            for o in substrate.supplier_offers
        ],
        "inventory": None if inventory is None else {
            "ordering_tier": inventory.ordering_tier, "stock_location_text": inventory.stock_location_text,
            "inventory_match_result": inventory.inventory_match_result, "inventory_match_basis": inventory.inventory_match_basis,
            "inventory_source": inventory.inventory_source,
        },
        "intended": [
            {**link, "references": [reference_dict(r) for r in link["references"]]}
            for link in intended_links(db, substrate_id=substrate_id)
        ],
        "results": results,
        "literature_activity": substrate_activity_calls(db, substrate_id),  # what the papers found per synthetase (active / inactive), with the numbers they give
        "literature": [{**row, "reference": reference_dict(row["reference"])} for row in substrate_literature(db, substrate_id)],
        "boltz_pairs": [boltz_pair_dict(p) for p in pair_summaries(db, substrate_id=substrate_id)],
        "boltz_measured": {str(k): v for k, v in best_measured(results, "synthetase_id").items()},
    }


# ─────────────────────────────────────────────────────────────────
# helpers (they were part of the Jinja pages)
# ─────────────────────────────────────────────────────────────────


def _ordering_tiers(db: Session) -> list[str]:
    values = db.scalars(
        select(SubstrateInventory.ordering_tier).where(SubstrateInventory.ordering_tier.isnot(None)).distinct()
    ).all()
    return sorted(values)


def _plate_badge(plate_name: str, abbreviation: str | None, color: str | None) -> dict[str, str]:
    """'Kan1' -> kind 'kan', label '1'; a plate without such an abbreviation shows its name. `color` = the plate's colour."""
    match = re.fullmatch(r"([A-Za-z]+)(\d+)", abbreviation or "")
    if match:
        kind, number = match.group(1).lower(), match.group(2)
        return {"label": number, "title": f"{kind.capitalize()} plate {number}", "kind": kind, "number": number, "color": plate_color(color)}
    return {"label": plate_name, "title": plate_name, "kind": "other", "number": plate_name, "color": plate_color(color)}


def _tried_plates(db: Session) -> dict[int, list[dict[str, str]]]:
    """Substrate id -> badges for the plates it has measured runs on (Kan first)."""
    rows = db.execute(
        select(Run.substrate_id, Plate.name, Plate.abbreviation, Plate.color)
        .join(Plate, Plate.id == Run.plate_id)
        .join(WellMeasurement, WellMeasurement.run_id == Run.id)
        .where(Run.substrate_id.isnot(None))
        .distinct()
    ).all()
    plates: dict[int, list[dict[str, str]]] = {}
    for substrate_id, plate_name, abbreviation, color in rows:
        plates.setdefault(substrate_id, []).append(_plate_badge(plate_name, abbreviation, color))
    for badges in plates.values():
        badges.sort(key=lambda b: (b["kind"] != "kan", b["kind"], b["number"]))
    return plates


def _filtered_substrates(db: Session, q: str | None, tried: str | None, ordering_tier: str | None = None):
    stmt = select(Substrate).options(*substrate_options())
    if q:
        stmt = stmt.where(
            Substrate.full_name.ilike(f"%{q}%") | Substrate.abbreviation.ilike(f"%{q}%") | Substrate.cas_number.ilike(f"%{q}%")
        )
    if ordering_tier:
        stmt = stmt.where(
            Substrate.id.in_(select(SubstrateInventory.substrate_id).where(SubstrateInventory.ordering_tier == ordering_tier))
        )
    substrates = db.scalars(stmt.order_by(Substrate.full_name)).all()

    tried_plates = _tried_plates(db)
    if tried == "true":
        substrates = [s for s in substrates if s.id in tried_plates]
    elif tried == "false":
        substrates = [s for s in substrates if s.id not in tried_plates]
    return substrates, tried_plates
