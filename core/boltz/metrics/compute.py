"""Calculating the registered metrics: find what is to do, do it (in worker processes), store the results.

Only what is missing or out of date is calculated: a metric that is not stored yet, structures without a value, pairs
pairs whose predictions changed (pair-level metrics), everything of a metric whose `version` was raised. Values are committed in batches, so an
interrupted run continues where it stopped.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Iterable

from sqlalchemy.orm import Session

from core.boltz.metrics.pair_groups import PairKey, find_campaign_id, group_structures
from core.boltz.metrics.registry import MetricSpec, select_specs
from core.boltz.metrics.report import MetricRun, MetricsReport
from core.boltz.metrics.structure_data import load_structure_infos
from core.boltz.metrics.values import (
    add_pair_metric,
    delete_pair_metric,
    delete_unlinked_pair_metrics,
    ensure_metric,
    stored_pair_structures,
    stored_structure_ids,
)
from core.boltz.metrics.workers import map_in_workers, pair_task, structure_task
from core.models import BoltzMetric, BoltzStructureMetric

COMMIT_EVERY = 50  # values / pairs


@dataclass
class StructurePlan:
    spec: MetricSpec
    metric: BoltzMetric | None  # None only in a dry run, for a metric that is not stored yet
    run: MetricRun
    structure_ids: list[int]


@dataclass
class PairPlan:
    spec: MetricSpec
    metric: BoltzMetric | None
    run: MetricRun
    keys: list[PairKey]


def compute_metrics(
    session: Session,
    names: list[str] | None = None,
    *,
    dry_run: bool = False,
    recompute: bool = False,
    limit: int | None = None,
    workers: int = 1,
    campaign: str | None = None,
    log: Callable[[str], None] = print,
) -> MetricsReport:
    """Calculate the registered metrics (all, or those in `names`) where values are missing or out of date.

    `limit`: at most this many structures (structure metrics) or pairs (pair metrics) per metric, to try things out.
    `workers`: worker processes that do the calculating (1 = in this process). The metric functions run in the workers and
    must only use what their context gives them; the database is read and written here only, in batches.
    `campaign`: the name of a Boltz campaign; only its structures and pairs are calculated, and the values of the other
    campaigns are left alone (except that a raised metric `version` drops the values of all campaigns: the others are
    recalculated when their campaign is run). Unknown name: MetricError. None = every campaign.
    With `dry_run` only the report is made: nothing is written."""
    specs = select_specs(names)
    report = MetricsReport()
    campaign_id = find_campaign_id(session, campaign) if campaign else None
    groups = group_structures(session, campaign_id)
    if campaign:
        log(f"campaign '{campaign}': {sum(map(len, groups.values()))} structure(s) in {len(groups)} pair group(s)")
    if not dry_run:  # pair rows whose structures are all gone (deleted / replaced predictions) are of no pair any more
        removed = delete_unlinked_pair_metrics(session)
        session.commit()
        if removed:
            log(f"removed {removed} pair metric row(s) that were linked to no structure any more")
    structure_plans, pair_plans = _plan(session, specs, groups, report, recompute, dry_run, limit, campaign_id, log)
    if not dry_run:
        _run_structure_plans(session, structure_plans, report, max(1, workers), log)
        for plan in pair_plans:
            _run_pair_plan(session, plan, groups, report, max(1, workers), log)
    _log_summary(report, dry_run, log)
    return report


# ---------------------------------------------------------------------------
# what is to do
# ---------------------------------------------------------------------------


def _plan(session, specs, groups, report, recompute, dry_run, limit, campaign_id, log):
    structure_plans: list[StructurePlan] = []
    pair_plans: list[PairPlan] = []
    for spec in specs:
        metric, state = ensure_metric(session, spec, recompute, dry_run, campaign_id)
        if campaign_id is not None and state == "outdated" and not recompute:
            log(f"note: the version of '{spec.name}' was raised, so its values of ALL campaigns {'would be' if dry_run else 'were'} "
                f"dropped; the other campaigns are calculated again when they are run")
        run = MetricRun(spec.name, spec.level, state)
        report.runs.append(run)
        if spec.level == "structure":
            structure_plans.append(_plan_structure_metric(session, spec, metric, run, groups, limit))
        else:
            pair_plans.append(_plan_pair_metric(session, spec, metric, run, groups, limit))
    return structure_plans, pair_plans


def _has_stored_values(metric: BoltzMetric | None, run: MetricRun) -> bool:
    """Whether the stored values of the metric are valid (not a new or outdated metric)."""
    return metric is not None and run.state == "current"


def _plan_structure_metric(session, spec, metric, run, groups, limit) -> StructurePlan:
    done = stored_structure_ids(session, metric.id) if _has_stored_values(metric, run) else set()
    todo = sorted(
        structure_id
        for key, structure_ids in groups.items()
        if spec.applies_to_form(key.substrate_form)
        for structure_id in structure_ids
        if structure_id not in done
    )
    chosen = todo if limit is None else todo[:limit]
    run.todo = len(chosen)
    return StructurePlan(spec, metric, run, chosen)


def _plan_pair_metric(session, spec, metric, run, groups, limit) -> PairPlan:
    stored = stored_pair_structures(session, metric.id) if _has_stored_values(metric, run) else {}
    stale = [  # no value, or one that was calculated from other structures than the pair has now
        key
        for key, structure_ids in groups.items()
        if spec.applies_to_form(key.substrate_form) and stored.get(key) != frozenset(structure_ids)
    ]
    chosen = stale if limit is None else stale[:limit]
    run.todo = len(chosen)
    return PairPlan(spec, metric, run, chosen)


# ---------------------------------------------------------------------------
# structure metrics
# ---------------------------------------------------------------------------


def _run_structure_plans(session, plans: list[StructurePlan], report, workers: int, log) -> None:
    """One pass over the structures: each is parsed once, in a worker, for all the metrics that need it."""
    wanted = _metric_names_by_structure(plans)
    structure_ids = sorted(wanted)
    if structure_ids:
        log(f"calculating {sum(map(len, wanted.values()))} value(s) for {len(structure_ids)} structure(s) with {workers} worker process(es)")
    infos = load_structure_infos(session, structure_ids)
    payloads = [(infos[structure_id], wanted[structure_id]) for structure_id in structure_ids]
    metric_ids = {plan.spec.name: plan.metric.id for plan in plans}
    runs = {plan.spec.name: plan.run for plan in plans}
    _store_structure_results(session, map_in_workers(structure_task, payloads, workers), metric_ids, runs, report, len(payloads), log)


def _metric_names_by_structure(plans: Iterable[StructurePlan]) -> dict[int, list[str]]:
    wanted: dict[int, list[str]] = {}
    for plan in plans:
        for structure_id in plan.structure_ids:
            wanted.setdefault(structure_id, []).append(plan.spec.name)
    return wanted


def _store_structure_results(session, results, metric_ids, runs, report, total: int, log) -> None:
    pending = 0
    for number, (structure_id, outcome) in enumerate(results, 1):
        pending += _store_outcome(session, structure_id, outcome, metric_ids, runs, report)
        if pending >= COMMIT_EVERY:
            session.commit()
            pending = 0
            log(f"... {number} of {total} structures")
    session.commit()


def _store_outcome(session, structure_id: int, outcome: dict, metric_ids, runs, report) -> int:
    """Store the values of one structure (and note the failures). Returns the number of values added."""
    added = 0
    for name, result in outcome.items():
        if result[0] == "ok":
            _, value, detail = result
            session.add(BoltzStructureMetric(structure_id=structure_id, metric_id=metric_ids[name], value=value, detail=detail))
            runs[name].computed += 1
            added += 1
        else:
            report.add_failure(runs[name], f"structure {structure_id}", result[1])
    return added


# ---------------------------------------------------------------------------
# pair metrics
# ---------------------------------------------------------------------------


def _run_pair_plan(session, plan: PairPlan, groups, report, workers: int, log) -> None:
    needed = sorted({structure_id for key in plan.keys for structure_id in groups[key]})
    infos = load_structure_infos(session, needed)
    payloads = [(plan.spec.name, key, [infos[i] for i in groups[key]]) for key in plan.keys]
    for number, (key, result) in enumerate(map_in_workers(pair_task, payloads, workers), 1):
        _store_pair_result(session, plan, key, result, groups[key], report)
        if number % COMMIT_EVERY == 0:
            session.commit()
            log(f"... {number} of {len(payloads)} pairs ({plan.spec.name})")
    session.commit()


def _store_pair_result(session, plan: PairPlan, key: PairKey, result: tuple, structure_ids: list[int], report) -> None:
    delete_pair_metric(session, key, plan.metric.id)  # a stale value goes, also if the new calculation fails
    if result[0] == "error":
        report.add_failure(plan.run, f"pair {tuple(key)}", result[1])
        return
    add_pair_metric(session, plan.metric.id, structure_ids, result[1])
    plan.run.pair_rows += 1


# ---------------------------------------------------------------------------
# the summary
# ---------------------------------------------------------------------------


def _log_summary(report: MetricsReport, dry_run: bool, log) -> None:
    verb = "would calculate" if dry_run else "calculated"
    for run in report.runs:
        line = f"[{verb:15}] {run.name} ({run.level}, {run.state}): {run.todo} {run.unit_of_work} to do"
        if not dry_run:
            line += f", {run.done} done, {run.failed} failed"
        log(line)
