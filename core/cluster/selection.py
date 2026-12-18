"""Which synthetase / substrate pairs get cluster jobs.

A selector is a function ``(session) -> list[Pair]``. To change what is run, either
switch ``DEFAULT_SELECTOR`` or pass ``--pairs <name>`` to ``scripts/create_euler_jobs.py``,
or register another selector in ``PAIR_SELECTORS``.

Most selectors choose pairs that get a **new** job. ``no_substrate`` / ``no_substrate_without_jobs`` / ``no_substrate_scaffolds`` choose synthetases, whose job has no substrate at all (a "pair" with ``substrate_id`` None). ``missing_predictions`` is different: it chooses jobs that exist
already (registered in the database) and have predictions that were never imported; the job creator writes their
configuration again (the registered one, with the same seeds) instead of making a new job. Such a selector depends on the
campaign the jobs were registered in (``CAMPAIGN_SELECTORS``); so does ``outdated_jobs``: a job belongs to one campaign, so what replaces an outdated job
is a current job of the same pair in the same campaign.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace

from sqlalchemy import select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from core.boltz.jobs import default_campaign
from core.models import BoltzCampaign, BoltzJob, BoltzPrediction, Substrate, Synthetase, SynthetaseSequence, SynthetaseSubstrateActivity
from core.prediction.errors import BoltzError
from core.prediction.spec import NO_SUBSTRATE, NO_SUBSTRATE_LABEL
from core.prediction.trna import synthetases_with_trna
from core.queries import list_tried_pairs


@dataclass(frozen=True)
class Pair:
    synthetase_id: int
    substrate_id: int | None  # None: a job without any substrate (the selector no_substrate)
    synthetase_name: str
    substrate_label: str
    reason: str  # why this pair was selected, kept in the job's run.json
    job_id: int | None = None  # a job that exists already (boltz_job.id) whose configuration is to be written again
    missing_seeds: tuple[int, ...] = ()  # ... and the seeds of it that have no prediction in the database
    substrate_form: str | None = None  # the form / oligomeric state the job is to be made in: None = the job creator's settings (outdated_jobs: those of the outdated job)
    oligomeric_state: str | None = None

    @property
    def label(self) -> str:
        return f"{self.synthetase_name} + {self.substrate_label}"


def tested_pairs(session: Session) -> list[Pair]:
    """Pairs that were already tried in the lab: at least one plate-reader measurement."""
    pairs = []
    for p in list_tried_pairs(session):
        best = f"{p.best_relative_to_wt:.3f}" if p.best_relative_to_wt is not None else "n/a"
        pairs.append(
            Pair(
                synthetase_id=p.synthetase_id,
                substrate_id=p.substrate_id,
                synthetase_name=p.synthetase_name,
                substrate_label=p.substrate_abbreviation or p.substrate_full_name,
                reason=f"tested: {p.n_runs} run(s), best relative to WT {best}",
            )
        )
    return sorted(pairs, key=lambda p: (p.synthetase_name, p.substrate_label))


def all_pairs(session: Session) -> list[Pair]:
    """Every synthetase that has a protein sequence and a tRNA (through the primary reporter of its wells, else its parent scaffold) with
    every substrate that has a SMILES."""
    with_protein = set(session.scalars(select(SynthetaseSequence.synthetase_id)))
    eligible = with_protein & synthetases_with_trna(session)
    synthetases = [s for s in session.scalars(select(Synthetase).order_by(Synthetase.name)) if s.id in eligible]
    substrates = list(session.scalars(select(Substrate).where(Substrate.smiles.isnot(None)).order_by(Substrate.id)))
    return [
        Pair(syn.id, sub.id, syn.name, sub.abbreviation or sub.full_name, "all combinations")
        for syn in synthetases
        for sub in substrates
    ]


def no_substrate_pairs(session: Session) -> list[Pair]:
    """Every synthetase that has a protein sequence and a tRNA, **without any substrate**: one job each, made for the synthetase and its tRNA alone
    (substrate form "none": no ncAA, no ATP, no Mg2+). The "pair" has no substrate (``substrate_id`` None)."""
    with_protein = set(session.scalars(select(SynthetaseSequence.synthetase_id)))
    eligible = with_protein & synthetases_with_trna(session)
    return [
        Pair(syn.id, None, syn.name, NO_SUBSTRATE_LABEL, "no substrate", substrate_form=NO_SUBSTRATE)
        for syn in session.scalars(select(Synthetase).order_by(Synthetase.name))
        if syn.id in eligible
    ]


def _pairs_with_jobs(session: Session) -> set[tuple[int, int]]:
    """(synthetase id, substrate id) of every pair that has a Boltz job in the database.

    Any registered job counts, whatever its campaign, substrate form or oligomeric state (the old local
    runs too), so a pair that was run once in any way is not selected again. A job whose protein sequence or tRNA no longer matches the synthetase's
    (``outdated_reason``) does not count: its pair is selected again. Job folders that were never
    registered (`--no-register`) are not known to the database and do not count."""
    try:
        rows = session.execute(
            select(BoltzJob.synthetase_id, BoltzJob.substrate_id).where(BoltzJob.outdated_reason.is_(None)).distinct()
        )
        return {(row[0], row[1]) for row in rows}
    except OperationalError as exc:  # e.g. no such table: alembic upgrade head was not run
        raise BoltzError(f"the Boltz jobs cannot be read from the database ({exc.orig}); run 'alembic upgrade head'") from exc


def pairs_without_jobs(session: Session) -> list[Pair]:
    """The pairs of `all_pairs` that have no Boltz job in the database yet."""
    with_jobs = _pairs_with_jobs(session)
    return [
        replace(pair, reason="no Boltz job yet")
        for pair in all_pairs(session)
        if (pair.synthetase_id, pair.substrate_id) not in with_jobs
    ]


def no_substrate_scaffolds(session: Session) -> list[Pair]:
    """The parent scaffolds without any substrate: the `no_substrate_pairs` of the wild-type synthetases (no mutation, no loop swap, with a sequence:
    ``Synthetase.is_wildtype``), which carry the sequence of their parent scaffold itself, not a variant of it."""
    wild_type = set(session.scalars(select(Synthetase.id).where(Synthetase.is_wildtype)))
    return [
        replace(pair, reason="no substrate; parent scaffold (wild type)")
        for pair in no_substrate_pairs(session)
        if pair.synthetase_id in wild_type
    ]


def no_substrate_without_jobs(session: Session) -> list[Pair]:
    """The `no_substrate_pairs` of the synthetases that have no job without a substrate in the database yet (any campaign or oligomeric state)."""
    with_jobs = _pairs_with_jobs(session)
    return [
        replace(pair, reason="no substrate; no job without a substrate yet")
        for pair in no_substrate_pairs(session)
        if (pair.synthetase_id, None) not in with_jobs
    ]


def tested_pairs_without_jobs(session: Session) -> list[Pair]:
    """The `tested_pairs` that have no Boltz job in the database yet."""
    with_jobs = _pairs_with_jobs(session)
    return [
        replace(pair, reason=f"{pair.reason}; no Boltz job yet")
        for pair in tested_pairs(session)
        if (pair.synthetase_id, pair.substrate_id) not in with_jobs
    ]


def outdated_jobs(session: Session, campaign: str | None = None) -> list[Pair]:
    """The pairs that have an outdated Boltz job **in this campaign** (``boltz_job.outdated_reason`` is set: the protein sequence, the tRNA or the ligand structure of the job no
    longer matches the database) and no current job in the same campaign, substrate form and oligomeric state: they are made again. A job belongs to one campaign, so the job
    that replaces an outdated one has to be in that campaign too: a current job of the pair in another campaign (e.g. ``literature-activity``) is another job and does not replace it.
    The new job gets the substrate form and the oligomeric state of the outdated one (not the creator's settings).
    Written to a folder without the outdated job's folder, the new job has the same name and replaces the outdated job in the database (which keeps its predictions as
    ``<name>~<id of the new job>``); see core.boltz.jobs.replaces_outdated_job."""
    campaign = campaign or default_campaign()
    try:
        rows = session.execute(
            select(BoltzJob.synthetase_id, BoltzJob.substrate_id, Synthetase.name, Substrate.abbreviation, Substrate.full_name, BoltzJob.outdated_reason, BoltzJob.substrate_form,
                   BoltzJob.oligomeric_state)
            .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id)
            .join(Synthetase, Synthetase.id == BoltzJob.synthetase_id)
            .outerjoin(Substrate, Substrate.id == BoltzJob.substrate_id)  # a job without a substrate has none
            .where(BoltzCampaign.name == campaign, BoltzJob.outdated_reason.isnot(None))
            .order_by(BoltzJob.id)
        ).all()
        current = {
            tuple(row) for row in session.execute(
                select(BoltzJob.synthetase_id, BoltzJob.substrate_id, BoltzJob.substrate_form, BoltzJob.oligomeric_state)
                .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id)
                .where(BoltzCampaign.name == campaign, BoltzJob.outdated_reason.is_(None)).distinct()
            )
        }
    except OperationalError as exc:  # e.g. no such table: alembic upgrade head was not run
        raise BoltzError(f"the Boltz jobs cannot be read from the database ({exc.orig}); run 'alembic upgrade head'") from exc
    found: dict[tuple[int, int, str, str], dict] = {}
    for synthetase_id, substrate_id, synthetase_name, abbreviation, full_name, reason, form, state in rows:
        if (synthetase_id, substrate_id, form, state) in current:
            continue
        entry = found.setdefault((synthetase_id, substrate_id, form, state),
                                 {"name": synthetase_name, "label": abbreviation or full_name or NO_SUBSTRATE_LABEL, "reasons": [], "form": form, "state": state})
        if reason not in entry["reasons"]:
            entry["reasons"].append(reason)
    pairs = [
        Pair(syn, sub, e["name"], e["label"], "outdated job: " + "; ".join(e["reasons"]), substrate_form=e["form"], oligomeric_state=e["state"])
        for (syn, sub, _form, _state), e in found.items()
    ]
    return sorted(pairs, key=lambda p: (p.synthetase_name, p.substrate_label, p.substrate_form or "", p.oligomeric_state or ""))


def literature_activity_pairs(session: Session) -> list[Pair]:
    """The pairs that have a literature call in ``synthetase_substrate_activity`` (the paper says the substrate is incorporated or not, with this synthetase),
    with the number of active / inactive calls and of papers in the reason."""
    try:
        rows = session.execute(
            select(
                SynthetaseSubstrateActivity.synthetase_id, SynthetaseSubstrateActivity.substrate_id, Synthetase.name, Substrate.abbreviation, Substrate.full_name,
                SynthetaseSubstrateActivity.outcome, SynthetaseSubstrateActivity.reference_id,
            )
            .join(Synthetase, Synthetase.id == SynthetaseSubstrateActivity.synthetase_id)
            .join(Substrate, Substrate.id == SynthetaseSubstrateActivity.substrate_id)
        ).all()
    except OperationalError as exc:  # e.g. no such table: alembic upgrade head was not run
        raise BoltzError(f"the literature activity cannot be read from the database ({exc.orig}); run 'alembic upgrade head'") from exc
    found: dict[tuple[int, int], dict] = {}
    for synthetase_id, substrate_id, synthetase_name, abbreviation, full_name, outcome, reference_id in rows:
        entry = found.setdefault((synthetase_id, substrate_id), {"name": synthetase_name, "label": abbreviation or full_name, "active": 0, "inactive": 0, "papers": set()})
        entry[outcome] += 1
        entry["papers"].add(reference_id)
    pairs = [
        Pair(syn, sub, e["name"], e["label"], f"literature: {e['active']} active / {e['inactive']} inactive call(s), {len(e['papers'])} paper(s)")
        for (syn, sub), e in found.items()
    ]
    return sorted(pairs, key=lambda p: (p.synthetase_name, p.substrate_label))


def jobs_with_missing_predictions(session: Session, campaign: str | None = None) -> list[Pair]:
    """The registered jobs of `campaign` that have fewer predictions in the database than seeds: one Pair per job, with the job
    and its missing seeds (the seeds of the job that have no prediction row).

    Only current jobs count (an outdated one is regenerated instead: see core.boltz.jobs.replaces_outdated_job) and only jobs that
    were made by the job creator (they have planned seeds, their run.json and the input YAML on record; the old local runs have no
    configuration to write again). A job whose seeds are all imported is not selected, whatever happened to the files in scratch."""
    campaign = campaign or default_campaign()
    try:
        jobs = session.scalars(
            select(BoltzJob)
            .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id)
            .where(
                BoltzCampaign.name == campaign, BoltzJob.outdated_reason.is_(None), BoltzJob.seeds.isnot(None),
                BoltzJob.conditions.isnot(None), BoltzJob.input_yaml.isnot(None),
            )
            .order_by(BoltzJob.job_name)
        ).all()
        stored: dict[int, set[int]] = {}
        for job_id, seed in session.execute(
            select(BoltzPrediction.job_id, BoltzPrediction.seed)
            .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
            .join(BoltzCampaign, BoltzCampaign.id == BoltzJob.campaign_id)
            .where(BoltzCampaign.name == campaign)
        ):
            stored.setdefault(job_id, set()).add(seed)
    except OperationalError as exc:  # e.g. no such table: alembic upgrade head was not run
        raise BoltzError(f"the Boltz jobs cannot be read from the database ({exc.orig}); run 'alembic upgrade head'") from exc
    pairs = []
    for job in jobs:
        missing = tuple(seed for seed in job.seeds if seed not in stored.get(job.id, set()))
        if not missing:
            continue
        pairs.append(
            Pair(
                synthetase_id=job.synthetase_id,
                substrate_id=job.substrate_id,
                synthetase_name=job.synthetase.name,
                substrate_label=job.substrate.abbreviation or job.substrate.full_name if job.substrate else NO_SUBSTRATE_LABEL,
                reason=f"{len(missing)} of {len(job.seeds)} predictions missing (seeds {', '.join(map(str, missing))})",
                job_id=job.id,
                missing_seeds=missing,
            )
        )
    return pairs


PAIR_SELECTORS: dict[str, Callable[..., list[Pair]]] = {
    "tested": tested_pairs,
    "all": all_pairs,
    "without_jobs": pairs_without_jobs,
    "tested_without_jobs": tested_pairs_without_jobs,
    "no_substrate": no_substrate_pairs,
    "no_substrate_without_jobs": no_substrate_without_jobs,
    "no_substrate_scaffolds": no_substrate_scaffolds,
    "missing_predictions": jobs_with_missing_predictions,
    "outdated_jobs": outdated_jobs,
    "literature_activity": literature_activity_pairs,
}
CAMPAIGN_SELECTORS = {"missing_predictions", "outdated_jobs"}  # selectors that take the campaign of the jobs: selector(session, campaign)
DEFAULT_SELECTOR = "tested"


def select_pairs(session: Session, selector: str, campaign: str | None = None) -> list[Pair]:
    """The pairs of a selector (`campaign` only matters for CAMPAIGN_SELECTORS; None = the default Euler campaign)."""
    if selector in CAMPAIGN_SELECTORS:
        return PAIR_SELECTORS[selector](session, campaign or default_campaign())
    return PAIR_SELECTORS[selector](session)
