"""What a run of the job creator reports."""

from __future__ import annotations

from dataclasses import dataclass, field

from core.boltz.jobs import RegistrationReport


@dataclass
class Report:
    pairs: int = 0
    left_out: dict[str, int] = field(default_factory=dict)  # pairs that match a pair filter but cannot be made (no protein sequence / tRNA / SMILES), by reason
    created: list[str] = field(default_factory=list)
    recreated: list[str] = field(default_factory=list)  # missing_predictions: jobs whose registered configuration was written again
    existing: list[str] = field(default_factory=list)
    outdated: list[str] = field(default_factory=list)
    skipped: dict[str, str] = field(default_factory=dict)  # pair -> reason
    ligand_order: dict[str, str] = field(default_factory=dict)  # substrate -> its ligand SMILES, when Boltz will write that ligand's atoms in another order than the SMILES (one entry per substrate)
    msa_copied: int = 0
    server_jobs: list[str] = field(default_factory=list)  # created jobs that will use the MSA server
    missing_msa_files: set[str] = field(default_factory=set)  # MSA files the jobs need that are not in the local cache
    missing_msa_jobs: list[str] = field(default_factory=list)  # created jobs that need one of them
    changed_msa_files: set[str] = field(default_factory=set)  # recreated jobs: MSA files whose copy in the local cache is not the one the job was made with
    changed_msa_jobs: list[str] = field(default_factory=list)  # ... and the recreated jobs that refer to them (the file is not copied)
    total_jobs: int = 0  # job folders in the output folder after this run
    registration: RegistrationReport | None = None  # the jobs in the database (None: not registered)
    registration_error: str | None = None  # why they could not be registered (e.g. the database has no boltz tables yet)
