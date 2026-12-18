"""Import Boltz-2 predictions into the boltz_* tables.

Jobs are normally registered in the database when ``scripts/create_euler_jobs.py`` makes them (``core.boltz.jobs``: campaign,
MSA, job and chain rows with the planned seeds); this import adds the predictions to those jobs, and the registered job is the
reference for its seeds and conditions. Only a job that was never registered needs its configuration (``jobs_dir``): it is
registered while importing.

The source is an **Euler campaign**: the job configurations (``manifest.json``, ``<job>/run.json`` and the input
  YAML; ``jobs_dir``, usually ``outputs/euler`` or the copy in ``$HOME/aaRS_screen``) and the results the
  runners wrote to the cluster's scratch folder (``scratch_dir``, the locally mapped
  ``$SCRATCH/aaRS_screen``; only read, never written);

Only finished predictions are imported: a prediction needs a structure file. Failed attempts are not
stored. Structures are copied (gzipped, deterministic) into ``structure_dir``; the database keeps the
path relative to it, the SHA-256 and the size of the *uncompressed* ``.cif``.

A job that is **outdated** (its protein sequence or tRNA no longer matches the synthetase's) is replaced by a regenerated job folder
of the same name: the new job takes the name, the outdated one keeps its predictions under ``<name>~<id of the new job>``, and the pair's new
predictions are imported into the new job (needs the folder's configuration: ``jobs_dir``, or the job registered by the creator).

With ``replace_existing`` a prediction of a **current** job that is already in the database is replaced when the same seed
was run again later and finished (the runner's ``result.json`` has it as finished, with a later finish time than the stored
one): the old prediction, its structures, affinity and metrics are deleted, the new one is stored in its place (the structure
file of the same name is overwritten). Outdated jobs, seeds that did not finish and runs that are not newer are left as they are.

``import_structures_only`` is the read-only variant for a computer that has the database but not the structure files (e.g. after
the database was copied from another one): for every structure the database knows whose file is missing in the structure folder
it copies the file from the scratch folder, if the scratch file is the one the database describes (same SHA-256 of the
uncompressed structure). Nothing is written to the database; scratch job folders the database does not know are reported.
A job that was replaced by a regenerated job of the same name is called ``<name>~<id of the job that replaced it>`` in the database; its scratch folder is ``<name>``.

Re-running is safe: a prediction that is already in the database (campaign + job + seed) is skipped, so
the import can be repeated while a screen is still running. Each job is committed on its own, so an
interrupted import continues where it stopped. The seed of a prediction must be one of the seeds in the
job's seeds (a registered job's own seeds: see below); otherwise the job folder was regenerated after it was registered
and the prediction is skipped and counted. A Euler prediction is imported only when the runner has recorded it as
finished in the job's ``result.json`` (a structure alone can still be in the making, and an imported
prediction is never updated), so an import during a running screen is safe.
"""

from __future__ import annotations

import gzip
import hashlib
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from core.appsettings import get
from core.boltz.pair_keys import metric_keys
from core.boltz.jobs import (
    default_campaign,
    create_job_row,
    ensure_msa,
    get_or_create_campaign,
    job_settings,
    parse_time as _parse_time,
    refresh_msa_rows,
    replaces_outdated_job,
    resolve_entities,
    seeds_of_superseded_jobs,
    SUPERSEDED_SEPARATOR,
    replace_outdated_job,
)
from core.models import (
    BoltzAffinity,
    BoltzCampaign,
    BoltzJob,
    BoltzPairMetric,
    BoltzPrediction,
    BoltzStructure,
)
from core.paths import PathError, boltz_structure_dir, confine, safe_join, safe_name
from core.paths import msa_dir as default_msa_dir

SKIPPED_SCRATCH_FOLDERS = {"logs", "analysis"}  # folders in the scratch dir that are not jobs
CONFIDENCE_FIELDS = (
    "confidence_score", "ptm", "iptm", "ligand_iptm", "protein_iptm",
    "complex_plddt", "complex_iplddt", "complex_pde", "complex_ipde",
)
AFFINITY_FIELDS = (
    "affinity_pred_value", "affinity_probability_binary", "affinity_pred_value1",
    "affinity_probability_binary1", "affinity_pred_value2", "affinity_probability_binary2",
)
MODEL_RE = re.compile(r"_model_(\d+)\.cif$")
SEED_DIR_RE = re.compile(r"^seed-(\d+)$")


class BoltzImportError(Exception):
    """The import cannot start (a path is wrong, ...). The message says what to fix."""


# What the importer leaves out and why. kind -> (heading with {n}, needs attention?, what to do). A kind that needs attention is
# logged one line per item as it happens and listed (up to the setting importer.attention_listed) in the summary; the others are expected while a
# screen is running (not started, not finished) or are a choice (not replaced), so the summary gives examples (the setting importer.waiting_listed).
SKIP_KINDS: dict[str, tuple[str, bool, str]] = {
    "not_registered": (
        "SKIPPED: {n} job folder(s) in scratch are not registered in the database",
        True, "register the jobs with scripts/create_euler_jobs.py, or give --jobs-dir with the folder that has their run.json",
    ),
    "bad_config": (
        "SKIPPED: {n} job(s) whose configuration does not match the database",
        True, "fix the job configuration (or the synthetase / substrate in the database) and import again",
    ),
    "unreadable": (
        "SKIPPED: {n} job(s) whose folder in scratch could not be read",
        True, "check that the scratch drive is still mapped, then import again (nothing was stored for them)",
    ),
    "foreign_seed": (
        "SKIPPED: {n} prediction folder(s) have a seed that is not in their job's configuration",
        True, "the job folders were probably regenerated after they were registered (the registered seeds are the reference): use the "
              "campaign they were registered in, or a new campaign for the regenerated jobs",
    ),
    "failed": (
        "SKIPPED: {n} prediction folder(s) the runner recorded as failed or interrupted",
        True, "the seed has to be run again on the cluster (resubmit the job); nothing was imported for it",
    ),
    "unfinished": (
        "Not imported yet: {n} prediction folder(s) not finished yet",
        False, "import again once the runner has finished them",
    ),
    "not_started": (
        "Not imported yet: {n} job(s) without results in scratch",
        False, "",
    ),
    "not_replaced": (
        "Left as they are: {n} stored prediction(s) that a re-run in scratch does not replace",
        False, "",
    ),
}


@dataclass(frozen=True)
class Skip:
    """One job (or one seed folder of a job) the import left out, with the reason in words."""

    job: str
    seed: int | None  # None = the whole job (or folder)
    kind: str  # a key of SKIP_KINDS
    reason: str

    @property
    def label(self) -> str:
        return self.job if self.seed is None else f"{self.job} seed {self.seed}"


def describe_skips(skips: list[Skip]) -> list[str]:
    """The lines of the summary that say what was left out and why, one block per kind (see SKIP_KINDS)."""
    lines: list[str] = []
    by_kind: dict[str, list[Skip]] = {}
    for skip in skips:
        by_kind.setdefault(skip.kind, []).append(skip)
    for kind, (heading, attention, advice) in SKIP_KINDS.items():
        items = by_kind.get(kind)
        if not items:
            continue
        shown = items[: get("importer.attention_listed" if attention else "importer.waiting_listed")]
        lines.append(heading.format(n=len(items)) + ":")
        lines += [f"  {skip.label}: {skip.reason}" for skip in shown]
        if len(items) > len(shown):
            lines.append(f"  ... and {len(items) - len(shown)} more" + (" (every one is in the log above)" if attention else ""))
        if advice:
            lines.append(f"  -> {advice}")
    return lines


@dataclass
class Report:
    campaigns: list[str] = field(default_factory=list)
    jobs_created: int = 0
    jobs_existing: int = 0
    predictions_new: int = 0
    predictions_existing: int = 0
    predictions_replaced: int = 0  # replace_existing: stored predictions replaced by a later run of the same seed
    replace_not_newer: int = 0  # replace_existing: stored predictions whose scratch run is not later (or is not finished)
    structures_new: int = 0
    affinities_new: int = 0
    msas_new: int = 0
    msas_filled: int = 0  # MSA rows whose file (hash, size) was added now
    unregistered: int = 0  # job folders in scratch that the database does not know (and no configuration was given)
    not_started: int = 0  # jobs without a folder in scratch
    unfinished: int = 0  # seed folders without a structure yet
    foreign_seeds: int = 0  # seed folders whose seed is not in the job's configuration
    outdated_foreign: int = 0  # ... of those, the ones of an outdated job whose regenerated folder is not known (no configuration)
    superseded_jobs: int = 0  # outdated jobs replaced by a regenerated job of the same name
    older_seeds: int = 0  # seed folders of an outdated job that was replaced (imported with that job, not a problem)
    skipped: dict[str, str] = field(default_factory=dict)  # job -> why it was left out (the jobs that fail the import)
    skips: list[Skip] = field(default_factory=list)  # everything that was left out, each with its reason (describe_skips)
    bytes_stored: int = 0

    @property
    def problems(self) -> int:
        return len(self.skipped) + self.foreign_seeds


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _read_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _store_structure(source: Path, destination: Path) -> tuple[str, int]:
    """Gzip `source` to `destination` (atomically, byte-identical for identical input).

    Returns the SHA-256 and the size of the uncompressed content."""
    data = source.read_bytes()
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp = destination.with_name(destination.name + f".{os.getpid()}.tmp")
    with open(tmp, "wb") as raw, gzip.GzipFile(filename="", mode="wb", fileobj=raw, mtime=0, compresslevel=6) as gz:
        gz.write(data)
    os.replace(tmp, destination)
    return hashlib.sha256(data).hexdigest(), len(data)


def _prediction_files(seed_dir: Path):
    """(predictions folder, {model index: (cif, confidence json or None)}, affinity json or None) of a Boltz out_dir."""
    folders = sorted(seed_dir.glob("boltz_results_*/predictions/*"))
    folders = [f for f in folders if f.is_dir()]
    if not folders:
        return None, {}, None
    folder = folders[0]
    models: dict[int, tuple[Path, Path | None]] = {}
    affinity = None
    for entry in sorted(folder.iterdir()):
        match = MODEL_RE.search(entry.name)
        if match and entry.suffix == ".cif" and not entry.name.startswith(("confidence_", "plddt_", "pae_", "pde_")):
            confidence = folder / f"confidence_{entry.name[:-4]}.json"
            models[int(match.group(1))] = (entry, confidence if confidence.is_file() else None)
        elif entry.name.startswith("affinity_") and entry.suffix == ".json":
            affinity = entry
    return folder, models, affinity


def _structure_path(campaign_name: str, job_name: str, seed: int | None, model_index: int, n_models: int) -> str:
    """Where a structure is stored, relative to the structure folder: one file per seed, or one per model when the seed has several."""
    stem = f"seed-{seed}" if seed is not None else "model"
    suffix = ".cif.gz" if n_models == 1 else f"-model{model_index}.cif.gz"
    # the campaign and the job come from the command line, a manifest or the database: each is one folder name, nothing that leads out of the structure folder
    return f"{safe_name(campaign_name, 'campaign name')}/{safe_name(job_name, 'job name')}/{stem}{suffix}"


class _JobLeftOut(Exception):
    """The job cannot be imported (its configuration does not match the database); it is recorded as skipped already."""


# ---------------------------------------------------------------------------
# what is found in scratch
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SeedFolder:
    """A seed folder in scratch with a structure, and the runner's record of it: all that is needed to store its prediction."""

    seed: int
    path: Path
    models: dict  # model index -> (cif, confidence json or None)
    affinity: Path | None
    run: dict  # the seed's entry in the job's result.json


@dataclass
class _JobSource:
    """Where the seeds and conditions of a job come from."""

    existing: BoltzJob | None  # the registered job to add to; None: the job is registered while importing
    config: dict | None  # run.json of the job folder in jobs_dir (needed when the job is not registered)
    outdated_job: BoltzJob | None  # a registered outdated job that the folder in jobs_dir replaces

    @property
    def is_current(self) -> bool:
        return self.existing is not None and self.existing.outdated_reason is None

    @property
    def conditions(self) -> dict | None:
        return self.existing.conditions if self.existing is not None else self.config

    @property
    def planned_seeds(self) -> set:
        seeds = self.existing.seeds if self.existing is not None else self.config.get("seeds")
        return set(seeds or [])

    @property
    def binder_chain(self) -> str | None:
        return (((self.conditions or {}).get("chains") or {}).get("substrate") or [None])[0]


@dataclass
class _SeedPlan:
    """What the import does with the seed folders of one job."""

    to_import: list[SeedFolder] = field(default_factory=list)
    to_replace: list[tuple[BoltzPrediction, SeedFolder]] = field(default_factory=list)  # (stored prediction, its later run)

    def __bool__(self) -> bool:
        return bool(self.to_import or self.to_replace)


def _replace_refusal(run: dict, models: dict, stored: BoltzPrediction) -> str | None:
    """Why the run in scratch does not replace the stored prediction; None when it does (finished, with a structure, and later)."""
    finished = _parse_time(run.get("finished_at"))
    if run.get("status") != "finished":
        return f"the run in scratch is not finished (status: {run.get('status') or 'no run record'})"
    if not models:
        return "the run in scratch has no structure file"
    if finished is None or stored.finished_at is None:
        return "the finish time of the run in scratch or of the stored prediction is missing, so they cannot be compared"
    if finished <= stored.finished_at:
        return f"the run in scratch (finished {finished:%Y-%m-%d %H:%M}) is not later than the stored prediction ({stored.finished_at:%Y-%m-%d %H:%M})"
    return None


# ---------------------------------------------------------------------------
# the importer
# ---------------------------------------------------------------------------


class _Importer:
    def __init__(self, session: Session, structure_dir: Path, msa_dir: Path, dry_run: bool, log: Callable[[str], None], replace_existing: bool = False):
        self.session = session
        self.replace_existing = replace_existing
        self.structure_dir = structure_dir
        self.msa_dir = msa_dir
        self.dry_run = dry_run
        self.log = log
        self.report = Report()
        self._msa_cache: dict = {}

    def skip(self, job: str, seed: int | None, kind: str, reason: str, *, fails: bool = False) -> None:
        """Record that a job (or one seed folder) was left out and why; a kind that needs attention is also logged at once.
        `fails`: the job is also in Report.skipped, which makes the script exit with 1."""
        self.report.skips.append(Skip(job, seed, kind, reason))
        if fails:
            self.report.skipped[job] = reason
        if SKIP_KINDS[kind][1]:
            self.log(f"[skipped     ] {job}" + (f" seed {seed}" if seed is not None else "") + f"  {reason}")

    # -- entities --------------------------------------------------------

    def campaign(self, name: str, source: str, settings: dict | None, boltz_version: str | None, created_at) -> BoltzCampaign | None:
        campaign, created = get_or_create_campaign(
            self.session, name, source, settings, boltz_version, created_at, dry_run=self.dry_run
        )
        if created and name not in self.report.campaigns:
            self.report.campaigns.append(name)
        return campaign

    def entities(self, config: dict, input_yaml: str | None = None):
        """(synthetase, substrate, protein sequence, tRNA sequence) of a job, or a text saying what is wrong."""
        return resolve_entities(self.session, config, input_yaml)

    def job(self, campaign: BoltzCampaign | None, job_name: str, config: dict, entities, input_yaml: str | None, settings: dict) -> tuple[BoltzJob | None, bool]:
        """(job row, created now). In a dry run the row can be None (nothing is created)."""
        if campaign is not None:
            existing = self.session.scalar(
                select(BoltzJob).where(BoltzJob.campaign_id == campaign.id, BoltzJob.job_name == job_name)
            )
            if existing is not None:
                return existing, False
        if self.dry_run:
            return None, True
        msa, created = ensure_msa(self.session, config.get("msa_file"), entities[2], self.msa_dir, self._msa_cache)
        self.report.msas_new += created
        return create_job_row(self.session, campaign, job_name, config, entities, input_yaml, settings, msa), True

    # -- one prediction --------------------------------------------------

    def add_prediction(self, job: BoltzJob | None, campaign_name: str, job_name: str, folder: SeedFolder, binder_chain: str | None) -> None:
        """Count a prediction that is not in the database yet and store it (not in a dry run)."""
        self.report.predictions_new += 1
        self.report.structures_new += len(folder.models)
        if folder.affinity is not None:
            self.report.affinities_new += 1
        if self.dry_run or job is None:
            return
        self._store_prediction(job, campaign_name, job_name, folder, binder_chain)

    def _store_prediction(self, job: BoltzJob, campaign_name: str, job_name: str, folder: SeedFolder, binder_chain: str | None) -> None:
        """Add the prediction row of a seed folder with the structure and affinity rows of its models, and write the structure files."""
        run = folder.run
        slurm = run.get("slurm") or {}
        prediction = BoltzPrediction(
            job=job,
            seed=folder.seed,
            started_at=_parse_time(run.get("started_at")),
            finished_at=_parse_time(run.get("finished_at")),
            duration_s=run.get("duration_s"),
            msa_used=run.get("msa"),
            command=run.get("command"),
            slurm_job_id=slurm.get("SLURM_JOB_ID"),
            slurm_node=slurm.get("SLURMD_NODENAME") or slurm.get("host"),
            slurm_partition=slurm.get("SLURM_JOB_PARTITION"),
            host=slurm.get("host"),
            source_dir=str(folder.path),
        )
        self.session.add(prediction)
        top_model = min(folder.models)  # Boltz computes the affinity for the top model
        for index, (cif, confidence_file) in sorted(folder.models.items()):
            structure = self._structure_row(prediction, campaign_name, job_name, folder, index, cif, confidence_file)
            if folder.affinity is not None and index == top_model:
                values = _read_json(folder.affinity) or {}
                structure.affinity = BoltzAffinity(binder_chain_id=binder_chain, **{f: values.get(f) for f in AFFINITY_FIELDS})
            self.session.add(structure)

    def _structure_row(self, prediction: BoltzPrediction, campaign_name: str, job_name: str, folder: SeedFolder,
                       index: int, cif: Path, confidence_file: Path | None) -> BoltzStructure:
        """Store the structure file of one model and make its row with the confidence scores."""
        relative = _structure_path(campaign_name, job_name, folder.seed, index, len(folder.models))
        sha, size = _store_structure(cif, safe_join(self.structure_dir, relative, what="structure path"))
        self.report.bytes_stored += size
        scores = (_read_json(confidence_file) if confidence_file else None) or {}
        return BoltzStructure(
            prediction=prediction,
            model_index=index,
            structure_path=relative,
            structure_sha256=sha,
            size_bytes=size,
            chains_ptm=scores.get("chains_ptm"),
            pair_chains_iptm=scores.get("pair_chains_iptm"),
            **{f: scores.get(f) for f in CONFIDENCE_FIELDS},
        )

    def _replace_prediction(self, job: BoltzJob | None, campaign_name: str, job_name: str, old: BoltzPrediction, folder: SeedFolder, binder_chain: str | None) -> None:
        """Delete a stored prediction and store the later run of its seed in its place."""
        self.report.predictions_replaced += 1
        self.report.predictions_existing -= 1  # counted as existing when the folder was looked at; it is replaced, not kept
        if self.dry_run:
            return
        old_paths = {s.structure_path for s in old.structures}
        self.session.delete(old)  # its structures, affinities and metrics go with it (cascade)
        self.session.flush()  # frees the (job, seed) the new prediction takes
        self._store_prediction(job, campaign_name, job_name, folder, binder_chain)
        kept = {_structure_path(campaign_name, job_name, folder.seed, index, len(folder.models)) for index in folder.models}
        for path in old_paths - kept:  # a file the new prediction does not use (it has fewer models)
            try:
                safe_join(self.structure_dir, path, what="structure path", follow_last=False).unlink(missing_ok=True)  # the path is read from the database: only inside the structure folder
            except PathError:
                continue

    def _delete_pair_metrics(self, job: BoltzJob) -> None:
        """Remove the pair's metric rows (e.g. the RMSD between its seeds) before predictions of the pair are replaced: they describe the
        structures that are replaced. (A row that keeps only some of its structures counts as out of date anyway, the metric calculation
        compares the structures; this removes them at once.)"""
        keys = metric_keys()  # the pair of a row is read through the structures it is linked to
        in_pair = select(keys.c.pair_metric_id).where(
            keys.c.campaign_id == job.campaign_id, keys.c.synthetase_id == job.synthetase_id, keys.c.substrate_id.is_not_distinct_from(job.substrate_id),  # NULL: a job without a substrate
            keys.c.substrate_form == job.substrate_form, keys.c.oligomeric_state == job.oligomeric_state)
        self.session.execute(delete(BoltzPairMetric).where(BoltzPairMetric.id.in_(in_pair)))

    # -- Euler campaign --------------------------------------------------

    def euler(self, scratch_dir: Path, jobs_dir: Path | None, campaign_name: str) -> None:
        if not scratch_dir.is_dir():
            raise BoltzImportError(f"scratch folder not found: {scratch_dir} (is the Euler scratch drive mapped?)")
        manifest = self._read_manifest(jobs_dir)
        job_entries = manifest["jobs"] if manifest else []
        campaign = self._find_or_create_campaign(campaign_name, manifest, jobs_dir)
        registered = {}
        if campaign is not None:
            registered = {j.job_name: j for j in self.session.scalars(select(BoltzJob).where(BoltzJob.campaign_id == campaign.id))}
        names = [entry["id"] for entry in job_entries]
        names += sorted(set(registered) - set(names))  # registered jobs that are not in the manifest (any more)
        in_scratch = {p.name for p in scratch_dir.iterdir() if p.is_dir() and p.name not in SKIPPED_SCRATCH_FOLDERS}
        self._skip_unknown_folders(sorted(in_scratch - set(names)), campaign_name, jobs_dir)  # results of jobs the database does not know
        self.log(
            f"Euler campaign '{campaign_name}': {len(names)} jobs ({len(registered)} registered in the database"
            + (f", configurations in {jobs_dir}" if jobs_dir is not None else "")
            + f"), results in {scratch_dir}"
        )

        for number, job_name in enumerate(names, 1):
            try:
                safe_name(job_name, "job name")  # it becomes a folder name in the structure folder
            except PathError as exc:
                self.skip(str(job_name), None, "bad_config", f"its name cannot be used: {exc}", fails=True)
                continue
            if job_name not in in_scratch:
                self.report.not_started += 1
                self.skip(job_name, None, "not_started", "there is no folder for it in the scratch folder yet: the runner has not started it")
                continue
            try:
                self.euler_job(campaign, campaign_name, job_name, scratch_dir / job_name, jobs_dir, registered.get(job_name))
            except OSError as exc:  # e.g. the mapped drive went away: say which job, go on with the others
                self.session.rollback()
                self.skip(job_name, None, "unreadable", f"its folder in scratch could not be read ({exc}); is the scratch drive still mapped?", fails=True)
            if number % 250 == 0:
                self.log(f"... {number} of {len(names)} jobs looked at")

    @staticmethod
    def _read_manifest(jobs_dir: Path | None) -> dict | None:
        """The manifest.json of the jobs folder; None when no jobs folder was given."""
        if jobs_dir is None:
            return None
        manifest = _read_json(jobs_dir / "manifest.json")
        if not isinstance(manifest, dict) or "jobs" not in manifest:
            raise BoltzImportError(f"{jobs_dir} has no readable manifest.json (give the folder with the job configurations)")
        return manifest

    def _find_or_create_campaign(self, campaign_name: str, manifest: dict | None, jobs_dir: Path | None) -> BoltzCampaign | None:
        """The campaign of the database; one that is not registered yet is made from the manifest (None in a dry run)."""
        campaign = self.session.scalar(select(BoltzCampaign).where(BoltzCampaign.name == campaign_name))
        if campaign is not None:
            return campaign
        if manifest is None:
            raise BoltzImportError(
                f"campaign '{campaign_name}' is not in the database: create the jobs with scripts/create_euler_jobs.py "
                "(it registers them) or give the folder with the job configurations (--jobs-dir)"
            )
        job_entries = manifest["jobs"]
        first = _read_json(jobs_dir / job_entries[0]["id"] / "run.json") if job_entries else None
        return self.campaign(campaign_name, "euler", manifest.get("settings"), (first or {}).get("created_with_boltz"), manifest.get("generated_at"))

    def _skip_unknown_folders(self, folders: list[str], campaign_name: str, jobs_dir: Path | None) -> None:
        self.report.unregistered = len(folders)
        for folder in folders:
            self.skip(folder, None, "not_registered",
                      f"the folder is in scratch, but no job of this name is registered in campaign '{campaign_name}' and "
                      + ("it is not in the manifest.json of the jobs folder either" if jobs_dir is not None else "no jobs folder with its configuration was given (--jobs-dir)"))

    # -- one job ---------------------------------------------------------

    def euler_job(self, campaign, campaign_name: str, job_name: str, job_scratch: Path, jobs_dir: Path | None, existing: BoltzJob | None) -> None:
        """One job of the campaign. A registered job (`existing`) is the reference for its seeds and conditions; the
        configuration in `jobs_dir` is only needed for a job that is not registered yet."""
        source = self._job_source(campaign_name, job_name, jobs_dir, existing)
        if source is None:
            return
        plan = self._plan_seeds(campaign, job_name, job_scratch, source)
        if not plan:
            if existing is not None:
                self.report.jobs_existing += 1
            return

        try:
            job = self._job_to_import_into(campaign, job_name, jobs_dir, source)
        except _JobLeftOut:
            return
        binder = source.binder_chain
        stored = len(source.existing.predictions) if source.existing is not None else 0  # before the new ones are added: adding one puts it in this list at once
        if plan.to_replace and not self.dry_run:
            self._delete_pair_metrics(job)
        for old, folder in plan.to_replace:
            self._replace_prediction(job, campaign_name, job_name, old, folder, binder)
        for folder in plan.to_import:
            self.add_prediction(job, campaign_name, job_name, folder, binder)
        if not self.dry_run:
            self.session.commit()
        self._log_job(job_name, plan, stored=stored)

    def _job_source(self, campaign_name: str, job_name: str, jobs_dir: Path | None, existing: BoltzJob | None) -> _JobSource | None:
        """Where the seeds and conditions of the job come from; None (skipped) when the job is not registered and has no configuration."""
        if existing is not None and existing.outdated_reason is None:
            return _JobSource(existing, None, None)
        config = _read_json(jobs_dir / job_name / "run.json") if jobs_dir is not None else None
        if existing is not None and replaces_outdated_job(existing, config):
            return _JobSource(None, config, outdated_job=existing)
        if existing is None and not isinstance(config, dict):
            self.skip(job_name, None, "not_registered",
                      f"the job is not registered in campaign '{campaign_name}' and "
                      + (f"there is no readable run.json for it in {jobs_dir / job_name}" if jobs_dir is not None else "no jobs folder with its run.json was given (--jobs-dir)"),
                      fails=True)
            return None
        return _JobSource(existing, config, None)

    def _plan_seeds(self, campaign, job_name: str, job_scratch: Path, source: _JobSource) -> _SeedPlan:
        """Look at the seed folders of the job in scratch: which are imported, which replace a stored prediction, which are left out."""
        runs = (_read_json(job_scratch / "result.json") or {}).get("runs") or {}
        planned = source.planned_seeds
        stored = {p.seed: p for p in source.existing.predictions} if source.existing is not None else {}
        # prediction folders of the outdated job(s) that this job replaced: already imported with them
        older = seeds_of_superseded_jobs(self.session, campaign.id, job_name) if campaign is not None else set()
        if source.outdated_job is not None:
            older |= set(source.outdated_job.seeds or [])

        plan = _SeedPlan()
        for seed_dir in sorted(p for p in job_scratch.iterdir() if p.is_dir() and SEED_DIR_RE.match(p.name)):
            seed = int(SEED_DIR_RE.match(seed_dir.name).group(1))
            if seed not in planned:
                self._note_unplanned_seed(job_name, seed, planned, older, source.existing)
                continue
            run = runs.get(str(seed)) or {}
            if seed in stored:
                self.report.predictions_existing += 1
                if self.replace_existing and source.is_current:
                    self._plan_replacement(plan, job_name, stored[seed], seed, seed_dir, run)
                continue
            folder = self._finished_seed_folder(job_name, seed, seed_dir, run)
            if folder is not None:
                plan.to_import.append(folder)
        return plan

    def _note_unplanned_seed(self, job_name: str, seed: int, planned: set, older: set, existing: BoltzJob | None) -> None:
        """A seed folder whose seed is not in the job's configuration: one of an outdated job that was replaced (fine), or a problem."""
        if seed in older:
            self.report.older_seeds += 1
            return
        is_outdated = existing is not None and existing.outdated_reason is not None
        self.report.foreign_seeds += 1
        self.report.outdated_foreign += is_outdated
        self.skip(job_name, seed, "foreign_seed",
                  f"seed {seed} is not one of the {len(planned)} seed(s) the job was registered with ({', '.join(map(str, sorted(planned))) or 'none'})"
                  + (f"; the job is outdated ({existing.outdated_reason}) and the regenerated job folder is not known: give --jobs-dir with it" if is_outdated else ""))

    def _plan_replacement(self, plan: _SeedPlan, job_name: str, stored: BoltzPrediction, seed: int, seed_dir: Path, run: dict) -> None:
        """A seed that is stored already: the run in scratch replaces it when it finished later, otherwise it is left as it is."""
        _, models, affinity = _prediction_files(seed_dir)
        refusal = _replace_refusal(run, models, stored)
        if refusal is None:
            plan.to_replace.append((stored, SeedFolder(seed, seed_dir, models, affinity, run)))
            return
        self.report.replace_not_newer += 1
        self.skip(job_name, seed, "not_replaced", refusal)

    def _finished_seed_folder(self, job_name: str, seed: int, seed_dir: Path, run: dict) -> SeedFolder | None:
        """The seed folder when the runner has finished it and it has a structure; otherwise None (counted and noted as left out).

        The structure and the confidence file appear before Boltz is done (the affinity comes after them) and the runner writes
        the run record only when Boltz has exited. A prediction is imported once, so wait for the record."""
        status = run.get("status")
        if status != "finished":
            self.report.unfinished += 1
            if status in ("failed", "interrupted"):
                self.skip(job_name, seed, "failed", f"the runner recorded this seed as '{status}' in result.json")
            else:
                self.skip(job_name, seed, "unfinished", "the runner has not recorded it as finished in result.json yet"
                          + (f" (status: {status})" if status else " (no run record: still queued or running)"))
            return None
        _, models, affinity = _prediction_files(seed_dir)
        if not models:
            self.report.unfinished += 1
            self.skip(job_name, seed, "unfinished",
                      "the runner recorded it as finished, but the seed folder has no structure (.cif) file under boltz_results_*/predictions/")
            return None
        return SeedFolder(seed, seed_dir, models, affinity, run)

    def _job_to_import_into(self, campaign, job_name: str, jobs_dir: Path | None, source: _JobSource):
        """The registered job; a job that was never registered (made before the creator did that), or that replaces an outdated one,
        is registered now. Raises _JobLeftOut when its configuration does not match the database. In a dry run the job can be None."""
        if source.existing is not None:
            self.report.jobs_existing += 1
            return source.existing
        config = source.config
        input_yaml = None
        try:
            input_yaml = (jobs_dir / job_name / config["input_yaml"]).read_text(encoding="utf-8")
        except (OSError, KeyError):
            pass
        entities = self.entities(config, input_yaml)
        if isinstance(entities, str):
            self.skip(job_name, None, "bad_config", f"its configuration does not match the database: {entities}", fails=True)
            raise _JobLeftOut
        def make() -> BoltzJob | None:
            return self.job(campaign, job_name, config, entities, input_yaml, job_settings(config))[0]

        if source.outdated_job is not None:
            self.report.superseded_jobs += 1
        if source.outdated_job is not None and not self.dry_run:
            job = replace_outdated_job(self.session, source.outdated_job, make)  # the outdated job gives up the name for the new job (same commit)
        else:
            job = make()
        self.report.jobs_created += 1
        return job

    def _log_job(self, job_name: str, plan: _SeedPlan, stored: int) -> None:
        already_there = stored - len(plan.to_replace)
        self.log(f"[{'would import' if self.dry_run else 'imported':12}] {job_name}  {len(plan.to_import)} prediction(s)"
                 + (f", {len(plan.to_replace)} replaced by a later run" if plan.to_replace else "")
                 + (f", {already_there} already there" if already_there else ""))


# ---------------------------------------------------------------------------
# only the structure files
# ---------------------------------------------------------------------------


@dataclass
class StructuresReport:
    """What ``import_structures_only`` found and did."""

    jobs_with_missing: int = 0  # registered jobs that have a structure without a file in the structure folder
    files_missing: int = 0  # structures the database knows whose file is not in the structure folder
    files_copied: int = 0  # ... copied now (with a dry run: that would be copied)
    bytes_stored: int = 0
    not_in_scratch: dict[str, int] = field(default_factory=dict)  # job -> structures whose seed folder / model is not in scratch
    different_run: dict[str, int] = field(default_factory=dict)  # job -> structures where scratch holds another run than the database
    unregistered: list[str] = field(default_factory=list)  # job folders in scratch that the database does not know

    @property
    def files_skipped(self) -> int:
        return sum(self.not_in_scratch.values()) + sum(self.different_run.values())


def _scratch_folder_name(job_name: str) -> str:
    """A replaced (outdated) job is renamed '<name>~<id of the new job>' in the database but its results stay in the folder '<name>' in scratch."""
    return job_name.split(SUPERSEDED_SEPARATOR)[0]


def _scratch_structure(seed_dir: Path, model_index: int) -> tuple[Path, bytes] | None:
    """The structure file of a model in a seed folder of scratch with its content; None when the folder or the model is not there.
    Raises OSError when scratch cannot be read."""
    _, models, _ = _prediction_files(seed_dir) if seed_dir.is_dir() else (None, {}, None)
    model = models.get(model_index)
    if model is None:
        return None
    cif = model[0]
    return cif, cif.read_bytes()


def _count_for(counts: dict[str, int], job_name: str) -> None:
    counts[job_name] = counts.get(job_name, 0) + 1


def import_structures_only(
    session: Session,
    *,
    scratch_dir: Path | str | None,
    campaign: str | None = None,
    structure_dir: Path | None = None,
    dry_run: bool = False,
    log: Callable[[str], None] = print,
) -> StructuresReport:
    """Copy the structure files the database describes but this computer does not have from the Euler scratch folder.

    Reads the database, never writes it (no job, prediction or structure row is made or changed). A structure is copied
    only when the file in scratch is the one the database describes: its uncompressed content has the stored SHA-256
    (a later re-run of the same seed in scratch is another structure and is reported, not copied). With `dry_run`
    nothing is written to `structure_dir` either. Job folders in scratch that the database does not know are listed in
    the report. Raises BoltzImportError when a path is wrong or the campaign is not in the database."""
    campaign = campaign or default_campaign()
    if scratch_dir is None:
        raise BoltzImportError("nothing to import: give the Euler scratch folder")
    scratch_dir = Path(scratch_dir)
    if not scratch_dir.is_dir():
        raise BoltzImportError(f"scratch folder not found: {scratch_dir} (is the Euler scratch drive mapped?)")
    structure_dir = confine(structure_dir or boltz_structure_dir(), "structure folder")  # files are only copied below the folders the app may write to
    camp = session.scalar(select(BoltzCampaign).where(BoltzCampaign.name == campaign))
    if camp is None:
        raise BoltzImportError(f"campaign '{campaign}' is not in the database")
    report = StructuresReport()
    registered = set(session.scalars(select(BoltzJob.job_name).where(BoltzJob.campaign_id == camp.id)))
    known = registered | {_scratch_folder_name(name) for name in registered}
    report.unregistered = sorted(
        p.name for p in scratch_dir.iterdir() if p.is_dir() and p.name not in SKIPPED_SCRATCH_FOLDERS and p.name not in known
    )
    rows = session.execute(
        select(BoltzJob.job_name, BoltzPrediction.seed, BoltzStructure.model_index, BoltzStructure.structure_path, BoltzStructure.structure_sha256)
        .select_from(BoltzStructure)
        .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
        .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
        .where(BoltzJob.campaign_id == camp.id)
        .order_by(BoltzJob.job_name, BoltzPrediction.seed, BoltzStructure.model_index)
    ).all()
    def target_of(path: str) -> Path | None:
        try:
            return safe_join(structure_dir, path, what="structure path")  # read from the database: only inside the structure folder
        except PathError:
            return None

    unusable = [row for row in rows if target_of(row.structure_path) is None]
    for row in unusable:
        log(f"[unusable    ] {row.job_name}: the structure path {row.structure_path!r} in the database leads out of the structure folder; left alone")
    rows = [row for row in rows if target_of(row.structure_path) is not None]
    missing = [row for row in rows if not target_of(row.structure_path).is_file()]
    report.files_missing = len(missing)
    log(f"Campaign '{campaign}': {len(rows)} structures in the database, {len(missing)} without a file in {structure_dir}")
    done_jobs: set[str] = set()
    for number, (job_name, seed, index, path, sha) in enumerate(missing, 1):
        done_jobs.add(job_name)
        seed_dir = scratch_dir / _scratch_folder_name(job_name) / (f"seed-{seed}" if seed is not None else "")
        try:
            found = _scratch_structure(seed_dir, index)
        except OSError as exc:  # e.g. the mapped drive went away: say which job, go on
            log(f"[failed      ] {job_name} seed {seed}: could not read it: {exc}")
            found = None
        if found is None:
            _count_for(report.not_in_scratch, job_name)
            continue
        cif, data = found
        if hashlib.sha256(data).hexdigest() != sha:
            _count_for(report.different_run, job_name)
            continue
        report.files_copied += 1
        report.bytes_stored += len(data)
        if not dry_run:
            _store_structure(cif, target_of(path))
        if number % 1000 == 0:
            log(f"... {number} of {len(missing)} files looked at")
    report.jobs_with_missing = len(done_jobs)
    return report


def import_boltz_results(
    session: Session,
    *,
    scratch_dir: Path | None = None,
    jobs_dir: Path | None = None,
    campaign: str | None = None,
    msa_dir: Path | None = None,
    structure_dir: Path | None = None,
    dry_run: bool = False,
    log: Callable[[str], None] = print,
    replace_existing: bool = False,
) -> Report:
    """Import the Euler campaign.

    `replace_existing`: replace stored predictions of current jobs by a later finished run of the same seed (see the module docstring).

    `structure_dir`: where the structures are copied to (default: core.paths.boltz_structure_dir()).
    With `dry_run`, nothing is written: not to the database and not to `structure_dir`.
    Raises BoltzImportError when a path is wrong."""
    campaign = campaign or default_campaign()
    if scratch_dir is None:
        raise BoltzImportError("nothing to import: give the Euler scratch folder")
    if msa_dir is None:
        msa_dir = default_msa_dir()
    structure_dir = confine(structure_dir or boltz_structure_dir(), "structure folder")  # files are only stored below the folders the app may write to
    safe_name(campaign, "campaign name")  # it is a folder name in the structure folder
    importer = _Importer(session, structure_dir, msa_dir, dry_run, log, replace_existing)
    try:
        if not dry_run:
            importer.report.msas_filled = refresh_msa_rows(session, msa_dir)
        importer.euler(Path(scratch_dir), Path(jobs_dir) if jobs_dir is not None else None, campaign)
    except BaseException:
        session.rollback()
        raise
    return importer.report
