"""The atlas of the synthetases: the ESMC embeddings (core/esmc_embeddings.py) reduced to a plane, and the neighbours of a synthetase in the embedding space.

Three projections, all on the vectors as they are in the file: ``pca`` (the first two principal components, fast and the same every time), ``tsne`` (t-SNE with the
cosine distance on the first 50 components; it brings out groups but the distances between groups mean little) and ``umap`` (UMAP, same input: it also separates groups
and keeps more of the larger structure than t-SNE). t-SNE and UMAP have a fixed seed, so a page shows the same picture every time. All are scaled to the square -1 .. 1.
The **scaffold view** draws one parent scaffold alone: its synthetases are projected again (``subset`` + ``project``), so the differences between its variants are not drowned by the
differences between the scaffolds, and the picture is centred (``centre``) on the parent's own sequence (the wild-type synthetase; the middle of the group if there is none).
The **centred view** moves every scaffold to the same origin before projecting: the vector of its parent (the mean of the scaffold's wild-type synthetases, or the mean of the whole scaffold when
you ask for that or when it has no wild type) is taken off every synthetase of the scaffold (``centre_on_scaffolds``), so the picture shows how the variants differ from their own parent and the
scaffolds can be compared on the same axes. PCA is then taken around that origin (the parents are at 0, 0); t-SNE and UMAP use the euclidean distance (the cosine distance is undefined for a parent, whose vector is 0).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from core.esmc_embeddings import Embeddings, read_embeddings

METHODS = {"pca": "PCA", "tsne": "t-SNE", "umap": "UMAP"}


def available_methods() -> dict[str, str]:
    """The projections this installation can make (UMAP needs the optional package umap-learn, which the installed app does not have)."""
    import importlib.util

    return {key: text for key, text in METHODS.items() if key != "umap" or importlib.util.find_spec("umap") is not None}
REFERENCES = {"wildtype": "its wild type (the parent)", "mean": "its average"}  # what the centred view takes off every synthetase of a scaffold
REDUCED_COMPONENTS = 50  # t-SNE and UMAP start from the first 50 principal components
SEED = 0
UMAP_NEIGHBOURS = 15
UMAP_MIN_DIST = 0.1

_files: dict[str, tuple[tuple[int, int], Embeddings | None]] = {}
_projections: dict[tuple[str, int, int, str], "Projection"] = {}


@dataclass
class Projection:
    x: np.ndarray
    y: np.ndarray
    note: str  # e.g. the share of the variance the two components hold


def load(path: Path) -> Embeddings | None:
    """The embeddings in the file (None if there is no file), read again only when the file changed."""
    try:
        stat = path.stat()
    except FileNotFoundError:
        _files.pop(str(path), None)
        return None
    stamp = (stat.st_mtime_ns, stat.st_size)
    cached = _files.get(str(path))
    if cached is None or cached[0] != stamp:
        _files[str(path)] = (stamp, read_embeddings(path))
    return _files[str(path)][1]


def _scale(points: np.ndarray) -> np.ndarray:
    span = np.abs(points).max(axis=0)
    span = np.where(span > 0, span, 1.0)
    return points / span


def _pca(matrix: np.ndarray, k: int, centre: bool = True) -> tuple[np.ndarray, np.ndarray]:
    centred = matrix - matrix.mean(axis=0) if centre else matrix  # not centred: the origin of the matrix is the origin of the plane (the centred view)
    U, S, Vt = np.linalg.svd(centred, full_matrices=False)
    k = min(k, len(S))
    scores = U[:, :k] * S[:k]
    total = (S**2).sum()
    return scores, (S[:k] ** 2) / total if total > 0 else np.zeros(k)


def subset(embeddings: Embeddings, ids: list[int]) -> Embeddings:
    """The rows of `ids` (those that are in the file), in the order of the file."""
    wanted = set(ids)
    rows = [i for i, synthetase_id in enumerate(embeddings.ids) if synthetase_id in wanted]
    return Embeddings(
        ids=[embeddings.ids[i] for i in rows], names=[embeddings.names[i] for i in rows], lengths=[embeddings.lengths[i] for i in rows],
        hashes=[embeddings.hashes[i] for i in rows], model=embeddings.model, matrix=embeddings.matrix[rows],
    )


def centre(projection: Projection, rows: list[int]) -> tuple[Projection, str]:
    """The plane moved so that the mean of the points in `rows` is at the origin (the middle of all the points when `rows` is empty), and scaled to the square again;
    also says what it was centred on: "wildtype" or "centroid"."""
    use = rows or list(range(len(projection.x)))
    moved = np.column_stack([projection.x - projection.x[use].mean(), projection.y - projection.y[use].mean()])
    moved = _scale(moved)
    return Projection(moved[:, 0], moved[:, 1], projection.note), ("wildtype" if rows else "centroid")


def centre_on_scaffolds(embeddings: Embeddings, groups: list, wild: list[bool], reference: str = "wildtype") -> tuple[Embeddings, list]:
    """The embeddings with the vector of the scaffold's parent taken off every row of the scaffold. `groups[i]` is the scaffold of row i (None: the row is left as it is), `wild[i]` whether
    it is a wild-type synthetase. `reference` "wildtype": the mean of the scaffold's wild types (the mean of the scaffold if it has none); "mean": the mean of the scaffold.
    Also returns the scaffolds that had no wild type to be centred on (when "wildtype" was asked for)."""
    if reference not in REFERENCES:
        raise ValueError(f"unknown reference {reference!r}; it is one of {', '.join(REFERENCES)}")
    matrix = embeddings.matrix.astype(np.float64)
    centred = matrix.copy()
    without = []
    for group in {g for g in groups if g is not None}:
        rows = [i for i, g in enumerate(groups) if g == group]
        parents = [i for i in rows if wild[i]]
        if reference == "wildtype" and not parents:
            without.append(group)
        use = parents if reference == "wildtype" and parents else rows
        centred[rows] -= matrix[use].mean(axis=0)
    result = Embeddings(ids=embeddings.ids, names=embeddings.names, lengths=embeddings.lengths, hashes=embeddings.hashes, model=embeddings.model, matrix=centred)
    return result, sorted(without)


def project(embeddings: Embeddings, method: str, key: tuple | None = None, *, origin: bool = False) -> Projection:
    """The synthetases of the file on a plane. `key` (file, modification time, size, ...) lets a repeat request take the earlier result. `origin`: the vectors are already centred on
    something (the centred view): the plane is taken around 0 and not around their mean, and t-SNE / UMAP use the euclidean distance."""
    if method not in available_methods():
        raise ValueError(f"unknown or unavailable projection {method!r}; it is one of {', '.join(available_methods())}")
    cache_key = (*key, method) if key else None
    if cache_key and cache_key in _projections:
        return _projections[cache_key]
    n = len(embeddings)
    matrix = embeddings.matrix.astype(np.float64)
    if n < 3:
        raise ValueError("an atlas needs at least 3 embedded synthetases")
    if method == "pca" or n < 8:  # too few points for t-SNE / UMAP
        scores, share = _pca(matrix, 2, centre=not origin)
        if scores.shape[1] < 2:
            scores = np.hstack([scores, np.zeros((n, 2 - scores.shape[1]))])
        note = f"PC1 {share[0] * 100:.0f} %, PC2 {share[1] * 100:.0f} % of the variance" if len(share) > 1 else ""
        if origin:
            note = note.replace("of the variance", "of the spread around the parents")
        points = scores
    elif method == "tsne":
        from sklearn.manifold import TSNE

        reduced, _ = _pca(matrix, REDUCED_COMPONENTS, centre=not origin)
        perplexity = float(min(30, max(2, (n - 1) / 3)))
        points = TSNE(n_components=2, perplexity=perplexity, metric="euclidean" if origin else "cosine", init="pca", random_state=SEED).fit_transform(reduced)
        note = f"t-SNE, perplexity {perplexity:.0f}: neighbours are close, distances between groups mean little"
    else:
        import warnings

        import umap

        reduced, _ = _pca(matrix, REDUCED_COMPONENTS, centre=not origin)
        neighbours_used = min(UMAP_NEIGHBOURS, n - 1)
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message=".*n_jobs.*")  # a seed makes UMAP run on one thread, which is what is wanted
            points = umap.UMAP(n_components=2, n_neighbors=neighbours_used, min_dist=UMAP_MIN_DIST, metric="euclidean" if origin else "cosine", init="pca", random_state=SEED).fit_transform(reduced)
        note = f"UMAP, {neighbours_used} neighbours: groups are kept apart, distances between groups mean little"
    points = _scale(points)
    result = Projection(points[:, 0], points[:, 1], note)
    if cache_key:
        _projections[cache_key] = result
    return result


def neighbours(embeddings: Embeddings, synthetase_id: int, k: int = 10) -> list[tuple[int, float]]:
    """The k synthetases most like `synthetase_id`, the closest first; [] if it is not in the file. The measure is the cosine similarity of the vectors after the mean
    of all synthetases is taken off (the mean-pooled vectors of one protein family share a large common part, so without that every similarity would be about 1)."""
    try:
        row = embeddings.ids.index(synthetase_id)
    except ValueError:
        return []
    centred = embeddings.matrix - embeddings.matrix.mean(axis=0)
    unit = centred / np.where((norms := np.linalg.norm(centred, axis=1, keepdims=True)) > 0, norms, 1.0)
    similarity = unit @ unit[row]
    similarity[row] = -np.inf
    order = np.argsort(-similarity)[:k]
    return [(embeddings.ids[i], float(similarity[i])) for i in order]
