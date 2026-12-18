"""The structure store (``core.paths.boltz_structure_dir()``, default ``boltz_structures/`` of the data folder) against the database.

The database says which structure files belong to it (``BoltzStructure.structure_path``, relative to the store). Two things can differ:

- **orphans**: structure files (``.cif`` / ``.cif.gz``) in the store that no structure of the database points to, for instance what is
  left after a prediction was replaced or a job was deleted. ``clean_store`` removes them (and the folders that are empty afterwards);
- **missing files**: structures of the database whose file is not in the store. They are only reported, grouped by prediction
  (the structures-only import, ``scripts/import_boltz_results.py --mode=structures-only``, copies them from the Euler scratch folder).

Files of the store that are not structure files are never touched; they are listed in the report.
"""

from __future__ import annotations

import os
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from core.models import BoltzCampaign, BoltzJob, BoltzPrediction, BoltzStructure
from core.paths import PathError, confine, safe_join

STRUCTURE_SUFFIXES = (".cif", ".cif.gz")


class StructureStoreError(Exception):
    """The store cannot be checked or cleaned (reported to the user as it is)."""


@dataclass(frozen=True)
class MissingFiles:
    """A prediction with structures whose file is not in the store."""

    campaign: str
    job: str
    seed: int | None
    models_missing: tuple[int, ...]  # model indices without a file
    models: int  # structures the database has for the prediction


@dataclass
class StoreReport:
    store: Path
    structures: int = 0  # structure rows in the database
    predictions: int = 0
    files: int = 0  # structure files in the store
    orphans: list[str] = field(default_factory=list)  # paths relative to the store (posix style), sorted
    orphan_bytes: int = 0
    other_files: list[str] = field(default_factory=list)  # not structure files: left alone
    missing: list[MissingFiles] = field(default_factory=list)  # predictions with a structure that has no file
    without_structures: list[tuple[str, str, int | None]] = field(default_factory=list)  # (campaign, job, seed): predictions with no structure row
    removed: int = 0
    bytes_freed: int = 0
    folders_removed: int = 0
    not_removed: list[str] = field(default_factory=list)  # orphans that could not be deleted (path: reason)

    @property
    def files_missing(self) -> int:
        return sum(len(m.models_missing) for m in self.missing)


def _key(relative: str) -> str:
    """A path as it is compared: the file system decides about case (Windows: a database path in another case is the same file)."""
    return os.path.normcase(relative.replace("\\", "/"))


def _store_files(store: Path) -> tuple[list[tuple[str, int]], list[str]]:
    """(structure files with their sizes, other files), as paths relative to the store (posix style). Symbolic links to folders are not entered."""
    structures, others = [], []
    for folder, _dirs, names in os.walk(store):
        for name in names:
            path = Path(folder) / name
            relative = path.relative_to(store).as_posix()
            if name.lower().endswith(STRUCTURE_SUFFIXES):
                try:
                    structures.append((relative, path.stat().st_size))
                except OSError:
                    structures.append((relative, 0))
            else:
                others.append(relative)
    return sorted(structures), sorted(others)


def check_store(session: Session, store: Path) -> StoreReport:
    """Compare the store with the database; nothing is changed."""
    if not store.is_dir():
        raise StructureStoreError(f"the structure store {store} does not exist")
    report = StoreReport(store=store)
    report.predictions = session.scalar(select(func.count()).select_from(BoltzPrediction)) or 0
    rows = session.execute(
        select(BoltzCampaign.name, BoltzJob.job_name, BoltzPrediction.seed, BoltzPrediction.id, BoltzStructure.model_index, BoltzStructure.structure_path)
        .select_from(BoltzStructure)
        .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
        .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
        .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id)
        .order_by(BoltzCampaign.name, BoltzJob.job_name, BoltzPrediction.seed, BoltzStructure.model_index)
    ).all()
    report.structures = len(rows)

    files, report.other_files = _store_files(store)
    report.files = len(files)
    referenced = {_key(row.structure_path) for row in rows}
    for relative, size in files:
        if _key(relative) not in referenced:
            report.orphans.append(relative)
            report.orphan_bytes += size

    existing = {_key(relative) for relative, _ in files}
    by_prediction: dict[int, list] = defaultdict(list)
    for row in rows:
        by_prediction[row.id].append(row)
    for structures in by_prediction.values():
        first = structures[0]
        absent = tuple(row.model_index for row in structures if _key(row.structure_path) not in existing and not (store / row.structure_path).is_file())
        if absent:
            report.missing.append(MissingFiles(first.name, first.job_name, first.seed, absent, len(structures)))

    report.without_structures = [
        (campaign, job, seed) for campaign, job, seed in session.execute(
            select(BoltzCampaign.name, BoltzJob.job_name, BoltzPrediction.seed)
            .select_from(BoltzPrediction)
            .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
            .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id)
            .where(~BoltzPrediction.structures.any())
            .order_by(BoltzCampaign.name, BoltzJob.job_name, BoltzPrediction.seed)
        )
    ]
    return report


def clean_store(session: Session, store: Path, *, dry_run: bool = False) -> StoreReport:
    """Check the store and remove the orphan structure files, then the folders that are empty. With `dry_run` nothing is removed.

    Refuses when the database holds no structure at all: every file would be an orphan, which is what a wrong or empty
    database looks like (``AARS_DB_PATH``)."""
    store = confine(store, "structure folder")  # files are only deleted below the folders the app may write to
    report = check_store(session, store)
    if report.structures == 0 and report.orphans:
        raise StructureStoreError(
            f"the database has no structures but the store holds {len(report.orphans)} structure files: nothing is removed "
            "(is this the right database? see AARS_DB_PATH)"
        )
    if dry_run:
        return report
    for relative in report.orphans:
        try:
            path = safe_join(store, relative, what="structure file", follow_last=False)  # (found by walking the store; checked all the same) a symbolic link to a file is removed as a link, never its target
            size = path.lstat().st_size
            path.unlink()
        except (OSError, PathError) as exc:
            report.not_removed.append(f"{relative}: {exc}")
            continue
        report.removed += 1
        report.bytes_freed += size
    report.folders_removed = _remove_empty_folders(store)
    return report


def _remove_empty_folders(store: Path) -> int:
    """Remove the folders below the store that hold nothing (the store itself stays)."""
    removed = 0
    for folder, _dirs, _names in os.walk(store, topdown=False):
        if Path(folder) == store:
            continue
        try:
            os.rmdir(folder)  # only works on an empty folder
            removed += 1
        except OSError:
            pass
    return removed
