"""sidechain_pose_rmsd: how well the seeds of a pair agree on where the ncAA side chain sits in the pocket (a pair-level metric).

For every two predictions (seeds) of a pair and for each of the two active sites: the structures are superposed on the confident C-alpha
atoms of **the protein chain of that site** (not of the whole dimer, so a different arrangement of the two protomers does not count as a
move of the ligand), and the RMSD of the heavy atoms of the side chain is taken. It is **symmetry-aware**: the side chain of the second
structure may be renamed by any symmetry of the molecule (a flipped phenyl ring, the methyls of a tert-butyl group), and the best
naming is used (``side_chain_symmetries`` in ``ligand.py``). Each comparison is one value; the pair statistics (mean, SD, min, max)
are over all of them.

The same idea as ``seed_ca_rmsd``, for the part of the structure that decides whether the pocket accepts the ncAA: a pocket that holds
the side chain in one place in every seed is a different pocket from one that gives a different answer each time.
"""

from __future__ import annotations

from dataclasses import dataclass
from itertools import combinations

import numpy as np

from core.boltz.metrics.contexts import PairContext, StructureContext
from core.boltz.metrics.geometry import kabsch_transform
from core.boltz.metrics.ligand import side_chain_symmetries
from core.boltz.metrics.registry import pair_metric
from core.boltz.metrics.sites import structure_sites

MIN_PLDDT = 50.0
MIN_RESIDUES = 3


@dataclass(frozen=True, eq=False)
class SitePose:
    """What is compared between two structures for one active site."""

    ca: np.ndarray  # C-alpha coordinates of the site's protein chain (n x 3)
    plddt: np.ndarray  # n
    side_chain: np.ndarray  # coordinates of the side-chain atoms (m x 3), in the order of moieties.side_chain
    symmetries: tuple[tuple[int, ...], ...]  # permutations of the m positions


@pair_metric(
    "sidechain_pose_rmsd",
    description=(
        "Heavy-atom RMSD of the ncAA side chain between the predictions (seeds) of a pair, one value for every two of them and each of the two "
        "active sites: after superposing on the confident C-alpha atoms of the site's own protein chain, and taking the best renaming of "
        "symmetric atoms (a flipped ring does not count). How well the seeds agree on where the side chain sits"
    ),
    unit="A",
    parameters={"min_plddt": MIN_PLDDT, "min_residues": MIN_RESIDUES, "alignment": "C-alpha of the site's protein chain", "symmetry": "best of the automorphisms of the side chain"},
    forms=("amp",),
)
def sidechain_pose_rmsd(ctx: PairContext):
    poses = [_poses(ctx.context(structure)) for structure in ctx.structures]
    values = (
        _site_rmsd(first_site, second_site)
        for first, second in combinations(poses, 2)
        for first_site, second_site in zip(first, second)
    )
    return [value for value in values if value is not None]


def _poses(ctx: StructureContext) -> list[SitePose]:
    return ctx.cached("sidechain_pose", lambda: [_pose(ctx, site) for site in structure_sites(ctx).sites])


def _pose(ctx: StructureContext, site) -> SitePose:
    ca, plddt = ctx.ca_data(site.protein_chain)
    return SitePose(ca, plddt, site.part_coordinates("side_chain"), side_chain_symmetries(site.smiles))


def _site_rmsd(first: SitePose, second: SitePose) -> float | None:
    """The side-chain RMSD of one site in two structures, or None if they cannot be compared (not the same protein or ligand, too few confident residues)."""
    if len(first.ca) != len(second.ca) or first.symmetries != second.symmetries or len(first.side_chain) != len(second.side_chain):
        return None
    confident = (first.plddt >= MIN_PLDDT) & (second.plddt >= MIN_PLDDT)
    if confident.sum() < MIN_RESIDUES:
        return None
    rotation, translation = kabsch_transform(second.ca[confident], first.ca[confident])
    moved = second.side_chain @ rotation.T + translation
    return side_chain_rmsd(first.side_chain, moved, first.symmetries)


def side_chain_rmsd(reference: np.ndarray, moved: np.ndarray, symmetries) -> float:
    """The RMSD of two sets of side-chain atoms (in the same frame) with the best renaming of `moved` among the symmetries."""
    permutations = np.array(symmetries, dtype=int)  # k x m
    squared = ((reference[None, :, :] - moved[permutations]) ** 2).sum(axis=2).mean(axis=1)
    return float(np.sqrt(squared.min()))
