"""Page data of the mutation maps (one map per parent scaffold), for the SolidJS frontend."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.deps import get_db
from app.routers.ui_common import organism_dict
from core.mutation_map import RESIDUE_CLASS_LABELS, build_maps, residue_class

router = APIRouter(prefix="/api/ui/mutation-map", tags=["ui"])


@router.get("")
def mutation_maps(db: Session = Depends(get_db)):
    maps = []
    for m in build_maps(db):
        loop_keys = [list(key) for key in m.loop_columns]
        maps.append(
            {
                "scaffold": {"id": m.scaffold.id, "name": m.scaffold.name, "organism": organism_dict(m.scaffold.organism)},
                "reference_name": m.reference_name,
                "reference_length": m.reference_length,
                "n_mutations": m.n_mutations,
                "n_mismatches": m.n_mismatches,
                "track": m.track,
                "columns": [{"position": c.position, "wildtype": c.wildtype, "n": c.n, "tooltip": c.tooltip} for c in m.columns],
                "loop_columns": loop_keys,
                "rows": [
                    {
                        "synthetase_id": r.synthetase_id,
                        "name": r.name,
                        "has_sequence": r.has_sequence,
                        "is_wildtype": r.is_wildtype,
                        "total": r.total,
                        "cells": {
                            str(position): {
                                "mutant": cell.mutant, "designed": cell.designed, "mismatch": cell.mismatch, "note": cell.note,
                                "class": residue_class(cell.mutant),
                            }
                            for position, cell in r.cells.items()
                        },
                        "loops": {f"{key[0]}-{key[1]}": motif for key, motif in r.loops.items()},
                    }
                    for r in m.rows
                ],
            }
        )
    return {"class_labels": [{"key": k, "text": t} for k, t in RESIDUE_CLASS_LABELS.items()], "maps": maps}
