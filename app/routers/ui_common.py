"""Serializers shared by the page endpoints of the SolidJS frontend (``ui_*.py``): plain dicts, FastAPI turns them into JSON."""

from __future__ import annotations

import math

from core.boltz.summary import PairSummaryRow
from core.organisms import organism_color, organism_text_color

SCORE_FIELDS = ("ligand_iptm", "iptm", "complex_plddt", "confidence_score", "affinity_pred_value")


def organism_dict(name: str | None) -> dict | None:
    """An origin organism with the colours of its badge (the same on every page: core/organisms.py)."""
    if not name:
        return None
    return {"name": name, "color": organism_color(name), "text_color": organism_text_color(name)}


def reference_dict(reference) -> dict:
    return {
        "id": reference.id,
        "citation_type": reference.citation_type,
        "citation_text": reference.citation_text,
        "url_or_doi": reference.url_or_doi,
    }


def boltz_pair_dict(row: PairSummaryRow) -> dict:
    """One line of the 'Boltz-2 predictions and measured activity' table."""
    summary = row.summary
    scores = {name: {"mean": getattr(summary, f"{name}_mean"), "sd": getattr(summary, f"{name}_sd")} for name in SCORE_FIELDS}
    return {
        "synthetase_id": row.synthetase_id,
        "synthetase_name": row.synthetase_name,
        "substrate_id": row.substrate_id,
        "substrate_label": row.substrate_label,
        "campaign": row.campaign,
        "substrate_form": row.substrate_form,
        "oligomeric_state": row.oligomeric_state,
        "outdated_reason": row.outdated_reason,
        "best_structure_id": row.best_structure_id,
        "n_predictions": summary.n_predictions,
        "n_affinity": summary.n_affinity,
        "scores": scores,
        "affinity_probability_binary_mean": summary.affinity_probability_binary_mean,
    }


def json_safe(value):
    """The value with every NaN / infinity replaced by None (JSON has neither), looking into dicts, lists and tuples."""
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, dict):
        return {key: json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_safe(item) for item in value]
    return value
