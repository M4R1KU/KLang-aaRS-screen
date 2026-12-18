"""Reusable read queries shared between the JSON API and server-rendered pages."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence

from sqlalchemy import func, select, Row
from sqlalchemy.orm import Session

from core.models import PlateWell, Run, Substrate, Synthetase, WellMeasurement


@dataclass
class TriedPair:
    synthetase_id: int
    synthetase_name: str
    substrate_id: int
    substrate_abbreviation: str | None
    substrate_full_name: str
    best_relative_to_wt: float | None
    n_runs: int
    most_recent_run_date: str | None

def get_tried_pairs(db: Session) -> Sequence[Row[tuple[Any, ...] | Any]]:
    return db.execute(
        select(
            PlateWell.synthetase_id,
            Synthetase.name,
            Run.substrate_id,
            Substrate.abbreviation,
            Substrate.full_name,
            WellMeasurement.relative_to_wt,
            Run.run_date,
        )
        .join(WellMeasurement, WellMeasurement.plate_well_id == PlateWell.id)
        .join(Run, Run.id == WellMeasurement.run_id)
        .join(Synthetase, Synthetase.id == PlateWell.synthetase_id)
        .join(Substrate, Substrate.id == Run.substrate_id)
        .where(PlateWell.role == "assigned_construct")
        .where(Run.substrate_id.isnot(None))
    ).all()


def list_tried_pairs(db: Session) -> list[TriedPair]:
    """One row per (synthetase, substrate) pair that has at least one
    well_measurement from an assigned_construct well, with the best
    relative-to-WT value seen and the most recent run date."""
    rows = get_tried_pairs(db)

    grouped: dict[tuple[int, int], dict] = {}
    for synth_id, synth_name, sub_id, sub_abbrev, sub_full_name, relative_to_wt, run_date in rows:
        key = (synth_id, sub_id)
        entry = grouped.setdefault(
            key,
            {
                "synthetase_id": synth_id,
                "synthetase_name": synth_name,
                "substrate_id": sub_id,
                "substrate_abbreviation": sub_abbrev,
                "substrate_full_name": sub_full_name,
                "values": [],
                "run_dates": [],
            },
        )
        entry["values"].append(relative_to_wt)
        entry["run_dates"].append(run_date)

    pairs = []
    for entry in grouped.values():
        finite_values = [v for v in entry["values"] if v is not None]
        pairs.append(
            TriedPair(
                synthetase_id=entry["synthetase_id"],
                synthetase_name=entry["synthetase_name"],
                substrate_id=entry["substrate_id"],
                substrate_abbreviation=entry["substrate_abbreviation"],
                substrate_full_name=entry["substrate_full_name"],
                best_relative_to_wt=max(finite_values) if finite_values else None,
                n_runs=len(entry["values"]),
                most_recent_run_date=max(entry["run_dates"]) if entry["run_dates"] else None,
            )
        )
    return pairs


def run_analysis_states(db: Session, run_ids: list[int]) -> dict[int, str]:
    """Per run: whether its assigned_construct wells are in the analysis set: "all", "partial" or "none".
    A run without such a measurement is missing from the result."""
    if not run_ids:
        return {}
    rows = db.execute(
        select(
            WellMeasurement.run_id,
            func.count(),
            func.sum(WellMeasurement.in_analysis_set),
        )
        .join(PlateWell, PlateWell.id == WellMeasurement.plate_well_id)
        .where(WellMeasurement.run_id.in_(run_ids), PlateWell.role == "assigned_construct")
        .group_by(WellMeasurement.run_id)
    ).all()
    return {run_id: "none" if not n_in else "all" if n_in == n else "partial" for run_id, n, n_in in rows}
