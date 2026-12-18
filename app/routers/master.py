"""API: reporter plasmids, plasmid maps and references, read-only."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.deps import get_db
from app.schemas import PlasmidMapDetail, ReferenceOut, ReporterOut
from core.models import (
    PlasmidMap,
    PlasmidMapFeature,
    PlasmidMapPrimer,
    PlateWellReporter,
    Reference,
    ReporterPlasmid,
    Synthetase,
    SynthetasePlasmidMap,
)

router = APIRouter(prefix="/api", tags=["reporters, plasmid maps, references"])


def reporter_out(r: ReporterPlasmid, n_wells: int) -> dict:
    trna = r.trna
    return {
        "id": r.id,
        "name": r.name,
        "aliases": [a.alias for a in r.aliases],
        "plasmid_list_id": r.plasmid_list_id,
        "description": r.description,
        "map_confidence": r.map_confidence,
        "plasmid_map_id": r.plasmid_map_id,
        "trna": None if trna is None else {"id": trna.id, "lab_class": trna.lab_class, "sequence": trna.sequence, "length": len(trna.sequence)},
        "trna_feature_name": r.trna_feature_name,
        "trna_verified": None if r.trna_verified is None else bool(r.trna_verified),
        "notes": r.notes,
        "n_wells": n_wells,
    }


def reporter_well_counts(db: Session) -> dict[int, int]:
    return dict(db.execute(select(PlateWellReporter.reporter_plasmid_id, func.count()).group_by(PlateWellReporter.reporter_plasmid_id)).all())


def map_summary(db: Session, m: PlasmidMap) -> dict:
    synthetases = db.execute(
        select(Synthetase.id, Synthetase.name)
        .join(SynthetasePlasmidMap, SynthetasePlasmidMap.synthetase_id == Synthetase.id)
        .where(SynthetasePlasmidMap.plasmid_map_id == m.id)
        .order_by(Synthetase.name)
    ).all()
    reporters = db.execute(select(ReporterPlasmid.id, ReporterPlasmid.name).where(ReporterPlasmid.plasmid_map_id == m.id).order_by(ReporterPlasmid.name)).all()
    return {
        "id": m.id,
        "path": m.path,
        "mtime": m.mtime,
        "topology": m.topology,
        "bp": m.bp,
        "properties": {p.name: p.value for p in m.properties},
        "synthetases": [{"id": i, "name": n} for i, n in synthetases],
        "reporters": [{"id": i, "name": n} for i, n in reporters],
    }


@router.get("/reporters", response_model=list[ReporterOut])
def list_reporters(db: Session = Depends(get_db)):
    counts = reporter_well_counts(db)
    reporters = db.scalars(select(ReporterPlasmid).options(selectinload(ReporterPlasmid.aliases), selectinload(ReporterPlasmid.trna)).order_by(ReporterPlasmid.name)).all()
    return [reporter_out(r, counts.get(r.id, 0)) for r in reporters]


@router.get("/plasmid-maps/{map_id}", response_model=PlasmidMapDetail)
def get_plasmid_map(map_id: int, db: Session = Depends(get_db)):
    m = db.get(
        PlasmidMap,
        map_id,
        options=[
            selectinload(PlasmidMap.properties),
            selectinload(PlasmidMap.features).selectinload(PlasmidMapFeature.segments),
            selectinload(PlasmidMap.primers).selectinload(PlasmidMapPrimer.sites),
        ],
    )
    if m is None:
        raise HTTPException(404, "Plasmid map not found")
    return {
        **map_summary(db, m),
        "sequence": m.sequence,
        "features": [
            {"id": f.id, "name": f.name, "type": f.type, "strand": f.strand, "reading_frame": f.reading_frame, "segments": [(s.start, s.end) for s in f.segments]}
            for f in m.features
        ],
        "primers": [
            {"id": p.id, "name": p.name, "sequence": p.sequence, "description": p.description, "sites": [(s.start, s.end, s.strand) for s in p.sites]}
            for p in m.primers
        ],
    }


@router.get("/references", response_model=list[ReferenceOut])
def list_references(q: str | None = None, citation_type: str | None = None, limit: int = 500, offset: int = 0, db: Session = Depends(get_db)):
    stmt = select(Reference)
    if q:
        stmt = stmt.where(Reference.citation_text.ilike(f"%{q}%") | Reference.url_or_doi.ilike(f"%{q}%"))
    if citation_type:
        stmt = stmt.where(Reference.citation_type == citation_type)
    return db.scalars(stmt.order_by(Reference.citation_text).offset(offset).limit(limit)).all()
