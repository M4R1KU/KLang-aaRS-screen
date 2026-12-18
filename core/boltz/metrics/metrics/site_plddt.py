"""Confidence of the prediction around the active site: pLDDT averaged over the residues near the ligand, for a few cutoff distances.

Boltz's own score ``complex_plddt`` is the mean of the per-residue pLDDT over everything in the complex. A PylRS dimer is large (about
840 residues with the N-terminal domain, 550 without) and the active site is a small part of it, so the global number is dominated by regions
that have nothing to do with the pocket (the flexible N-terminal domain, loops, the tRNA). The same per-residue values, taken only from the
residues within a cutoff distance of the active site, say how well the model knows the pocket and its surroundings.

The **shell** of a site is every protein residue (of either protomer) with any heavy atom within the cutoff of any atom of the ncAA-AMP of
that site. The **score** of a residue is its pLDDT, the B-factor Boltz writes on its atoms. The value of a structure is the mean over its
two sites (a site with no residue in its shell is left out; if both are empty the structure has no value). ``detail`` has the mean of each
site and the number of residues in each shell.

One metric per cutoff in ``SHELL_CUTOFFS_A``; to add a cutoff, add a number there (the new metric is calculated on the next run).
"""

from __future__ import annotations

import numpy as np

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.registry import structure_metric
from core.boltz.metrics.sites import ProteinAtoms, site_result, structure_sites

SHELL_CUTOFFS_A = (6.0, 8.0, 12.0)


def shell_plddt(protein: ProteinAtoms, ligand: np.ndarray, cutoff: float) -> tuple[float | None, int]:
    """(the mean pLDDT of the protein residues within `cutoff` of any of the ligand atoms, how many there are); (None, 0) if there are none."""
    residues = protein.residues_near(ligand, cutoff)
    if not residues:
        return None, 0
    return float(np.mean(protein.residue_plddt[residues])), len(residues)


def _register(cutoff: float) -> None:
    name = f"site_plddt_{f'{cutoff:g}'.replace('.', 'p')}a"

    @structure_metric(
        name,
        description=(
            f"Mean pLDDT (0-100) of the protein residues with an atom within {cutoff:g} A of an atom of the ncAA-AMP of an active site, mean over "
            "the two sites: how well Boltz knows the pocket and its surroundings (the global complex_plddt is dominated by the rest of the dimer); "
            "the number of residues in each shell is in the detail"
        ),
        unit="pLDDT (0-100)",
        parameters={
            "cutoff_a": cutoff,
            "shell": "protein residues, either protomer, any heavy atom within the cutoff of any atom of the site's ligand",
            "score": "per-residue pLDDT (the B-factor)",
            "sites": "mean of the two active sites",
        },
        forms=("amp",),
    )
    def metric(ctx: StructureContext):
        sites = structure_sites(ctx)
        per_site = [shell_plddt(sites.protein, site.coordinates, cutoff) for site in sites.sites]
        return site_result([mean for mean, _ in per_site], n_residues=[n for _, n in per_site])

    metric.__name__ = name


for _cutoff in SHELL_CUTOFFS_A:
    _register(_cutoff)
