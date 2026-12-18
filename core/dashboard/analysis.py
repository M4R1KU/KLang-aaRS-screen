"""The numbers behind the dashboard graphs, from the rows of a Selection.

Plain functions on lists of rows (``core.dashboard.data.JobRow`` / ``PredictionRow``, or anything with their attributes); no database, no drawing.
A "pair" is a synthetase / substrate pair over everything the filters left of it (campaigns, forms, seeds).
"""

from __future__ import annotations

import math
import statistics
from collections import defaultdict
from dataclasses import dataclass

from core.stats import mean_sd

# ---------------------------------------------------------------------------
# what is selected
# ---------------------------------------------------------------------------


@dataclass
class Kpis:
    jobs: int
    predictions: int
    synthetases: int
    substrates: int


def kpis(jobs: list, predictions: list) -> Kpis:
    return Kpis(
        jobs=len(jobs),
        predictions=len(predictions),
        synthetases=len({job.synthetase_id for job in jobs}),
        substrates=len({job.substrate_id for job in jobs}),
    )


# ---------------------------------------------------------------------------
# scores
# ---------------------------------------------------------------------------


def value_of(prediction, name: str) -> float | None:
    """A score column, or else a structure metric, of a prediction."""
    value = getattr(prediction, name, None)
    if value is None and prediction.metrics:
        value = prediction.metrics.get(name)
    return value


def score_values(predictions: list, name: str) -> list[float]:
    return [v for v in (value_of(p, name) for p in predictions) if v is not None]


def metric_names(predictions: list) -> list[str]:
    return sorted({name for p in predictions if p.metrics for name in p.metrics})


# ---------------------------------------------------------------------------
# per job: do the seeds agree?
# ---------------------------------------------------------------------------


@dataclass
class JobStat:
    job_id: int
    job_name: str
    synthetase_id: int
    substrate_id: int
    label: str  # "synthetase + substrate"
    n: int
    mean: float
    sd: float | None
    low: float
    high: float
    values: list[float]

    @property
    def spread(self) -> float:
        return self.high - self.low


def job_stats(jobs: list, predictions: list, score: str) -> list[JobStat]:
    """Mean, SD and range of `score` over the predictions (seeds) of every job that has any."""
    values = defaultdict(list)
    for p in predictions:
        value = value_of(p, score)
        if value is not None:
            values[p.job_id].append(value)
    stats = []
    for job in jobs:
        found = values.get(job.id)
        if found:
            mean, sd = mean_sd(found)
            label = f"{job.synthetase_name} + {job.substrate_label}"
            stats.append(JobStat(job.id, job.job_name, job.synthetase_id, job.substrate_id, label, len(found), mean, sd, min(found), max(found), found))
    return stats


def top_jobs(stats: list[JobStat], limit: int = 30) -> list[JobStat]:
    return sorted(stats, key=lambda s: -s.mean)[:limit]


def least_consistent(stats: list[JobStat], minimum_seeds: int = 3, limit: int = 10) -> list[JobStat]:
    """The jobs whose seeds disagree most (largest range), among those with at least `minimum_seeds` predictions."""
    return sorted((s for s in stats if s.n >= minimum_seeds), key=lambda s: -s.spread)[:limit]


# ---------------------------------------------------------------------------
# per pair: synthetase x substrate
# ---------------------------------------------------------------------------


@dataclass
class PairMean:
    synthetase_id: int
    synthetase_name: str
    substrate_id: int
    substrate_label: str
    mean: float
    n: int  # predictions
    measured: float | None  # best plate-reader activity relative to the WT, None = not measured
    job_id: int = 0  # the first job of the pair: what the pair is coloured by


def pair_means(jobs: list, predictions: list, score: str) -> list[PairMean]:
    """Mean of `score` over all selected predictions of each synthetase / substrate pair."""
    job_by_id = {job.id: job for job in jobs}
    values = defaultdict(list)
    for p in predictions:
        value = value_of(p, score)
        if value is not None and p.job_id in job_by_id:
            job = job_by_id[p.job_id]
            values[(job.synthetase_id, job.substrate_id)].append(value)
    first_job = {}
    for job in jobs:
        first_job.setdefault((job.synthetase_id, job.substrate_id), job)
    return [_pair_mean(first_job[key], found) for key, found in values.items()]


def _pair_mean(job, found: list[float]) -> PairMean:
    return PairMean(
        synthetase_id=job.synthetase_id,
        synthetase_name=job.synthetase_name,
        substrate_id=job.substrate_id,
        substrate_label=job.substrate_label,
        mean=statistics.fmean(found),
        n=len(found),
        measured=job.measured_best_relative_to_wt,
        job_id=job.id,
    )


@dataclass
class RankRow:
    id: int
    name: str
    n_pairs: int
    mean: float
    best: float


def rankings(pairs: list[PairMean], by: str, limit: int = 15) -> list[RankRow]:
    """Synthetases (`by` = "synthetase") or substrates ("substrate") by the mean of their pairs' means."""
    groups, names = defaultdict(list), {}
    for pair in pairs:
        key = pair.synthetase_id if by == "synthetase" else pair.substrate_id
        groups[key].append(pair.mean)
        names[key] = pair.synthetase_name if by == "synthetase" else pair.substrate_label
    rows = [RankRow(key, names[key], len(v), statistics.fmean(v), max(v)) for key, v in groups.items()]
    return sorted(rows, key=lambda row: -row.mean)[:limit]


# ---------------------------------------------------------------------------
# predicted against measured
# ---------------------------------------------------------------------------


def measured_pairs(pairs: list[PairMean]) -> list[PairMean]:
    return [pair for pair in pairs if pair.measured is not None]


def spearman(xs: list[float], ys: list[float]) -> float | None:
    """Spearman rank correlation (ties share the mean rank); None for fewer than 3 points or no spread."""
    if len(xs) < 3:
        return None
    rx, ry = _ranks(xs), _ranks(ys)
    mx, my = statistics.fmean(rx), statistics.fmean(ry)
    sx = math.sqrt(sum((a - mx) ** 2 for a in rx))
    sy = math.sqrt(sum((b - my) ** 2 for b in ry))
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(rx, ry)) / (sx * sy)


def _ranks(values: list[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    i = 0
    while i < len(order):
        j = i
        while j + 1 < len(order) and values[order[j + 1]] == values[order[i]]:
            j += 1
        for k in range(i, j + 1):
            ranks[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return ranks
