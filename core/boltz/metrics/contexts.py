"""What a metric function gets: plain data about a structure (or the structures of a pair) and its parsed model.

The data are plain dataclasses, not database rows, so that they can be sent to worker processes (which never use the
database). A context also accepts a database row and converts it.
"""

from __future__ import annotations

import io
from dataclasses import dataclass
from typing import Callable

import numpy as np

from core.boltz.summary import read_structure
from core.models import BoltzStructure


@dataclass(frozen=True)
class ChainInfo:
    chain_id: str
    role: str  # protein, trna, atp, mg or substrate
    protomer_index: int | None


@dataclass(frozen=True)
class JobInfo:
    id: int
    substrate_form: str  # free, amp or none (no substrate: no ligand_smiles, no substrate chain)
    ligand_smiles: str | None
    ligand_smiles_by_chain: dict | None
    chains: tuple[ChainInfo, ...]


@dataclass(frozen=True)
class StructureInfo:
    id: int
    structure_path: str
    job: JobInfo

    @classmethod
    def from_row(cls, structure: BoltzStructure) -> "StructureInfo":
        job = structure.prediction.job
        chains = tuple(ChainInfo(c.chain_id, c.role, c.protomer_index) for c in job.chains)
        job_info = JobInfo(job.id, job.substrate_form, job.ligand_smiles, job.ligand_smiles_by_chain, chains)
        return cls(structure.id, structure.structure_path, job_info)


def load_model(structure: BoltzStructure | StructureInfo):
    """The first model of a structure's .cif as a Bio.PDB model."""
    from Bio.PDB import MMCIFParser  # comes with Boltz; only needed when metrics are calculated

    data = read_structure(structure)
    if data is None:
        raise FileNotFoundError(f"the structure file {structure.structure_path} is not in the structure store")
    return MMCIFParser(QUIET=True).get_structure("s", io.StringIO(data.decode("utf-8")))[0]


class StructureContext:
    """A structure, its job and its parsed model (parsed on first use)."""

    def __init__(self, structure: BoltzStructure | StructureInfo):
        self.structure = structure if isinstance(structure, StructureInfo) else StructureInfo.from_row(structure)
        self.job: JobInfo = self.structure.job
        self._model = None
        self._cache: dict = {}

    @property
    def model(self):
        if self._model is None:
            self._model = load_model(self.structure)
        return self._model

    def cached(self, key: str, factory: Callable):
        """A value that several metrics of this structure share: calculated by `factory()` on first use."""
        if key not in self._cache:
            self._cache[key] = factory()
        return self._cache[key]

    def chain_ids(self, role: str) -> list[str]:
        """The chain ids of a role (protein, trna, atp, mg, substrate), in protomer order."""
        chains = [chain for chain in self.job.chains if chain.role == role]
        chains.sort(key=lambda chain: (-1 if chain.protomer_index is None else chain.protomer_index, chain.chain_id))
        return [chain.chain_id for chain in chains]

    @property
    def binder_chain(self) -> str:
        """The substrate chain whose affinity is predicted: the first one."""
        ids = self.chain_ids("substrate")
        if not ids:
            raise ValueError("the job has no substrate chain")
        return ids[0]

    def ca_data(self, chain_id: str | None = None) -> tuple[np.ndarray, np.ndarray]:
        """C-alpha coordinates (n x 3) and pLDDT (the B-factor, n) of all protein chains in chain order, or of one chain."""
        atoms = [
            residue["CA"]
            for chain in ([chain_id] if chain_id is not None else self.chain_ids("protein"))
            for residue in self.model[chain]
            if "CA" in residue
        ]
        coordinates = np.array([atom.coord for atom in atoms], dtype=float)
        plddt = np.array([atom.get_bfactor() for atom in atoms], dtype=float)
        return coordinates, plddt


class PairContext:
    """The predictions of one synthetase / substrate pair (their top-ranked structures)."""

    def __init__(self, structures: list[BoltzStructure | StructureInfo]):
        self.structures = structures
        self._contexts: dict[int, StructureContext] = {}

    def context(self, structure: BoltzStructure | StructureInfo) -> StructureContext:
        if structure.id not in self._contexts:
            self._contexts[structure.id] = StructureContext(structure)
        return self._contexts[structure.id]
