"""Remove the outdated Boltz jobs (``boltz_job.outdated_reason`` set) with everything that hangs on them, and their structure files.

A job is outdated when it no longer matches the synthetase / substrate it was made for (protein sequence, tRNA or ligand changed).
Its predictions are kept until this is run; the dashboard leaves them out by default and the pair counts as having no job.

What is removed (``scripts/remove_outdated_jobs.py``, the admin task "Remove outdated Boltz jobs"):

- the job rows; their chains, predictions, structures, affinities, structure metrics and the dashboard rows go with them (the foreign keys
  cascade), the pair-level metric rows (e.g. the RMSD between seeds) that were calculated from one of their structures are deleted, and
  the per-pair summary is rebuilt (``core.boltz.summary.rebuild_pair_summary``);
- the structure files of their structures in the structure store, unless a remaining structure points to the same file, and the folders
  that are empty afterwards.

Not removed: the campaign, the MSAs and the input sequences (provenance; a sequence is shared between jobs), the job configurations in
``outputs/`` and on the cluster.

By default only jobs whose pair (synthetase, substrate, form, oligomeric state) has a **current job with finished predictions in the same campaign** are removed (a job belongs to one campaign: a job of the pair in another campaign is another job):
the outdated predictions of a pair that was not made again are all the structure data it has. ``unreplaced="delete"`` removes them too.
"""

from __future__ import annotations

import os
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import delete, exists, func, select
from sqlalchemy.orm import Session, aliased

from core.boltz.structure_store import _key
from core.paths import PathError, confine, safe_join
from core.boltz.summary import rebuild_pair_summary
from core.models import (
    BoltzCampaign,
    BoltzJob,
    BoltzPairMetric,
    BoltzPairMetricStructure,
    BoltzPrediction,
    BoltzStructure,
    BoltzStructureMetric,
)

UNREPLACED_CHOICES = ("keep", "delete")
CHUNK = 500  # ids per statement (SQLite limits the number of variables)


class OutdatedJobsError(Exception):
    """The removal cannot be done (reported to the user as it is)."""


@dataclass
class RemovalReport:
    store: Path
    outdated_jobs: int = 0  # jobs that are outdated (inside the campaign / reason filter)
    jobs: int = 0  # jobs selected for removal
    kept_unreplaced: list[tuple[str, str, str]] = field(default_factory=list)  # (campaign, job, reason): outdated, no current job with predictions
    reasons: Counter = field(default_factory=Counter)  # reason of the selected jobs -> count
    campaigns: Counter = field(default_factory=Counter)
    predictions: int = 0
    structures: int = 0
    structure_metrics: int = 0
    pair_metrics: int = 0  # pair-level metric rows calculated from their structures
    files: int = 0  # structure files that belong only to them and exist in the store
    file_bytes: int = 0
    files_missing: int = 0  # files that were not in the store
    files_shared: int = 0  # kept: a remaining structure points to the same file
    files_removed: int = 0
    bytes_freed: int = 0
    folders_removed: int = 0
    not_removed: list[str] = field(default_factory=list)  # files that could not be deleted (path: reason)
    summary_rows: int | None = None  # rows of the rebuilt per-pair summary
    dry_run: bool = False


def _chunks(items: list, size: int = CHUNK):
    for start in range(0, len(items), size):
        yield items[start:start + size]


def _outdated_filter(campaign: str | None, reason: str | None) -> list:
    conditions = [BoltzJob.outdated_reason.is_not(None)]
    if campaign:
        conditions.append(BoltzJob.campaign_id.in_(select(BoltzCampaign.id).where(BoltzCampaign.name == campaign)))
    if reason:
        conditions.append(func.lower(BoltzJob.outdated_reason).contains(reason.lower(), autoescape=True))
    return conditions


def _has_current_job_with_predictions():
    """True for an outdated job whose pair has a current job in the same campaign with at least one finished prediction."""
    current = aliased(BoltzJob)
    return exists().where(
        current.campaign_id == BoltzJob.campaign_id, current.synthetase_id == BoltzJob.synthetase_id, current.substrate_id.is_not_distinct_from(BoltzJob.substrate_id),
        current.substrate_form == BoltzJob.substrate_form, current.oligomeric_state == BoltzJob.oligomeric_state,
        current.outdated_reason.is_(None), current.predictions.any(),
    )


def remove_outdated_jobs(
    session: Session, store: Path, *, dry_run: bool = False, campaign: str | None = None, reason: str | None = None,
    unreplaced: str = "keep", log: Callable[[str], None] = lambda message: None,
) -> RemovalReport:
    """Remove the outdated jobs (see the module docstring). With `dry_run` nothing is changed; the report says what would be.

    `campaign`: only the jobs of this campaign; `reason`: only the jobs whose outdated reason contains this text (case ignored);
    `unreplaced`: "keep" (default) leaves the outdated jobs whose pair has no current job with predictions, "delete" removes them too."""
    if unreplaced not in UNREPLACED_CHOICES:
        raise OutdatedJobsError(f"unreplaced must be one of {', '.join(UNREPLACED_CHOICES)}, not '{unreplaced}'")
    if campaign and session.scalar(select(BoltzCampaign.id).where(BoltzCampaign.name == campaign)) is None:
        raise OutdatedJobsError(f"there is no campaign named '{campaign}'")
    store = confine(store, "structure folder")  # files are only deleted below the folders the app may write to
    report = RemovalReport(store=store, dry_run=dry_run)
    conditions = _outdated_filter(campaign, reason)
    report.outdated_jobs = session.scalar(select(func.count()).select_from(BoltzJob).where(*conditions)) or 0

    replaced = _has_current_job_with_predictions()
    rows = session.execute(
        select(BoltzJob.id, BoltzJob.outdated_reason, BoltzJob.job_name, BoltzCampaign.name, replaced.label("replaced"))
        .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id)
        .where(*conditions).order_by(BoltzCampaign.name, BoltzJob.job_name)
    ).all()
    selected: list[int] = []
    for job_id, why, job_name, campaign_name, has_replacement in rows:
        if has_replacement or unreplaced == "delete":
            selected.append(job_id)
            report.reasons[why] += 1
            report.campaigns[campaign_name] += 1
        else:
            report.kept_unreplaced.append((campaign_name, job_name, why))
    report.jobs = len(selected)
    if not selected:
        return report

    # what hangs on the jobs
    paths: list[tuple[str, int | None]] = []
    structure_ids: list[int] = []
    for chunk in _chunks(selected):
        report.predictions += session.scalar(select(func.count()).select_from(BoltzPrediction).where(BoltzPrediction.job_id.in_(chunk))) or 0
        for structure_id, path, size in session.execute(
            select(BoltzStructure.id, BoltzStructure.structure_path, BoltzStructure.size_bytes)
            .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id).where(BoltzPrediction.job_id.in_(chunk))
        ):
            structure_ids.append(structure_id)
            paths.append((path, size))
    report.structures = len(structure_ids)
    pair_metric_ids: set[int] = set()
    for chunk in _chunks(structure_ids):
        report.structure_metrics += session.scalar(select(func.count()).select_from(BoltzStructureMetric).where(BoltzStructureMetric.structure_id.in_(chunk))) or 0
        pair_metric_ids.update(session.scalars(select(BoltzPairMetricStructure.pair_metric_id).where(BoltzPairMetricStructure.structure_id.in_(chunk))))
    report.pair_metrics = len(pair_metric_ids)

    # the files: those no remaining structure points to
    selected_set = set(structure_ids)
    remaining = {
        _key(path) for structure_id, path in session.execute(select(BoltzStructure.id, BoltzStructure.structure_path))
        if structure_id not in selected_set
    }
    doomed: dict[str, str] = {}  # normalised path -> path as stored (one file may be pointed to twice)
    for path, _size in paths:
        if _key(path) in remaining:
            report.files_shared += 1
        else:
            doomed.setdefault(_key(path), path)
    sizes: dict[str, int] = {}
    for key, path in list(doomed.items()):
        try:
            target = safe_join(store, path, what="structure path", follow_last=False)  # read from the database: only a file inside the structure folder is touched
        except PathError as exc:
            report.not_removed.append(f"{path}: {exc}")
            del doomed[key]
            continue
        try:
            sizes[key] = target.lstat().st_size
        except OSError:
            report.files_missing += 1
    report.files = len(sizes)
    report.file_bytes = sum(sizes.values())
    if dry_run:
        return report

    log(f"Deleting {report.jobs} job(s) from the database ...")
    for chunk in _chunks(sorted(pair_metric_ids)):
        session.execute(delete(BoltzPairMetric).where(BoltzPairMetric.id.in_(chunk)))
    for chunk in _chunks(selected):
        session.execute(delete(BoltzJob).where(BoltzJob.id.in_(chunk)))  # chains, predictions, structures, affinities, metrics, dashboard rows cascade
    session.commit()
    left = session.scalar(select(func.count()).select_from(BoltzPrediction).where(BoltzPrediction.job_id.in_(selected)))
    if left:  # the foreign keys did not cascade (a database opened with them off)
        raise OutdatedJobsError(f"{left} prediction(s) of the deleted jobs are still in the database: the foreign keys are not enforced")
    log("Rebuilding the per-pair summary ...")
    report.summary_rows = rebuild_pair_summary(session)

    log(f"Removing {report.files} structure file(s) ...")
    folders: set[Path] = set()
    for key in sizes:
        path = safe_join(store, doomed[key], what="structure path", follow_last=False)
        try:
            path.unlink()  # a symbolic link is removed as a link, never its target
        except OSError as exc:
            report.not_removed.append(f"{doomed[key]}: {exc}")
            continue
        report.files_removed += 1
        report.bytes_freed += sizes[key]
        folders.add(path.parent)
    report.folders_removed = _remove_empty_parents(store, folders)
    return report


def _remove_empty_parents(store: Path, folders: set[Path]) -> int:
    """Remove the given folders and their parents below the store while they are empty."""
    removed = 0
    store = store.resolve()
    for folder in sorted(folders, key=lambda p: len(p.parts), reverse=True):
        current = folder.resolve()
        while current != store and store in current.parents:
            try:
                os.rmdir(current)  # only works on an empty folder
            except OSError:
                break
            removed += 1
            current = current.parent
    return removed
