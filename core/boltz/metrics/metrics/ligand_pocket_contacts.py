"""ligand_pocket_contacts: how many protein residues touch the substrate in the first active site."""

from __future__ import annotations

import numpy as np

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.registry import structure_metric

CUTOFF_A = 4.0


@structure_metric(
    "ligand_pocket_contacts",
    description="Number of protein residues with an atom within the cutoff of an atom of the substrate in the first active site",
    unit="residues",
    parameters={"cutoff_a": CUTOFF_A},
    forms=("free", "amp"),  # not for a job without a substrate (form "none")
)
def ligand_pocket_contacts(ctx: StructureContext):
    ligand = _atom_coordinates(ctx.model[ctx.binder_chain])
    if len(ligand) == 0:
        return None
    residues = [
        _residue_label(chain_id, residue)
        for chain_id in ctx.chain_ids("protein")
        for residue in ctx.model[chain_id]
        if _touches(residue, ligand)
    ]
    return float(len(residues)), {"residues": residues}


def _atom_coordinates(entity) -> np.ndarray:
    return np.array([atom.coord for atom in entity.get_atoms()], dtype=float)


def _touches(residue, ligand: np.ndarray) -> bool:
    """Whether any atom of the residue is within the cutoff of any ligand atom."""
    atoms = _atom_coordinates(residue)
    if len(atoms) == 0:
        return False
    distances = np.linalg.norm(atoms[:, None, :] - ligand[None, :, :], axis=-1)
    return bool(distances.min() <= CUTOFF_A)


def _residue_label(chain_id: str, residue) -> str:
    return f"{chain_id}:{residue.id[1]} {residue.get_resname()}"
