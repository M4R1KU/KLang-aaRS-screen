"""Page data of the dashboard (the home page) and the analysis page, with the filter form they share, for the SolidJS frontend.

Everything is read from the Boltz tables when the page is asked for (``core/dashboard/data.py``): there is no snapshot to build or to be out of date."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.deps import get_db
from app.routers.ui_common import json_safe, organism_dict
from core.appsettings import get
from core.analysis.dataset import AGGREGATES, GROUPS, PAIR_METRICS, SCORES, feature_group, feature_label
from core.boltz.metric_groups import structure_metric_order
from core.analysis.view import COLOURS, SCALES, Options, build_view as build_analysis_view, dataset_csv, query_string
from core.dashboard.filters import (
    COLOUR_CHOICES,
    MEASURED_CHOICES,
    OUTDATED_CHOICES,
    SCORE_CHOICES,
    UNKNOWN_ORGANISM,
    WILDTYPE_CHOICES,
    XSCALE_CHOICES,
    Filters,
)
from core.dashboard.data import filter_options, load_selection, read_jobs
from core.dashboard.view import build_metric_figures, build_view
from core.models import BoltzMetric

router = APIRouter(prefix="/api/ui", tags=["ui"])


def _choices(mapping: dict[str, str]) -> list[dict]:
    return [{"key": key, "label": label} for key, label in mapping.items()]


def filter_form(all_jobs: list) -> dict:
    """What the job filter form offers: the values the jobs have, with their counts."""
    options = filter_options(all_jobs)
    return {
        "organisms": [{"value": value, "count": count, **({"organism": organism_dict(value)} if value != UNKNOWN_ORGANISM else {"organism": None})} for value, count in options.organisms],
        "campaigns": options.campaigns,
        "forms": options.forms,
        "states": options.states,
        "parents": options.parents,
        "wildtype_choices": _choices(WILDTYPE_CHOICES),
        "outdated_choices": _choices(OUTDATED_CHOICES),
        "measured_choices": _choices(MEASURED_CHOICES),
        "unknown_organism": UNKNOWN_ORGANISM,
    }


def _filters_dict(filters: Filters) -> dict:
    return {**asdict(filters), "organisms": list(filters.organisms)}


# ─────────────────────────────────────────────────────────────────
# The dashboard
# ─────────────────────────────────────────────────────────────────


@router.get("/dashboard")
def dashboard(request: Request, db: Session = Depends(get_db)):
    filters = Filters.from_query(request.query_params)
    v = build_view(load_selection(db, filters), filters)
    return json_safe({
        "filters": _filters_dict(filters),
        "descriptions": filters.descriptions(),
        "score_choices": _choices(SCORE_CHOICES),
        "xscale_choices": _choices(XSCALE_CHOICES),
        "colour_choices": _choices(COLOUR_CHOICES),
        "form": filter_form(v.selection.all_jobs),
        "content": {
            "n_jobs_total": len(v.selection.all_jobs),
            "kpis": asdict(v.kpis),
            "colour": None if v.grouping is None else {"by": v.grouping.by, "label": v.grouping.label, "legend": v.colour_legend},
            "figures": v.figures,
            "score_figures": v.score_figures,
            "score_label": v.score_label,
            "least_consistent": [{**asdict(s), "spread": s.spread} for s in v.least_consistent],
            "synthetase_ranking": [asdict(r) for r in v.synthetase_ranking],
            "substrate_ranking": [asdict(r) for r in v.substrate_ranking],
            "correlation_note": v.correlation_note,
        },
    })


@router.get("/dashboard/metrics")
def dashboard_metrics(request: Request, db: Session = Depends(get_db)):
    """The histograms of the structure metrics and of the PLIP interactions for the same filters. They need the metric values of every selected prediction (over a million rows for the
    whole screen), so the page asks for them only when the folded section is opened."""
    filters = Filters.from_query(request.query_params)
    selection = load_selection(db, filters, with_metrics=True)
    metric_figures, plip_figures = build_metric_figures(selection, filters)
    return {"metric_figures": metric_figures, "plip_figures": plip_figures}


# ─────────────────────────────────────────────────────────────────
# The analysis page
# ─────────────────────────────────────────────────────────────────


@router.get("/analysis")
def analysis(request: Request, db: Session = Depends(get_db)):
    filters, options = Filters.from_query(request.query_params), Options.from_query(request.query_params)
    base = {
        "filters": _filters_dict(filters),
        "descriptions": filters.descriptions(),
        "options": {**asdict(options), "features": list(options.features)},
        "aggregates": AGGREGATES,
        "group_labels": GROUPS,
        "aggregate_choices": _choices(AGGREGATES),
        "scale_choices": _choices(SCALES),
        "colour_choices": _choices(COLOURS),
        "component_choices": list(range(1, get("analysis.max_components_choice") + 1)),
    }
    v = build_analysis_view(db, filters, options)
    form = {**filter_form(read_jobs(db)), "feature_groups": {key: features for key, features in all_features(db).items()}}
    content = {"problem": v.problem}
    if v.problem is None:
        rows = v.dataset.rows
        content.update(
            {
                "n_pairs": len(rows),
                "n_synthetases": len({r.synthetase_id for r in rows}),
                "n_substrates": len({r.substrate_id for r in rows}),
                "n_features": len(v.dataset.features),
                "components_for_80": v.components_for_80,
                "findings": v.findings,
                "figures": v.figures,
                "organisms": [{"name": name, "organism": organism_dict(name), "count": count} for name, count in v.organisms],
                "substrates": [asdict(i) for i in v.substrates],
                "synthetases": [asdict(i) for i in v.synthetases],
                "max_legend": v.max_legend,
                "components": [asdict(c) for c in v.components[:10]],
                "features": [asdict(f) for f in v.features],
                "pcx": v.pcx,
                "pcy": v.pcy,
                "notes": v.notes,
                "query": query_string(filters, options, v.dataset.available),
            }
        )
    return json_safe({**base, "form": form, "content": content})


@router.get("/analysis/data.csv")
def analysis_data(request: Request, db: Session = Depends(get_db)):
    """The pairs of the analysis with their activity, features and principal components, for other tools."""
    filters, options = Filters.from_query(request.query_params), Options.from_query(request.query_params)
    view = build_analysis_view(db, filters, options)
    return Response(dataset_csv(view), media_type="text/csv", headers={"Content-Disposition": 'attachment; filename="analysis_pairs.csv"'})


# ─────────────────────────────────────────────────────────────────
# helpers (they were part of the Jinja pages)
# ─────────────────────────────────────────────────────────────────


def all_features(db: Session) -> dict[str, list[tuple[str, str]]]:
    """Every feature the page can use, by group: (name, label); the structure metrics are the registered ones."""
    names = [*SCORES, *sorted(db.scalars(select(BoltzMetric.name).where(BoltzMetric.level == "structure")), key=structure_metric_order), *PAIR_METRICS]
    groups: dict[str, list[tuple[str, str]]] = {key: [] for key in GROUPS}
    for name in names:
        groups[feature_group(name)].append((name, feature_label(name)))
    return groups
