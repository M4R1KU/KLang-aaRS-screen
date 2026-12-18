"""ESMC embeddings of the synthetases: one vector per synthetase, kept in a CSV file in the data folder (``embeddings/``), and what is drawn from it (the atlas page).

The vector of a synthetase is **the mean over its residues of the last layer** of ESMC-6B (``biohub/ESMC-6B``, 2560 numbers; the start and end tokens and the
padding are left out). The file ``embeddings/<model>_mean.csv`` has one row per synthetase::

    synthetase_id, name, n_residues, sequence_sha1, model, d0, d1, ... d2559

``sequence_sha1`` is the hash of the sequence that was embedded, so a later run only does the synthetases that are new or whose sequence changed.
619 synthetases are about 17 MB as text. The model weights (25 GB) are not here: they are downloaded to the user folder (``models/``), see ``scripts/compute_esmc_embeddings.py``.

This module needs neither torch nor the model: ``read_embeddings`` / ``write_embeddings`` / ``missing_rows`` are what the script and the atlas share; ``load_model`` and ``embed`` are
the only parts that import torch and run on the GPU.
"""

from __future__ import annotations

import csv
import hashlib
import os
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from core import paths
from core.models import Synthetase, SynthetaseSequence

MODEL_REPO = "biohub/ESMC-6B"  # the default model
MODELS = (MODEL_REPO, "biohub/ESMC-600M", "biohub/ESMC-300M")  # the published ESMC models the admin task offers and the atlas can show
FIXED_COLUMNS = ("synthetase_id", "name", "n_residues", "sequence_sha1", "model")
MAX_RESIDUES = 2046  # the context window of ESMC is 2048 tokens, two of them are the start and the end


def model_slug(model: str = MODEL_REPO) -> str:
    """The name of a model as part of a file name (biohub/ESMC-6B -> ESMC-6B)."""
    return paths.safe_name(model.rsplit("/", 1)[-1], "model name")


def embeddings_path(model: str = MODEL_REPO) -> Path:
    return paths.embeddings_dir() / f"{model_slug(model)}_mean.csv"


def available_models() -> list[str]:
    """The models that have an embeddings file in the data folder, in the order of MODELS (the default first)."""
    return [m for m in MODELS if embeddings_path(m).is_file()]


def model_dir(model: str = MODEL_REPO) -> Path:
    """Where the weights of the model are (or will be) kept."""
    return paths.models_dir() / model_slug(model)


def sequence_hash(sequence: str) -> str:
    return hashlib.sha1(sequence.encode("ascii")).hexdigest()


# -- what has to be embedded -----------------------------------------------------------------------------------------


@dataclass
class Target:
    synthetase_id: int
    name: str
    sequence: str

    @property
    def sha1(self) -> str:
        return sequence_hash(self.sequence)


def targets(session: Session) -> list[Target]:
    """Every synthetase with a stored sequence (letters only, upper case), by name."""
    rows = session.execute(
        select(Synthetase.id, Synthetase.name, SynthetaseSequence.sequence)
        .join(SynthetaseSequence, SynthetaseSequence.synthetase_id == Synthetase.id)
        .order_by(Synthetase.name, Synthetase.id)
    ).all()
    result = []
    for synthetase_id, name, sequence in rows:
        clean = re.sub(r"[^A-Za-z]", "", sequence or "").upper()
        if clean:
            result.append(Target(synthetase_id, name, clean))
    return result


# -- the file --------------------------------------------------------------------------------------------------------


@dataclass
class Embeddings:
    ids: list[int]
    names: list[str]
    lengths: list[int]
    hashes: list[str]
    model: str
    matrix: np.ndarray  # n x d, float32

    def __len__(self) -> int:
        return len(self.ids)

    @property
    def dimension(self) -> int:
        return self.matrix.shape[1]


def read_embeddings(path: Path) -> Embeddings | None:
    """The file as arrays; None if it is not there. A file that is not one of these raises ValueError."""
    if not path.is_file():
        return None
    ids, names, lengths, hashes, models, vectors = [], [], [], [], set(), []
    with open(path, newline="", encoding="utf-8") as handle:
        reader = csv.reader(handle)
        header = next(reader, None)
        if header is None or tuple(header[: len(FIXED_COLUMNS)]) != FIXED_COLUMNS:
            raise ValueError(f"{path.name} is not an embeddings file (it should start with the columns {', '.join(FIXED_COLUMNS)})")
        width = len(header) - len(FIXED_COLUMNS)
        for number, row in enumerate(reader, start=2):
            if len(row) != len(header):
                raise ValueError(f"{path.name}, line {number}: {len(row)} columns, the header has {len(header)}")
            ids.append(int(row[0]))
            names.append(row[1])
            lengths.append(int(row[2]))
            hashes.append(row[3])
            models.add(row[4])
            vectors.append(np.asarray(row[len(FIXED_COLUMNS):], dtype=np.float32))
    matrix = np.vstack(vectors) if vectors else np.zeros((0, width), dtype=np.float32)
    return Embeddings(ids, names, lengths, hashes, next(iter(models)) if len(models) == 1 else ", ".join(sorted(models)), matrix)


def write_embeddings(path: Path, embeddings: Embeddings) -> None:
    """Writes the whole file (to a temporary file next to it first, so a crash never leaves half a file). The folder has to be one the app may write to."""
    path = paths.confine(path, "embeddings file")
    path.parent.mkdir(parents=True, exist_ok=True)
    width = embeddings.dimension
    handle, temporary = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(handle, "w", newline="", encoding="utf-8") as out:
            writer = csv.writer(out, lineterminator="\n")
            writer.writerow(list(FIXED_COLUMNS) + [f"d{i}" for i in range(width)])
            for i, synthetase_id in enumerate(embeddings.ids):
                writer.writerow([synthetase_id, embeddings.names[i], embeddings.lengths[i], embeddings.hashes[i], embeddings.model]
                                + [f"{value:.6g}" for value in embeddings.matrix[i]])
        os.replace(temporary, path)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def missing_rows(wanted: list[Target], have: Embeddings | None, model: str, recompute: bool = False) -> list[Target]:
    """The synthetases that still need an embedding: not in the file, another sequence than the one embedded, or all of them with `recompute`."""
    if recompute or have is None or have.model != model:
        return list(wanted)
    done = dict(zip(have.ids, have.hashes))
    return [t for t in wanted if done.get(t.synthetase_id) != t.sha1]


def merge(have: Embeddings | None, new: list[tuple[Target, np.ndarray]], wanted: list[Target], model: str) -> Embeddings:
    """The file after a run: the new vectors, the old ones that are still current, nothing for synthetases that are gone or whose sequence changed."""
    fresh = {t.synthetase_id: (t, vector) for t, vector in new}
    old = {}
    if have is not None and have.model == model:
        old = {have.ids[i]: i for i in range(len(have))}
    ids, names, lengths, hashes, rows = [], [], [], [], []
    for t in wanted:
        if t.synthetase_id in fresh:
            vector = fresh[t.synthetase_id][1]
        elif t.synthetase_id in old and have.hashes[old[t.synthetase_id]] == t.sha1:
            vector = have.matrix[old[t.synthetase_id]]
        else:
            continue
        ids.append(t.synthetase_id)
        names.append(t.name)
        lengths.append(len(t.sequence))
        hashes.append(t.sha1)
        rows.append(np.asarray(vector, dtype=np.float32))
    width = rows[0].shape[0] if rows else 0
    return Embeddings(ids, names, lengths, hashes, model, np.vstack(rows) if rows else np.zeros((0, width), dtype=np.float32))


# -- the model (the only part that needs torch and a GPU) --------------------------------------------------------------


def model_is_downloaded(model: str = MODEL_REPO) -> bool:
    folder = model_dir(model)
    return (folder / "config.json").is_file() and any(folder.glob("*.safetensors"))


def download_model(model: str = MODEL_REPO, token: str | None = None, log=print) -> Path:
    """Downloads the weights (the json and safetensors files of the repository) into the user folder, unless they are there already."""
    folder = paths.confine(model_dir(model), "model folder")
    if model_is_downloaded(model):
        return folder
    from huggingface_hub import snapshot_download

    folder.mkdir(parents=True, exist_ok=True)
    log(f"downloading {model} to {folder}" + (" (about 25 GB)" if model == MODEL_REPO else "") + "; an interrupted download continues where it stopped")
    snapshot_download(repo_id=model, local_dir=str(folder), allow_patterns=["*.json", "*.safetensors"], token=token)
    return folder


def load_model(model: str = MODEL_REPO, device: str | None = None, dtype: str = "bfloat16", token: str | None = None, log=print):
    """The model (in the given precision, on `device`) and its tokenizer; downloads the weights first if they are not there."""
    import torch
    from esm.models.esmc import EsmcModel, EsmcTokenizer

    folder = download_model(model, token=token, log=log)
    device = device or ("cuda" if torch.cuda.is_available() else "cpu")
    torch_dtype = getattr(torch, dtype)
    log(f"loading {model} ({dtype}) on {device}")
    network = EsmcModel.from_pretrained(str(folder), device=device, dtype=torch_dtype, attn_implementation="sdpa", local_files_only=True).eval()
    tokenizer = EsmcTokenizer.from_pretrained(str(folder)) if (folder / "tokenizer_config.json").is_file() else EsmcTokenizer()
    return network, tokenizer


def embed(network, tokenizer, batch: list[Target]) -> list[np.ndarray]:
    """The mean over the residues of the last layer, one float32 vector per synthetase of the batch (start / end tokens and padding are not counted)."""
    import torch

    encoded = tokenizer([t.sequence for t in batch], return_tensors="pt", padding=True, add_special_tokens=True)
    device = network.device
    input_ids = encoded["input_ids"].to(device)
    attention = encoded["attention_mask"].to(device).bool()
    special = torch.zeros_like(attention)
    for token_id in tokenizer.all_special_ids:
        special |= input_ids == token_id
    residues = (attention & ~special).unsqueeze(-1)
    with torch.inference_mode():
        hidden = network(input_ids=input_ids, attention_mask=attention).last_hidden_state.float()
    pooled = (hidden * residues).sum(dim=1) / residues.sum(dim=1).clamp(min=1)
    return [row.cpu().numpy().astype(np.float32) for row in pooled]
