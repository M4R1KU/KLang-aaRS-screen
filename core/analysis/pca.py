"""The statistics of the analysis page, on plain numpy arrays: PCA and rank correlations.

A PCA is unsupervised: it finds the directions in which the features vary together and says nothing about the activity. How much the
activity goes with those directions is measured by the rank correlation of each component (and of each feature) with it.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy import stats


@dataclass
class Pca:
    scores: np.ndarray  # n x k: the pairs on the components
    loadings: np.ndarray  # p x k: the weight of each (standardised) feature in each component (unit length)
    explained: np.ndarray  # k: share of the total variance of each component
    mean: np.ndarray
    std: np.ndarray

    @property
    def k(self) -> int:
        return self.scores.shape[1]


def standardise(X: np.ndarray, mean: np.ndarray | None = None, std: np.ndarray | None = None):
    """Z-scores of the columns (a column without spread is only centred); returns (Z, mean, std)."""
    mean = X.mean(axis=0) if mean is None else mean
    std = X.std(axis=0) if std is None else std
    std = np.where(std > 0, std, 1.0)
    return (X - mean) / std, mean, std


def fit_pca(X: np.ndarray) -> Pca:
    """PCA of the standardised columns (so every feature counts the same whatever its unit), by singular value decomposition."""
    Z, mean, std = standardise(X)
    U, S, Vt = np.linalg.svd(Z, full_matrices=False)
    keep = S > 1e-9
    variance = S[keep] ** 2
    signs = np.sign(Vt[keep][np.arange(keep.sum()), np.abs(Vt[keep]).argmax(axis=1)])  # make the largest loading of a component positive
    signs[signs == 0] = 1
    loadings = (Vt[keep] * signs[:, None]).T
    return Pca(scores=Z @ loadings, loadings=loadings, explained=variance / variance.sum(), mean=mean, std=std)


@dataclass
class Correlation:
    rho: float | None
    p: float | None
    n: int


def spearman(x: np.ndarray, y: np.ndarray) -> Correlation:
    """Spearman rank correlation and its two-sided p value (None without spread or with fewer than 3 points)."""
    ok = np.isfinite(x) & np.isfinite(y)
    if ok.sum() < 3 or np.ptp(x[ok]) == 0 or np.ptp(y[ok]) == 0:
        return Correlation(None, None, int(ok.sum()))
    result = stats.spearmanr(x[ok], y[ok])
    return Correlation(float(result.statistic), float(result.pvalue), int(ok.sum()))


def correlate_columns(M: np.ndarray, y: np.ndarray) -> list[Correlation]:
    return [spearman(M[:, j], y) for j in range(M.shape[1])]
