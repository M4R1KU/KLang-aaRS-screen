"""2D chemical structure image generation for substrates, from SMILES.

Uses RDKit to lay out and render each substrate's structure. Wedge/hash
bonds are drawn at defined stereocenters, and stereo annotations (R/S)
are switched on so that the alpha-carbon configuration - the most
relevant stereocenter for these ncAAs - is unambiguous whenever the
source SMILES encodes it (e.g. `[C@@H]`).
"""

from __future__ import annotations

from pathlib import Path

from rdkit import Chem
from rdkit.Chem import AllChem, Draw, rdMolDescriptors
from rdkit.Chem.Draw import rdMolDraw2D

from core.paths import confine, substrate_structures_dir

IMAGE_SIZE = (360, 280)


class NcaaAmpError(ValueError):
    """The ncAA-AMP SMILES cannot be generated for this substrate (reason in the message)."""


# 5'-AMP phosphate as a mono-anion, with the ribose/adenine stereochemistry; its P is bonded
# to the acyl oxygen of the amino acid, giving the aminoacyl adenylate.
_ADENYLATE_TAIL = "P(=O)([O-])OC[C@H]1O[C@@H](n2cnc3c(N)ncnc32)[C@H](O)[C@@H]1O"
_ACID = Chem.MolFromSmarts("[CX3](=O)[OX2H1,OX1-]")


def _is_amide_like(nitrogen) -> bool:
    """N bonded to C(=O/S/N) or S(=O): not basic, so never protonated."""
    for neighbor in nitrogen.GetNeighbors():
        if neighbor.GetSymbol() in ("C", "S"):
            for bond in neighbor.GetBonds():
                other = bond.GetOtherAtom(neighbor)
                if bond.GetBondTypeAsDouble() == 2 and other.GetSymbol() in ("O", "S", "N"):
                    return True
    return False


def _alpha_amine(mol, acid_carbon_idx: int) -> int | None:
    """Index of the basic amine on the carbon next to this carboxyl carbon, if any."""
    for alpha in mol.GetAtomWithIdx(acid_carbon_idx).GetNeighbors():
        if alpha.GetSymbol() != "C" or alpha.GetIsAromatic():
            continue
        for atom in alpha.GetNeighbors():
            if (
                atom.GetSymbol() == "N"
                and not atom.GetIsAromatic()
                and atom.GetFormalCharge() == 0
                and not _is_amide_like(atom)
            ):
                return atom.GetIdx()
    return None


def _acid_carbon(mol) -> tuple[int, int]:
    """(carboxyl carbon, hydroxyl oxygen) of the carboxylic acid that becomes the adenylate."""
    acids = mol.GetSubstructMatches(_ACID)
    if not acids:
        raise NcaaAmpError("no carboxylic acid")
    if len(acids) > 1:
        # prefer the alpha-amino acid; several equivalent acids on one carbon (malonic acids) are fine
        alpha_amino = [a for a in acids if _alpha_amine(mol, a[0]) is not None]
        if len(alpha_amino) == 1:
            acids = alpha_amino
        else:
            neighbors = {
                frozenset(n.GetIdx() for n in mol.GetAtomWithIdx(a[0]).GetNeighbors() if n.GetSymbol() == "C")
                for a in acids
            }
            if len(neighbors) != 1:
                raise NcaaAmpError(f"{len(acids)} carboxylic acids, cannot tell which one is activated")
    carbon, _carbonyl_oxygen, hydroxyl_oxygen = acids[0]
    return carbon, hydroxyl_oxygen


def ncaa_amp_smiles(smiles: str) -> str:
    """SMILES of the ncAA-AMP (aminoacyl adenylate) made from a substrate's SMILES.

    The carboxylic acid becomes the mixed anhydride with the 5'-phosphate of AMP (phosphate as
    a mono-anion). The alpha amine, if there is a basic one, is protonated (-NH3+); everything
    else, including all stereocenters, is kept as in the input. Salts lose their counterion
    (only the largest fragment is used). Raises NcaaAmpError if there
    is no SMILES, it cannot be parsed, or the activated acid is ambiguous.
    """
    if not smiles or not smiles.strip():
        raise NcaaAmpError("no SMILES")
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        raise NcaaAmpError("SMILES cannot be parsed")
    fragments = Chem.GetMolFrags(mol, asMols=True)
    if len(fragments) > 1:  # salts such as "...C(=O)O.Cl": keep the amino acid, drop the counterion
        mol = max(fragments, key=lambda fragment: fragment.GetNumHeavyAtoms())
    carbon, hydroxyl_oxygen = _acid_carbon(mol)

    rw = Chem.RWMol(mol)
    amine = _alpha_amine(rw, carbon)
    if amine is not None:
        nitrogen = rw.GetAtomWithIdx(amine)
        hydrogens = nitrogen.GetTotalNumHs()
        nitrogen.SetFormalCharge(1)
        nitrogen.SetNumExplicitHs(hydrogens + 1)
        nitrogen.SetNoImplicit(True)

    tail = Chem.MolFromSmiles(_ADENYLATE_TAIL)
    phosphorus = next(a.GetIdx() for a in tail.GetAtoms() if a.GetSymbol() == "P")
    offset = rw.GetNumAtoms()
    combined = Chem.RWMol(Chem.CombineMols(rw, tail))
    oxygen = combined.GetAtomWithIdx(hydroxyl_oxygen)
    oxygen.SetFormalCharge(0)
    oxygen.SetNumExplicitHs(0)
    oxygen.SetNoImplicit(False)
    combined.AddBond(hydroxyl_oxygen, offset + phosphorus, Chem.BondType.SINGLE)
    try:
        Chem.SanitizeMol(combined)
    except Exception as exc:  # RDKit raises various ValueError subclasses
        raise NcaaAmpError(f"could not build the adenylate: {exc}") from exc
    return Chem.MolToSmiles(combined)


def render_structure_svg(smiles: str) -> str | None:
    """Render a SMILES string to a 2D structure SVG. None if unparseable."""
    mol = Chem.MolFromSmiles(smiles)
    if mol is None:
        return None

    AllChem.Compute2DCoords(mol)

    drawer = rdMolDraw2D.MolDraw2DSVG(-1, -1)
    options = drawer.drawOptions()
    mean_bond_len = Draw.MeanBondLength(mol)
    Draw.SetACS1996Mode(options, mean_bond_len)
    options.backgroundColour = (0, 0, 0, 0)
    rdMolDraw2D.PrepareAndDrawMolecule(drawer, mol)
    drawer.FinishDrawing()
    return drawer.GetDrawingText()


def molecular_formula(smiles: str | None) -> str | None:
    """The molecular formula of a SMILES in Hill order (``C6H14N2O2``); None if there is no SMILES or it cannot be parsed."""
    if not smiles:
        return None
    mol = Chem.MolFromSmiles(smiles)
    return None if mol is None else rdMolDescriptors.CalcMolFormula(mol)


def structure_image_relative_path(substrate_id: int) -> str:
    """Path (relative to core.paths.substrate_structures_dir()) where a substrate's image is saved."""
    return f"{substrate_id}.svg"


def generate_structure_image(substrate_id: int, smiles: str, *, out_dir: Path | None = None) -> str | None:
    """Render and save a substrate's structure image. Returns the relative
    path written (for `Substrate.structure_image_path`), or None if the
    SMILES was missing/unparseable (in which case any stale file is removed).
    """
    out_dir = confine(out_dir or substrate_structures_dir(), "image folder")
    out_dir.mkdir(parents=True, exist_ok=True)
    relative_path = structure_image_relative_path(substrate_id)
    out_path = out_dir / relative_path

    if not smiles:
        out_path.unlink(missing_ok=True)
        return None

    svg = render_structure_svg(smiles)
    if svg is None:
        out_path.unlink(missing_ok=True)
        return None

    out_path.write_text(svg, encoding="utf-8")
    return relative_path
