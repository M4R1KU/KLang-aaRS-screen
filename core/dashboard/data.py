"""Reading the Boltz screen for the dashboard and the analysis page, straight from the tables.

There is no copy of the results: every request reads ``boltz_job`` / ``boltz_prediction`` / ``boltz_structure`` (the top-ranked model of each
prediction) / ``boltz_affinity`` and, where a page needs them, ``boltz_structure_metric``.

* **Jobs** (about 8,000 rows) are all read, as flat rows with the attributes the filters and the colouring use, and filtered in Python
  (``Filters.matches``): the filters are on attributes of the synthetase, the substrate and the job, and the measured pairs of the plates.
* **Predictions** are the top-ranked structure of every prediction of the selected jobs, with its scores and affinity.
* **Structure metrics** are by far the largest table (every structure has about 40 values). They are read only when asked for (``add_metrics``),
  for the predictions that are asked about, and with the plain DBAPI cursor, because converting 1.6 million rows to SQLAlchemy rows costs more than reading them.

A job without any substrate (substrate form "none") is not here: the dashboard is about the substrates (their filters, labels and activity).
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.dashboard.filters import UNKNOWN_ORGANISM, Filters
from core.models import (
    BoltzAffinity,
    BoltzCampaign,
    BoltzJob,
    BoltzMetric,
    BoltzPrediction,
    BoltzStructure,
    ParentScaffold,
    Substrate,
    SubstrateInventory,
    Synthetase,
)
from core.queries import list_tried_pairs

CHUNK = 20000  # structure ids per query (SQLite allows 32766 variables in one)
MANY = 8000  # from this many structures on, all the metric rows are read with one join instead of looking structures up in chunks


@dataclass
class JobRow:
    """A Boltz job (a synthetase / substrate pair in one campaign, form and state) with the attributes the page filters and colours by."""

    id: int
    campaign: str
    job_name: str
    synthetase_id: int
    synthetase_name: str
    organism: str | None
    parent_scaffold: str
    is_wildtype: int
    substrate_id: int
    substrate_label: str  # abbreviation, else full name
    ordering_tier: str | None
    derived_from: str | None  # the substrate's parent amino acid
    substrate_form: str
    oligomeric_state: str
    expected_predictions: int  # the planned seeds (1 for an old local run)
    done_predictions: int = 0  # imported predictions
    measured_best_relative_to_wt: float | None = None  # best plate-reader activity of the pair; none = not measured
    measured_runs: int = 0
    outdated: int = 0  # 1 = the job's boltz_job.outdated_reason is set


@dataclass
class PredictionRow:
    """One finished prediction (its top-ranked model) with its scores; `metrics` is filled by ``add_metrics``."""

    id: int  # the prediction
    structure_id: int
    job_id: int
    confidence_score: float | None
    iptm: float | None
    ligand_iptm: float | None
    complex_plddt: float | None
    complex_pde: float | None
    complex_ipde: float | None
    affinity_pred_value: float | None
    affinity_probability_binary: float | None
    metrics: dict = field(default_factory=dict)  # {metric name: value}


@dataclass
class Selection:
    """The jobs that match the filters and their predictions; `all_jobs` is every job of the screen (what the filter form offers and what colours stay stable against)."""

    jobs: list[JobRow]
    predictions: list[PredictionRow]
    all_jobs: list[JobRow]
    units: dict[str, str] = field(default_factory=dict)  # structure metric name -> unit (boltz_metric.unit), for the axis labels


@dataclass
class FilterOptions:
    """What the filter form offers: (value, number of jobs) for each filter with a fixed set of values."""

    organisms: list[tuple[str, int]]
    campaigns: list[tuple[str, int]]
    forms: list[tuple[str, int]]
    states: list[tuple[str, int]]
    parents: list[tuple[str, int]]  # the substrates' parent amino acids


# ---------------------------------------------------------------------------
# jobs
# ---------------------------------------------------------------------------


def read_jobs(session: Session) -> list[JobRow]:
    """Every job that has a substrate, with how many predictions are imported and what the plates measured for its pair."""
    done = dict(
        session.execute(
            select(BoltzPrediction.job_id, func.count())
            .join(BoltzStructure, BoltzStructure.prediction_id == BoltzPrediction.id)
            .where(BoltzStructure.model_index == 0)
            .group_by(BoltzPrediction.job_id)
        ).all()
    )
    measured = {(p.synthetase_id, p.substrate_id): p for p in list_tried_pairs(session)}
    rows = session.execute(
        select(
            BoltzJob.id, BoltzCampaign.name, BoltzJob.job_name, Synthetase.id, Synthetase.name, ParentScaffold.organism, ParentScaffold.name,
            Synthetase.is_wildtype, Substrate.id, func.coalesce(Substrate.abbreviation, Substrate.full_name), SubstrateInventory.ordering_tier,
            Substrate.derived_from, BoltzJob.substrate_form, ParentScaffold.oligomeric_state, BoltzJob.seeds, BoltzJob.outdated_reason,
        )
        .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id)
        .join(Synthetase, Synthetase.id == BoltzJob.synthetase_id)
        .join(ParentScaffold, ParentScaffold.id == Synthetase.parent_scaffold_id)
        .join(Substrate, Substrate.id == BoltzJob.substrate_id)
        .outerjoin(SubstrateInventory, SubstrateInventory.substrate_id == Substrate.id)
        .order_by(BoltzJob.id)
    ).all()
    jobs = []
    for (job_id, campaign, job_name, synthetase_id, synthetase_name, organism, scaffold, wild, substrate_id, label, tier, derived_from, form, state, seeds, outdated) in rows:
        pair = measured.get((synthetase_id, substrate_id))
        jobs.append(
            JobRow(
                id=job_id, campaign=campaign, job_name=job_name, synthetase_id=synthetase_id, synthetase_name=synthetase_name, organism=organism,
                parent_scaffold=scaffold or "none", is_wildtype=int(bool(wild)), substrate_id=substrate_id, substrate_label=label, ordering_tier=tier,
                derived_from=derived_from, substrate_form=form, oligomeric_state=state, expected_predictions=len(seeds) if seeds else 1,
                done_predictions=done.get(job_id, 0), measured_best_relative_to_wt=pair.best_relative_to_wt if pair else None,
                measured_runs=pair.n_runs if pair else 0, outdated=1 if outdated else 0,
            )
        )
    return jobs


def filter_options(jobs: list[JobRow]) -> FilterOptions:
    """The values the filter form offers, with the number of jobs that have each (from all the jobs)."""

    def counted(values) -> list[tuple[str, int]]:
        return sorted(Counter(v for v in values if v is not None).items())

    organisms = sorted(Counter(job.organism or UNKNOWN_ORGANISM for job in jobs).items(), key=lambda row: (-row[1], row[0]))  # the common organisms first
    parents = sorted(counted(job.derived_from for job in jobs), key=lambda row: (-row[1], row[0]))  # the common parents first
    return FilterOptions(
        organisms=organisms,
        campaigns=counted(job.campaign for job in jobs),
        forms=counted(job.substrate_form for job in jobs),
        states=counted(job.oligomeric_state for job in jobs),
        parents=parents,
    )


# ---------------------------------------------------------------------------
# predictions and their metrics
# ---------------------------------------------------------------------------


def read_predictions(session: Session, job_ids: set[int] | None = None) -> list[PredictionRow]:
    """The finished predictions (the top-ranked model of each) of the jobs in `job_ids` (all jobs with a substrate when None)."""
    rows = session.execute(
        select(
            BoltzPrediction.id, BoltzStructure.id, BoltzPrediction.job_id, BoltzStructure.confidence_score, BoltzStructure.iptm, BoltzStructure.ligand_iptm,
            BoltzStructure.complex_plddt, BoltzStructure.complex_pde, BoltzStructure.complex_ipde, BoltzAffinity.affinity_pred_value,
            BoltzAffinity.affinity_probability_binary,
        )
        .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
        .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)  # a prediction whose job was deleted is left out
        .outerjoin(BoltzAffinity, BoltzAffinity.structure_id == BoltzStructure.id)
        .where(BoltzStructure.model_index == 0, BoltzJob.substrate_id.is_not(None))  # jobs without a substrate are not in the dashboard
        .order_by(BoltzPrediction.id)
    ).all()
    return [PredictionRow(*row) for row in rows if job_ids is None or row[2] in job_ids]


def metric_names(session: Session) -> dict[int, str]:
    return dict(session.execute(select(BoltzMetric.id, BoltzMetric.name)).all())


def metric_units(session: Session) -> dict[str, str]:
    return {name: unit for name, unit in session.execute(select(BoltzMetric.name, BoltzMetric.unit)) if unit}


def add_metrics(session: Session, predictions: list[PredictionRow], names: set[str] | None = None) -> None:
    """Fill `metrics` of the predictions with the structure metrics of their top-ranked structure (only the metrics in `names` when given)."""
    if not predictions:
        return
    metric = metric_names(session)
    wanted = {i for i, name in metric.items() if names is None or name in names}
    by_structure = {p.structure_id: p for p in predictions}
    cursor = session.connection().connection.cursor()  # the DBAPI cursor: plain tuples, several times faster than SQLAlchemy rows for this many
    try:
        if len(predictions) >= MANY:
            cursor.execute(
                "SELECT m.structure_id, m.metric_id, m.value FROM boltz_structure_metric m JOIN boltz_structure s ON s.id = m.structure_id WHERE s.model_index = 0"
            )
            _store(cursor, by_structure, metric, wanted)
        else:
            ids = list(by_structure)
            for start in range(0, len(ids), CHUNK):
                part = ids[start : start + CHUNK]
                cursor.execute(
                    f"SELECT structure_id, metric_id, value FROM boltz_structure_metric WHERE structure_id IN ({','.join('?' * len(part))})", part
                )
                _store(cursor, by_structure, metric, wanted)
    finally:
        cursor.close()


def _store(cursor, by_structure: dict[int, PredictionRow], metric: dict[int, str], wanted: set[int]) -> None:
    for structure_id, metric_id, value in cursor.fetchall():
        prediction = by_structure.get(structure_id)
        if prediction is not None and metric_id in wanted:
            prediction.metrics[metric[metric_id]] = value


# ---------------------------------------------------------------------------
# the selection
# ---------------------------------------------------------------------------


def load_selection(session: Session, filters: Filters, *, with_metrics: bool | set[str] = False) -> Selection:
    """The jobs that match the filters and their predictions; with `with_metrics` the structure metrics too (all of them, or the names in the set)."""
    all_jobs = read_jobs(session)
    jobs = [job for job in all_jobs if filters.matches(job)]
    predictions = read_predictions(session, {job.id for job in jobs})
    if with_metrics:
        add_metrics(session, predictions, None if with_metrics is True else with_metrics)
    return Selection(jobs, predictions, all_jobs, metric_units(session))
