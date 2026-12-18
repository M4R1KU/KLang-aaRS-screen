"""Storing metric definitions, structure values and the values of pair-level metrics in the database."""

from __future__ import annotations

from collections import defaultdict

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.boltz.metrics.pair_groups import PairKey
from core.boltz.metrics.registry import MetricSpec
from core.boltz.pair_keys import metric_keys
from core.models import (
    BoltzJob,
    BoltzMetric,
    BoltzPairMetric,
    BoltzPairMetricStructure,
    BoltzPrediction,
    BoltzStructure,
    BoltzStructureMetric,
)
from core.stats import describe


# ---------------------------------------------------------------------------
# metric definitions
# ---------------------------------------------------------------------------


def ensure_metric(
    session: Session, spec: MetricSpec, recompute: bool, dry_run: bool, campaign_id: int | None = None
) -> tuple[BoltzMetric | None, str]:
    """The stored definition of a metric and its state: "new", "outdated" (another version, or --recompute) or "current".

    An outdated metric loses its stored values (they are recomputed); nothing is written in a dry run. A raised
    `version` invalidates the values of every campaign, so they all go; `recompute` only drops those of `campaign_id`
    when one is given (the other campaigns are not being calculated, so their values stay)."""
    row = session.scalar(select(BoltzMetric).where(BoltzMetric.name == spec.name))
    if row is None:
        return (None if dry_run else _create_metric(session, spec)), "new"
    if row.version != spec.version or recompute:
        if not dry_run:
            _reset_metric(session, row, spec, only_campaign_id=None if row.version != spec.version else campaign_id)
        return row, "outdated"
    return row, "current"


def _create_metric(session: Session, spec: MetricSpec) -> BoltzMetric:
    row = BoltzMetric(
        name=spec.name, description=spec.description, unit=spec.unit, level=spec.level, version=spec.version, parameters=spec.parameters
    )
    session.add(row)
    session.commit()
    return row


def _reset_metric(session: Session, row: BoltzMetric, spec: MetricSpec, only_campaign_id: int | None = None) -> None:
    """Drop the values of a metric (only those of one campaign if given) and take over the definition of the registered method."""
    structures = delete(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == row.id)
    pairs = delete(BoltzPairMetric).where(BoltzPairMetric.metric_id == row.id)
    if only_campaign_id is not None:
        in_campaign = (
            select(BoltzStructure.id)
            .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
            .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
            .where(BoltzJob.campaign_id == only_campaign_id)
        )
        structures = structures.where(BoltzStructureMetric.structure_id.in_(in_campaign))
        keys = metric_keys()  # the campaign of a pair row is that of the jobs of its structures
        pairs = pairs.where(BoltzPairMetric.id.in_(select(keys.c.pair_metric_id).where(keys.c.campaign_id == only_campaign_id)))
    session.execute(structures)
    session.execute(pairs)
    row.version, row.description, row.unit, row.level, row.parameters = (
        spec.version, spec.description, spec.unit, spec.level, spec.parameters
    )
    session.commit()


# ---------------------------------------------------------------------------
# what is stored already
# ---------------------------------------------------------------------------


def stored_structure_ids(session: Session, metric_id: int) -> set[int]:
    return set(session.scalars(select(BoltzStructureMetric.structure_id).where(BoltzStructureMetric.metric_id == metric_id)))


def stored_pair_structures(session: Session, metric_id: int) -> dict[PairKey, frozenset[int]]:
    """For each pair with a stored value: the structures the value was calculated from (a row that has lost structures, or none,
    since then is a different set, so the value counts as out of date)."""
    keys = metric_keys()
    rows = session.execute(
        select(
            keys.c.campaign_id, keys.c.synthetase_id, keys.c.substrate_id, keys.c.substrate_form, keys.c.oligomeric_state,
            BoltzPairMetricStructure.structure_id,
        )
        .select_from(keys)
        .join(BoltzPairMetricStructure, BoltzPairMetricStructure.pair_metric_id == keys.c.pair_metric_id)
        .where(keys.c.metric_id == metric_id)
    )
    found: dict[PairKey, set[int]] = defaultdict(set)
    for *key, structure_id in rows:
        found[PairKey(*key)].add(structure_id)
    return {key: frozenset(ids) for key, ids in found.items()}


# ---------------------------------------------------------------------------
# writing
# ---------------------------------------------------------------------------


def add_pair_metric(session: Session, metric_id: int, structure_ids: list[int], values: list[float]) -> None:
    """The values a pair-level metric calculated for the predictions of a pair, as n / mean / SD / min / max, linked to the structures they
    were calculated from. Only pair-level metrics are stored here: a structure-level metric has its values in boltz_structure_metric
    (the mean over a pair is a query over it)."""
    stats = describe(values)
    session.add(BoltzPairMetric(
        metric_id=metric_id, n_predictions=len(structure_ids), n=stats.n, mean=stats.mean, sd=stats.sd,
        value_min=stats.minimum, value_max=stats.maximum,
        structures=[BoltzPairMetricStructure(structure_id=structure_id, metric_id=metric_id) for structure_id in structure_ids],
    ))


def delete_pair_metric(session: Session, key: PairKey, metric_id: int | None = None) -> None:
    """Delete the rows of the pair (of one metric, or of all metrics): those that are linked to a structure of its jobs."""
    keys = metric_keys()
    in_pair = select(keys.c.pair_metric_id).where(
        keys.c.campaign_id == key.campaign_id, keys.c.synthetase_id == key.synthetase_id, keys.c.substrate_id.is_not_distinct_from(key.substrate_id),  # NULL: a pair without a substrate
        keys.c.substrate_form == key.substrate_form, keys.c.oligomeric_state == key.oligomeric_state,
    )
    if metric_id is not None:
        in_pair = in_pair.where(keys.c.metric_id == metric_id)
    session.execute(delete(BoltzPairMetric).where(BoltzPairMetric.id.in_(in_pair)))


def delete_unlinked_pair_metrics(session: Session) -> int:
    """Delete the rows that lost all their structures (the predictions they were calculated from were deleted or replaced). Returns their number."""
    linked = select(BoltzPairMetricStructure.pair_metric_id)
    return session.execute(delete(BoltzPairMetric).where(BoltzPairMetric.id.not_in(linked))).rowcount
