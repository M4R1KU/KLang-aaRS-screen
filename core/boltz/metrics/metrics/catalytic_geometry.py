"""Catalytic geometry of the ncAA-AMP: is it placed for the transfer of the aminoacyl group to the tRNA? Three metrics.

In the second step of aminoacylation the 3'-hydroxyl of the terminal adenosine of the tRNA (A76) attacks the carbonyl carbon of the
aminoacyl-AMP (the acyl carbon) and the AMP leaves. The structures hold the aminoacyl-AMP, the tRNA and the Mg2+ ions, so how far the
hydroxyl oxygen is from the acyl carbon, from which side it comes, and whether a Mg2+ holds the phosphate, can be read from them.

* ``acyl_a76_oxygen_distance``: the acyl carbon to the nearer of O2' and O3' of the last residue of a tRNA chain (the nearest over the tRNA chains).
* ``acyl_attack_angle``: the angle at the acyl carbon between that oxygen and the carbonyl oxygen (the Burgi-Dunitz angle; about 107 degrees is the textbook value).
* ``mg_bound_sites``: how many of the two sites have a Mg2+ within ``MG_MAX_DISTANCE_A`` of the phosphorus of the aminoacyl-AMP.

The Mg2+ ions are not tied to a site by their chain index (one can sit at the other site, or nowhere near either), so each site looks at
the nearest ion of all. A distance with such failure modes (3 A or 40 A) is a count of sites, not a mean.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from core.boltz.metrics.contexts import StructureContext
from core.boltz.metrics.registry import structure_metric
from core.boltz.metrics.sites import Site, Sites, site_result, structure_sites

MG_MAX_DISTANCE_A = 5.0
_PARAMETERS = {
    "tRNA atoms": "O2' and O3' of the last residue of each tRNA chain",
    "acyl carbon": "the carbonyl carbon of the aminoacyl group of the ncAA-AMP",
}


@dataclass(frozen=True)
class TrnaGeometry:
    """The attack geometry of one site."""

    distance: float  # acyl carbon to the nearer hydroxyl oxygen, A
    angle: float  # hydroxyl oxygen - acyl carbon - carbonyl oxygen, degrees
    oxygen: str  # "O2'" or "O3'": the one that is nearer


@structure_metric(
    "acyl_a76_oxygen_distance",
    description=(
        "Distance from the acyl (carbonyl) carbon of the ncAA-AMP to the nearer of O2' and O3' of the last tRNA residue (A76), nearest over the tRNA chains, "
        "mean over the two active sites; the atom that is nearer is in the detail"
    ),
    unit="A",
    parameters={**_PARAMETERS, "sites": "mean of the two active sites"},
    forms=("amp",),
)
def acyl_a76_oxygen_distance(ctx: StructureContext):
    geometries = _trna_geometry(ctx)
    return site_result([g.distance for g in geometries], oxygen=[g.oxygen for g in geometries])


@structure_metric(
    "acyl_attack_angle",
    description=(
        "Angle at the acyl carbon of the ncAA-AMP between the nearer of O2' / O3' of the last tRNA residue and the carbonyl oxygen "
        "(the Burgi-Dunitz angle of the attack, about 107 degrees in the textbook), mean over the two active sites"
    ),
    unit="degrees",
    parameters={**_PARAMETERS, "sites": "mean of the two active sites"},
    forms=("amp",),
)
def acyl_attack_angle(ctx: StructureContext):
    return site_result([g.angle for g in _trna_geometry(ctx)])


@structure_metric(
    "mg_bound_sites",
    description=(
        "Number of the two active sites (0 to 2, a count, not a mean) that have a Mg2+ within 5 A of the phosphorus of the ncAA-AMP, whichever Mg2+ chain "
        "it is; the distance of the nearest ion for each site is in the detail"
    ),
    unit="sites",
    parameters={"max_distance_a": MG_MAX_DISTANCE_A, "ion": "the nearest Mg2+ of the structure to the phosphorus of the site's ligand"},
    forms=("amp",),
)
def mg_bound_sites(ctx: StructureContext):
    distances = _magnesium_distances(ctx)
    bound = [int(d is not None and d <= MG_MAX_DISTANCE_A) for d in distances]
    return float(sum(bound)), {"sites": bound, "closest": [None if d is None else round(d, 1) for d in distances]}


# ---------------------------------------------------------------------------
# the geometry of each site (shared by the metrics that need it)
# ---------------------------------------------------------------------------


def _trna_geometry(ctx: StructureContext) -> list[TrnaGeometry]:
    return ctx.cached("catalytic_trna_geometry", lambda: [_site_trna_geometry(structure_sites(ctx), site) for site in structure_sites(ctx).sites])


def _site_trna_geometry(sites: Sites, site: Site) -> TrnaGeometry:
    acyl = site.coordinates[site.moieties.acyl_carbon]
    carbonyl = site.coordinates[site.moieties.carbonyl_oxygen]
    oxygen_name, oxygen = _nearest_hydroxyl_oxygen(sites, acyl)
    return TrnaGeometry(float(np.linalg.norm(oxygen - acyl)), angle_degrees(oxygen, acyl, carbonyl), oxygen_name)


def _magnesium_distances(ctx: StructureContext) -> list[float | None]:
    """For each site: the distance of the nearest Mg2+ of the structure to the phosphorus of its ligand (None if the structure has no Mg2+)."""
    def calculate():
        sites = structure_sites(ctx)
        return [_nearest_magnesium(sites, site.coordinates[site.moieties.phosphorus]) for site in sites.sites]

    return ctx.cached("catalytic_magnesium", calculate)


def _nearest_hydroxyl_oxygen(sites: Sites, point: np.ndarray) -> tuple[str, np.ndarray]:
    """("O2'" or "O3'", its coordinates) of the hydroxyl oxygen of a tRNA end that is nearest to the point."""
    candidates = [(name, xyz) for end in sites.trna_ends for name, xyz in (("O2'", end.o2), ("O3'", end.o3)) if xyz is not None]
    if not candidates:
        raise ValueError("the structure has no O2' or O3' on the last residue of a tRNA chain")
    return min(candidates, key=lambda candidate: float(np.linalg.norm(candidate[1] - point)))


def _nearest_magnesium(sites: Sites, point: np.ndarray) -> float | None:
    if len(sites.magnesium) == 0:
        return None
    return float(np.linalg.norm(sites.magnesium - point, axis=1).min())


def angle_degrees(first: np.ndarray, vertex: np.ndarray, second: np.ndarray) -> float:
    """The angle at `vertex` between the directions to `first` and `second`, in degrees (0 to 180)."""
    a, b = first - vertex, second - vertex
    cosine = float(a @ b / (np.linalg.norm(a) * np.linalg.norm(b)))
    return float(np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0))))
