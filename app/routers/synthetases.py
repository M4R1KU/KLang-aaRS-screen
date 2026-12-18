"""API: synthetases (read-only)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db
from app.schemas import SynthetaseDetail, SynthetaseOut
from core.master_queries import (
    derivations,
    synthetase_filter,
    synthetase_groups,
    synthetase_options,
    synthetase_reporters,
)
from core.models import Synthetase

router = APIRouter(prefix="/api/synthetases", tags=["synthetases"])


def synthetase_out(s: Synthetase) -> dict:
    return {
        "id": s.id,
        "name": s.name,
        "aliases": [a.alias for a in s.aliases],
        "parent_scaffold_id": s.parent_scaffold_id,
        "scaffold_name": s.scaffold_name,
        "organism": s.organism,
        "oligomeric_state": s.oligomeric_state,
        "scaffold_variant": s.scaffold_variant,
        "mutation_string": s.mutation_string,
        "is_wildtype": bool(s.is_wildtype),
        "has_sequence": s.sequence is not None,
    }


@router.get("", response_model=list[SynthetaseOut])
def list_synthetases(
    q: str | None = None,
    is_wildtype: bool | None = None,
    scaffold_id: int | None = None,
    group_kind: str | None = None,
    has_sequence: bool | None = None,
    has_map: bool | None = None,
    limit: int = 500,
    offset: int = 0,
    db: Session = Depends(get_db),
):
    stmt = synthetase_filter(
        select(Synthetase), q=q, scaffold_id=scaffold_id, group_kind=group_kind, has_sequence=has_sequence, is_wildtype=is_wildtype,
        has_map=has_map,
    )
    stmt = stmt.options(*synthetase_options()).order_by(Synthetase.name).offset(offset).limit(limit)
    return [synthetase_out(s) for s in db.scalars(stmt)]


@router.get("/{synthetase_id}", response_model=SynthetaseDetail)
def get_synthetase(synthetase_id: int, db: Session = Depends(get_db)):
    synthetase = db.get(Synthetase, synthetase_id, options=synthetase_options())
    if synthetase is None:
        raise HTTPException(404, "Synthetase not found")
    made_from, _makes = derivations(db, synthetase_id)
    return {
        **synthetase_out(synthetase),
        "lab_comments": synthetase.lab_comments,
        "scaffold": synthetase.parent_scaffold,
        "mutations": [
            {"position": m.position, "wildtype_residue": m.wildtype_residue, "mutant_residue": m.mutant_residue, "is_designed": bool(m.is_designed), "label": m.label}
            for m in synthetase.mutations
        ],
        "loop_replacements": synthetase.loop_replacements,
        "derived_from": made_from,
        "sequence": synthetase.sequence,
        "groups": synthetase_groups(db, synthetase_id),
        "reporters": synthetase_reporters(db, synthetase_id),
    }
