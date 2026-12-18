"""The data behind the analysis page: one row per synthetase / substrate pair that has a measured activity and predictions.

The activity is the plate-reader activity relative to the sfGFP WT of the measurements the user put in the analysis set
(``well_measurement.in_analysis_set``), the mean (or best) of those per pair. The features are what the Boltz screen says about the same
pair: the confidence scores, the structure metrics (averaged over the pair's seeds) and the pair metrics (how well the seeds agree).
Which pairs are used follows the dashboard's filters (``core.dashboard.filters``), applied to the jobs read from the Boltz tables (``core.dashboard.data``).

Plain functions and dataclasses; the statistics are in ``core.analysis.pca`` and the drawing in ``core.analysis.view``.
"""

from __future__ import annotations

import statistics
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.appsettings import get
from core.boltz.metric_groups import PLIP_GROUP, is_plip_metric, plip_label, structure_metric_order
from core.dashboard.data import Selection
from core.boltz.pair_keys import metric_keys
from core.models import BoltzCampaign, BoltzMetric, BoltzPairMetric, PlateWell, Run, WellMeasurement

# the features, in the order they are listed and plotted
SCORES = {
    "ligand_iptm": "ligand ipTM",
    "iptm": "ipTM",
    "confidence_score": "confidence score",
    "complex_plddt": "complex pLDDT",
    "complex_pde": "complex PDE",
    "complex_ipde": "complex iPDE",
    "affinity_pred_value": "predicted affinity",
    "affinity_probability_binary": "binder probability",
}
PAIR_METRICS = ("seed_ca_rmsd", "sidechain_pose_rmsd")  # level "pair" in boltz_metric: one value per synthetase / substrate pair
GROUPS = {
    "scores": "Boltz confidence scores",
    "structure": "Structure metrics (mean over the seeds)",
    "plip": "PLIP interactions (protein-ligand contacts of the ncAA-AMP, mean over the seeds)",
    "pair": "Pair metrics (agreement of the seeds)",
}
AGGREGATES = {"mean": "mean of its measurements", "best": "best of its measurements"}


def feature_group(name: str) -> str:
    if name in SCORES:
        return "scores"
    if is_plip_metric(name):
        return PLIP_GROUP
    return "pair" if name in PAIR_METRICS else "structure"


def feature_label(name: str) -> str:
    return SCORES.get(name) or plip_label(name)



@dataclass
class PairRow:
    synthetase_id: int
    synthetase_name: str
    organism: str | None
    substrate_id: int
    substrate_label: str
    activity: float  # relative to the WT
    n_measurements: int
    n_predictions: int


@dataclass
class Dataset:
    """The complete rows (every kept feature present): `rows[i]` goes with `X[i]`."""

    rows: list[PairRow] = field(default_factory=list)
    features: list[str] = field(default_factory=list)
    X: np.ndarray = field(default_factory=lambda: np.empty((0, 0)))
    available: list[str] = field(default_factory=list)  # every feature the selection has, before choosing and dropping
    dropped: dict[str, str] = field(default_factory=dict)  # feature -> why it was left out
    n_measured: int = 0  # pairs of the selection with a measured activity
    n_with_predictions: int = 0  # ... of those, the ones with at least one prediction
    n_incomplete: int = 0  # ... of those, the ones that lack a kept feature

    @property
    def activity(self) -> np.ndarray:
        return np.array([row.activity for row in self.rows], dtype=float)


# ---------------------------------------------------------------------------
# reading
# ---------------------------------------------------------------------------


def measured_activity(session: Session, aggregate: str = "mean") -> dict[tuple[int, int], tuple[float, int]]:
    """(synthetase id, substrate id) -> (activity relative to the WT, number of measurements), over the measurements in the analysis set."""
    rows = session.execute(
        select(PlateWell.synthetase_id, Run.substrate_id, WellMeasurement.relative_to_wt)
        .join(WellMeasurement, WellMeasurement.plate_well_id == PlateWell.id)
        .join(Run, Run.id == WellMeasurement.run_id)
        .where(
            PlateWell.role == "assigned_construct",
            Run.substrate_id.isnot(None),
            WellMeasurement.in_analysis_set == 1,
            WellMeasurement.relative_to_wt.isnot(None),
        )
    ).all()
    values: dict[tuple[int, int], list[float]] = defaultdict(list)
    for synthetase_id, substrate_id, value in rows:
        values[(synthetase_id, substrate_id)].append(value)
    combine = max if aggregate == "best" else statistics.fmean
    return {key: (combine(found), len(found)) for key, found in values.items()}


def pair_metric_values(session: Session) -> dict[tuple, dict[str, float]]:
    """(campaign, synthetase id, substrate id, form, state) -> {pair metric: value} (boltz_pair_metric.mean of the pair-level metrics;
    the pair of a row is read through the structures it is linked to)."""
    keys = metric_keys()
    rows = session.execute(
        select(
            BoltzCampaign.name, keys.c.synthetase_id, keys.c.substrate_id, keys.c.substrate_form, keys.c.oligomeric_state,
            BoltzMetric.name, BoltzPairMetric.mean,
        )
        .select_from(BoltzPairMetric)
        .join(keys, keys.c.pair_metric_id == BoltzPairMetric.id)
        .join(BoltzMetric, BoltzMetric.id == BoltzPairMetric.metric_id)
        .join(BoltzCampaign, BoltzCampaign.id == keys.c.campaign_id)
        .where(BoltzMetric.name.in_(PAIR_METRICS), BoltzPairMetric.mean.isnot(None))
    ).all()
    found: dict[tuple, dict[str, float]] = defaultdict(dict)
    for campaign, synthetase_id, substrate_id, form, state, name, value in rows:
        found[(campaign, synthetase_id, substrate_id, form, state)][name] = value
    return found


# ---------------------------------------------------------------------------
# building the dataset
# ---------------------------------------------------------------------------


def _mean_features(predictions: list, pair_values: list[dict[str, float]]) -> dict[str, float]:
    """The feature values of one pair: each score / structure metric averaged over its predictions, each pair metric over its jobs."""
    found: dict[str, list[float]] = defaultdict(list)
    for prediction in predictions:
        for name in SCORES:
            value = getattr(prediction, name)
            if value is not None:
                found[name].append(value)
        for name, value in (prediction.metrics or {}).items():
            if value is not None:
                found[name].append(value)
    for values in pair_values:
        for name, value in values.items():
            found[name].append(value)
    return {name: statistics.fmean(values) for name, values in found.items()}


def _feature_order(names: set[str]) -> list[str]:
    scores = [name for name in SCORES if name in names]
    pair = [name for name in PAIR_METRICS if name in names]
    others = names - set(scores) - set(pair)
    structure = sorted((n for n in others if not is_plip_metric(n)), key=structure_metric_order)
    plip = sorted((n for n in others if is_plip_metric(n)), key=structure_metric_order)
    return scores + structure + plip + pair


def build_dataset(
    session: Session, selection: Selection, *, chosen: set[str] | None = None, aggregate: str = "mean",
    activity: dict[tuple[int, int], tuple[float, int]] | None = None, pair_metrics: dict[tuple, dict[str, float]] | None = None,
) -> Dataset:
    """The measured pairs of the selection with their features.

    `chosen`: the features to use (None = all). A feature that fewer than the setting analysis.min_coverage (0.5 by default) of the pairs have, or that does not vary, is left out;
    a pair that lacks one of the remaining features (e.g. its metrics are not calculated yet) is left out."""
    activity = activity if activity is not None else measured_activity(session, aggregate)
    pair_metrics = pair_metrics if pair_metrics is not None else pair_metric_values(session)
    jobs = {job.id: job for job in selection.jobs}
    predictions: dict[tuple[int, int], list] = defaultdict(list)
    keys: dict[tuple[int, int], list[tuple]] = defaultdict(list)  # the pair metric keys of the pair's jobs
    first_job: dict[tuple[int, int], object] = {}  # one job per pair, for the names
    for job in selection.jobs:
        pair = (job.synthetase_id, job.substrate_id)
        first_job.setdefault(pair, job)
        keys[pair].append((job.campaign, job.synthetase_id, job.substrate_id, job.substrate_form, job.oligomeric_state))
    for prediction in selection.predictions:
        job = jobs[prediction.job_id]
        predictions[(job.synthetase_id, job.substrate_id)].append(prediction)

    dataset = Dataset()
    measured = [pair for pair in keys if pair in activity]
    dataset.n_measured = len(measured)
    pair_rows, pair_features = [], []
    for pair in sorted(measured):
        if not predictions.get(pair):
            continue
        features = _mean_features(predictions[pair], [pair_metrics[k] for k in keys[pair] if k in pair_metrics])
        job = first_job[pair]
        value, n = activity[pair]
        pair_rows.append(PairRow(pair[0], job.synthetase_name, job.organism, pair[1], job.substrate_label, value, n, len(predictions[pair])))
        pair_features.append(features)
    dataset.n_with_predictions = len(pair_rows)

    dataset.available = _feature_order({name for features in pair_features for name in features})
    wanted = [name for name in dataset.available if chosen is None or name in chosen]
    for name in wanted:
        coverage = sum(name in features for features in pair_features) / max(len(pair_features), 1)
        if coverage < get("analysis.min_coverage"):  # a feature that fewer of the pairs have is left out (and said so); of the others, the pairs that lack it are left out
            dataset.dropped[name] = f"only {coverage:.0%} of the pairs have it"
    kept = [name for name in wanted if name not in dataset.dropped]

    complete = [i for i, features in enumerate(pair_features) if all(name in features for name in kept)]
    dataset.n_incomplete = len(pair_features) - len(complete)
    matrix = np.array([[pair_features[i][name] for name in kept] for i in complete], dtype=float).reshape(len(complete), len(kept))
    varying = matrix.std(axis=0) > 0 if len(matrix) else np.zeros(len(kept), dtype=bool)
    for name, vary in zip(kept, varying):
        if not vary:
            dataset.dropped[name] = "the same value in every pair"
    dataset.features = [name for name, vary in zip(kept, varying) if vary]
    dataset.X = matrix[:, varying] if len(matrix) else matrix
    dataset.rows = [pair_rows[i] for i in complete]
    return dataset
