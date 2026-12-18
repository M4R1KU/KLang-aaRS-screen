"""Solvent-accessible surface area (Shrake-Rupley) of a few atoms among many, and the van der Waals radii it uses.

The structures have no hydrogens, so the radii are those of the heavy atoms (Bondi; the same table as Biopython's
``Bio.PDB.SASA``, and the same points on the sphere, so the numbers agree with ``ShrakeRupley`` for the same atoms). Only the atoms
that are asked for get a surface: the others just occlude. That is what a ligand in a pocket needs, and it is much cheaper than
the surface of the whole complex.
"""

from __future__ import annotations

import math
from functools import lru_cache

import numpy as np

PROBE_A = 1.4  # radius of a water molecule
N_POINTS = 200  # points on the sphere of each atom
DEFAULT_RADIUS_A = 1.7  # for an element that is not in the table
RADII_A = {
    "H": 1.2, "C": 1.7, "N": 1.55, "O": 1.52, "F": 1.47, "P": 1.8, "S": 1.8, "CL": 1.75, "BR": 1.85, "I": 1.98, "MG": 1.73,
}
MAX_RADIUS_A = max(RADII_A.values())


def radii_of(elements) -> np.ndarray:
    """The van der Waals radius of each element symbol (upper case), as an array."""
    return np.array([RADII_A.get(str(element).upper(), DEFAULT_RADIUS_A) for element in elements], dtype=float)


@lru_cache(maxsize=8)
def sphere_points(n_points: int = N_POINTS) -> np.ndarray:
    """`n_points` points spread evenly on the unit sphere (golden spiral, as Biopython's ShrakeRupley)."""
    longitude_step = math.pi * (3 - 5 ** 0.5)
    z = 1 - (1.0 / n_points) - (2.0 / n_points) * np.arange(n_points)
    radius = np.sqrt(1 - z * z)
    longitude = longitude_step * np.arange(n_points)
    return np.column_stack([np.cos(longitude) * radius, np.sin(longitude) * radius, z])


def sasa(coordinates: np.ndarray, radii: np.ndarray, subject, *, probe: float = PROBE_A, n_points: int = N_POINTS) -> np.ndarray:
    """The solvent-accessible surface area (A^2) of the atoms `subject` (their indices) among the atoms given.

    Every atom of `coordinates` (n x 3, with `radii`, n) can hide a point of the surface of a subject atom; an atom does not hide itself.
    Returns one area per subject atom, in the order of `subject`."""
    subject = np.asarray(subject, dtype=int)
    unit = sphere_points(n_points)
    areas = np.zeros(len(subject))
    for k, i in enumerate(subject):
        reach = radii[i] + radii + 2 * probe  # an atom closer than this can hide a point of atom i's surface
        distance = np.linalg.norm(coordinates - coordinates[i], axis=1)
        neighbours = np.flatnonzero((distance < reach) & (np.arange(len(coordinates)) != i))
        points = coordinates[i] + (radii[i] + probe) * unit
        if len(neighbours):
            gaps = np.linalg.norm(points[:, None, :] - coordinates[neighbours][None, :, :], axis=2)
            exposed = (gaps >= radii[neighbours] + probe).all(axis=1)
        else:
            exposed = np.ones(n_points, dtype=bool)
        areas[k] = 4 * math.pi * (radii[i] + probe) ** 2 * exposed.sum() / n_points
    return areas
