"""The ligand of a structure: its molecule (from the job's SMILES) and the parts of an aminoacyl-AMP.

The Boltz .cif names the ligand atoms with element + a running number (``N23``, ``C43``) that means nothing, and it has no
hydrogens or bonds. What it does keep is the order of the atoms of the SMILES the job was run with, and the SMILES can be
different for each ligand chain of a job (the two active sites of a dimer spell the same molecule differently in nearly every job).
So everything about the chemistry of a ligand atom is looked up by atom index in the molecule of that chain's own SMILES.

An aminoacyl-AMP (the ncAA-AMP of the "amp" jobs) is split into three parts that together contain every atom once:

* ``backbone``: the acyl carbon, its carbonyl oxygen, the alpha carbon and, if there is one, the alpha amine;
* ``side_chain``: the rest of the aminoacyl group, i.e. the ncAA's side chain (the part that differs between substrates);
* ``adenylate``: everything on the other side of the acyl-phosphate ester: its bridging oxygen, the phosphate, the ribose, the adenine.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

# acyl carbon, carbonyl oxygen, bridging (ester) oxygen, phosphorus, then the rest of the phosphate and the 5' carbon of the ribose
_ACYL_PHOSPHATE = "[CX3](=[OX1])[OX2][PX4](=[OX1])([OX1,OX2])[OX2][CH2]"


@dataclass(frozen=True)
class Moieties:
    """The atom indices (in the order of the SMILES) of the parts of an aminoacyl-AMP."""

    backbone: tuple[int, ...]
    side_chain: tuple[int, ...]
    adenylate: tuple[int, ...]
    acyl_carbon: int
    carbonyl_oxygen: int
    alpha_carbon: int
    alpha_amine: int | None  # None for a ncAA without an alpha amine
    ester_oxygen: int
    phosphorus: int

    @property
    def n_atoms(self) -> int:
        return len(self.backbone) + len(self.side_chain) + len(self.adenylate)

    def part(self, name: str) -> tuple[int, ...]:
        """The atoms of a part: "backbone", "side_chain" or "adenylate"."""
        if name not in ("backbone", "side_chain", "adenylate"):
            raise ValueError(f"unknown part of the ligand: {name}")
        return getattr(self, name)


@lru_cache(maxsize=1024)
def moieties_of(smiles: str) -> Moieties:
    """The parts of the aminoacyl-AMP with this SMILES. Raises ValueError if it is not one (cached: a screen has few distinct SMILES)."""
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"RDKit cannot read the ligand SMILES: {smiles}")
    matches = mol.GetSubstructMatches(Chem.MolFromSmarts(_ACYL_PHOSPHATE))
    if len(matches) != 1:
        raise ValueError(f"expected one acyl phosphate (aminoacyl-AMP) in the ligand, found {len(matches)}: {smiles}")
    acyl, carbonyl, ester, phosphorus = matches[0][:4]
    aminoacyl = _aminoacyl_atoms(mol, acyl, ester)
    alpha_candidates = [n.GetIdx() for n in mol.GetAtomWithIdx(acyl).GetNeighbors() if n.GetIdx() not in (carbonyl, ester)]
    if len(alpha_candidates) != 1:
        raise ValueError(f"the acyl carbon has {len(alpha_candidates)} neighbours besides its oxygens, expected the alpha carbon: {smiles}")
    alpha = alpha_candidates[0]
    amines = [n.GetIdx() for n in mol.GetAtomWithIdx(alpha).GetNeighbors() if n.GetSymbol() == "N"]
    amine = amines[0] if amines else None
    backbone = {acyl, carbonyl, alpha} | ({amine} if amine is not None else set())
    side_chain = sorted(aminoacyl - backbone)
    adenylate = sorted(set(range(mol.GetNumAtoms())) - aminoacyl)
    return Moieties(tuple(sorted(backbone)), tuple(side_chain), tuple(adenylate), acyl, carbonyl, alpha, amine, ester, phosphorus)


def _aminoacyl_atoms(mol, acyl: int, ester: int) -> set[int]:
    """The atoms that stay connected to the acyl carbon when the bond to the ester oxygen is cut."""
    from rdkit import Chem

    editable = Chem.RWMol(mol)
    editable.RemoveBond(acyl, ester)
    for fragment in Chem.GetMolFrags(editable):
        if acyl in fragment:
            if ester in fragment:
                raise ValueError("the acyl-phosphate ester is part of a ring, which is not an aminoacyl-AMP")
            return set(fragment)
    raise ValueError("the acyl carbon is in no fragment")  # cannot happen


MAX_SYMMETRIES = 5000  # more automorphisms than this is not a side chain we compare by trying every one


@lru_cache(maxsize=1024)
def side_chain_symmetries(smiles: str) -> tuple[tuple[int, ...], ...]:
    """The ways the atoms of the side chain can be renamed without changing the molecule (a flipped phenyl ring, the methyls of a tert-butyl group, ...).

    Each is a permutation of the *positions* in ``moieties_of(smiles).side_chain``: atom k of the side chain may be called atom ``permutation[k]``.
    They are the automorphisms of the whole aminoacyl-AMP (chirality respected, so a mirror image is not one) that leave every atom outside the side chain
    in place. The identity comes first. Comparing the same side chain in two structures atom by atom must take the best of these, or a flipped ring looks like a move."""
    from rdkit import Chem

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"RDKit cannot read the ligand SMILES: {smiles}")
    side_chain = moieties_of(smiles).side_chain
    matches = mol.GetSubstructMatches(mol, uniquify=False, useChirality=True, maxMatches=MAX_SYMMETRIES)
    if len(matches) >= MAX_SYMMETRIES:
        raise ValueError(f"the ligand has {MAX_SYMMETRIES} or more symmetries, too many to compare by trying each: {smiles}")
    others = set(range(mol.GetNumAtoms())) - set(side_chain)
    position = {atom: k for k, atom in enumerate(side_chain)}
    permutations = {tuple(position[match[atom]] for atom in side_chain) for match in matches if all(match[atom] == atom for atom in others)}
    identity = tuple(range(len(side_chain)))
    return (identity, *sorted(permutations - {identity}))


@lru_cache(maxsize=1024)
def polar_atoms_of(smiles: str) -> tuple[int, ...]:
    """The N and O atoms of the molecule that RDKit's base feature definitions (BaseFeatures.fdef) call a hydrogen-bond donor or acceptor.

    Without hydrogens in the structure this is what "can make a hydrogen bond" means here. It leaves out groups that RDKit does not count as
    donors or acceptors, such as an azide, a nitro group and the carbon-bound halogens. Atom indices are in the order of the SMILES."""
    import os

    from rdkit import Chem, RDConfig
    from rdkit.Chem import ChemicalFeatures

    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"RDKit cannot read the ligand SMILES: {smiles}")
    factory = ChemicalFeatures.BuildFeatureFactory(os.path.join(RDConfig.RDDataDir, "BaseFeatures.fdef"))
    found = {
        atom_id
        for family in ("Donor", "Acceptor")
        for feature in factory.GetFeaturesForMol(mol, includeOnly=family)
        for atom_id in feature.GetAtomIds()
    }
    return tuple(sorted(i for i in found if mol.GetAtomWithIdx(i).GetSymbol() in ("N", "O")))


# ---------------------------------------------------------------------------
# the molecule of a ligand chain of a structure
# ---------------------------------------------------------------------------


def ligand_template(ctx, chain: str):
    """The molecule of the job's SMILES for this chain (heavy atoms, in the order of the SMILES)."""
    from rdkit import Chem

    smiles = ligand_smiles(ctx, chain)
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise ValueError(f"RDKit cannot read the ligand SMILES of the job: {smiles}")
    return mol


def ligand_smiles(ctx, chain: str) -> str:
    """The SMILES this ligand chain of the job was run with."""
    return (ctx.job.ligand_smiles_by_chain or {}).get(chain) or ctx.job.ligand_smiles


MAX_BOND_A = 2.3  # a bond of the SMILES between heavy atoms is shorter than this in a structure (C-I 2.1 A is the longest); the 1-3 distances are 2.3 A and more


def _same_elements(template, atoms: list) -> bool:
    return [atom.element.capitalize() for atom in atoms] == [atom.GetSymbol() for atom in template.GetAtoms()]


def _long_bonds(template, atoms: list) -> int:
    """How many bonds of the SMILES are longer than MAX_BOND_A between the atoms: a wrong assignment of the atoms breaks many bonds."""
    import numpy as np

    coordinates = np.array([atom.coord for atom in atoms], dtype=float)
    return sum(
        1 for bond in template.GetBonds()
        if np.linalg.norm(coordinates[bond.GetBeginAtomIdx()] - coordinates[bond.GetEndAtomIdx()]) > MAX_BOND_A
    )


def ligand_atoms(ctx, chain: str) -> list:
    """The atoms of a ligand chain of the structure, in the order of the chain's own SMILES (the order every atom index of the ligand refers to).

    The atoms of the structure follow the SMILES the job was run with, except for the ligand whose affinity is predicted (the binder, the first
    substrate chain): Boltz builds that one from its *standardized* SMILES, whose atoms are in RDKit's canonical order. For a SMILES that is not
    written in that order the atoms are put back in the order of the SMILES (``core.prediction.ligand_atoms``). The order of the SMILES is taken
    when it fits (the same elements, and the bonds of the SMILES have the length of bonds); the other one only when it fits better.
    Raises ValueError when no order fits."""
    from core.prediction.ligand_atoms import affinity_ligand_order

    atoms = list(ctx.model[chain].get_atoms())
    template = ligand_template(ctx, chain)
    as_smiles = atoms if _same_elements(template, atoms) else None
    long_as_smiles = _long_bonds(template, as_smiles) if as_smiles is not None else None
    if long_as_smiles == 0 or chain != ctx.binder_chain:
        if as_smiles is None:
            raise ValueError(_no_order_message(atoms, chain, template, binder=False))
        return as_smiles
    order = affinity_ligand_order(ligand_smiles(ctx, chain))
    if order is not None and len(order) == len(atoms):
        as_boltz = [None] * len(atoms)  # the structure's atom at position i is the SMILES' atom order[i]
        for position, index in enumerate(order):
            as_boltz[index] = atoms[position]
        if _same_elements(template, as_boltz) and (as_smiles is None or _long_bonds(template, as_boltz) < long_as_smiles):
            return as_boltz
    if as_smiles is None:
        raise ValueError(_no_order_message(atoms, chain, template, binder=True))
    return as_smiles


def _no_order_message(atoms: list, chain: str, template, binder: bool) -> str:
    return (
        f"the {len(atoms)} atoms of chain {chain} do not follow the atom order of the job's SMILES "
        + ("or the order of Boltz's standardized SMILES, which it uses for the affinity ligand " if binder else "")
        + f"({template.GetNumAtoms()} heavy atoms)"
    )
