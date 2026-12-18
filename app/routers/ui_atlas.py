"""Page data of the synthetase atlas: the ESMC embeddings of the synthetases on a plane (core/atlas.py), and the details of one synthetase for the sidebar."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db
from app.routers.ui_common import organism_dict
from app.routers.ui_synthetases import _plates_by_synthetase, _tried_counts
from core.plate_editor import plate_color
from core import atlas as atlas_core
from core import atlas_colours
from core import esmc_embeddings as ee
from core.master_queries import synthetase_activity_calls, synthetase_groups, synthetase_options, intended_links
from core.models import Synthetase

router = APIRouter(prefix="/api/ui/atlas", tags=["ui"])

COMMAND = "uv run python scripts/compute_esmc_embeddings.py"


def _choose_model(requested: str | None) -> tuple[str, list[str]]:
    """The model to show and the models that have a file: the requested one if it has a file, else the default (ESMC-6B) if it has, else the first that has; the default if none has."""
    models = ee.available_models()
    if requested in models:
        return requested, models
    return (ee.MODEL_REPO if ee.MODEL_REPO in models or not models else models[0]), models


def _current(db: Session, model: str):
    """The embeddings in the file of `model` that still belong to the stored sequences, with what is missing: (embeddings or None, file, stamp, n_missing, n_changed, n_total)."""
    path = ee.embeddings_path(model)
    have = atlas_core.load(path)
    wanted = ee.targets(db)
    if have is None:
        return None, path, None, len(wanted), 0, len(wanted)
    done = dict(zip(have.ids, have.hashes))
    n_changed = sum(1 for t in wanted if t.synthetase_id in done and done[t.synthetase_id] != t.sha1)
    n_missing = sum(1 for t in wanted if t.synthetase_id not in done)
    stat = path.stat()
    return have, path, (str(path), stat.st_mtime_ns, stat.st_size), n_missing, n_changed, len(wanted)


@router.get("")
def atlas_page(method: str = "tsne", model: str | None = None, scaffold: int | None = None, centred: bool = False, reference: str = "wildtype", db: Session = Depends(get_db)):
    """The atlas. With `scaffold` (a parent scaffold's id) only its synthetases are drawn, projected again and centred on the parent's own sequence. With `centred` every scaffold is moved
    to the same origin first (the vector of its parent taken off every synthetase of it; `reference` "wildtype" or "mean"); together, the one scaffold is centred that way. See core/atlas.py."""
    if method not in atlas_core.available_methods():
        raise HTTPException(400, f"method must be one of {', '.join(atlas_core.available_methods())}")
    if reference not in atlas_core.REFERENCES:
        raise HTTPException(400, f"reference must be one of {', '.join(atlas_core.REFERENCES)}")
    model, models = _choose_model(model)
    have, path, stamp, n_missing, n_changed, n_total = _current(db, model)
    base = {
        "file": str(path), "command": COMMAND, "model": model, "models": [{"key": m, "text": ee.model_slug(m)} for m in models],
        "methods": [{"key": k, "text": t} for k, t in atlas_core.available_methods().items()], "method": method,
        "references": [{"key": k, "text": t} for k, t in atlas_core.REFERENCES.items()],
    }
    if have is None or len(have) < 3:
        return {**base, "available": False, "n_embedded": 0 if have is None else len(have), "n_missing": n_missing, "n_changed": n_changed, "n_total": n_total, "points": []}

    synthetases = {s.id: s for s in db.scalars(select(Synthetase).where(Synthetase.id.in_(have.ids)).options(*synthetase_options()))}
    current = {t.synthetase_id: t.sha1 for t in ee.targets(db)}
    # the synthetases that can be drawn: still there, and embedded from the sequence they have now
    valid = [synthetase_id for i, synthetase_id in enumerate(have.ids) if synthetase_id in synthetases and current.get(synthetase_id) == have.hashes[i]]
    options: dict[int, dict] = {}
    for synthetase_id in valid:
        s = synthetases[synthetase_id]
        options.setdefault(s.parent_scaffold_id, {"id": s.parent_scaffold_id, "name": s.scaffold_name, "n": 0})["n"] += 1
    scaffold_options = sorted(options.values(), key=lambda o: o["name"].lower())

    shown = have
    chosen = None
    if scaffold is not None:
        if scaffold not in options:
            raise HTTPException(404, "No embedded synthetase of that scaffold")
        if options[scaffold]["n"] < 3:
            raise HTTPException(400, f"The scaffold {options[scaffold]['name']} has {options[scaffold]['n']} embedded synthetase(s): its own atlas needs at least 3")
        chosen = [i for i in valid if synthetases[i].parent_scaffold_id == scaffold]
        shown = atlas_core.subset(have, chosen)
    groups = [synthetases[i].parent_scaffold_id if i in synthetases else None for i in shown.ids]
    wild = [bool(i in synthetases and synthetases[i].is_wildtype) for i in shown.ids]
    wild_rows = [i for i, w in enumerate(wild) if w]
    # the plane depends on which synthetases are in it and on which are wild types, not only on the file
    signature = hash((tuple(shown.ids), tuple(wild)))

    centred_info = None
    scaffold_view = None
    if centred:
        moved, without = atlas_core.centre_on_scaffolds(shown, groups, wild, reference)
        projection = atlas_core.project(moved, method, (*stamp, "centred", reference, signature), origin=True)
        names = {s.parent_scaffold_id: s.scaffold_name for s in synthetases.values()}
        centred_info = {"reference": reference, "without_wildtype": sorted(names[g] for g in without if g in names)}
        if scaffold is not None:  # the parent is at the origin already
            scaffold_view = {"id": scaffold, "name": options[scaffold]["name"], "centre": "wildtype" if wild_rows and reference == "wildtype" else "centroid", "centre_ids": [shown.ids[i] for i in wild_rows]}
    elif scaffold is None:
        projection = atlas_core.project(have, method, stamp)
    else:
        projection = atlas_core.project(shown, method, (*stamp, "scaffold", signature))
        projection, kind = atlas_core.centre(projection, wild_rows)
        scaffold_view = {"id": scaffold, "name": options[scaffold]["name"], "centre": kind, "centre_ids": [shown.ids[i] for i in wild_rows]}

    tried = _tried_counts(db)
    points = []
    for i, synthetase_id in enumerate(shown.ids):
        s = synthetases.get(synthetase_id)
        if s is None or current.get(synthetase_id) != shown.hashes[i]:
            continue  # deleted since, or its sequence changed after it was embedded
        points.append(
            {
                "id": s.id,
                "name": s.name,
                "x": round(float(projection.x[i]), 5),
                "y": round(float(projection.y[i]), 5),
                "scaffold_id": s.parent_scaffold_id,
                "scaffold": s.scaffold_name,
                "organism": organism_dict(s.organism),
                "is_wildtype": bool(s.is_wildtype),
                "mutation_string": s.mutation_string,
                "n_mutations": len(s.mutations),  # the substitutions (a loop swap is not counted)
                "tried": tried.get(s.id, 0),
            }
        )
    scaffolds = {}
    for p in points:
        scaffolds.setdefault(p["scaffold_id"], {"id": p["scaffold_id"], "name": p["scaffold"], "organism": p["organism"], "n": 0})["n"] += 1
    return {
        **base,
        "available": True,
        "embedding_model": have.model,
        "dimension": have.dimension,
        "note": projection.note,
        "n_embedded": len(points),
        "n_missing": n_missing,
        "n_changed": n_changed,
        "n_total": n_total,
        "scaffolds": sorted(scaffolds.values(), key=lambda s: -s["n"]),
        "scaffold_options": scaffold_options,  # every scaffold that has embedded synthetases (the choice of the scaffold view), whatever is drawn
        "scaffold_view": scaffold_view,
        "centred": centred_info,
        "points": points,
    }


@router.get("/colours")
def atlas_colours_page(mode: str, substrate: int | None = None, db: Session = Depends(get_db)):
    """What the dots can be coloured by besides the sequence data (core/atlas_colours.py): the measured activity or the literature calls, for all substrates or one. Before the
    route of a synthetase, or "colours" would be taken for its id."""
    if mode not in atlas_colours.MODES:
        raise HTTPException(400, f"mode must be one of {', '.join(atlas_colours.MODES)}")
    found = atlas_colours.colours(db, mode, substrate)
    if found is None:
        raise HTTPException(404, "No data for that substrate")
    return {**found, "values": {str(synthetase_id): value for synthetase_id, value in found["values"].items()}}


@router.get("/{synthetase_id}")
def atlas_detail(synthetase_id: int, model: str | None = None, db: Session = Depends(get_db)):
    """What the sidebar of the atlas shows about one synthetase, with its nearest neighbours in the embedding space."""
    s = db.get(Synthetase, synthetase_id, options=synthetase_options())
    if s is None:
        raise HTTPException(404, "Synthetase not found")
    have = atlas_core.load(ee.embeddings_path(_choose_model(model)[0]))
    near = atlas_core.neighbours(have, synthetase_id, 10) if have is not None else []
    names = {
        row.id: row
        for row in db.scalars(select(Synthetase).where(Synthetase.id.in_([i for i, _ in near])).options(*synthetase_options()))
    }
    calls = synthetase_activity_calls(db, synthetase_id)
    return {
        "id": s.id,
        "name": s.name,
        "alias_names": s.alias_names,
        "scaffold_id": s.parent_scaffold_id,
        "scaffold": s.scaffold_name,
        "organism": organism_dict(s.organism),
        "oligomeric_state": s.oligomeric_state,
        "is_wildtype": bool(s.is_wildtype),
        "mutation_string": s.mutation_string,
        "n_mutations": len(s.mutations),
        "n_loop_swaps": len(s.loop_replacements),
        "length": len(s.sequence.sequence) if s.sequence else None,
        "lab_comments": s.lab_comments,
        "tried": _tried_counts(db).get(s.id, 0),
        "plates": [{"id": plate_id, "label": label, "color": plate_color(color)} for plate_id, label, color in _plates_by_synthetase(db).get(s.id, [])],
        "groups": [{"kind_text": g["kind_text"], "label": g["label"], "n_members": len(g["members"])} for g in synthetase_groups(db, s.id)],
        "intended": [link["substrate_label"] for link in intended_links(db, synthetase_id=s.id)],
        "literature": {"active": sum(1 for c in calls if c["outcome"] == "active"), "inactive": sum(1 for c in calls if c["outcome"] == "inactive")},
        "neighbours": [
            {
                "id": other_id,
                "name": names[other_id].name,
                "similarity": round(similarity, 4),
                "scaffold": names[other_id].scaffold_name,
                "mutation_string": names[other_id].mutation_string,
            }
            for other_id, similarity in near
            if other_id in names
        ],
    }
