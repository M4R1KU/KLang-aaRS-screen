"""Polar fit of the ncAA side chain: do its hydrogen-bonding atoms find a partner in the pocket? Two metrics (mean over the two active sites).

The structures have no hydrogens, so everything is a distance proxy. A **polar atom** of the side chain is an N or O atom that RDKit's base
feature definitions call a hydrogen-bond donor or acceptor (``polar_atoms_of`` in ``ligand.py``; an azide, a nitro group and the
halogens are not). A **partner** is a nitrogen or oxygen atom of the protein within ``MAX_DISTANCE_A`` (the tRNA and the ions are not counted).

A side chain without a polar atom (Phe, the halophenylalanines, Sac, ...) has 0 for both metrics: that is a value, not a failure, and the
``n_polar`` of the detail says why.
"""

from __future__ import annotations

import numpy as np

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.ligand import ligand_smiles, polar_atoms_of
from core.boltz.metrics.metrics.sidechain_burial import burial_by_site
from core.boltz.metrics.registry import structure_metric
from core.boltz.metrics.sites import Site, Sites, site_result, structure_sites

MAX_DISTANCE_A = 3.5  # an N / O pair this close counts as a hydrogen-bond partner
BURIED_BELOW = 0.2  # a polar atom is buried when its accessible surface in the pocket is at most this fraction of its isolated surface
_PARAMETERS = {
    "max_distance_a": MAX_DISTANCE_A,
    "polar_atoms": "side-chain N, O atoms that RDKit BaseFeatures calls a donor or acceptor",
    "partners": "protein N, O heavy atoms",
    "sites": "mean of the two active sites",
}


@structure_metric(
    "sidechain_polar_contacts",
    description=(
        "Number of pairs of a hydrogen-bonding (donor or acceptor) N/O atom of the ncAA side chain and a protein N/O atom within 3.5 A, "
        "mean over the two active sites (no hydrogens in the structure, so a distance proxy); 0 if the side chain has no such atom"
    ),
    unit="atom pairs",
    parameters=_PARAMETERS,
    forms=("amp",),
)
def sidechain_polar_contacts(ctx: StructureContext):
    sites = structure_sites(ctx)
    counts = [int(sum(_partner_counts(sites, site))) for site in sites.sites]
    return site_result(counts, n_polar=len(_polar_side_chain_atoms(sites.sites[0])))


@structure_metric(
    "sidechain_unsatisfied_polar",
    description=(
        "Number of hydrogen-bonding (donor or acceptor) N/O atoms of the ncAA side chain that are buried (at most 20 % of their isolated "
        "accessible surface is left in the pocket) and have no protein N/O atom within 3.5 A, mean over the two active sites; "
        "0 if the side chain has no such atom"
    ),
    unit="atoms",
    parameters={**_PARAMETERS, "buried_below": BURIED_BELOW},
    forms=("amp",),
)
def sidechain_unsatisfied_polar(ctx: StructureContext):
    sites = structure_sites(ctx)
    burials = burial_by_site(ctx)
    counts = [_unsatisfied(sites, site, burial) for site, burial in zip(sites.sites, burials)]
    return site_result(counts, n_polar=len(_polar_side_chain_atoms(sites.sites[0])))


def _polar_side_chain_atoms(site: Site) -> list[int]:
    """The indices of the polar atoms among the side-chain atoms of a site's ligand (looked up with this chain's own SMILES)."""
    polar = set(polar_atoms_of(site.smiles))
    return [i for i in site.moieties.side_chain if i in polar]


def _partner_counts(sites: Sites, site: Site) -> list[int]:
    """For each polar side-chain atom: the number of protein N/O atoms within the distance."""
    atoms = _polar_side_chain_atoms(site)
    if not atoms:
        return []
    return sites.protein.polar_tree.query_ball_point(site.coordinates[atoms], r=MAX_DISTANCE_A, return_length=True).tolist()


def _unsatisfied(sites: Sites, site: Site, burial) -> int:
    atoms = _polar_side_chain_atoms(site)
    if not atoms:
        return 0
    partners = np.array(_partner_counts(sites, site))
    row = [burial.side_chain.index(i) for i in atoms]  # the per-atom areas are in the order of the side chain
    buried = burial.pocket_atoms[row] <= BURIED_BELOW * burial.isolated_atoms[row]
    return int((buried & (partners == 0)).sum())
