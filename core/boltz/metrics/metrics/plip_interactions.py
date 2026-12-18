"""PLIP interactions of the ncAA-AMP with the protein: hydrogen bonds, hydrophobic contacts, pi-stacking, pi-cation interactions, salt bridges,
halogen bonds, counted for the whole ligand and for the ncAA side chain alone, plus the number of interacting residues.
16 metrics (the category "PLIP interactions": every name starts with ``plip_``), all the mean over the two active sites of the structure
(see ``core/boltz/metrics/sites.py``); what PLIP is given and how it counts is in ``core/boltz/metrics/plip_runner.py``.

Unlike the distance cutoffs of ``sidechain_pocket_contacts`` and ``sidechain_polar_contacts``, PLIP uses angles as well (the geometry of a hydrogen bond,
the offset of stacked rings) and the chemistry Open Babel perceives (which atoms are donors, acceptors, charged, aromatic, halogens). A count of 0 is a value.
"""

from __future__ import annotations

from core.boltz.metric_groups import PLIP_PREFIX, PLIP_TYPES
from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.plip_runner import site_interactions
from core.boltz.metrics.registry import structure_metric
from core.boltz.metrics.sites import site_result

_PARAMETERS = {
    "tool": "PLIP (Open Babel), default thresholds",
    "receptor": "the protein chains; the tRNA, the Mg2+ ions and the other site's ligand are left out; no water in the structure",
    "sites": "mean of the two active sites",
}

_WHAT = {
    "hbonds": "hydrogen bonds (donor-acceptor distance and angle at the hydrogen that Open Babel adds)",
    "hydrophobic": "hydrophobic contacts (pairs of apolar carbon atoms within the cutoff)",
    "pi_stacking": "pi-stacking interactions of aromatic rings (parallel or T-shaped, within distance and offset limits)",
    "pi_cation": "pi-cation interactions (an aromatic ring and a charged group)",
    "salt_bridges": "salt bridges (oppositely charged groups within the cutoff)",
    "halogen_bonds": "halogen bonds (a halogen of the ligand and an N / O acceptor, with the angles)",
}


def _register(name: str, description: str, unit: str, value) -> None:
    @structure_metric(name, description=description, unit=unit, parameters=_PARAMETERS, forms=("amp",))
    def metric(ctx: StructureContext):
        return site_result([value(site) for site in site_interactions(ctx)])

    metric.__name__ = name


for _kind in PLIP_TYPES:
    _register(
        f"{PLIP_PREFIX}{_kind}",
        f"Number of PLIP {_WHAT[_kind]} between the ncAA-AMP and the protein, mean over the two active sites",
        "interactions",
        lambda site, kind=_kind: site.counts[kind],
    )
for _kind in PLIP_TYPES:
    _register(
        f"{PLIP_PREFIX}sidechain_{_kind}",
        f"Number of PLIP {_WHAT[_kind]} that involve an atom of the ncAA side chain (not the alpha carbon, alpha amine, carbonyl or adenylate only), mean over the two active sites",
        "interactions",
        lambda site, kind=_kind: site.side_counts[kind],
    )

_register(
    f"{PLIP_PREFIX}interactions",
    "Total number of PLIP interactions of the ncAA-AMP with the protein (all six types), mean over the two active sites",
    "interactions",
    lambda site: site.total,
)
_register(
    f"{PLIP_PREFIX}sidechain_interactions",
    "Total number of PLIP interactions that involve an atom of the ncAA side chain (the six types with a side-chain version), mean over the two active sites",
    "interactions",
    lambda site: site.side_total,
)
_register(
    f"{PLIP_PREFIX}interacting_residues",
    "Number of protein residues in at least one PLIP interaction with the ncAA-AMP, mean over the two active sites",
    "residues",
    lambda site: len(site.residues),
)
_register(
    f"{PLIP_PREFIX}sidechain_interacting_residues",
    "Number of protein residues in at least one PLIP interaction that involves an atom of the ncAA side chain, mean over the two active sites",
    "residues",
    lambda site: len(site.side_residues),
)
