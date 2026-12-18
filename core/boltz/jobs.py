"""Registering Boltz jobs in the database: the campaign, MSA, job and chain rows (the setup of a screen, not its results).

Used by the job creator (``core.cluster.jobs.create_jobs`` registers the job folders it writes, so the database knows
what was planned, including the seeds) and by the results importer (for a job that was never registered, e.g. one
made before this existed). The registered job is the reference for what was planned: it is never changed afterwards;
a job folder that differs from its registered job is reported as a conflict. The exception is an **outdated** job (its protein
sequence or tRNA no longer matches the synthetase's): a regenerated job folder of the same name (other seeds) replaces it, and the
outdated job keeps its predictions under its name plus ``~<id of the job that replaced it>`` (``replace_outdated_job``).
"""

from __future__ import annotations

import datetime as dt
import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import yaml
from sqlalchemy import select
from sqlalchemy.orm import Session

from core.models import (
    BoltzCampaign,
    BoltzChain,
    BoltzInputSequence,
    BoltzJob,
    BoltzMsa,
    Substrate,
    Synthetase,
)
from core.appsettings import get
from core.paths import PROJECT_ROOT
from core.prediction.msa import sequence_key
from core.prediction.sequences import protein_for_prediction
from core.prediction.spec import sha256_16



def default_campaign() -> str:
    """The campaign of the jobs when none is given (the setting boltz.default_campaign)."""
    return get("boltz.default_campaign")


def parse_time(value) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(str(value))
    except ValueError:
        return None


def display_path(path: Path) -> str:
    """A path inside the project is stored relative to it (posix style), any other as it is."""
    try:
        return path.resolve().relative_to(PROJECT_ROOT).as_posix()
    except ValueError:
        return str(path)


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def chain_roles(chains: dict | None) -> list[tuple[str, str, int | None]]:
    """(chain id, role, protomer index) for a run.json "chains" entry."""
    rows: list[tuple[str, str, int | None]] = []
    if not chains:
        return rows
    copies = max(len(chains.get("protein", [])), 1)
    for role in ("protein", "trna", "atp", "mg", "substrate"):
        ids = chains.get(role, [])
        per_protomer = max(len(ids) // copies, 1)
        for position, chain_id in enumerate(ids):
            rows.append((chain_id, role, position // per_protomer if len(ids) >= copies else None))
    return rows


def job_settings(config: dict) -> dict:
    """The condition fields of a job, from its run.json."""
    return {
        "substrate_form": config.get("substrate_form") or "free",
        "ligand_smiles": config.get("ligand_smiles") or config.get("smiles"),
        "ligand_smiles_by_chain": config.get("ligand_smiles_by_chain"),
        "sampling_steps": config.get("sampling_steps"),
        "diffusion_samples": config.get("diffusion_samples") or 1,
        "boltz_args": config.get("boltz_args"),
    }


# ---------------------------------------------------------------------------
# rows
# ---------------------------------------------------------------------------


def get_or_create_campaign(
    session: Session, name: str, source: str, settings: dict | None, boltz_version: str | None, created_at,
    *, dry_run: bool = False,
) -> tuple[BoltzCampaign | None, bool]:
    """(campaign, created now). In a dry run a missing campaign is not created: (None, True)."""
    existing = session.scalar(select(BoltzCampaign).where(BoltzCampaign.name == name))
    if existing is not None:
        return existing, False
    if dry_run:
        return None, True
    campaign = BoltzCampaign(
        name=name, source=source, settings=settings, boltz_version=boltz_version, created_at=parse_time(created_at)
    )
    session.add(campaign)
    session.commit()
    return campaign, True


SUPERSEDED_SEPARATOR = "~"  # <job name>~<id of the new job>: the name an outdated job keeps when a regenerated job takes over its name


def replaces_outdated_job(existing: BoltzJob | None, config: dict | None) -> bool:
    """Whether the job folder `config` is a regeneration of the registered job `existing` that is outdated: same name, other seeds
    (seeds are drawn at random whenever a job is made, so another set means it is another run of the pair)."""
    if existing is None or existing.outdated_reason is None or not isinstance(config, dict):
        return False
    seeds = config.get("seeds")
    return bool(seeds) and seeds != existing.seeds


def replace_outdated_job(session: Session, outdated: BoltzJob, create: Callable[[], BoltzJob]) -> BoltzJob:
    """Let the job that `create` makes take over the name of an outdated job (flushed, not committed).

    The new job has the name of the outdated one (the same pair, form and state give the same name, and it is the job's folder in scratch), and a name is
    unique within a campaign. So the outdated job gives its name up first: it is renamed ``<name>~`` while `create` makes the new job (it has to flush, so the
    job has its id), and then ``<name>~<id of the new job>``. Its predictions, structures and the outdated reason stay as they are; the suffix says which job replaced it.
    Returns the new job."""
    name = outdated.job_name
    outdated.job_name = f"{name}{SUPERSEDED_SEPARATOR}"
    session.flush()
    new = create()
    outdated.job_name = f"{name}{SUPERSEDED_SEPARATOR}{new.id}"
    session.flush()
    return new


def seeds_of_superseded_jobs(session: Session, campaign_id: int, job_name: str) -> set[int]:
    """The seeds of the outdated jobs that were replaced by the job of this name (their prediction folders are still in scratch)."""
    seeds: set[int] = set()
    for value in session.scalars(
        select(BoltzJob.seeds).where(
            BoltzJob.campaign_id == campaign_id, BoltzJob.job_name.startswith(job_name + SUPERSEDED_SEPARATOR, autoescape=True)
        )
    ):
        seeds.update(value or [])
    return seeds


def input_yaml_sequences(input_yaml: str | None) -> tuple[str | None, str | None]:
    """(protein, tRNA) sequence of the first protein and the first RNA entity of a Boltz input YAML."""
    protein = rna = None
    try:
        document = yaml.safe_load(input_yaml) if input_yaml else None
    except yaml.YAMLError:
        document = None
    for entity in (document or {}).get("sequences") or []:
        if isinstance(entity, dict):
            protein = protein or (entity.get("protein") or {}).get("sequence")
            rna = rna or (entity.get("rna") or {}).get("sequence")
    return protein, rna


def _is_same_substrate(substrate: Substrate, config: dict) -> bool:
    """Whether the substrate of the database is the one a job folder was made for: the same SMILES, or a name of the
    folder (its label at that time) that is the abbreviation, a "/" part of it, the full name or an alias today."""
    if config.get("smiles") is not None and substrate.smiles == config["smiles"]:
        return True
    name = config.get("substrate_name")
    if not name:
        return config.get("smiles") is None
    names = {substrate.full_name, substrate.abbreviation, *(substrate.abbreviation or "").split(" / "), *substrate.alias_names}
    return name in names


def resolve_entities(session: Session, config: dict, input_yaml: str | None = None):
    """(synthetase, substrate, protein sequence, tRNA sequence) of a job, or a text saying what is wrong. The substrate is None for a job
    without any substrate (its run.json has the substrate form "none" and no substrate id).

    The synthetase is found by its name (the database was renumbered once, so the ids in an older
    run.json can point at another synthetase), the substrate by its id and name. The sequences are the ones the job ran with, from its input
    YAML; without the YAML they are the synthetase's current ones if run.json's fingerprint says they are the same."""
    name = config.get("synthetase_name")
    synthetase = session.scalar(select(Synthetase).where(Synthetase.name == name)) if name else None
    if synthetase is None:
        return f"synthetase '{name}' is not in the database" if name else "the job names no synthetase"
    substrate = None
    if config.get("substrate_form") == "none":  # no substrate whatsoever
        if config.get("substrate_id") is not None:
            return "the job has the substrate form 'none' but names a substrate"
    else:
        substrate = session.get(Substrate, config["substrate_id"]) if config.get("substrate_id") else None
        if substrate is None:
            return "its substrate is not in the database"
        if not _is_same_substrate(substrate, config):
            return f"substrate {config['substrate_id']} is '{substrate.label}' here but '{config.get('substrate_name')}' in the job"
    protein, trna = input_yaml_sequences(input_yaml)
    if protein is None and synthetase.sequence is not None:
        # the fingerprint is of the sequence the job was made with (without tags; older jobs: the raw stored sequence)
        for candidate in (protein_for_prediction(synthetase.sequence.sequence), synthetase.sequence.sequence):
            if config.get("sequence_sha256") == sha256_16(candidate):
                protein = candidate
                break
    if protein is None or trna is None:
        return "the sequences of the job cannot be read (no input YAML in its folder)"
    return synthetase, substrate, protein, trna


def get_or_create_input_sequence(session: Session, kind: str, sequence: str) -> BoltzInputSequence:
    """The row for a protein / RNA sequence a job ran with (made if it is not there yet; flushed)."""
    row = session.scalar(select(BoltzInputSequence).where(BoltzInputSequence.kind == kind, BoltzInputSequence.sequence == sequence))
    if row is None:
        row = BoltzInputSequence(kind=kind, sequence=sequence, sequence_key=sequence_key(sequence) if kind == "protein" else None)
        session.add(row)
        session.flush()
    return row


def ensure_msa(
    session: Session, msa_ref, protein: str, msa_dir: Path, cache: dict | None = None, *, dry_run: bool = False
) -> tuple[BoltzMsa | None, bool]:
    """(row for the MSA file a job refers to, created now). `msa_ref` is a name like msa/<key>.csv or an absolute path.

    The row is made even if the file is not in the local cache (the file may be added later: refresh_msa_rows fills in
    its hash and size)."""
    if not msa_ref:
        return None, False
    key = Path(str(msa_ref).replace("\\", "/")).stem
    if cache is not None and key in cache:
        return cache[key], False
    row = session.scalar(select(BoltzMsa).where(BoltzMsa.sequence_key == key))
    created = False
    if row is None and not dry_run:
        row = BoltzMsa(input_sequence_id=get_or_create_input_sequence(session, "protein", protein).id, sequence_key=key, source="colabfold-server")
        _fill_msa_row(row, msa_dir / f"{key}.csv")
        session.add(row)
        session.flush()
        created = True
    if cache is not None:
        cache[key] = row
    return row, created


def _fill_msa_row(row: BoltzMsa, path: Path) -> bool:
    """Set the hash, size and time of an MSA row from its file, if the file exists. True if something was filled."""
    if not path.is_file():
        return False
    with open(path, "rb") as handle:
        row.n_alignments = max(sum(1 for _ in handle) - 1, 0)  # header line
    row.file_sha256 = sha256_of(path)
    row.file_path = display_path(path)
    row.created_at = dt.datetime.fromtimestamp(path.stat().st_mtime)
    return True


def refresh_msa_rows(session: Session, msa_dir: Path) -> int:
    """Fill in the hash and size of MSA rows whose file was not in the local cache when the row was made."""
    filled = 0
    for row in session.scalars(select(BoltzMsa).where(BoltzMsa.file_sha256.is_(None))):
        filled += _fill_msa_row(row, msa_dir / f"{row.sequence_key}.csv")
    if filled:
        session.commit()
    return filled


def create_job_row(
    session: Session, campaign: BoltzCampaign, job_name: str, config: dict, entities, input_yaml: str | None,
    settings: dict, msa: BoltzMsa | None,
) -> BoltzJob:
    """The job and its chain rows (flushed, not committed)."""
    synthetase, substrate, protein, trna = entities
    job = BoltzJob(
        campaign=campaign,
        job_name=job_name,
        synthetase_id=synthetase.id,
        substrate_id=substrate.id if substrate is not None else None,
        protein_sequence_id=get_or_create_input_sequence(session, "protein", protein).id,
        trna_sequence_id=get_or_create_input_sequence(session, "rna", trna).id,
        msa=msa,
        substrate_form=settings["substrate_form"],
        oligomeric_state=config["oligomeric_state"],
        oligomeric_state_recorded=config.get("oligomeric_state_recorded"),
        ligand_smiles=settings["ligand_smiles"],
        ligand_smiles_by_chain=settings["ligand_smiles_by_chain"],
        msa_mode=config.get("msa") or "single-sequence",
        sampling_steps=settings["sampling_steps"],
        diffusion_samples=settings["diffusion_samples"],
        use_potentials=int("--use_potentials" in (settings["boltz_args"] or [])),
        boltz_args=settings["boltz_args"],
        seeds=config.get("seeds"),
        input_yaml=input_yaml,
        conditions=config,
        selection_reason=(config.get("selection") or {}).get("reason"),
    )
    job.chains = [BoltzChain(chain_id=c, role=r, protomer_index=p) for c, r, p in chain_roles(config.get("chains"))]
    session.add(job)
    session.flush()
    return job


def describe_difference(job: BoltzJob, config: dict, input_yaml: str | None) -> str | None:
    """What differs between a registered job and the job folder (a text), or None if they agree."""
    settings = job_settings(config)
    checks = [
        ("seeds", job.seeds, config.get("seeds")),
        ("synthetase", job.synthetase.name, config.get("synthetase_name")),  # by name: ids in an older run.json can be stale
        ("substrate", job.substrate_id, config.get("substrate_id")),
        ("substrate form", job.substrate_form, settings["substrate_form"]),
        ("oligomeric state", job.oligomeric_state, config.get("oligomeric_state")),
        ("ligand SMILES", job.ligand_smiles, settings["ligand_smiles"]),
        ("Boltz arguments", job.boltz_args, settings["boltz_args"]),
    ]
    if input_yaml is not None and job.input_yaml is not None:
        checks.append(("input YAML", job.input_yaml, input_yaml))
    differing = [name for name, registered, now in checks if registered != now]
    return ", ".join(differing) if differing else None


# ---------------------------------------------------------------------------
# registering job folders
# ---------------------------------------------------------------------------


@dataclass
class RegistrationReport:
    campaign: str = ""
    campaign_created: bool = False
    jobs_created: int = 0
    jobs_existing: int = 0
    msas_created: int = 0
    conflicts: dict[str, str] = field(default_factory=dict)  # job -> what differs from the registered job
    superseded: list[str] = field(default_factory=list)  # outdated jobs that a regenerated job of the same name replaced
    skipped: dict[str, str] = field(default_factory=dict)  # job -> why it could not be registered


def register_jobs(
    session: Session,
    campaign_name: str,
    folders: list[tuple[Path, dict]],
    msa_dir: Path,
    *,
    settings: dict | None = None,
    boltz_version: str | None = None,
    created_at=None,
    dry_run: bool = False,
) -> RegistrationReport:
    """Register job folders (each: folder, its run.json) in the campaign, creating the campaign if needed.

    Idempotent: a job that is registered already is left as it is (and reported as a conflict if the folder differs).
    With `dry_run` nothing is written. Commits once per job."""
    report = RegistrationReport(campaign=campaign_name)
    campaign, report.campaign_created = get_or_create_campaign(
        session, campaign_name, "euler", settings, boltz_version, created_at, dry_run=dry_run
    )
    registered = {}
    if campaign is not None:
        registered = {j.job_name: j for j in session.scalars(select(BoltzJob).where(BoltzJob.campaign_id == campaign.id))}
    msa_cache: dict = {}
    for folder, config in folders:
        job_name = folder.name
        input_yaml = None
        try:
            input_yaml = (folder / config["input_yaml"]).read_text(encoding="utf-8")
        except (OSError, KeyError):
            pass
        existing = registered.get(job_name)
        replaced = None
        if replaces_outdated_job(existing, config):
            replaced, existing = existing, None
        if existing is not None:
            report.jobs_existing += 1
            difference = describe_difference(existing, config, input_yaml)
            if difference:
                report.conflicts[job_name] = difference
            continue
        entities = resolve_entities(session, config, input_yaml)
        if isinstance(entities, str):
            report.skipped[job_name] = entities
            continue
        report.jobs_created += 1
        if replaced is not None:
            report.superseded.append(job_name)
        if dry_run:
            continue
        msa, msa_created = ensure_msa(session, config.get("msa_file"), entities[2], msa_dir, msa_cache)
        report.msas_created += msa_created

        def make(job_name=job_name, config=config, entities=entities, input_yaml=input_yaml, msa=msa) -> BoltzJob:
            return create_job_row(session, campaign, job_name, config, entities, input_yaml, job_settings(config), msa)

        if replaced is not None:
            replace_outdated_job(session, replaced, make)  # the outdated job gives up the name and is renamed after the new job
        else:
            make()
        session.commit()
    return report
