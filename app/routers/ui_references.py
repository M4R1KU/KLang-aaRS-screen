"""Page data of the reference list and the reference page, for the SolidJS frontend."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.deps import get_db
from core.models import Reference, Substrate, SubstrateReference, Synthetase, SynthetaseReference

router = APIRouter(prefix="/api/ui/references", tags=["ui"])


@router.get("")
def reference_list(q: str | None = None, citation_type: str | None = None, db: Session = Depends(get_db)):
    return {
        "total": db.scalar(select(func.count()).select_from(Reference)),
        "citation_types": list(CITATION_TYPES),
        "items": [
            {
                "id": row["reference"].id,
                "citation_text": row["reference"].citation_text,
                "citation_type": row["reference"].citation_type,
                "url_or_doi": row["reference"].url_or_doi,
                "accession": row["reference"].accession,
                "n_synthetases": row["n_synthetases"],
                "n_substrates": row["n_substrates"],
            }
            for row in _references(db, q, citation_type)
        ],
    }


@router.get("/{reference_id}")
def reference_page(reference_id: int, db: Session = Depends(get_db)):
    reference = db.get(Reference, reference_id)
    if reference is None:
        raise HTTPException(404, "Reference not found")
    synthetases = db.execute(
        select(Synthetase.id, Synthetase.name, SynthetaseReference.role)
        .join(SynthetaseReference, SynthetaseReference.synthetase_id == Synthetase.id)
        .where(SynthetaseReference.reference_id == reference_id)
        .order_by(Synthetase.name)
    ).all()
    substrates = db.execute(
        select(Substrate).join(SubstrateReference, SubstrateReference.substrate_id == Substrate.id)
        .where(SubstrateReference.reference_id == reference_id).order_by(Substrate.full_name)
    ).scalars().all()
    return {
        "id": reference.id,
        "citation_type": reference.citation_type,
        "citation_text": reference.citation_text,
        "url_or_doi": reference.url_or_doi,
        "accession": reference.accession,
        "synthetases": [{"id": s[0], "name": s[1], "role": s[2]} for s in synthetases],
        "substrates": [{"id": s.id, "label": s.label} for s in substrates],
    }


# ─────────────────────────────────────────────────────────────────
# helpers (they were part of the Jinja pages)
# ─────────────────────────────────────────────────────────────────


CITATION_TYPES = ("paper", "database", "inventory", "internal_doc", "other")


def _references(db: Session, q: str | None, citation_type: str | None) -> list[dict]:
    stmt = select(Reference)
    if q:
        stmt = stmt.where(Reference.citation_text.ilike(f"%{q}%") | Reference.url_or_doi.ilike(f"%{q}%") | Reference.accession.ilike(f"%{q}%"))
    if citation_type in CITATION_TYPES:
        stmt = stmt.where(Reference.citation_type == citation_type)
    references = db.scalars(stmt.order_by(Reference.citation_text)).all()
    synthetases = dict(db.execute(select(SynthetaseReference.reference_id, func.count(func.distinct(SynthetaseReference.synthetase_id))).group_by(SynthetaseReference.reference_id)).all())
    substrates = dict(db.execute(select(SubstrateReference.reference_id, func.count(func.distinct(SubstrateReference.substrate_id))).group_by(SubstrateReference.reference_id)).all())
    return [{"reference": r, "n_synthetases": synthetases.get(r.id, 0), "n_substrates": substrates.get(r.id, 0)} for r in references]
