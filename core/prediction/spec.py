"""What goes into a Boltz run, worked out from the database (no files are written).

``build_spec`` validates one synthetase / substrate combination and collects
everything a run needs: sequences, ligand SMILES, oligomeric state, chain layout,
cached MSA and the run name. Local runs (``prepare``) and the cluster job
configurations (``core.cluster``) are both built from it, so they stay identical.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from rdkit import Chem
from sqlalchemy.orm import Session

from core.models import OLIGOMERIC_STATES, Substrate, Synthetase, SynthetaseSequence, Trna
from core.prediction.errors import BoltzError
from core.prediction.input_yaml import chain_layout, substrate_smiles_by_chain
from core.prediction.msa import cached_msa_path
from core.prediction.sequences import clean_protein, clean_rna, strip_c_terminal_tags
from core.prediction.trna import trna_for_synthetase

NO_SUBSTRATE = "none"  # the substrate form of a job without any substrate: the synthetase and its tRNA alone
SUBSTRATE_FORMS = ("free", "amp", NO_SUBSTRATE)
NO_SUBSTRATE_LABEL = "no substrate"

# Boltz repeats the input name (the yaml stem) four times in its output paths, and Windows
# rejects paths over 260 characters. Keeping the stem at 28 characters or less keeps the longest
# output path around 220 characters in outputs/boltz/ even with a deeper project location.
MAX_STEM_LENGTH = 28


def slugify(text: str, limit: int = 30) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug[:limit].strip("-") or "x"


def sha256_16(text: str) -> str:
    """A short fingerprint of a sequence for run.json (the sequence itself is in the input YAML)."""
    return hashlib.sha256(text.encode("ascii")).hexdigest()[:16]


@dataclass
class RunSpec:
    synthetase: Synthetase
    substrate: Substrate | None  # None: no substrate whatsoever (substrate_form "none")
    protein: SynthetaseSequence
    trna: Trna
    trna_source: str  # where the tRNA comes from (the primary reporter plasmid of the synthetase's wells, or its parent scaffold)
    sequence: str  # cleaned protein sequence, without C-terminal expression tags
    removed_tail: str  # the C-terminal tags (with their linker) that were removed, "" if none
    trna_clean: str  # cleaned tRNA sequence
    state: str  # oligomeric state used
    substrate_form: str  # "free", "amp" or "none"
    ligand_smiles: str | None  # None: no substrate
    ligand_smiles_by_chain: dict[str, str]  # per substrate chain: the copies after the first are written differently
    chains: dict[str, list[str]]
    msa_file: Path | None  # cached MSA of the protein sequence, if there is one
    label: str  # substrate abbreviation or full name ("no substrate" without one)
    pair_stem: str  # run name, e.g. "mw42__bock-amp__dimer"

    def meta(self) -> dict:
        """The run.json fields that describe the conditions (shared by local and cluster runs)."""
        return {
            "synthetase_id": self.synthetase.id,
            "synthetase_name": self.synthetase.name,
            "substrate_id": self.substrate.id if self.substrate else None,
            "substrate_name": self.label if self.substrate else None,
            "smiles": self.substrate.smiles if self.substrate else None,
            "substrate_form": self.substrate_form,
            "ligand_smiles": self.ligand_smiles,
            "ligand_smiles_by_chain": self.ligand_smiles_by_chain,
            "sequence_origin": self.protein.origin,
            "sequence_length": len(self.sequence),
            "sequence_tags_removed": self.removed_tail or None,  # C-terminal expression tags of the construct, not predicted
            "sequence_sha256": sha256_16(self.sequence),
            "trna_id": self.trna.id,
            "trna_source": self.trna_source,
            "trna_length": len(self.trna_clean),
            "trna_sha256": sha256_16(self.trna_clean),
            "oligomeric_state": self.state,
            "oligomeric_state_recorded": self.synthetase.oligomeric_state,
            "chains": self.chains,
        }


def build_spec(
    session: Session,
    synthetase_id: int,
    substrate_id: int | None,
    *,
    oligomeric_state: str | None = None,
    substrate_form: str = "free",
) -> RunSpec:
    """Validate a synthetase / substrate combination and collect what a run needs.

    `oligomeric_state`: predict as this state (e.g. "monomer" or "dimer") instead of the
    synthetase's recorded one.
    `substrate_form`: "free" = the ncAA plus ATP in each active site; "amp" = the ncAA-AMP
    (aminoacyl adenylate, ``Substrate.smiles_ncaa_amp``) instead of the ncAA and the ATP; "none" = no substrate whatsoever (no ncAA,
    no ATP, no Mg2+: the protein chains and the tRNA only), which needs ``substrate_id=None`` (and the other forms need a substrate).
    Raises BoltzError when the combination cannot be run (missing sequence, SMILES, ...).
    """
    if substrate_form not in SUBSTRATE_FORMS:
        raise BoltzError(f"unknown substrate form '{substrate_form}'")
    synthetase = session.get(Synthetase, synthetase_id)
    if synthetase is None:
        raise BoltzError(f"synthetase {synthetase_id} not found")
    if (substrate_form == NO_SUBSTRATE) != (substrate_id is None):
        raise BoltzError(
            "the form 'none' is for a job without any substrate (no substrate id)" if substrate_form == NO_SUBSTRATE
            else f"the substrate form '{substrate_form}' needs a substrate"
        )
    substrate: Substrate | None = None
    ligand_smiles: str | None = None
    if substrate_id is not None:
        substrate = session.get(Substrate, substrate_id)
        if substrate is None:
            raise BoltzError(f"substrate {substrate_id} not found")
        if not substrate.smiles:
            raise BoltzError(f"{substrate.abbreviation or substrate.full_name} has no SMILES")
        if Chem.MolFromSmiles(substrate.smiles) is None:
            raise BoltzError("the substrate SMILES cannot be parsed")
        ligand_smiles = substrate.smiles
        if substrate_form == "amp":
            if not substrate.smiles_ncaa_amp:
                raise BoltzError(
                    f"{substrate.abbreviation or substrate.full_name} has no ncAA-AMP SMILES yet "
                    "(generate it on the Admin page)"
                )
            if Chem.MolFromSmiles(substrate.smiles_ncaa_amp) is None:
                raise BoltzError("the ncAA-AMP SMILES cannot be parsed")
            ligand_smiles = substrate.smiles_ncaa_amp
    protein = synthetase.sequence
    if protein is None:
        raise BoltzError("this synthetase has no protein sequence")
    sequence, removed_tail = strip_c_terminal_tags(clean_protein(protein.sequence))
    trna, trna_source = trna_for_synthetase(session, synthetase_id)
    trna_clean = clean_rna(trna.sequence)
    state = oligomeric_state or synthetase.oligomeric_state
    copies = OLIGOMERIC_STATES.get(state)
    if copies is None:
        raise BoltzError(f"unknown oligomeric state '{state}'")

    synthetase_slug = slugify(synthetase.name)
    if substrate is None:
        label = NO_SUBSTRATE_LABEL
        pair_stem = f"{synthetase_slug}__nosub__{state}"
    else:
        label = substrate.abbreviation or substrate.full_name
        amp_tag = "-amp" if substrate_form == "amp" else ""
        fixed = len(synthetase_slug) + len("__") + len(amp_tag) + len("__") + len(state)
        pair_stem = f"{synthetase_slug}__{slugify(label, limit=max(6, MAX_STEM_LENGTH - fixed))}{amp_tag}__{state}"
    chains = chain_layout(copies, with_atp=substrate_form == "free", with_substrate=substrate is not None)
    return RunSpec(
        synthetase=synthetase,
        substrate=substrate,
        protein=protein,
        trna=trna,
        trna_source=trna_source,
        sequence=sequence,
        removed_tail=removed_tail,
        trna_clean=trna_clean,
        state=state,
        substrate_form=substrate_form,
        ligand_smiles=ligand_smiles,
        ligand_smiles_by_chain=substrate_smiles_by_chain(ligand_smiles, chains["substrate"]) if ligand_smiles else {},
        chains=chains,
        msa_file=cached_msa_path(sequence),
        label=label,
        pair_stem=pair_stem,
    )
