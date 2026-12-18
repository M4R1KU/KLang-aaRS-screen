"""How much of the ncAA side chain the pocket buries, and how much empty room is left around it: four metrics (mean over the two active sites).

**Buried area**: the solvent-accessible surface (Shrake-Rupley, probe 1.4 A, 200 points, Bondi radii; ``core/boltz/metrics/surface.py``)
of each side-chain atom is calculated twice, with only the rest of the aminoacyl-AMP around it (isolated) and with the protein, the tRNA
and the Mg2+ ions around it too (in the pocket). What the pocket hides is the difference. It is summed over the polar side-chain atoms
(N, O) and the apolar ones (everything else), and as a fraction of the isolated area.

**Free volume**: the empty, enclosed space around the side chain (``core/boltz/metrics/cavity.py``).
"""

from __future__ import annotations

import numpy as np

from core.boltz.metrics.cavity import (
    MIN_BLOCKED_RAYS, N_RAYS, RAY_LENGTH_A, RAY_RADIUS_A, REGION_A, SPACING_A, free_volume,
)
from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.registry import structure_metric
from core.boltz.metrics.sites import Site, Sites, site_result, structure_sites
from core.boltz.metrics.surface import MAX_RADIUS_A, N_POINTS, PROBE_A, radii_of, sasa

POLAR_ELEMENTS = ("N", "O")
_BURIAL_PARAMETERS = {
    "probe_a": PROBE_A, "n_points": N_POINTS, "radii": "Bondi, heavy atoms only (as Biopython)",
    "environment": "protein, tRNA, Mg2+", "polar_elements": list(POLAR_ELEMENTS), "sites": "mean of the two active sites",
}


@structure_metric(
    "sidechain_buried_area_apolar",
    description=(
        "Solvent-accessible surface of the apolar (C, S, halogen) atoms of the ncAA side chain that the pocket hides: the area of the "
        "isolated aminoacyl-AMP minus the area in the pocket (protein, tRNA, Mg2+ around it); mean over the two active sites"
    ),
    unit="A^2",
    parameters=_BURIAL_PARAMETERS,
    forms=("amp",),
)
def sidechain_buried_area_apolar(ctx: StructureContext):
    return site_result([burial.apolar for burial in burial_by_site(ctx)])


@structure_metric(
    "sidechain_buried_area_polar",
    description=(
        "Solvent-accessible surface of the polar (N, O) atoms of the ncAA side chain that the pocket hides: the area of the "
        "isolated aminoacyl-AMP minus the area in the pocket (protein, tRNA, Mg2+ around it); mean over the two active sites"
    ),
    unit="A^2",
    parameters=_BURIAL_PARAMETERS,
    forms=("amp",),
)
def sidechain_buried_area_polar(ctx: StructureContext):
    return site_result([burial.polar for burial in burial_by_site(ctx)])


@structure_metric(
    "sidechain_buried_fraction",
    description=(
        "Fraction of the solvent-accessible surface of the ncAA side chain (in the isolated aminoacyl-AMP) that the pocket hides "
        "(0 if nothing of it is accessible); mean over the two active sites; the isolated area of each site is in the detail"
    ),
    unit="fraction",
    parameters=_BURIAL_PARAMETERS,
    forms=("amp",),
)
def sidechain_buried_fraction(ctx: StructureContext):
    burials = burial_by_site(ctx)
    return site_result([burial.fraction for burial in burials], isolated=[round(burial.isolated, 1) for burial in burials])


@structure_metric(
    "sidechain_free_volume",
    description=(
        "Volume of the empty, enclosed space around the ncAA side chain: grid points within 5 A of a side-chain atom where a 1.4 A probe "
        "overlaps no atom and at least 10 of 14 rays hit an atom within 10 A; mean over the two active sites. Small = a tight pocket"
    ),
    unit="A^3",
    parameters={
        "spacing_a": SPACING_A, "region_a": REGION_A, "probe_a": PROBE_A, "rays": N_RAYS, "min_blocked_rays": MIN_BLOCKED_RAYS,
        "ray_length_a": RAY_LENGTH_A, "ray_radius_a": RAY_RADIUS_A, "sites": "mean of the two active sites",
    },
    forms=("amp",),
)
def sidechain_free_volume(ctx: StructureContext):
    sites = structure_sites(ctx)
    volumes = []
    for site in sites.sites:
        coordinates = site.coordinates
        volume, _ = free_volume(site.part_coordinates("side_chain"), coordinates, radii_of(site.elements), sites.environment)
        volumes.append(volume)
    return site_result(volumes)


# ---------------------------------------------------------------------------
# the buried area of a site (shared by the three burial metrics)
# ---------------------------------------------------------------------------


class Burial:
    """What the pocket hides of the side chain of one site (areas in A^2). The per-atom areas are in the order of `side_chain`."""

    def __init__(self, side_chain: list[int], isolated: np.ndarray, in_pocket: np.ndarray, polar: np.ndarray):
        self.side_chain = side_chain  # the ligand atom indices of the side chain
        self.isolated_atoms, self.pocket_atoms = isolated, in_pocket
        buried = np.maximum(isolated - in_pocket, 0.0)
        self.apolar, self.polar = float(buried[~polar].sum()), float(buried[polar].sum())
        self.isolated = float(isolated.sum())

    @property
    def fraction(self) -> float:
        return (self.apolar + self.polar) / self.isolated if self.isolated > 0 else 0.0


def burial_by_site(ctx: StructureContext) -> list[Burial]:
    """For each active site: the burial of its side chain (calculated once per structure and shared by the metrics that need it)."""
    return ctx.cached("sidechain_burial", lambda: [_burial(structure_sites(ctx), site) for site in structure_sites(ctx).sites])


def _burial(sites: Sites, site: Site) -> Burial:
    ligand_radii = radii_of(site.elements)
    side_chain = list(site.moieties.side_chain)
    isolated = sasa(site.coordinates, ligand_radii, side_chain)
    # the atoms of the environment that can hide a point of a side-chain atom's surface
    near = sites.environment.near(site.coordinates[side_chain], 2 * MAX_RADIUS_A + 2 * PROBE_A)
    coordinates = np.vstack([site.coordinates, sites.environment.coordinates[near]])
    radii = np.concatenate([ligand_radii, sites.environment.radii[near]])
    in_pocket = sasa(coordinates, radii, side_chain)
    polar = np.array([site.elements[i] in POLAR_ELEMENTS for i in side_chain])
    return Burial(side_chain, isolated, in_pocket, polar)
