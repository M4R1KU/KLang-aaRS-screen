"""ligand_plddt: how confident Boltz is about the atoms of the substrate in the first active site."""

from __future__ import annotations

import numpy as np

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.registry import structure_metric


@structure_metric(
    "ligand_plddt",
    description="Mean pLDDT (the B-factor, 0-100) of the atoms of the substrate in the first active site",
    unit="pLDDT (0-100)",
    forms=("free", "amp"),  # not for a job without a substrate (form "none")
)
def ligand_plddt(ctx: StructureContext):
    chain = ctx.binder_chain
    plddt = [atom.get_bfactor() for atom in ctx.model[chain].get_atoms()]
    if not plddt:
        return None
    return float(np.mean(plddt)), {"chain": chain, "n_atoms": len(plddt)}
