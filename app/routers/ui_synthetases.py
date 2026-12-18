"""Page data of the synthetase list and the synthetase page, for the SolidJS frontend (JSON of what the Jinja pages render)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import get_db
from app.routers.ui_common import boltz_pair_dict, organism_dict, reference_dict
from core.boltz.summary import best_measured, pair_summaries
from core.master_queries import (
    GROUP_KINDS,
    derivations,
    intended_links,
    synthetase_filter,
    synthetase_groups,
    synthetase_maps,
    synthetase_activity_calls,
    synthetase_options,
    synthetase_reporters,
)
from core.plate_editor import plate_color
from core.models import ParentScaffold, Plate, PlateWell, Reference, Run, Substrate, Synthetase, SynthetaseReference, WellMeasurement
from core.queries import run_analysis_states

router = APIRouter(prefix="/api/ui/synthetases", tags=["ui"])


@router.get("")
def synthetase_list(
    q: str | None = None,
    scaffold: str | None = None,
    group: str | None = None,
    sequence: str | None = None,
    plasmid_map: str | None = None,
    db: Session = Depends(get_db),
):
    scaffold_id = int(scaffold) if scaffold and scaffold.isdigit() else None
    stmt = synthetase_filter(
        select(Synthetase),
        q=q,
        scaffold_id=scaffold_id,
        group_kind=group if group in GROUP_KINDS else None,
        has_sequence={"yes": True, "no": False}.get(sequence or ""),
        has_map={"yes": True, "no": False}.get(plasmid_map or ""),
    )
    synthetases = db.scalars(stmt.options(*synthetase_options()).order_by(Synthetase.name)).all()
    tried, plates = _tried_counts(db), _plates_by_synthetase(db)
    return {
        "total": db.scalar(select(func.count()).select_from(Synthetase)),
        "scaffolds": [{"id": s.id, "name": s.name, "organism": s.organism} for s in db.scalars(select(ParentScaffold).order_by(ParentScaffold.name))],
        "group_kinds": [{"kind": kind, "text": text} for kind, text in GROUP_KINDS.items()],
        "items": [
            {
                "id": s.id,
                "name": s.name,
                "is_wildtype": bool(s.is_wildtype),
                "has_sequence": s.sequence is not None,
                "scaffold_name": s.scaffold_name,
                "organism": organism_dict(s.organism),
                "mutation_string": s.mutation_string,
                "plates": [{"id": plate_id, "label": label, "color": plate_color(color)} for plate_id, label, color in plates.get(s.id, [])],
                "tried": tried.get(s.id, 0),
            }
            for s in synthetases
        ],
    }


@router.get("/{synthetase_id}")
def synthetase_page(synthetase_id: int, db: Session = Depends(get_db)):
    synthetase = db.get(Synthetase, synthetase_id, options=synthetase_options())
    if synthetase is None:
        raise HTTPException(404, "Synthetase not found")

    rows = db.execute(
        select(
            Substrate.id, Substrate.abbreviation, Substrate.full_name, WellMeasurement.relative_to_wt, Run.id, Run.run_date, Plate.name, Run.media,
        )
        .select_from(PlateWell)
        .join(WellMeasurement, WellMeasurement.plate_well_id == PlateWell.id)
        .join(Run, Run.id == WellMeasurement.run_id)
        .join(Substrate, Substrate.id == Run.substrate_id)
        .join(Plate, Plate.id == Run.plate_id)
        .where(PlateWell.synthetase_id == synthetase_id)
        .where(PlateWell.role == "assigned_construct")
        .order_by(WellMeasurement.relative_to_wt.desc())
    ).all()
    analysis = run_analysis_states(db, sorted({r[4] for r in rows}))
    results = [
        {
            "substrate_id": r[0], "substrate_abbreviation": r[1], "substrate_full_name": r[2], "relative_to_wt": r[3],
            "run_id": r[4], "analysis": analysis.get(r[4]), "run_date": r[5], "plate_name": r[6], "media": r[7],
        }
        for r in rows
    ]
    placements = [
        {"plate_id": r[0], "plate_name": r[1], "plate_color": plate_color(r[4]), "well": r[2], "role": r[3]}
        for r in db.execute(
            select(Plate.id, Plate.name, PlateWell.well, PlateWell.role, Plate.color)
            .select_from(PlateWell).join(Plate, Plate.id == PlateWell.plate_id)
            .where(PlateWell.synthetase_id == synthetase_id).order_by(Plate.name, PlateWell.well)
        ).all()
    ]
    references = [
        {"role": r[4], **reference_dict_row(r)}
        for r in db.execute(
            select(Reference.id, Reference.citation_type, Reference.citation_text, Reference.url_or_doi, SynthetaseReference.role)
            .select_from(SynthetaseReference).join(Reference, Reference.id == SynthetaseReference.reference_id)
            .where(SynthetaseReference.synthetase_id == synthetase_id).order_by(SynthetaseReference.role, Reference.citation_text)
        ).all()
    ]
    made_from, makes = derivations(db, synthetase_id)
    sequence = synthetase.sequence
    scaffold = synthetase.parent_scaffold
    return {
        "id": synthetase.id,
        "name": synthetase.name,
        "is_wildtype": bool(synthetase.is_wildtype),
        "scaffold_name": synthetase.scaffold_name,
        "scaffold_variant": synthetase.scaffold_variant,
        "oligomeric_state": synthetase.oligomeric_state,
        "sequence_source": scaffold.sequence_source,
        "organism": organism_dict(synthetase.organism),
        "alias_names": synthetase.alias_names,
        "mutation_string": synthetase.mutation_string,
        "lab_comments": synthetase.lab_comments,
        "mutations": [
            {"position": m.position, "wildtype_residue": m.wildtype_residue, "mutant_residue": m.mutant_residue, "is_designed": bool(m.is_designed)}
            for m in synthetase.mutations
        ],
        "loop_replacements": [{"start": l.start, "end": l.end, "motif": l.motif} for l in synthetase.loop_replacements],
        "sequence": None if sequence is None else {"sequence": sequence.sequence, "length": sequence.length, "origin": sequence.origin, "plasmid_map_id": sequence.plasmid_map_id},
        "made_from": made_from,
        "makes": makes,
        "scaffold_references": [reference_dict(link.reference) for link in scaffold.reference_links],
        "groups": synthetase_groups(db, synthetase_id),
        "placements": placements,
        "maps": synthetase_maps(db, synthetase_id),
        "reporters": [{k: v for k, v in r.items() if k != "boxes"} for r in synthetase_reporters(db, synthetase_id)],  # the storage boxes are not shown
        "intended": [{**link, "references": [reference_dict(r) for r in link["references"]]} for link in intended_links(db, synthetase_id=synthetase_id)],
        "results": results,
        "boltz_pairs": [boltz_pair_dict(p) for p in pair_summaries(db, synthetase_id=synthetase_id)],
        "boltz_measured": {str(k): v for k, v in best_measured(results, "substrate_id").items()},
        "references": references,
        "literature_activity": synthetase_activity_calls(db, synthetase_id),  # what the papers found for this synthetase (active / inactive), with the numbers they give
    }


def reference_dict_row(row) -> dict:
    return {"id": row[0], "citation_type": row[1], "citation_text": row[2], "url_or_doi": row[3]}


# ─────────────────────────────────────────────────────────────────
# helpers (they were part of the Jinja pages)
# ─────────────────────────────────────────────────────────────────


def _tried_counts(db: Session) -> dict[int, int]:
    rows = db.execute(
        select(PlateWell.synthetase_id, func.count(func.distinct(Run.substrate_id)))
        .join(WellMeasurement, WellMeasurement.plate_well_id == PlateWell.id)
        .join(Run, Run.id == WellMeasurement.run_id)
        .where(PlateWell.role == "assigned_construct")
        .where(Run.substrate_id.isnot(None))
        .group_by(PlateWell.synthetase_id)
    ).all()
    return {synth_id: count for synth_id, count in rows}


def _plates_by_synthetase(db: Session) -> dict[int, list[tuple[int, str, str | None]]]:
    rows = db.execute(
        select(PlateWell.synthetase_id, Plate.id, Plate.abbreviation, Plate.name, Plate.color)
        .join(Plate, Plate.id == PlateWell.plate_id)
        .where(PlateWell.synthetase_id.isnot(None))
        .distinct()
        .order_by(Plate.name)
    ).all()
    result: dict[int, list[tuple[int, str, str | None]]] = {}
    for synth_id, plate_id, abbreviation, plate_name, color in rows:
        result.setdefault(synth_id, []).append((plate_id, abbreviation or plate_name, color))
    return result
