"""Small geometry helpers shared by metrics."""

from __future__ import annotations

import numpy as np


def kabsch_rmsd(p: np.ndarray, q: np.ndarray) -> float:
    """RMSD of two point sets (n x 3) after the best rigid superposition."""
    p = p - p.mean(axis=0)
    q = q - q.mean(axis=0)
    u, singular_values, vt = np.linalg.svd(p.T @ q)
    reflection = np.sign(np.linalg.det(u @ vt))
    s0, s1, s2 = singular_values
    mean_square = ((p ** 2).sum() + (q ** 2).sum() - 2 * (s0 + s1 + reflection * s2)) / len(p)
    return float(np.sqrt(max(mean_square, 0.0)))


def kabsch_transform(moving: np.ndarray, fixed: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """The rotation (3 x 3, a proper one) and translation that put the points `moving` (n x 3) onto `fixed` with the least RMSD:
    ``moving @ rotation.T + translation`` is the superposed set."""
    moving_center, fixed_center = moving.mean(axis=0), fixed.mean(axis=0)
    u, _, vt = np.linalg.svd((moving - moving_center).T @ (fixed - fixed_center))
    sign = np.sign(np.linalg.det(vt.T @ u.T))  # -1 would be a reflection: flip the weakest axis instead
    rotation = vt.T @ np.diag([1.0, 1.0, sign if sign != 0 else 1.0]) @ u.T
    return rotation, fixed_center - rotation @ moving_center
