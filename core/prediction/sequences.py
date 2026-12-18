"""Validation and normalisation of the sequences that go into a Boltz input."""

from __future__ import annotations

import re

from core.prediction.errors import BoltzError

AMINO_ACIDS = set("ACDEFGHIKLMNPQRSTVWYX")
RNA_BASES = set("ACGU")


def clean_protein(raw: str) -> str:
    sequence = re.sub(r"\s+", "", raw).upper().rstrip("*")
    bad = sorted(set(sequence) - AMINO_ACIDS)
    if not sequence or bad:
        raise BoltzError(f"protein sequence is empty or has invalid characters: {bad or 'empty'}")
    return sequence


# Expression tags at the C-terminus of a construct (read from its plasmid map) that are not part of the synthetase: a
# (G4S)n linker, then tags such as His6 or Strep-tag II with short G/S/A spacers between them. Predicting them only adds
# disordered residues that pull the confidence scores down, so a job runs without them.
_TAGS = r"(?:H{6,10}|WSHPQFEK|DYKDDDDK|EQKLISEEDL|YPYDVPDYA)"  # His6-10, Strep-tag II, FLAG, myc, HA
_C_TERMINAL_TAGS = re.compile(rf"(?:S?(?:GGGGS)+)?(?:{_TAGS}[GSA]{{0,4}})+$")


def strip_c_terminal_tags(sequence: str) -> tuple[str, str]:
    """(sequence without its C-terminal expression tags, the removed tail ("" if none)). Only a tail that holds at least
    one known tag is removed, together with the linker before it and the spacers between and after the tags."""
    match = _C_TERMINAL_TAGS.search(sequence)
    if match is None or match.start() == 0:
        return sequence, ""
    return sequence[: match.start()], sequence[match.start():]


def protein_for_prediction(raw: str) -> str:
    """The protein sequence a Boltz job is made with: cleaned, without C-terminal expression tags."""
    return strip_c_terminal_tags(clean_protein(raw))[0]


def clean_rna(raw: str) -> str:
    sequence = re.sub(r"\s+", "", raw).upper().replace("T", "U")
    bad = sorted(set(sequence) - RNA_BASES)
    if not sequence or bad:
        raise BoltzError(f"tRNA sequence is empty or has invalid characters: {bad or 'empty'}")
    return sequence
