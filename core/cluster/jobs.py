"""Write the Boltz job configurations for the Euler cluster.

One folder per job in the output folder (``outputs/<campaign>/`` in the user folder by default, see ``core.paths.campaign_out_dir``), which is
copied to ``$HOME/aaRS_screen/`` on the cluster. A job is one synthetase / substrate
pair. Its predictions are independent Boltz runs: one ``boltz predict`` per seed, each
with a single diffusion sample (default 5 seeds, chosen at random when the job is made):

    <job id>/<job id>.yaml   the Boltz input
    <job id>/run.json        the exact conditions, including the seeds (read-only for the runners)
    msa/<hash>.csv           cached MSAs, shared by the jobs of a synthetase
    manifest.json            all jobs with their seeds (the runners take one seed of every job per round)
    runner.py, submit_runner.sbatch, environment.sh, README.txt

Existing job folders are never changed (their seeds and conditions stay fixed): they
are only reported as existing, or as outdated when the database or the settings differ.

The selector ``missing_predictions`` works on jobs that are registered in the database but have seeds without a prediction: it
writes their folder again from the registered job (the same name, input, conditions and seeds, so the database row stays valid and
the predictions that exist are not made again). run.json gets ``seeds_to_run`` (the missing seeds) and ``recreated``; the
manifest lists only the missing seeds. A folder that exists already is never overwritten.
"""

from __future__ import annotations

import hashlib
import secrets
import shutil
from dataclasses import asdict, dataclass
from importlib import metadata
from pathlib import Path

from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from core.background import now, read_json
from core.boltz.jobs import default_campaign, describe_difference, register_jobs, sha256_of
from core.cluster.folders import (
    JOB_KIND,
    JOB_META,
    SCHEMA,
    copy_runner_files,
    job_folders,
    job_identity,
    remove_interrupted_writes,
    write_job,
    write_manifest,
)
from core.cluster.report import Report
from core.cluster.pair_filter import filter_pairs
from core.cluster.selection import Pair, select_pairs
from core.cluster.settings import Settings, check_settings
from core.models import BoltzJob
from core.paths import campaign_out_dir, confine, msa_dir, safe_join, safe_name
from core.prediction.command import boltz_options
from core.prediction.errors import BoltzError
from core.prediction.input_yaml import render_input_yaml
from core.prediction.ligand_atoms import keeps_smiles_order
from core.prediction.msa import sequence_key
from core.prediction.spec import RunSpec, build_spec

SCRATCH_DIR_TEXT = "$SCRATCH/aaRS_screen"


def create_jobs(
    session: Session,
    out_dir: Path | None = None,
    settings: Settings | None = None,
    *,
    dry_run: bool = False,
    limit: int | None = None,
    campaign: str | None = None,
) -> Report:
    """Create the job folders that do not exist yet. With `dry_run`, only report.

    `limit`: only the first N selected pairs (for trying things out).
    `campaign`: the campaign the jobs are registered in; with the selector ``missing_predictions`` it is also the campaign whose jobs
    are written again (None = the default Euler campaign). Register the jobs of the output folder (the existing ones too) in this campaign of the database
    (core.boltz.jobs.register_jobs: campaign, MSA, job and chain rows, so the planned seeds are on record before the
    results come in); None = files only. With `dry_run` nothing is written, the report says how many would be registered.
    """
    settings = settings or Settings()
    out_dir = confine(out_dir or campaign_out_dir(campaign or default_campaign()), "output folder")  # never a folder outside the user and data folders
    check_settings(settings)
    if settings.pair_filter is not None:
        selected = filter_pairs(session, settings.pair_filter, campaign)
        pairs: list[Pair] = selected.pairs
    else:
        selected = None
        pairs = select_pairs(session, settings.selector, campaign)
    if limit is not None:
        pairs = pairs[:limit]

    creation = _Creation(session, Path(out_dir), settings, dry_run)
    if selected is not None:
        creation.report.left_out = selected.left_out
    creation.handle_pairs(pairs)
    creation.finish()
    if campaign:
        creation.register(campaign)
    return creation.report


@dataclass
class _PlannedJob:
    """What the job of a pair would consist of, before it is compared with the existing folders or written."""

    spec: RunSpec
    yaml_text: str
    msa_ref: str | None  # relative to the working folder
    use_server: bool
    msa_sha256: str | None  # None: the MSA was not in the local cache
    boltz_args: list[str]  # the flags that are the same for every prediction of the job (the seed is added per prediction)


class _Creation:
    """One run of the job creator: the jobs that exist already, the ones to make, and the report."""

    def __init__(self, session: Session, out_dir: Path, settings: Settings, dry_run: bool):
        self.session = session
        self.out_dir = out_dir
        self.settings = settings
        self.dry_run = dry_run
        self.report = Report()
        self.existing = {job_identity(meta): (folder.name, meta) for folder, meta in job_folders(out_dir)}
        self.boltz_version = _boltz_version()
        self.msas_handled: set[str] = set()
        if not dry_run:
            out_dir.mkdir(parents=True, exist_ok=True)
            remove_interrupted_writes(out_dir)

    # -- the pairs ----------------------------------------------------------

    def handle_pairs(self, pairs: list[Pair]) -> None:
        self.report.pairs = len(pairs)
        for pair in pairs:
            self._handle_pair(pair)

    def _handle_pair(self, pair: Pair) -> None:
        if pair.job_id is not None:  # a job that exists in the database: write its registered configuration again
            self._recreate(pair)
            return
        planned = self._plan(pair)
        if planned is None:
            return
        self._copy_msa_once(planned)
        key = _job_key(planned.spec, self.settings)
        if key in self.existing:
            self._compare_with_existing(key, planned)
        else:
            self._create(pair, planned)

    def _plan(self, pair: Pair) -> _PlannedJob | None:
        """The job the pair would get, or None (and a note in the report) when the pair must be skipped."""
        try:
            spec = build_spec(
                self.session,
                pair.synthetase_id,
                pair.substrate_id,
                oligomeric_state=pair.oligomeric_state or self.settings.oligomeric_state,  # the pair's own form / state: the outdated_jobs selector makes the job again as it was
                substrate_form=pair.substrate_form or self.settings.substrate_form,
            )
        except BoltzError as exc:
            self.report.skipped[pair.label] = str(exc)
            return None
        expected = _expected_input(spec, self.settings)
        if expected is None:
            self.report.skipped[pair.label] = "no cached MSA for the synthetase (run scripts/cache_msas.py)"
            return None
        if spec.ligand_smiles and spec.label not in self.report.ligand_order and keeps_smiles_order(spec.ligand_smiles) is False:
            self.report.ligand_order[spec.label] = spec.ligand_smiles
        yaml_text, msa_ref, use_server = expected
        return _PlannedJob(
            spec=spec,
            yaml_text=yaml_text,
            msa_ref=msa_ref,
            use_server=use_server,
            msa_sha256=sha256_of(spec.msa_file) if spec.msa_file else None,
            boltz_args=[
                *boltz_options(use_server), "--sampling_steps", str(self.settings.sampling_steps),
                *(["--recycling_steps", str(self.settings.recycling_steps)] if self.settings.recycling_steps is not None else []),
            ],
        )

    def _copy_msa_once(self, planned: _PlannedJob) -> None:
        """Copy the job's cached MSA into the output folder (once per MSA, also for jobs that exist already)."""
        if not planned.spec.msa_file or planned.msa_ref in self.msas_handled:
            return
        self.msas_handled.add(planned.msa_ref)
        target = safe_join(self.out_dir, planned.msa_ref, what="MSA file")
        if target.exists():
            return
        if not self.dry_run:
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(planned.spec.msa_file, target)
        self.report.msa_copied += 1

    # -- a job that exists already -------------------------------------------

    def _compare_with_existing(self, key: tuple, planned: _PlannedJob) -> None:
        job_id, meta = self.existing[key]
        current = self._is_current(job_id, meta, planned)
        (self.report.existing if current else self.report.outdated).append(job_id)

    def _is_current(self, job_id: str, meta: dict, planned: _PlannedJob) -> bool:
        """Whether the existing job still matches what would be made now (its seeds are not compared: they stay)."""
        yaml_path = self.out_dir / job_id / meta["input_yaml"]
        return (
            yaml_path.is_file()
            and yaml_path.read_text(encoding="utf-8") == planned.yaml_text
            and (meta.get("msa_sha256") is None or meta.get("msa_sha256") == planned.msa_sha256)  # None: file was not there then
            and meta.get("boltz_args") == planned.boltz_args
            and meta.get("predictions") == self.settings.predictions_per_pair
        )

    # -- a job that exists in the database, written again --------------------------

    def _recreate(self, pair: Pair) -> None:
        """Write the registered configuration of the job again (same name, input, conditions and seeds), for the seeds that have
        no prediction. A job folder that is there already is never overwritten: it is reported as existing (it agrees with the
        registered job) or as skipped (it differs from it)."""
        job = self.session.get(BoltzJob, pair.job_id)
        meta = dict(job.conditions or {})
        if meta.get("kind") != JOB_KIND or meta.get("schema") != SCHEMA or not meta.get("input_yaml") or not job.input_yaml:
            self.report.skipped[f"{pair.label} [{job.job_name}]"] = "the registered job has no configuration that can be written again (it was not made by the job creator)"
            return
        folder = self.out_dir / job.job_name
        if folder.exists():
            self._compare_registered(pair, job, folder)
            return
        msa_ref = meta.get("msa_file")
        if msa_ref:
            self._copy_registered_msa(msa_ref, meta.get("msa_sha256"), job.job_name)
        meta["seeds_to_run"] = list(pair.missing_seeds)  # the manifest lists only these; seeds keeps all the registered ones
        meta["recreated"] = {"at": now(), "reason": pair.reason}
        if not self.dry_run:
            write_job(self.out_dir, job.job_name, job.input_yaml, meta)
        self.report.recreated.append(job.job_name)

    def _compare_registered(self, pair: Pair, job: BoltzJob, folder: Path) -> None:
        """A folder of the job's name is there already: it stays as it is. Say whether it is the registered job."""
        existing = read_json(folder / JOB_META) if folder.is_dir() else None
        if not existing:
            self.report.skipped[f"{pair.label} [{job.job_name}]"] = f"{folder} exists but is not a job folder: left untouched"
            return
        yaml_file = folder / existing.get("input_yaml", "")
        difference = describe_difference(job, existing, yaml_file.read_text(encoding="utf-8") if yaml_file.is_file() else None)
        if difference:
            self.report.skipped[f"{pair.label} [{job.job_name}]"] = (
                f"the job folder {job.job_name} is there but differs from the registered job ({difference}): left untouched; "
                "delete the folder to have the registered configuration written again"
            )
        else:
            self.report.existing.append(job.job_name)

    def _copy_registered_msa(self, msa_ref: str, expected_sha256: str | None, job_name: str) -> None:
        """Copy the MSA file a registered job refers to from the local cache (once), if it is the file the job was made with.
        Neither a missing file nor a different one stops the job from being written again, because the job only refers to the
        file by name: one that is not in the cache is reported like for new jobs, one whose content differs from the registered
        hash is not copied (that would put another MSA under the job's name, so the missing predictions would be made with a
        different input than the existing ones) and is reported too: the original has to be on the cluster.

        Line endings do not count as a difference: the registered hash can be of the LF text while the cache has CRLF (Windows).
        The file goes to a Linux machine, so what is copied is the version that has the registered hash (the LF text then)."""
        source = msa_dir() / Path(msa_ref).name
        if not source.is_file():
            self.report.missing_msa_files.add(msa_ref)
            self.report.missing_msa_jobs.append(job_name)
            return
        raw = source.read_bytes()
        lf = raw.replace(b"\r\n", b"\n")
        if expected_sha256 is None or expected_sha256 == hashlib.sha256(raw).hexdigest():
            content = raw
        elif expected_sha256 == hashlib.sha256(lf).hexdigest():
            content = lf
        else:
            self.report.changed_msa_files.add(msa_ref)
            self.report.changed_msa_jobs.append(job_name)
            return
        if msa_ref not in self.msas_handled:
            self.msas_handled.add(msa_ref)
            target = safe_join(self.out_dir, msa_ref, what="MSA file")  # the reference is read from a registered job: never a path that leaves the folder
            if not target.exists():
                if not self.dry_run:
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(content)
                self.report.msa_copied += 1

    # -- a new job -------------------------------------------------------------

    def _create(self, pair: Pair, planned: _PlannedJob) -> None:
        job_id = self._new_job_id(planned.spec)
        meta = self._job_meta(job_id, pair, planned)
        if not self.dry_run:
            write_job(self.out_dir, job_id, planned.yaml_text, meta)
        self.existing[_job_key(planned.spec, self.settings)] = (job_id, meta)
        self._note_created(job_id, planned)

    def _new_job_id(self, spec: RunSpec) -> str:
        job_id = spec.pair_stem + (f"__rec{self.settings.recycling_steps}" if self.settings.recycling_steps is not None else "")
        if (self.out_dir / job_id).exists():  # same name, other synthetase / substrate (names are shortened)
            job_id = f"{job_id}-{spec.synthetase.id}-{spec.substrate.id if spec.substrate else 'nosub'}"
        return safe_name(job_id, "job name")

    def _job_meta(self, job_id: str, pair: Pair, planned: _PlannedJob) -> dict:
        """The content of the job's run.json."""
        settings = self.settings
        return {
            "kind": JOB_KIND,
            "schema": SCHEMA,
            "id": job_id,
            "status": "prepared",  # static: the runners never change this file
            "created_at": now(),
            "selection": {"selector": "filter" if settings.pair_filter is not None else settings.selector, "reason": pair.reason,
                          **({"filter": settings.pair_filter.to_dict()} if settings.pair_filter is not None else {})},
            **planned.spec.meta(),
            "predictions": settings.predictions_per_pair,
            "seeds": _new_seeds(settings.predictions_per_pair),  # one independent boltz run per seed
            "diffusion_samples": 1,  # Boltz default, one structure per prediction
            "sampling_steps": settings.sampling_steps,
            **({"recycling_steps": settings.recycling_steps} if settings.recycling_steps is not None else {}),  # none: the Boltz default (3)
            "msa": "cached" if planned.msa_ref else ("server" if planned.use_server else "single-sequence"),
            "msa_file": planned.msa_ref,  # relative to the working folder
            "msa_sha256": planned.msa_sha256,  # None: the MSA was not in the local cache when the job was made
            "input_yaml": f"{job_id}.yaml",
            "boltz_args": planned.boltz_args,
            "command_template": (
                f"boltz predict {job_id}.yaml --out_dir {SCRATCH_DIR_TEXT}/{job_id}/seed-<seed> "
                + " ".join(planned.boltz_args)
                + " --seed <seed>"
            ),
            "output_dir": f"{SCRATCH_DIR_TEXT}/{job_id}",
            "created_with_boltz": self.boltz_version,
        }

    def _note_created(self, job_id: str, planned: _PlannedJob) -> None:
        self.report.created.append(job_id)
        if planned.use_server:
            self.report.server_jobs.append(job_id)
        if planned.msa_ref and planned.spec.msa_file is None:
            self.report.missing_msa_files.add(planned.msa_ref)
            self.report.missing_msa_jobs.append(job_id)

    # -- after the pairs -------------------------------------------------------

    def finish(self) -> None:
        """Write the manifest and the runner files (a dry run writes nothing)."""
        if self.dry_run:
            self.report.total_jobs = len(self.existing)
            return
        self.report.total_jobs = write_manifest(self.out_dir, self.settings)
        copy_runner_files(self.out_dir)

    def register(self, campaign: str) -> None:
        """Register the jobs of the output folder in the database; a failure goes into the report."""
        try:
            self.report.registration = register_jobs(
                self.session, campaign, job_folders(self.out_dir), msa_dir(), settings=asdict(self.settings),
                boltz_version=self.boltz_version, created_at=now(), dry_run=self.dry_run,
            )
        except OperationalError as exc:  # e.g. no such table: alembic upgrade head was not run
            self.session.rollback()
            self.report.registration_error = str(exc.orig)


def _job_key(spec: RunSpec, settings: Settings) -> tuple:
    """The identity of the spec's job, as job_identity gives it for an existing folder."""
    return (spec.synthetase.name, spec.substrate.id if spec.substrate else None, spec.state, spec.substrate_form, settings.recycling_steps)


def _boltz_version() -> str | None:
    try:
        return metadata.version("boltz")
    except metadata.PackageNotFoundError:
        return None


def _expected_input(spec: RunSpec, settings: Settings):
    """(yaml text, relative MSA path, ask the MSA server?) or None when the pair must be skipped."""
    use_server = False
    msa_ref = None
    if spec.msa_file is not None or settings.missing_msa == "require":
        msa_ref = f"msa/{sequence_key(spec.sequence)}.csv"  # the cache's file name for this sequence
    elif settings.missing_msa == "skip":
        return None
    elif settings.missing_msa == "server":
        use_server = True
    text = render_input_yaml(spec.sequence, spec.ligand_smiles, use_server, spec.chains, spec.trna_clean, msa_ref=msa_ref)
    return text, msa_ref, use_server


def _new_seeds(count: int) -> list[int]:
    seeds: set[int] = set()
    while len(seeds) < count:
        seeds.add(secrets.randbelow(2**31 - 1) + 1)
    return sorted(seeds)
