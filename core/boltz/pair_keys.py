"""The pair of a boltz_pair_summary / boltz_pair_metric row, read through the predictions / structures the row is linked to.

The two tables have no key columns: a row is linked (boltz_pair_summary_prediction, boltz_pair_metric_structure) to the predictions it
summarises / the structures its values were calculated from, and all of them belong to jobs of one pair: one campaign, synthetase,
substrate, substrate form and oligomeric state. These helpers give that key as a subquery to join to, one row per summary / pair-metric row.
(They take MIN() over the linked jobs; the rows are made per pair, so MIN() is the one value, which the tests check.)
"""

from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.sql import Subquery

from core.models import (
    BoltzJob,
    BoltzPairMetricStructure,
    BoltzPairSummaryPrediction,
    BoltzPrediction,
    BoltzStructure,
)

KEY_NAMES = ("campaign_id", "synthetase_id", "substrate_id", "substrate_form", "oligomeric_state")


def summary_keys() -> Subquery:
    """Columns: pair_summary_id, campaign_id, synthetase_id, substrate_id, substrate_form, oligomeric_state."""
    link = BoltzPairSummaryPrediction
    return (
        select(link.pair_summary_id.label("pair_summary_id"), *[func.min(getattr(BoltzJob, name)).label(name) for name in KEY_NAMES])
        .select_from(link)
        .join(BoltzPrediction, BoltzPrediction.id == link.prediction_id)
        .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
        .group_by(link.pair_summary_id)
        .subquery("summary_keys")
    )


def metric_keys() -> Subquery:
    """Columns: pair_metric_id, metric_id, campaign_id, synthetase_id, substrate_id, substrate_form, oligomeric_state."""
    link = BoltzPairMetricStructure
    return (
        select(
            link.pair_metric_id.label("pair_metric_id"), func.min(link.metric_id).label("metric_id"),
            *[func.min(getattr(BoltzJob, name)).label(name) for name in KEY_NAMES],
        )
        .select_from(link)
        .join(BoltzStructure, BoltzStructure.id == link.structure_id)
        .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
        .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
        .group_by(link.pair_metric_id)
        .subquery("metric_keys")
    )
