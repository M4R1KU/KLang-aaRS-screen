"""The atom order Boltz gives the ligand whose affinity is predicted.

Boltz-2 does not build the affinity ligand from the SMILES of the input as it is written: ``parse_boltz_schema`` first runs it through
``standardize`` (the ChEMBL standardizer: neutral charges, then RDKit's canonical SMILES), and the atoms of the structure follow the order of
that SMILES. Every other ligand keeps the order of the input SMILES. A SMILES that is written in RDKit's canonical atom order (what
``core.structures.ncaa_amp_smiles`` produces) is not reordered, so for it the two orders are the same; a SMILES written in any other order
(typed by hand, drawn in an editor) is, and then the structure's atom ``k`` is not the SMILES' atom ``k``.

``affinity_ligand_order`` says how the atoms are shuffled, ``keeps_smiles_order`` whether they are at all. The structure's atoms are put back
in the order of the job's SMILES by ``core.boltz.metrics.ligand.ligand_atoms``, so everything that counts atoms by their index in the SMILES
(the parts of the aminoacyl-AMP, polar atoms, symmetries) works whatever the SMILES' spelling.
"""

from __future__ import annotations

from functools import lru_cache

from rdkit import Chem


def boltz_standardized_smiles(smiles: str) -> str:
    """The SMILES Boltz builds the affinity ligand from (its own ``standardize``, so the version of Boltz that made the structures decides).

    Raises ValueError when Boltz is not installed or refuses the molecule."""
    try:
        from boltz.data.parse.schema import standardize
    except ImportError as exc:
        raise ValueError(f"Boltz is not installed, so its standardized SMILES cannot be made: {exc}") from exc
    standardized = standardize(smiles)
    if not standardized:
        raise ValueError(f"Boltz cannot standardize the SMILES {smiles}")
    return standardized


def _graph(mol, keep_bond_orders: bool):
    """The molecule reduced to its heavy-atom graph: elements and bonds (with their orders if asked), no charges, hydrogens or stereochemistry."""
    graph = Chem.RWMol(mol)
    for atom in graph.GetAtoms():
        atom.SetFormalCharge(0)
        atom.SetNoImplicit(True)
        atom.SetNumExplicitHs(0)
        atom.SetChiralTag(Chem.ChiralType.CHI_UNSPECIFIED)
    for bond in graph.GetBonds():
        if not keep_bond_orders:
            bond.SetBondType(Chem.BondType.SINGLE)
            bond.SetIsAromatic(False)
        bond.SetStereo(Chem.BondStereo.STEREONONE)
    return graph.GetMol()


@lru_cache(maxsize=1024)
def affinity_ligand_order(smiles: str) -> tuple[int, ...] | None:
    """``order[i]`` = the index, in `smiles`, of the atom that Boltz puts at position ``i`` of the structure's affinity ligand; None when that
    cannot be worked out (Boltz is not installed or refuses the molecule, or the two molecules do not match).

    The standardized molecule is matched onto the SMILES' own graph (the bond orders are kept; only a molecule that the standardizer rewrote
    in its bond orders is matched without them), so atoms that are not equivalent are never exchanged."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None
    try:
        standardized = Chem.MolFromSmiles(boltz_standardized_smiles(smiles))
    except ValueError:
        return None
    if standardized is None or standardized.GetNumAtoms() != mol.GetNumAtoms():
        return None
    for keep_bond_orders in (True, False):
        match = _graph(mol, keep_bond_orders).GetSubstructMatch(_graph(standardized, keep_bond_orders))
        if len(match) == mol.GetNumAtoms():
            return tuple(match)
    return None


def keeps_smiles_order(smiles: str) -> bool | None:
    """Whether Boltz's affinity ligand has the atoms of this SMILES in the same order (True), or in another (False); None if that cannot be told."""
    order = affinity_ligand_order(smiles)
    if order is None:
        return None
    if order == tuple(range(len(order))):
        return True
    # a different match can still be the same atom order: a molecule's symmetric atoms (a phenyl ring) can be matched in several ways
    mol = Chem.MolFromSmiles(smiles)
    standardized = Chem.MolFromSmiles(boltz_standardized_smiles(smiles))
    same_elements = [a.GetSymbol() for a in mol.GetAtoms()] == [a.GetSymbol() for a in standardized.GetAtoms()]
    bonds = lambda m: {tuple(sorted((b.GetBeginAtomIdx(), b.GetEndAtomIdx()))) for b in m.GetBonds()}  # noqa: E731
    return same_elements and bonds(mol) == bonds(standardized)
