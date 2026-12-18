"""The predictions grouped by synthetase / substrate pair."""

from __future__ import annotations

from typing import NamedTuple

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.boltz.metrics.registry import MetricError
from core.models import BoltzCampaign, BoltzJob, BoltzPrediction, BoltzStructure


class PairKey(NamedTuple):
    """A synthetase / substrate pair in one campaign, substrate form and oligomeric state (the key of boltz_pair_metric)."""

    campaign_id: int
    synthetase_id: int
    substrate_id: int | None  # None: a pair without a substrate (form "none")
    substrate_form: str
    oligomeric_state: str


def find_campaign_id(session: Session, name: str) -> int:
    """The id of the campaign with this name; MetricError (listing the campaigns there are) for an unknown one."""
    campaign_id = session.scalar(select(BoltzCampaign.id).where(BoltzCampaign.name == name))
    if campaign_id is None:
        known = ", ".join(f"'{n}'" for n in session.scalars(select(BoltzCampaign.name).order_by(BoltzCampaign.name))) or "none"
        raise MetricError(f"unknown campaign '{name}' (campaigns in the database: {known})")
    return campaign_id


def group_structures(session: Session, campaign_id: int | None = None) -> dict[PairKey, list[int]]:
    """The ids of the top-ranked structures (model_index 0) of every pair; only those of one campaign if given.

    A pair that has a current job is grouped from its current jobs only (the predictions of an outdated job that a regenerated
    job replaced do not count); a pair with only outdated jobs keeps them."""
    query = (
        select(
            BoltzJob.campaign_id, BoltzJob.synthetase_id, BoltzJob.substrate_id, BoltzJob.substrate_form,
            BoltzJob.oligomeric_state, BoltzJob.outdated_reason.is_(None), BoltzStructure.id,
        )
        .select_from(BoltzStructure)
        .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
        .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
        .where(BoltzStructure.model_index == 0)
        .order_by(BoltzStructure.id)
    )
    if campaign_id is not None:
        query = query.where(BoltzJob.campaign_id == campaign_id)
    rows = session.execute(query).all()
    current = {tuple(row[:5]) for row in rows if row[5]}
    groups: dict[PairKey, list[int]] = {}
    for *key, is_current, structure_id in rows:
        if is_current or tuple(key) not in current:
            groups.setdefault(PairKey(*key), []).append(structure_id)
    return groups
