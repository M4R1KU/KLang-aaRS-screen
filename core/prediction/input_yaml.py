"""The Boltz-2 input file: chain layout and YAML writing.

A complex is: the synthetase protein (one chain per protomer of its oligomeric
state), its tRNA (once), and per protomer one ATP, 3 Mg2+ and one substrate; with the
ncAA-AMP as ligand there is no ATP and only 1 Mg2+ per protomer. The affinity of the
first substrate chain is requested. A complex **without any substrate** (``chain_layout(..., with_substrate=False)``) is the protein
chains and the tRNA only: no ATP, no Mg2+, no ligand and so no affinity.

Boltz merges ligands with the same SMILES string into one entity and refuses to compute the
affinity of a ligand that has several copies. So the substrate in the second (third, ...) protomer
is written as a different SMILES string of the same molecule (see `substrate_smiles_by_chain`);
the first copy, the binder of the affinity, keeps the stored SMILES.
"""

from __future__ import annotations

import json
import string
from pathlib import Path

from rdkit import Chem

from core.prediction.errors import BoltzError

MG_PER_PROTOMER = 3  # ncAA + ATP
MG_PER_PROTOMER_AMP = 1  # ncAA-AMP


def chain_layout(copies: int, with_atp: bool = True, with_substrate: bool = True) -> dict[str, list[str]]:
    """Chain ids in the input. Every protomer gets its own active-site set
    (1 ATP, 3 Mg2+, 1 substrate); the tRNA is added once per complex.
    E.g. a dimer: A,B protein; C,D ATP; E-J Mg; K,L substrate; M tRNA.
    `with_atp=False` (the ligand is the ncAA-AMP, which already contains the AMP): no ATP chains and 1 Mg2+ per protomer instead of 3.
    `with_substrate=False` (no substrate whatsoever): only the protein and the tRNA chains; no ATP, no Mg2+, no substrate (`with_atp` does not matter)."""
    ids = iter(string.ascii_uppercase)

    def take(n: int) -> list[str]:
        return [next(ids) for _ in range(n)]

    if not with_substrate:
        return {"protein": take(copies), "atp": [], "mg": [], "substrate": [], "trna": take(copies)}
    return {
        "protein": take(copies),
        "atp": take(copies if with_atp else 0),
        "mg": take((MG_PER_PROTOMER if with_atp else MG_PER_PROTOMER_AMP) * copies),
        "substrate": take(copies),
        "trna": take(copies),
    }


def alternative_spellings(smiles: str, count: int) -> list[str]:
    """`count` SMILES strings that differ from `smiles` and from each other but describe the same molecule.

    Each one starts the (non-canonical) SMILES at another atom, which keeps the atoms, bonds and
    stereochemistry. The order is deterministic (first atom first), so an input is reproducible."""
    if count <= 0:
        return []
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise BoltzError(f"RDKit cannot read the SMILES '{smiles}'")
    canonical = Chem.MolToSmiles(mol)
    found: list[str] = []
    for atom in range(mol.GetNumAtoms()):
        text = Chem.MolToSmiles(mol, canonical=False, rootedAtAtom=atom)
        if text == smiles or text in found:
            continue
        again = Chem.MolFromSmiles(text)
        if again is None or Chem.MolToSmiles(again) != canonical:  # must be exactly the same molecule
            continue
        found.append(text)
        if len(found) == count:
            return found
    raise BoltzError(
        f"the substrate SMILES '{smiles}' cannot be written in {count + 1} different ways, "
        "which Boltz needs to compute the affinity of one copy of a ligand present several times"
    )


def substrate_smiles_by_chain(smiles: str, substrate_chains: list[str]) -> dict[str, str]:
    """SMILES string of each substrate chain: the first keeps `smiles`, the others are written differently."""
    spellings = [smiles, *alternative_spellings(smiles, len(substrate_chains) - 1)]
    return dict(zip(substrate_chains, spellings))


def render_input_yaml(
    sequence: str,
    smiles: str | None,
    use_msa_server: bool,
    chains: dict[str, list[str]],
    trna: str,
    msa_file: Path | None = None,
    msa_ref: str | None = None,
) -> str:
    """Boltz-2 input. JSON-quoted strings are valid YAML scalars. `smiles` None: no substrate (the chains have no ATP, Mg2+ or substrate
    entries; the protein and the tRNA are written, and no affinity is asked for).

    MSA of the protein: `msa_file` (a cached alignment, written as its absolute path) if given;
    `msa_ref` writes the given text as it is (a relative path, for inputs that are moved to
    another machine); otherwise left out when `use_msa_server` (Boltz then asks the server),
    else "empty" (single-sequence mode).
    """
    q = json.dumps
    protein_ids = chains["protein"]
    lines = [
        "version: 1",
        "sequences:",
        "  - protein:",
        f"      id: {q(protein_ids) if len(protein_ids) > 1 else protein_ids[0]}",  # list = identical copies
        f"      sequence: {q(sequence)}",
    ]
    if msa_ref is not None:
        lines.append(f"      msa: {q(msa_ref)}")
    elif msa_file is not None:
        lines.append(f"      msa: {q(msa_file.resolve().as_posix())}")
    elif not use_msa_server:
        lines.append("      msa: empty")  # single-sequence mode
    for chain in chains["trna"]:
        lines += ["  - rna:", f"      id: {chain}", f"      sequence: {q(trna)}"]
    for chain in chains["atp"]:
        lines += ["  - ligand:", f"      id: {chain}", "      ccd: ATP"]
    for chain in chains["mg"]:
        lines += ["  - ligand:", f"      id: {chain}", "      ccd: MG"]
    if smiles is None:
        return "\n".join(lines) + "\n"  # no substrate: no ligand and no affinity
    for chain, chain_smiles in substrate_smiles_by_chain(smiles, chains["substrate"]).items():
        lines += ["  - ligand:", f"      id: {chain}", f"      smiles: {q(chain_smiles)}"]
    # Boltz-2 affinity: one binder ligand chain (the first substrate chain, which has the stored SMILES)
    lines += ["properties:", "  - affinity:", f"      binder: {chains['substrate'][0]}"]
    return "\n".join(lines) + "\n"
