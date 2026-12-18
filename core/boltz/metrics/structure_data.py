"""Reading the plain data the workers need about structures (a few queries for many structures)."""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from core.boltz.metrics.contexts import ChainInfo, JobInfo, StructureInfo
from core.models import BoltzChain, BoltzJob, BoltzPrediction, BoltzStructure

QUERY_CHUNK = 500  # ids per query (SQLite limits the number of parameters)


def load_structure_infos(session: Session, structure_ids: list[int]) -> dict[int, StructureInfo]:
    """The plain data of the structures: id, file path and job with its chains."""
    infos: dict[int, StructureInfo] = {}
    jobs: dict[int, JobInfo] = {}
    for chunk in _chunks(structure_ids):
        rows = _structure_rows(session, chunk)
        _add_new_jobs(session, rows, jobs)
        for row in rows:
            infos[row.structure_id] = StructureInfo(row.structure_id, row.structure_path, jobs[row.job_id])
    return infos


def _chunks(items: list[int]):
    for start in range(0, len(items), QUERY_CHUNK):
        yield items[start:start + QUERY_CHUNK]


def _structure_rows(session: Session, structure_ids: list[int]):
    return session.execute(
        select(
            BoltzStructure.id.label("structure_id"), BoltzStructure.structure_path, BoltzJob.id.label("job_id"),
            BoltzJob.substrate_form, BoltzJob.ligand_smiles, BoltzJob.ligand_smiles_by_chain,
        )
        .select_from(BoltzStructure)
        .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
        .join(BoltzJob, BoltzJob.id == BoltzPrediction.job_id)
        .where(BoltzStructure.id.in_(structure_ids))
    ).all()


def _add_new_jobs(session: Session, rows, jobs: dict[int, JobInfo]) -> None:
    """Make the JobInfo of the jobs in `rows` that are not in `jobs` yet."""
    new_ids = {row.job_id for row in rows} - set(jobs)
    if not new_ids:
        return
    chains = _chains_by_job(session, new_ids)
    for row in rows:
        if row.job_id in new_ids and row.job_id not in jobs:
            jobs[row.job_id] = JobInfo(
                row.job_id, row.substrate_form, row.ligand_smiles, row.ligand_smiles_by_chain, tuple(chains.get(row.job_id, ()))
            )


def _chains_by_job(session: Session, job_ids: set[int]) -> dict[int, list[ChainInfo]]:
    chains: dict[int, list[ChainInfo]] = {}
    rows = session.execute(
        select(BoltzChain.job_id, BoltzChain.chain_id, BoltzChain.role, BoltzChain.protomer_index).where(BoltzChain.job_id.in_(job_ids))
    )
    for job_id, chain_id, role, protomer_index in rows:
        chains.setdefault(job_id, []).append(ChainInfo(chain_id, role, protomer_index))
    return chains
