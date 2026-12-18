"""Page data of the reporter page and the plasmid map page (the map, its sequence and its features), for the SolidJS frontend."""

from __future__ import annotations

import re

from dataclasses import asdict

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.deps import get_db
from app.routers.master import reporter_out, reporter_well_counts
from app.routers.ui_common import json_safe, organism_dict
from core.models import PlasmidMap, PlasmidMapFeature, PlasmidMapPrimer, Plate, PlateWell, PlateWellReporter, ReporterPlasmid, Synthetase, SynthetasePlasmidMap
from core.organisms import trna_organism
from core.plasmid_linear_view import build_linear_view
from core.plasmid_map_view import build_map_view

router = APIRouter(prefix="/api/ui", tags=["ui"])


def viewer_dict(m: PlasmidMap, highlight_names: set[str] | None = None) -> dict:
    """What the viewer draws for map `m` (loaded by _load_map): the circular and the linear drawing, the features and the sequence."""
    v = build_map_view(m, highlight_names)
    lv = build_linear_view(m)
    return {"bp": v.bp, "sequence": m.sequence, "circular": asdict(v), "linear": asdict(lv)}


def map_dict(m: PlasmidMap) -> dict:
    return {
        "id": m.id,
        "path": m.path,
        "mtime": m.mtime,
        "topology": m.topology,
        "bp": m.bp,
        "n_features": len(m.features),
        "n_primers": len(m.primers),
        "properties": [{"name": p.name, "value": p.value} for p in m.properties],
    }


def _reporter_row(r: dict) -> dict:
    return {**r, "organism": organism_dict(r["organism"])}


@router.get("/reporters")
def reporter_list(reporter: int | None = None, db: Session = Depends(get_db)):
    counts = reporter_well_counts(db)
    reporters = db.scalars(
        select(ReporterPlasmid).options(selectinload(ReporterPlasmid.aliases), selectinload(ReporterPlasmid.trna)).order_by(ReporterPlasmid.name)
    ).all()
    # the selected reporter (?reporter=<id>), else the first one that has a map
    selected = next((r for r in reporters if r.id == reporter), None) or next((r for r in reporters if r.plasmid_map_id), None)
    return {
        "reporters": [
            {"id": r.id, "name": r.name, "n_wells": counts.get(r.id, 0), "plasmid_map_id": r.plasmid_map_id,
             "lab_class": r.trna.lab_class if r.trna else None, "organism": organism_dict(trna_organism(r.trna.lab_class) if r.trna else None)}
            for r in reporters
        ],
        "selected_id": selected.id if selected else None,
    }


@router.get("/reporters/{reporter_id}")
def reporter_workspace(reporter_id: int, db: Session = Depends(get_db)):
    reporter = db.get(ReporterPlasmid, reporter_id, options=[selectinload(ReporterPlasmid.aliases), selectinload(ReporterPlasmid.trna)])
    if reporter is None:
        raise HTTPException(404, "Reporter plasmid not found")
    n_wells = reporter_well_counts(db).get(reporter.id, 0)
    m = _load_map(db, reporter.plasmid_map_id) if reporter.plasmid_map_id else None
    shared = []
    if m is not None:
        shared = db.execute(
            select(ReporterPlasmid.id, ReporterPlasmid.name).where(ReporterPlasmid.plasmid_map_id == m.id, ReporterPlasmid.id != reporter.id).order_by(ReporterPlasmid.name)
        ).all()
    return json_safe(
        {
            "reporter": _reporter_row(_with_organism(reporter_out(reporter, n_wells))),
            "plates": _reporter_plates(db, reporter.id),
            "shared_with": [{"id": i, "name": n} for i, n in shared],
            "map": map_dict(m) if m else None,
            "viewer": viewer_dict(m, {reporter.trna_feature_name} if reporter.trna_feature_name else None) if m else None,
        }
    )


@router.get("/plasmid-maps/{map_id}")
def plasmid_map_page(map_id: int, db: Session = Depends(get_db)):
    """A plasmid map (e.g. a synthetase's): the synthetases whose sequence it encodes, the map file's details and the viewer."""
    m = _load_map(db, map_id)
    if m is None:
        raise HTTPException(404, "Plasmid map not found")
    synthetases = db.execute(
        select(Synthetase, SynthetasePlasmidMap.is_primary)
        .join(SynthetasePlasmidMap, SynthetasePlasmidMap.synthetase_id == Synthetase.id)
        .where(SynthetasePlasmidMap.plasmid_map_id == m.id)
        .options(selectinload(Synthetase.parent_scaffold))
        .order_by(SynthetasePlasmidMap.is_primary.desc(), Synthetase.name)
    ).all()
    reporters = db.execute(select(ReporterPlasmid.id, ReporterPlasmid.name).where(ReporterPlasmid.plasmid_map_id == m.id).order_by(ReporterPlasmid.name)).all()
    return json_safe(
        {
            "name": map_name(m),
            "synthetases": [{"id": s.id, "name": s.name, "organism": organism_dict(s.organism), "is_primary": bool(primary)} for s, primary in synthetases],
            "reporters": [{"id": i, "name": n} for i, n in reporters],
            "map": map_dict(m),
            "viewer": viewer_dict(m),
        }
    )


# ─────────────────────────────────────────────────────────────────
# helpers (they were part of the Jinja pages)
# ─────────────────────────────────────────────────────────────────


def _load_map(db: Session, map_id: int) -> PlasmidMap | None:
    return db.get(
        PlasmidMap,
        map_id,
        options=[
            selectinload(PlasmidMap.properties),
            selectinload(PlasmidMap.features).selectinload(PlasmidMapFeature.segments),
            selectinload(PlasmidMap.features).selectinload(PlasmidMapFeature.qualifiers),
            selectinload(PlasmidMap.primers).selectinload(PlasmidMapPrimer.sites),
        ],
    )


def _reporter_plates(db: Session, reporter_id: int) -> list[str]:
    """The plates (abbreviation, else name) that have a well with this reporter."""
    return [
        abbreviation or name
        for abbreviation, name in db.execute(
            select(Plate.abbreviation, Plate.name)
            .select_from(PlateWellReporter)
            .join(PlateWell, PlateWell.id == PlateWellReporter.plate_well_id)
            .join(Plate, Plate.id == PlateWell.plate_id)
            .where(PlateWellReporter.reporter_plasmid_id == reporter_id)
            .distinct()
            .order_by(Plate.name)
        )
    ]


def _with_organism(out: dict) -> dict:
    """A reporter (reporter_out) with the organism of its tRNA, for the colour dot."""
    out["organism"] = trna_organism(out["trna"]["lab_class"]) if out["trna"] else None
    return out


def map_name(m: PlasmidMap) -> str:
    """A plasmid map's name: its file name without the folder and the extension."""
    name = re.split(r"[\\/]", m.path)[-1]
    return name.rsplit(".", 1)[0] if "." in name else name
