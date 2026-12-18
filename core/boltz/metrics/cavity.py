"""The empty, enclosed space around the side chain of a ligand: does the pocket fit it tightly or does it rattle?

A grid (a lattice at multiples of the spacing, so the same structure always gives the same number) covers the space within
``REGION_A`` of the side-chain atoms. A grid point counts when

1. **it is empty**: a probe of ``PROBE_A`` centred there overlaps no atom (protein, tRNA, Mg2+, the ligand itself), i.e. the distance to every atom is
   at least its radius plus the probe, and
2. **it is enclosed**: at least ``MIN_BLOCKED_RAYS`` of ``N_RAYS`` rays from it (the 6 axes and the 8 cube diagonals) hit an atom
   within ``RAY_LENGTH_A``. Rays are sampled every 1 A and hit an atom that is within ``RAY_RADIUS_A`` of a sample.

The volume is the number of such points times the volume of a grid cell. Without the second condition the solvent outside the pocket would count.
"""

from __future__ import annotations

import numpy as np

from core.boltz.metrics.sites import Environment
from core.boltz.metrics.surface import PROBE_A

SPACING_A = 0.75
REGION_A = 5.0
N_RAYS = 14
MIN_BLOCKED_RAYS = 10
RAY_LENGTH_A = 10.0
RAY_STEP_A = 1.0
RAY_RADIUS_A = 1.6  # one radius for every atom: close to carbon, nitrogen and oxygen

_DIRECTIONS = np.array(
    [[1, 0, 0], [-1, 0, 0], [0, 1, 0], [0, -1, 0], [0, 0, 1], [0, 0, -1]]
    + [[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)],
    dtype=float,
)
_DIRECTIONS /= np.linalg.norm(_DIRECTIONS, axis=1, keepdims=True)


def grid_around(centres: np.ndarray, region: float = REGION_A, spacing: float = SPACING_A) -> np.ndarray:
    """The points of the lattice (multiples of `spacing`) within `region` of any of the centres."""
    from scipy.spatial import cKDTree

    low, high = centres.min(axis=0) - region, centres.max(axis=0) + region
    axes = [np.arange(np.ceil(l / spacing) * spacing, h, spacing) for l, h in zip(low, high)]
    grid = np.stack(np.meshgrid(*axes, indexing="ij"), axis=-1).reshape(-1, 3)
    distance, _ = cKDTree(centres).query(grid, distance_upper_bound=region)
    return grid[np.isfinite(distance)]


def free_volume(
    side_chain: np.ndarray, ligand: np.ndarray, ligand_radii: np.ndarray, environment: Environment
) -> tuple[float, int]:
    """(the volume in A^3 of the empty, enclosed space around the side chain, the number of grid points in it)."""
    from scipy.spatial import cKDTree

    points = grid_around(side_chain)
    ligand_gaps = np.linalg.norm(points[:, None, :] - ligand[None, :, :], axis=2)
    empty = ~environment.blocked(points, PROBE_A) & ~(ligand_gaps < ligand_radii + PROBE_A).any(axis=1)
    points = points[empty]
    if len(points) == 0:
        return 0.0, 0
    steps = np.arange(RAY_STEP_A, RAY_LENGTH_A + 1e-9, RAY_STEP_A)
    samples = points[:, None, None, :] + _DIRECTIONS[None, :, None, :] * steps[None, None, :, None]  # points x rays x steps x 3
    flat = samples.reshape(-1, 3)
    hit = environment.tree.query_ball_point(flat, r=RAY_RADIUS_A, return_length=True) > 0
    hit |= np.isfinite(cKDTree(ligand).query(flat, distance_upper_bound=RAY_RADIUS_A)[0])
    blocked_rays = hit.reshape(len(points), N_RAYS, len(steps)).any(axis=2).sum(axis=1)
    count = int((blocked_rays >= MIN_BLOCKED_RAYS).sum())
    return count * SPACING_A ** 3, count
