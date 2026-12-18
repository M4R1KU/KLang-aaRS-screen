"""The site metrics (core/boltz/metrics/sites.py, ligand.py, metrics/pocket_contacts.py) and the helpers added with them:
the parts of an aminoacyl-AMP, the two active sites of a dimer structure, the mean over the sites, the side-chain / adenylate
pocket contacts, `kabsch_transform` and the guard against non-finite metric values.
AARS_DB_PATH = a scratch copy of the test fixture (at head); real structures are copied into a temporary store."""
import gzip
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

import numpy as np

from _helpers import FIXTURE_STRUCTURES, ROOT, check, finish, upgrade_to_head  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
STORE = WORK / "store"
STORE.mkdir(parents=True)
REAL_STORE = FIXTURE_STRUCTURES
os.environ["AARS_BOLTZ_STRUCTURE_DIR"] = str(STORE)
os.chdir(ROOT)

upgrade_to_head()
NAMES = ["sidechain_pocket_contacts", "adenylate_pocket_contacts"]
# the copy may already hold values of the site metrics (calculated on the live database): start without them (every metric except the five older ones)
OLDER_METRICS = ("ligand_plddt", "ligand_pocket_contacts", "seed_ca_rmsd", "posebusters_passed_fraction", "posebusters_all_passed")
_older = ", ".join(f"'{n}'" for n in OLDER_METRICS)
_con = sqlite3.connect(DB)
for _table in ("boltz_pair_metric", "boltz_structure_metric"):
    _con.execute(f"delete from {_table} where metric_id in (select id from boltz_metric where name not in ({_older}))")
_con.execute(f"delete from boltz_metric where name not in ({_older})")
_con.commit()
_con.close()

from Bio.PDB import MMCIFIO  # noqa: E402
from Bio.PDB.Atom import Atom  # noqa: E402
from Bio.PDB.Chain import Chain  # noqa: E402
from Bio.PDB.Model import Model  # noqa: E402
from Bio.PDB.Residue import Residue  # noqa: E402
from Bio.PDB.Structure import Structure  # noqa: E402
from rdkit import Chem  # noqa: E402
from rdkit.Chem import AllChem  # noqa: E402
from scipy.spatial.transform import Rotation  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

import core.boltz.metrics as bm  # noqa: E402
from core.boltz.metrics import cavity, surface, workers  # noqa: E402
from core.boltz.metrics.metrics import pocket_contacts as pcm  # noqa: E402
from core.boltz.metrics.sites import Environment  # noqa: E402
from Bio.PDB.SASA import ShrakeRupley  # noqa: E402
from core.boltz.metrics.contexts import ChainInfo, JobInfo, StructureInfo  # noqa: E402
from core.boltz.metrics.ligand import moieties_of, polar_atoms_of, side_chain_symmetries  # noqa: E402
from core.boltz.metrics.metrics import sidechain_pose_rmsd as prm  # noqa: E402
from core.boltz.metrics.sites import site_mean, site_result, structure_sites  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import BoltzJob, BoltzMetric, BoltzPairMetric, BoltzPrediction, BoltzStructure, BoltzStructureMetric  # noqa: E402

# ---------------------------------------------------------------- registration
check("both metrics are registered for ncAA-AMP (amp) jobs, per structure, at version 1",
      all(bm.REGISTRY[n].forms == ("amp",) and bm.REGISTRY[n].level == "structure" and bm.REGISTRY[n].version == 1 and bm.REGISTRY[n].unit == "residues" for n in NAMES))
check("their parameters say what was calculated (cutoff, mean over the sites)", all(bm.REGISTRY[n].parameters == {"cutoff_a": 4.0, "sites": "mean of the two active sites"} for n in NAMES))
clash = bm.REGISTRY["sidechain_pocket_clashes"]
check("sidechain_pocket_clashes: registered like the contacts, with its own cutoff (2.9 A) named in the parameters and the description",
      clash.forms == ("amp",) and clash.level == "structure" and clash.unit == "residues" and clash.parameters == {"clash_cutoff_a": 2.9, "sites": "mean of the two active sites"} and "2.9" in clash.description, clash.parameters)
check("the module's names are the metrics' own (the clash function does not hide the contacts function)",
      pcm.sidechain_pocket_contacts is bm.REGISTRY["sidechain_pocket_contacts"].function and pcm.sidechain_pocket_clashes is clash.function and pcm.sidechain_pocket_clashes is not pcm.sidechain_pocket_contacts)

# ---------------------------------------------------------------- the parts of an aminoacyl-AMP (indices counted by hand)
#   N0 C1 C2 c3 c4 c5 c6 c7 c8 C9 O10 O11 P12 O13 O14 O15 C16 C17
PHE_ETHYL = "N[C@@H](Cc1ccccc1)C(=O)OP(=O)([O-])OCC"
m = moieties_of(PHE_ETHYL)
check("Phe-like: backbone = alpha amine, alpha C, acyl C and its =O", m.backbone == (0, 1, 9, 10) and (m.acyl_carbon, m.carbonyl_oxygen, m.alpha_carbon, m.alpha_amine) == (9, 10, 1, 0), m)
check("... side chain = Cbeta and the phenyl ring", m.side_chain == (2, 3, 4, 5, 6, 7, 8), m.side_chain)
check("... adenylate = everything on the phosphate side of the ester (bridging O, phosphate, rest)", m.adenylate == tuple(range(11, 18)) and m.ester_oxygen == 11 and m.phosphorus == 12, m.adenylate)
check("the three parts hold every atom exactly once", sorted(m.backbone + m.side_chain + m.adenylate) == list(range(18)) and m.n_atoms == 18)
#   Boc-NH-(CH2)5-C(=O)-OP: no alpha amine; the side chain is everything but the acyl carbon, its =O and the carbon next to it
BOC_AHX = "CC(C)(C)OC(=O)NCCCCCC(=O)OP(=O)([O-])OCC"
m = moieties_of(BOC_AHX)
check("a ncAA without an alpha amine: the backbone is acyl C, =O and alpha C", m.alpha_amine is None and m.backbone == (12, 13, 14) and m.alpha_carbon == 12, m)
check("... and its side chain is the rest of the aminoacyl group (12 atoms: Boc-NH and the chain)", m.side_chain == tuple(range(12)) and m.adenylate == tuple(range(15, 22)), (m.side_chain, m.adenylate))
proline_like = moieties_of("O=C(OP(=O)([O-])OCC)[C@@H]1CCCN1")
check("a proline-like ncAA (the amine in the ring): the ring carbons are the side chain", proline_like.side_chain != () and proline_like.alpha_amine is not None and len(proline_like.side_chain) == 3, proline_like)


def raises(function, *args, text=""):
    try:
        function(*args)
    except ValueError as exc:
        return text in str(exc)
    return False


check("a free amino acid is not an aminoacyl-AMP (clear error)", raises(moieties_of, "N[C@@H](Cc1ccccc1)C(=O)O", text="acyl phosphate"))
check("an unreadable SMILES is a clear error", raises(moieties_of, "not a smiles", text="cannot read"))
check("the parts are cached by SMILES (same object)", moieties_of(PHE_ETHYL) is moieties_of(PHE_ETHYL))

con = sqlite3.connect(DB)
amp_smiles = {s for (s,) in con.execute("select distinct ligand_smiles from boltz_job where substrate_form='amp'")}
by_chain = {s for (raw,) in con.execute("select ligand_smiles_by_chain from boltz_job where substrate_form='amp' and ligand_smiles_by_chain is not null")
            for s in __import__("json").loads(raw).values()}
con.close()
bad = []
for smiles in amp_smiles | by_chain:
    try:
        mol = Chem.MolFromSmiles(smiles)
        part = moieties_of(smiles)
        ok = (sorted(part.backbone + part.side_chain + part.adenylate) == list(range(mol.GetNumAtoms())) and len(part.side_chain) >= 1
              and mol.GetAtomWithIdx(part.phosphorus).GetSymbol() == "P" and sum(a.GetSymbol() == "P" for a in mol.GetAtoms()) == 1
              and mol.GetAtomWithIdx(part.carbonyl_oxygen).GetSymbol() == "O" and mol.GetAtomWithIdx(part.acyl_carbon).GetSymbol() == "C")
        if not ok:
            bad.append(smiles)
    except ValueError as exc:
        bad.append((smiles, str(exc)))
check(f"every ligand SMILES of the amp jobs of the database can be split ({len(amp_smiles | by_chain)} distinct)", not bad and len(amp_smiles | by_chain) > 0, bad[:3])

# ---------------------------------------------------------------- a made-up dimer structure with a known answer
mol0 = Chem.MolFromSmiles(PHE_ETHYL)
molH = Chem.AddHs(mol0)
AllChem.EmbedMolecule(molH, randomSeed=11)
heavy = Chem.RemoveHs(molH)
coords0 = np.array(heavy.GetConformer().GetPositions())
smiles1 = Chem.MolToRandomSmilesVect(mol0, 1, randomSeed=5)[0]  # the second chain spells the molecule in another atom order
mol1 = Chem.MolFromSmiles(smiles1)
check("(the second chain's SMILES really orders the atoms differently)", smiles1 != PHE_ETHYL and [a.GetSymbol() for a in mol1.GetAtoms()] != [a.GetSymbol() for a in mol0.GetAtoms()], smiles1)
match = mol0.GetSubstructMatch(mol1)  # atom i of chain 2's molecule = atom match[i] of the first
SHIFT = np.array([200.0, 0.0, 0.0])
coords1 = coords0[list(match)] + SHIFT
phe = moieties_of(PHE_ETHYL)
parts0 = {name: set(phe.part(name)) for name in ("backbone", "side_chain", "adenylate")}
parts1 = {name: {i for i, k in enumerate(match) if k in idx} for name, idx in parts0.items()}
check("(the parts of the second chain follow the atoms, whatever their order)", {n: set(moieties_of(smiles1).part(n)) for n in parts1} == parts1)

prng = np.random.default_rng(3)


def points_around(centre, n, lo=2.5, hi=8.0):
    out = []
    while len(out) < n:
        v = prng.normal(size=3)
        v = v / np.linalg.norm(v) * prng.uniform(lo, hi)
        out.append(centre + v)
    return np.array(out)


def near_cutoff(points, ligand):
    return np.abs(np.linalg.norm(points[:, None, :] - ligand[None, :, :], axis=2).min(axis=1) - 4.0).min() < 0.02


stray = coords0[min(parts0["side_chain"])] + np.array([0.0, 0.0, 3.0])  # one chain B residue in site 0's pocket
while True:  # site 0: 40 residues of chain A around the ligand; site 1: 25 residues of chain B (fewer, so the sites differ)
    points_a = points_around(coords0.mean(axis=0), 40)
    points_b = points_around(coords1.mean(axis=0), 25)
    if not near_cutoff(points_a, coords0) and not near_cutoff(points_b, coords1) and not near_cutoff(stray[None, :], coords0):
        break
points_b = np.vstack([points_b, stray])


def write_structure(rel, ligand_blocks, protein_chains, resnames=None, elements=None, bfactors=None, extra=None):
    """ligand_blocks: {chain id: (elements, coordinates)}; protein_chains: {chain id: points (one CA-like atom per residue)};
    resnames: {chain id: residue names} (default ALA); elements: {chain id: element symbols} (default C);
    bfactors: {chain id: pLDDT per residue} (default 90);
    extra: {chain id: [(residue name, [(atom name, element, xyz), ...]), ...]} for tRNA and ion chains."""
    structure = Structure("s")
    model = Model(0)
    structure.add(model)
    for chain_id, points in protein_chains.items():
        chain = Chain(chain_id)
        model.add(chain)
        for number, xyz in enumerate(points, 1):
            residue = Residue((" ", number, " "), resnames[chain_id][number - 1] if resnames else "ALA", " ")
            element = elements[chain_id][number - 1] if elements else "C"
            atom_name = "CA" if element == "C" else element
            plddt = bfactors[chain_id][number - 1] if bfactors else 90.0
            residue.add(Atom(atom_name, np.array(xyz, dtype=float), plddt, 1.0, " ", f" {atom_name} ", 0, element))
            chain.add(residue)
    for chain_id, (elements, xyz) in ligand_blocks.items():
        chain = Chain(chain_id)
        model.add(chain)
        residue = Residue(("H_LIG", 1, " "), "LIG", " ")
        for k, (element, point) in enumerate(zip(elements, xyz)):
            residue.add(Atom(f"{element}{k + 1}", np.array(point, dtype=float), 80.0, 1.0, " ", f" {element}{k + 1} ", k, element))
        chain.add(residue)
    for chain_id, residues in (extra or {}).items():
        chain = Chain(chain_id)
        model.add(chain)
        for number, (resname, atoms) in enumerate(residues, 1):
            residue = Residue((" ", number, " "), resname, " ")
            for k, (atom_name, element, xyz) in enumerate(atoms):
                residue.add(Atom(atom_name, np.array(xyz, dtype=float), 70.0, 1.0, " ", f" {atom_name} ", k, element))
            chain.add(residue)
    writer = MMCIFIO()
    writer.set_structure(structure)
    path = STORE / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    writer.save(str(tmp))
    path.write_bytes(gzip.compress(tmp.read_bytes()))
    tmp.unlink()


elements0 = [a.GetSymbol() for a in mol0.GetAtoms()]
elements1 = [a.GetSymbol() for a in mol1.GetAtoms()]


def make_context(rel, smiles_by_chain, substrate_form="amp"):
    chains = (ChainInfo("A", "protein", 0), ChainInfo("B", "protein", 1), ChainInfo("K", "substrate", 0), ChainInfo("L", "substrate", 1))
    job = JobInfo(1, substrate_form, PHE_ETHYL, smiles_by_chain, chains)
    return bm.StructureContext(StructureInfo(1, rel, job))


def expected(points, ligand, indices, cutoff=4.0):
    """Brute force: the residues (one atom each) within `cutoff` (4 A) of the given ligand atoms."""
    if not indices:
        return set()
    distances = np.linalg.norm(points[:, None, :] - ligand[None, list(indices), :], axis=2).min(axis=1)
    return {k for k, d in enumerate(distances) if d <= cutoff}


write_structure("site-test/two-sites.cif.gz", {"K": (elements0, coords0), "L": (elements1, coords1)}, {"A": points_a, "B": points_b})
ctx = make_context("site-test/two-sites.cif.gz", {"K": PHE_ETHYL, "L": smiles1})
sites = structure_sites(ctx)
check("two sites, in the order of the substrate chains, each in its own protein chain", [(s.ligand_chain, s.protein_chain) for s in sites.sites] == [("K", "A"), ("L", "B")], [(s.ligand_chain, s.protein_chain) for s in sites.sites])
check("the protein has the 65 + 1 residues as atoms (the ligands and nothing else are left out)", len(sites.protein.residue_labels) == 66 and len(sites.protein.coordinates) == 66)
check("the sites are cached on the context (made once per structure)", structure_sites(ctx) is sites)

all_points = np.vstack([points_a, points_b])  # residue index: chain A first, then B
labels = ["A:%d ALA" % k for k in range(1, 41)] + ["B:%d ALA" % k for k in range(1, 27)]
value_side, detail_side = bm.REGISTRY[NAMES[0]].function(ctx)
value_ade, detail_ade = bm.REGISTRY[NAMES[1]].function(ctx)
exp_side = [sorted(expected(all_points, coords0, parts0["side_chain"])), sorted(expected(all_points, coords1, parts1["side_chain"]))]
exp_ade = [sorted(expected(all_points, coords0, parts0["adenylate"])), sorted(expected(all_points, coords1, parts1["adenylate"]))]
check("(the made-up pocket is a real test: the sites and the parts differ and nothing is empty)", len({len(exp_side[0]), len(exp_side[1])}) == 2 and exp_side[0] != exp_ade[0] and all(exp_side) and all(exp_ade), (exp_side, exp_ade))
check("side-chain contacts: the mean over the two sites, equal to a brute-force count", value_side == np.mean([len(e) for e in exp_side]) and detail_side["sites"] == [len(e) for e in exp_side], (value_side, detail_side["sites"], [len(e) for e in exp_side]))
check("... with the residues of each site in the detail", detail_side["residues"] == [[labels[i] for i in e] for e in exp_side])
check("... the residue of the other protein chain that touches the pocket counts", labels.index("B:26 ALA") in exp_side[0] and "B:26 ALA" in detail_side["residues"][0])
check("adenylate contacts: the same for the adenylate part", value_ade == np.mean([len(e) for e in exp_ade]) and detail_ade["sites"] == [len(e) for e in exp_ade], (value_ade, detail_ade["sites"]))
check("the second chain (another atom order) is read with its own SMILES: its counts are those of its atoms", detail_side["sites"][1] == len(exp_side[1]))
# the clash cutoff: three protein atoms 2.5, 3.5 and 6 A from a side-chain atom of site 0 (the other site is far away from everything)
side_indices = sorted(parts0["side_chain"])
side_atom = max((coords0[i] for i in side_indices), key=lambda xyz: np.linalg.norm(xyz - coords0.mean(axis=0)))  # the outermost side-chain atom
outward = (side_atom - coords0.mean(axis=0)) / np.linalg.norm(side_atom - coords0.mean(axis=0))  # away from the ligand: no other atom is nearer
probes = np.array([side_atom + 2.5 * outward, side_atom + 3.5 * outward, side_atom + 6.0 * outward])
write_structure("site-test/clash.cif.gz", {"K": (elements0, coords0), "L": (elements1, coords1 + np.array([5000.0, 0, 0]))}, {"A": probes, "B": np.array([[3000.0, 0, 0]])})
ctx_clash = make_context("site-test/clash.cif.gz", {"K": PHE_ETHYL, "L": smiles1})
value_clash, detail_clash = clash.function(ctx_clash)
value_touch, detail_touch = bm.REGISTRY["sidechain_pocket_contacts"].function(ctx_clash)
clash_labels = structure_sites(ctx_clash).protein.residue_labels
exp_clash = sorted(expected(probes, coords0, parts0["side_chain"], 2.9))
exp_touch = sorted(expected(probes, coords0, parts0["side_chain"], 4.0))
check("clashes: only the residue within 2.9 A, fewer than the contacts within 4 A (the made-up pocket tells them apart)", exp_clash == [0] and exp_touch == [0, 1], (exp_clash, exp_touch))
check("... the count is the brute-force count for the 2.9 A cutoff, the mean over the sites, with the residues in the detail",
      detail_clash["sites"] == [len(exp_clash), 0] and value_clash == len(exp_clash) / 2 and detail_clash["residues"] == [[clash_labels[i] for i in exp_clash], []], (detail_clash, exp_clash))
check("... and the contacts of the same structure still use 4 A (not the clash cutoff)", detail_touch["sites"] == [len(exp_touch), 0] and detail_touch["residues"][0] == [clash_labels[i] for i in exp_touch], (detail_touch, exp_touch))
value_clash_real, detail_clash_real = clash.function(ctx)
check("on the two-site pocket: the clashes are the brute-force 2.9 A residues of each site, a subset of the contacts",
      detail_clash_real["sites"] == [len(expected(all_points, coords0, parts0["side_chain"], 2.9)), len(expected(all_points, coords1, parts1["side_chain"], 2.9))]
      and all(set(c) <= set(t) for c, t in zip(detail_clash_real["residues"], detail_side["residues"])), detail_clash_real["sites"])

write_structure("site-test/wrong.cif.gz", {"K": (elements0, coords0), "L": (elements1, coords1)}, {"A": points_a, "B": points_b})
wrong = make_context("site-test/wrong.cif.gz", {"K": PHE_ETHYL, "L": PHE_ETHYL})  # chain L read with chain K's atom order
check("a ligand chain that does not follow its SMILES is refused (not silently mismatched)", raises(lambda c: structure_sites(c), wrong, text="atom order"))

far = np.vstack([points_b[:-1]])
write_structure("site-test/far.cif.gz", {"K": (elements0, coords0), "L": (elements1, coords1 + np.array([5000.0, 0, 0]))}, {"A": points_a, "B": far})
ctx_far = make_context("site-test/far.cif.gz", {"K": PHE_ETHYL, "L": smiles1})
value_far, detail_far = bm.REGISTRY[NAMES[0]].function(ctx_far)
check("a ligand that touches nothing has 0 contacts (a value, not a failure) and stays assigned to its protomer's chain",
      detail_far["sites"][1] == 0 and structure_sites(ctx_far).sites[1].protein_chain == "B" and value_far == detail_far["sites"][0] / 2, detail_far)

# the helpers that average the sites
check("site_mean and site_result: mean, whole numbers kept small in the detail", site_mean([5, 8]) == 6.5 and site_result([5, 8.0], x=1) == (6.5, {"sites": [5, 8], "x": 1}) and site_result([1.23456, 2])[1]["sites"] == [1.235, 2])

# ---------------------------------------------------------------- real structures: the first 6 amp structures
with Session(engine) as s:
    ids = [i for (i,) in s.execute(select(BoltzStructure.id).join(BoltzPrediction).join(BoltzJob).where(BoltzStructure.model_index == 0, BoltzJob.substrate_form == "amp").order_by(BoltzStructure.id).limit(6))]
    paths = [s.get(BoltzStructure, i).structure_path for i in ids]
for rel in paths:
    (STORE / rel).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REAL_STORE / rel, STORE / rel)
t0 = time.time()
with Session(engine) as s:
    report = bm.compute_metrics(s, NAMES, limit=6, log=lambda msg: None)
elapsed = time.time() - t0
by = {r.name: r for r in report.runs}
check("6 real structures: both metrics calculated, none failed", all(by[n].computed == 6 and by[n].failed == 0 and by[n].state == "new" for n in NAMES) and not report.failures, (report.runs, report.failures))
check(f"fast enough to run over thousands of structures ({elapsed / 6:.2f} s per structure including start-up)", elapsed / 6 < 5, elapsed)
with Session(engine) as s:
    metric = {r.name: r for r in s.scalars(select(BoltzMetric))}
    rows = {n: {r.structure_id: r for r in s.scalars(select(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == metric[n].id))} for n in NAMES}
    check("a value per structure, the mean of two sites, whole sites in the detail",
          all(set(rows[n]) == set(ids) and all(len(r.detail["sites"]) == 2 and abs(r.value - sum(r.detail["sites"]) / 2) < 1e-9 for r in rows[n].values()) for n in NAMES))
    check("the metric definitions are stored (unit, level, parameters)", all(metric[n].unit == "residues" and metric[n].level == "structure" and metric[n].parameters["cutoff_a"] == 4.0 for n in NAMES))
    check("the contacts are plausible (a pocket: some side-chain residues and about 10 to 25 around the adenylate)",
          all(1 <= r.value <= 40 for r in rows[NAMES[0]].values()) and all(5 <= r.value <= 40 for r in rows[NAMES[1]].values()), [(r.value, rows[NAMES[1]][i].value) for i, r in rows[NAMES[0]].items()])
    check("the stored detail is small (under 600 bytes)", all(len(str(r.detail)) < 600 for n in NAMES for r in rows[n].values()), max(len(str(r.detail)) for r in rows[NAMES[0]].values()))
    # an independent check against the existing metric, which looks at the first site's whole ligand
    agree, partition = [], []
    for i, rel in zip(ids, paths):
        info = StructureInfo.from_row(s.get(BoltzStructure, i))
        c = bm.StructureContext(info)
        old = bm.REGISTRY["ligand_pocket_contacts"].function(c)[1]["residues"]
        st = structure_sites(c)
        site0 = st.sites[0]
        union = set()
        for part in ("backbone", "side_chain", "adenylate"):
            union |= {st.protein.residue_labels[k] for k in st.protein.residues_near(site0.part_coordinates(part))}
        agree.append(union == set(old))
        side = {st.protein.residue_labels[k] for k in st.protein.residues_near(site0.part_coordinates("side_chain"))}
        partition.append(side <= set(old) and set(rows[NAMES[0]][i].detail["residues"][0]) == side)
    check("the residues near the three parts together are exactly those of ligand_pocket_contacts (site 0): the parts partition the ligand", all(agree), agree)
    check("the side-chain residues stored for site 0 are a subset of the whole ligand's", all(partition), partition)
    n_pair = s.query(BoltzPairMetric).filter(BoltzPairMetric.metric_id == metric[NAMES[0]].id).count()
    check("a structure metric has no pair rows (its values stay per structure)", n_pair == 0)

con = sqlite3.connect(DB)
n_amp = con.execute("select count(*) from boltz_structure s join boltz_prediction p on p.id=s.prediction_id join boltz_job j on j.id=p.job_id where s.model_index=0 and j.substrate_form='amp'").fetchone()[0]
con.close()
with Session(engine) as s:
    again = bm.compute_metrics(s, NAMES, dry_run=True, log=lambda msg: None)
check("nothing is calculated twice: the 6 are done, only the other amp structures are still to do", all(r.state == "current" and r.todo == n_amp - 6 for r in again.runs), [(r.state, r.todo) for r in again.runs])

# ================================================================ Plan 2: burial, atom contacts, residue classes, free volume
PLAN2 = ["sidechain_buried_area_apolar", "sidechain_buried_area_polar", "sidechain_buried_fraction", "sidechain_atom_contacts",
         "sidechain_contacts_aromatic", "sidechain_contacts_aliphatic", "sidechain_contacts_polar", "sidechain_contacts_charged", "sidechain_free_volume"]
UNITS = {"sidechain_buried_area_apolar": "A^2", "sidechain_buried_area_polar": "A^2", "sidechain_buried_fraction": "fraction", "sidechain_atom_contacts": "atom pairs",
         "sidechain_contacts_aromatic": "residues", "sidechain_contacts_aliphatic": "residues", "sidechain_contacts_polar": "residues",
         "sidechain_contacts_charged": "residues", "sidechain_free_volume": "A^3"}
check("the nine Plan 2 metrics are registered for amp jobs, per structure, at version 1, with their units",
      all(n in bm.REGISTRY and bm.REGISTRY[n].forms == ("amp",) and bm.REGISTRY[n].level == "structure" and bm.REGISTRY[n].version == 1 and bm.REGISTRY[n].unit == UNITS[n] for n in PLAN2))
check("every metric says in its parameters that it is the mean of the two sites", all(bm.REGISTRY[n].parameters["sites"] == "mean of the two active sites" for n in PLAN2))

# ---- the surface: against Biopython's ShrakeRupley
bio_sphere = ShrakeRupley(n_points=200)._sphere
check("the points on the sphere are those of Biopython (golden spiral)", np.allclose(surface.sphere_points(200), bio_sphere, atol=1e-6))
check("the radii are Biopython's (Bondi) for the elements of the structures", all(abs(surface.RADII_A[e] - ShrakeRupley().radii_dict[e]) < 1e-9 for e in ("C", "N", "O", "P", "S", "MG", "F", "CL", "BR", "I")))


def bio_atom_sasa(elements, coordinates):
    """Biopython's SASA per atom of a list of atoms (the reference)."""
    structure = Structure("b")
    model = Model(0)
    structure.add(model)
    chain = Chain("A")
    model.add(chain)
    residue = Residue((" ", 1, " "), "UNK", " ")
    for k, (element, xyz) in enumerate(zip(elements, coordinates)):
        residue.add(Atom(f"X{k}", np.array(xyz, dtype=float), 0.0, 1.0, " ", f"X{k}", k, element))
    chain.add(residue)
    ShrakeRupley(probe_radius=1.4, n_points=200, radii_dict=surface.RADII_A).compute(structure, level="A")
    return np.array([atom.sasa for atom in structure.get_atoms()])


check("a lone atom has the area of the sphere of its radius + probe", abs(surface.sasa(np.zeros((1, 3)), np.array([1.7]), [0])[0] - 4 * np.pi * (1.7 + 1.4) ** 2) < 1e-9)
two = surface.sasa(np.array([[0.0, 0, 0], [1.0, 0, 0]]), np.array([1.7, 1.7]), [0, 1])
check("two atoms 1 A apart hide part of each other: the area is symmetric and smaller than alone", abs(two[0] - two[1]) < 1e-6 and two[0] < 4 * np.pi * (1.7 + 1.4) ** 2 - 1)
cluster = np.random.default_rng(9).normal(scale=4.0, size=(150, 3))
cluster_elements = np.random.default_rng(10).choice(["C", "N", "O", "S", "P"], size=150)
mine = surface.sasa(cluster, surface.radii_of(cluster_elements), list(range(150)))
reference = bio_atom_sasa(cluster_elements, cluster)
check("sasa of 150 random atoms equals Biopython atom by atom", np.allclose(mine, reference, rtol=1e-4, atol=1e-3), np.abs(mine - reference).max())
check("only the subject atoms get an area, in the order asked, and the others still hide", np.allclose(surface.sasa(cluster, surface.radii_of(cluster_elements), [7, 3]), mine[[7, 3]]))

# ---- a made-up dimer with a dense pocket around each ligand (a polar side chain: a phenol)
TYR_ETHYL = "N[C@@H](Cc1ccc(O)cc1)C(=O)OP(=O)([O-])OCC"
tyr = Chem.MolFromSmiles(TYR_ETHYL)
tyr_h = Chem.AddHs(tyr)
AllChem.EmbedMolecule(tyr_h, randomSeed=21)
tyr_coords = np.array(Chem.RemoveHs(tyr_h).GetConformer().GetPositions())
tyr_elements = [a.GetSymbol() for a in tyr.GetAtoms()]
tyr_parts = moieties_of(TYR_ETHYL)
tyr_side = list(tyr_parts.side_chain)
check("(the phenol case has a polar and an apolar side-chain atom)", any(tyr_elements[i] == "O" for i in tyr_side) and any(tyr_elements[i] == "C" for i in tyr_side))
tyr_coords1 = tyr_coords + np.array([200.0, 0.0, 0.0])
rp = np.random.default_rng(5)


def shell(centre, n, lo, hi):
    vectors = rp.normal(size=(n, 3))
    return centre + vectors / np.linalg.norm(vectors, axis=1, keepdims=True) * rp.uniform(lo, hi, size=(n, 1))


NAMES20 = ["ALA", "ARG", "ASN", "ASP", "CYS", "GLN", "GLU", "GLY", "HIS", "ILE", "LEU", "LYS", "MET", "PHE", "PRO", "SER", "THR", "TRP", "TYR", "VAL"]
while True:
    pa = shell(tyr_coords.mean(axis=0), 450, 4.5, 8.5)
    pb = shell(tyr_coords1.mean(axis=0), 380, 4.5, 8.5)
    if not near_cutoff(pa, tyr_coords[tyr_side]) and not near_cutoff(pb, tyr_coords1[tyr_side]):
        break
names_a = [NAMES20[(k * 7) % 20] for k in range(len(pa))]
names_b = [NAMES20[(k * 3 + 1) % 20] for k in range(len(pb))]
write_structure("plan2/dense.cif.gz", {"K": (tyr_elements, tyr_coords), "L": (tyr_elements, tyr_coords1)}, {"A": pa, "B": pb}, {"A": names_a, "B": names_b})
ctx2 = make_context("plan2/dense.cif.gz", {"K": TYR_ETHYL, "L": TYR_ETHYL})
allp = np.vstack([pa, pb])
allnames = names_a + names_b
ligands = [tyr_coords, tyr_coords1]
polar_mask = np.array([tyr_elements[i] in ("N", "O") for i in tyr_side])

# burial against Biopython on the same atoms (complex and isolated)
exp_buried = []
for site_coords in ligands:
    iso = bio_atom_sasa(tyr_elements, site_coords)[tyr_side]
    pocket = bio_atom_sasa(tyr_elements + ["C"] * len(allp), np.vstack([site_coords, allp]))[tyr_side]
    buried = iso - pocket
    exp_buried.append((buried[~polar_mask].sum(), buried[polar_mask].sum(), iso.sum()))
v_apolar, d_apolar = bm.REGISTRY["sidechain_buried_area_apolar"].function(ctx2)
v_polar, d_polar = bm.REGISTRY["sidechain_buried_area_polar"].function(ctx2)
v_frac, d_frac = bm.REGISTRY["sidechain_buried_fraction"].function(ctx2)
check("(the pocket really hides part of the side chain, and of a polar atom)", all(0 < e[0] < e[2] and e[1] > 0 for e in exp_buried), exp_buried)
check("buried apolar area equals Biopython (isolated minus in the pocket), for both sites and as their mean",
      np.allclose(d_apolar["sites"], [e[0] for e in exp_buried], atol=0.01) and abs(v_apolar - np.mean([e[0] for e in exp_buried])) < 0.01, (d_apolar, exp_buried))
check("buried polar area equals Biopython", np.allclose(d_polar["sites"], [e[1] for e in exp_buried], atol=0.01) and abs(v_polar - np.mean([e[1] for e in exp_buried])) < 0.01, (d_polar, exp_buried))
check("buried fraction = buried / isolated per site, the isolated areas are in the detail",
      np.allclose(d_frac["sites"], [(e[0] + e[1]) / e[2] for e in exp_buried], atol=1e-3) and np.allclose(d_frac["isolated"], [e[2] for e in exp_buried], atol=0.1) and 0 <= v_frac <= 1, (d_frac, exp_buried))
write_structure("plan2/alone.cif.gz", {"K": (tyr_elements, tyr_coords), "L": (tyr_elements, tyr_coords1)}, {"A": np.array([[1000.0, 0, 0]]), "B": np.array([[1000.0, 50, 0]])})
alone = make_context("plan2/alone.cif.gz", {"K": TYR_ETHYL, "L": TYR_ETHYL})
check("a side chain with nothing around it has nothing buried (0 area, 0 fraction: a value, not a failure)",
      bm.REGISTRY["sidechain_buried_area_apolar"].function(alone)[0] == 0 and bm.REGISTRY["sidechain_buried_fraction"].function(alone)[0] == 0)

# atom contacts and the classes, brute force
exp_pairs, exp_closest = [], []
for site_coords in ligands:
    distances = np.linalg.norm(site_coords[tyr_side][:, None, :] - allp[None, :, :], axis=2)
    exp_pairs.append(int((distances <= 4.0).sum()))
    exp_closest.append(round(float(distances.min()), 2))
v_pairs, d_pairs = bm.REGISTRY["sidechain_atom_contacts"].function(ctx2)
check("atom contacts: the pairs within 4 A (mean over the sites) and the closest distance of each site, equal to brute force",
      d_pairs["sites"] == exp_pairs and v_pairs == np.mean(exp_pairs) and d_pairs["closest"] == exp_closest and all(p > 0 for p in exp_pairs), (d_pairs, exp_pairs, exp_closest))
class_values, class_sites = {}, {}
for name in pcm.RESIDUE_CLASSES:
    class_values[name], detail = bm.REGISTRY[f"sidechain_contacts_{name}"].function(ctx2)
    class_sites[name] = detail["sites"]
exp_class_sites = {name: [] for name in pcm.RESIDUE_CLASSES}
for site_coords in ligands:
    near_residues = expected(allp, site_coords, tyr_side)
    for name, members in pcm.RESIDUE_CLASSES.items():
        exp_class_sites[name].append(sum(1 for k in near_residues if allnames[k] in members))
check("residue classes: the contacting residues of each site in the four classes, equal to brute force", class_sites == exp_class_sites and all(sum(v) > 0 for v in exp_class_sites.values()), (class_sites, exp_class_sites))
total_contacts = bm.REGISTRY["sidechain_pocket_contacts"].function(ctx2)[0]
check("the four classes add up to sidechain_pocket_contacts; they are disjoint and cover the 20 amino acids",
      abs(sum(class_values.values()) - total_contacts) < 1e-9 and sorted(sum((list(v) for v in pcm.RESIDUE_CLASSES.values()), [])) == sorted(NAMES20))
write_structure("plan2/odd.cif.gz", {"K": (tyr_elements, tyr_coords), "L": (tyr_elements, tyr_coords1)}, {"A": pa, "B": pb}, {"A": ["MSE"] * len(pa), "B": names_b})
odd = make_context("plan2/odd.cif.gz", {"K": TYR_ETHYL, "L": TYR_ETHYL})
check("a residue that is not one of the 20 amino acids is a clear failure, not a silent miss", raises(lambda c: bm.REGISTRY["sidechain_contacts_polar"].function(c), odd, text="not one of the 20"))

# free volume: the grid version against a slow, direct implementation of the same definition
DIRECTIONS = cavity._DIRECTIONS


def brute_free_volume(side, ligand, ligand_elements, env_coordinates, env_elements):
    env_radii, lig_radii = surface.radii_of(env_elements), surface.radii_of(ligand_elements)
    low, high = side.min(axis=0) - cavity.REGION_A, side.max(axis=0) + cavity.REGION_A
    axes = [np.arange(np.ceil(l / cavity.SPACING_A) * cavity.SPACING_A, h, cavity.SPACING_A) for l, h in zip(low, high)]
    everything = np.vstack([env_coordinates, ligand])
    steps = np.arange(1.0, 10.0 + 1e-9, 1.0)[:, None]
    count = 0
    for x in axes[0]:
        for y in axes[1]:
            for z in axes[2]:
                p = np.array([x, y, z])
                if np.linalg.norm(side - p, axis=1).min() > cavity.REGION_A:
                    continue
                if (np.linalg.norm(env_coordinates - p, axis=1) < env_radii + 1.4).any() or (np.linalg.norm(ligand - p, axis=1) < lig_radii + 1.4).any():
                    continue
                blocked = 0
                for d in DIRECTIONS:
                    samples = p + d[None, :] * steps
                    if (np.linalg.norm(samples[:, None, :] - everything[None, :, :], axis=2) <= 1.6).any():
                        blocked += 1
                count += blocked >= cavity.MIN_BLOCKED_RAYS
    return count * cavity.SPACING_A ** 3, count


carbon = lambda n: np.array(["C"] * n)
# a closed hull of atoms 7 to 8 A from every ligand atom (empty, enclosed space inside it), for the free volume: the pocket above is
# too tight to leave room for a probe
def hull_around(coordinates, seed):
    r = np.random.default_rng(seed)
    candidates = coordinates.mean(axis=0) + r.uniform(-16, 16, size=(9000, 3))
    nearest = np.linalg.norm(candidates[:, None, :] - coordinates[None, :, :], axis=2).min(axis=1)
    return candidates[(nearest >= 7.0) & (nearest <= 8.0)]


ha, hb = hull_around(tyr_coords, 1), hull_around(tyr_coords1, 2)
write_structure("plan2/hull.cif.gz", {"K": (tyr_elements, tyr_coords), "L": (tyr_elements, tyr_coords1)}, {"A": ha, "B": hb})
ctx3 = make_context("plan2/hull.cif.gz", {"K": TYR_ETHYL, "L": TYR_ETHYL})
env0 = Environment(ha, carbon(len(ha)))
volume0, n0 = cavity.free_volume(tyr_coords[tyr_side], tyr_coords, surface.radii_of(tyr_elements), env0)
brute_volume0, brute_n0 = brute_free_volume(tyr_coords[tyr_side], tyr_coords, tyr_elements, ha, ["C"] * len(ha))
check("free volume: the grid version counts the same points as a direct implementation of the definition", n0 == brute_n0 and abs(volume0 - brute_volume0) < 1e-9, (n0, brute_n0))
check("(a dense pocket gives a non-zero volume, so that check is not trivial)", n0 > 0, n0)
half = ha[ha[:, 0] < tyr_coords[:, 0].mean()]
volume_open, _ = cavity.free_volume(tyr_coords[tyr_side], tyr_coords, surface.radii_of(tyr_elements), Environment(half, carbon(len(half))))
check("a pocket that is open on one side encloses less space than the closed one", volume_open < volume0, (volume_open, volume0))
volume_none, n_none = cavity.free_volume(tyr_coords[tyr_side], tyr_coords, surface.radii_of(tyr_elements), Environment(np.array([[1000.0, 0, 0]]), carbon(1)))
check("with nothing around the side chain the free volume is 0 (nothing encloses it)", volume_none == 0 and n_none == 0)
v_free, d_free = bm.REGISTRY["sidechain_free_volume"].function(ctx3)
# the structure file keeps 3 decimals, so the direct calls use the coordinates as read back from it (a grid point on the edge could flip)
sites3 = structure_sites(ctx3)
direct = [cavity.free_volume(s.part_coordinates("side_chain"), s.coordinates, surface.radii_of(s.elements), Environment(sites3.protein.coordinates, sites3.protein.elements))[0] for s in sites3.sites]
# (a site's environment in the metric holds the atoms of both chains; the other chain is 200 A away and changes nothing)
check("the metric is the mean of the two sites' free volume, with the volume of each in the detail", np.allclose(d_free["sites"], [round(v, 3) for v in direct], atol=1e-3) and abs(v_free - np.mean(direct)) < 1e-3 and all(v > 0 for v in direct), (d_free, direct))
shifted = cavity.free_volume(tyr_coords[tyr_side] + 3.0, tyr_coords + 3.0, surface.radii_of(tyr_elements), Environment(ha + 3.0, carbon(len(ha))))[1]
check("the grid is a lattice at multiples of the spacing: moving the system by a multiple of the spacing gives the same count", shifted == n0, (shifted, n0))

# ---- real structures: the nine on the first 6 amp structures, and burial against Biopython with the tRNA and Mg2+ in the environment
t0 = time.time()
with Session(engine) as s:
    report2 = bm.compute_metrics(s, PLAN2, limit=6, log=lambda msg: None)
elapsed2 = time.time() - t0
by2 = {r.name: r for r in report2.runs}
check("6 real structures: all nine new metrics calculated, none failed", all(by2[n].computed == 6 and by2[n].failed == 0 for n in PLAN2) and not report2.failures, (report2.runs, report2.failures))
check(f"fast enough to run over thousands of structures ({elapsed2 / 6:.2f} s per structure for the new metrics, including start-up)", elapsed2 / 6 < 5, elapsed2)
with Session(engine) as s:
    metric = {r.name: r for r in s.scalars(select(BoltzMetric))}
    vals = {n: {r.structure_id: r for r in s.scalars(select(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == metric[n].id))} for n in PLAN2 + NAMES}
    check("a value per structure, the mean of two sites, in the detail",
          all(set(vals[n]) == set(ids) and all(len(r.detail["sites"]) == 2 and abs(r.value - sum(r.detail["sites"]) / 2) < 1e-2 for r in vals[n].values()) for n in PLAN2))
    check("real structures: the four classes add up to sidechain_pocket_contacts", all(abs(sum(vals[f"sidechain_contacts_{c}"][i].value for c in pcm.RESIDUE_CLASSES) - vals["sidechain_pocket_contacts"][i].value) < 1e-9 for i in ids))
    check("real structures: areas are non-negative, the fraction is between 0 and 1, the volume is finite, contacts are plausible",
          all(vals["sidechain_buried_area_apolar"][i].value >= 0 and vals["sidechain_buried_area_polar"][i].value >= 0 and 0 <= vals["sidechain_buried_fraction"][i].value <= 1
              and 0 <= vals["sidechain_free_volume"][i].value < 500 and 5 <= vals["sidechain_atom_contacts"][i].value <= 200 for i in ids),
          [(vals["sidechain_buried_fraction"][i].value, vals["sidechain_free_volume"][i].value) for i in ids])
    check("the stored detail stays small (under 400 bytes)", all(len(str(r.detail)) < 400 for n in PLAN2 for r in vals[n].values()), max(len(str(r.detail)) for n in PLAN2 for r in vals[n].values()))
    # burial against Biopython on the whole real structure: protein + tRNA + Mg2+ + the site's ligand
    info = StructureInfo.from_row(s.get(BoltzStructure, ids[0]))
    c0 = bm.StructureContext(info)
    st0 = structure_sites(c0)
    keep = list(c0.chain_ids("protein")) + list(c0.chain_ids("trna")) + list(c0.chain_ids("mg"))
    env_atoms = [a for chain_id in keep for a in c0.model[chain_id].get_atoms()]
    site0 = st0.sites[0]
    ligand_atoms = list(c0.model[site0.ligand_chain].get_atoms())
    elements_all = [a.element.upper() for a in ligand_atoms + env_atoms]
    coords_all = np.array([a.coord for a in ligand_atoms + env_atoms])
    n_lig = len(ligand_atoms)
    side0 = list(site0.moieties.side_chain)
    pocket_bio = bio_atom_sasa(elements_all, coords_all)[:n_lig][side0]
    iso_bio = bio_atom_sasa([a.element.upper() for a in ligand_atoms], np.array([a.coord for a in ligand_atoms]))[side0]
    polar0 = np.array([site0.elements[i] in ("N", "O") for i in side0])
    bio_buried = iso_bio - pocket_bio
    stored_apolar = vals["sidechain_buried_area_apolar"][ids[0]].detail["sites"][0]
    stored_polar = vals["sidechain_buried_area_polar"][ids[0]].detail["sites"][0]
    check("a real structure: buried apolar / polar area of site 0 equal Biopython on protein + tRNA + Mg2+ + ligand",
          abs(stored_apolar - bio_buried[~polar0].sum()) < 0.01 and abs(stored_polar - bio_buried[polar0].sum()) < 0.01, (stored_apolar, bio_buried[~polar0].sum(), stored_polar, bio_buried[polar0].sum()))
    check("(the environment of a real structure includes the tRNA and the Mg2+ atoms)", len(st0.environment.coordinates) > len(st0.protein.coordinates) and "MG" in set(st0.environment.elements))


# ================================================================ Plan 3: polar fit
P3 = ["sidechain_polar_contacts", "sidechain_unsatisfied_polar"]
check("the two Plan 3 metrics are registered for amp jobs, per structure, at version 1, with their units",
      all(bm.REGISTRY[n].forms == ("amp",) and bm.REGISTRY[n].level == "structure" and bm.REGISTRY[n].version == 1 for n in P3)
      and bm.REGISTRY[P3[0]].unit == "atom pairs" and bm.REGISTRY[P3[1]].unit == "atoms")
check("their parameters name the distance, the partners and the mean over the sites", all(bm.REGISTRY[n].parameters["max_distance_a"] == 3.5 and bm.REGISTRY[n].parameters["sites"] == "mean of the two active sites" for n in P3)
      and bm.REGISTRY[P3[1]].parameters["buried_below"] == 0.2)


def side_polar(smiles):
    flagged = set(polar_atoms_of(smiles))
    return [i for i in moieties_of(smiles).side_chain if i in flagged]


mol_of = lambda smiles: Chem.MolFromSmiles(smiles)
check("a phenol: its oxygen is the one polar side-chain atom", [mol_of(TYR_ETHYL).GetAtomWithIdx(i).GetSymbol() for i in side_polar(TYR_ETHYL)] == ["O"])
check("a Phe-like side chain has no polar atom", side_polar(PHE_ETHYL) == [])
check("Boc-aminohexanoyl: the ester oxygen, the carbonyl oxygen and the carbamate nitrogen", side_polar(BOC_AHX) == [4, 6, 7], side_polar(BOC_AHX))
AZIDE = "[N-]=[N+]=Nc1ccc(C[C@H]([NH3+])C(=O)OP(=O)([O-])OCC)cc1"
NITRO = "O=[N+]([O-])c1ccc(C[C@H](N)C(=O)OP(=O)([O-])OCC)cc1"
FLUORO = "N[C@@H](Cc1cccc(F)c1)C(=O)OP(=O)([O-])OCC"
check("an azide and a nitro group are not hydrogen-bonding atoms for RDKit, and a fluorine is not counted (N and O only)", side_polar(AZIDE) == [] and side_polar(NITRO) == [] and side_polar(FLUORO) == [])
check("the alpha amine and the phosphate are polar atoms of the molecule but not of the side chain", 0 in polar_atoms_of(PHE_ETHYL) and 0 not in side_polar(PHE_ETHYL) and len(polar_atoms_of(PHE_ETHYL)) > 0)
check("the flags are cached by SMILES", polar_atoms_of(TYR_ETHYL) is polar_atoms_of(TYR_ETHYL))

# ---- made-up pockets around the phenol oxygen of the tyrosine-like ligand
oxygen = [i for i in tyr_side if tyr_elements[i] == "O"][0]
away = tyr_coords[oxygen] - tyr_coords.mean(axis=0)
away /= np.linalg.norm(away)
sideways = np.cross(away, [0.0, 0.0, 1.0])
sideways /= np.linalg.norm(sideways)
cage = lambda centre: centre + 3.8 * surface.sphere_points(150)  # carbon atoms all around an atom, 3.8 A away: it is buried


def polar_pocket(centre):
    """chain atoms: the cage, then a partner O at 3.0 A, a partner N at 3.3 A, an O at 3.9 A (too far) and a C at 2.9 A (not a partner)."""
    points = np.vstack([cage(centre), centre + 3.0 * away, centre + 3.3 * sideways, centre - 3.9 * away, centre + 2.9 * np.cross(away, sideways)])
    return points, ["C"] * 150 + ["O", "N", "O", "C"]


points_p0, elements_p0 = polar_pocket(tyr_coords[oxygen])  # site 0: buried, two partners
points_p1 = cage(tyr_coords1[oxygen])  # site 1: buried, no partner
elements_p1 = ["C"] * 150
write_structure("plan3/pockets.cif.gz", {"K": (tyr_elements, tyr_coords), "L": (tyr_elements, tyr_coords1)}, {"A": points_p0, "B": points_p1}, None, {"A": elements_p0, "B": elements_p1})
ctx_p = make_context("plan3/pockets.cif.gz", {"K": TYR_ETHYL, "L": TYR_ETHYL})
bio_ratio = []  # whether the oxygen is buried, by Biopython
for site_coords, points, elements in ((tyr_coords, points_p0, elements_p0), (tyr_coords1, points_p1, elements_p1)):
    iso = bio_atom_sasa(tyr_elements, site_coords)[oxygen]
    pocket = bio_atom_sasa(tyr_elements + elements, np.vstack([site_coords, points]))[oxygen]
    bio_ratio.append(pocket / iso)
check("(the made-up pockets bury the oxygen: at most 20 % of its isolated surface is left, by Biopython)", all(r <= 0.2 for r in bio_ratio) and bio_ratio[0] < 0.2, bio_ratio)
v_contacts, d_contacts = bm.REGISTRY[P3[0]].function(ctx_p)
v_unsat, d_unsat = bm.REGISTRY[P3[1]].function(ctx_p)
check("polar contacts: the O at 3.0 A and the N at 3.3 A count, the O at 3.9 A and the carbon at 2.9 A do not (site 0: 2, site 1: 0)",
      d_contacts["sites"] == [2, 0] and v_contacts == 1.0 and d_contacts["n_polar"] == 1, d_contacts)
check("unsatisfied polar atoms: the buried oxygen with partners is satisfied (site 0), the one without is not (site 1)", d_unsat["sites"] == [0, 1] and v_unsat == 0.5 and d_unsat["n_polar"] == 1, d_unsat)
write_structure("plan3/exposed.cif.gz", {"K": (tyr_elements, tyr_coords), "L": (tyr_elements, tyr_coords1)}, {"A": np.array([[1000.0, 0, 0]]), "B": np.array([[1000.0, 50, 0]])}, None, {"A": ["C"], "B": ["C"]})
ctx_e = make_context("plan3/exposed.cif.gz", {"K": TYR_ETHYL, "L": TYR_ETHYL})
check("a polar atom that is exposed (nothing around it) is not unsatisfied, and has no contacts", bm.REGISTRY[P3[1]].function(ctx_e)[0] == 0 and bm.REGISTRY[P3[0]].function(ctx_e)[0] == 0)
v0, d0 = bm.REGISTRY[P3[0]].function(ctx)  # the Phe-like case of Plan 1: no polar side-chain atom
v1, d1 = bm.REGISTRY[P3[1]].function(ctx)
check("a side chain without a polar atom: both metrics are 0 (a value, not a failure) and the detail says why", (v0, v1) == (0.0, 0.0) and d0["n_polar"] == 0 and d1["n_polar"] == 0 and d0["sites"] == [0, 0], (d0, d1))
check("the second chain's own SMILES decides its polar atoms (another atom order gives the same count)",
      len(side_polar(smiles1)) == 0 and len([i for i in moieties_of(smiles1).side_chain if i in set(polar_atoms_of(smiles1))]) == len(side_polar(PHE_ETHYL)))

# ---- real structures: the two metrics on the first 6 amp structures, checked for site 0 against Biopython's SASA and a brute-force count
with Session(engine) as s:
    report3 = bm.compute_metrics(s, P3, limit=6, log=lambda msg: None)
by3 = {r.name: r for r in report3.runs}
check("6 real structures: both polar-fit metrics calculated, none failed", all(by3[n].computed == 6 and by3[n].failed == 0 for n in P3) and not report3.failures, (report3.runs, report3.failures))
with Session(engine) as s:
    metric3 = {r.name: r for r in s.scalars(select(BoltzMetric))}
    rows3 = {n: {r.structure_id: r for r in s.scalars(select(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == metric3[n].id))} for n in P3}
check("a value per structure: whole numbers per site, the mean of two sites, small detail",
      all(set(rows3[n]) == set(ids) and all(len(r.detail["sites"]) == 2 and abs(r.value - sum(r.detail["sites"]) / 2) < 1e-9 and len(str(r.detail)) < 200 for r in rows3[n].values()) for n in P3))
check("unsatisfied atoms never outnumber the polar atoms, and both are 0 for a side chain without polar atoms",
      all(max(rows3[P3[1]][i].detail["sites"]) <= rows3[P3[1]][i].detail["n_polar"] and (rows3[P3[0]][i].value == 0 and rows3[P3[1]][i].value == 0 if rows3[P3[0]][i].detail["n_polar"] == 0 else True) for i in ids))
polar_flags = set(polar_atoms_of(site0.smiles))
atoms3 = [i for i in side0 if i in polar_flags]
protein_polar = st0.protein.coordinates[np.isin(st0.protein.elements, ("N", "O"))]
partners3 = [int((np.linalg.norm(protein_polar - site0.coordinates[i], axis=1) <= 3.5).sum()) for i in atoms3]
buried3 = [pocket_bio[side0.index(i)] <= 0.2 * iso_bio[side0.index(i)] for i in atoms3]
expected_unsat = sum(1 for b, n in zip(buried3, partners3) if b and n == 0)
check("a real structure, site 0: polar contacts equal a brute-force count over the protein N/O atoms", rows3[P3[0]][ids[0]].detail["sites"][0] == sum(partners3) and rows3[P3[0]][ids[0]].detail["n_polar"] == len(atoms3), (rows3[P3[0]][ids[0]].detail, partners3))
check("a real structure, site 0: unsatisfied atoms equal 'buried by Biopython and no partner'", rows3[P3[1]][ids[0]].detail["sites"][0] == expected_unsat, (rows3[P3[1]][ids[0]].detail, buried3, partners3))

# ================================================================ Plan 4: pose spread across seeds (sidechain_pose_rmsd)
spec4 = bm.REGISTRY["sidechain_pose_rmsd"]
check("sidechain_pose_rmsd is a pair metric for amp jobs, in A, at version 1, with its parameters",
      spec4.level == "pair" and spec4.forms == ("amp",) and spec4.unit == "A" and spec4.version == 1 and spec4.parameters["min_plddt"] == 50.0 and spec4.parameters["min_residues"] == 3)

# ---- the symmetries of a side chain (positions in moieties.side_chain; Phe-like: C2 Cbeta, c3 ipso, c4 ortho, c5 meta, c6 para, c7 meta, c8 ortho)
sym_phe = side_chain_symmetries(PHE_ETHYL)
check("a phenyl ring has two namings: as it is, and flipped (the two ortho and the two meta atoms swapped)", sym_phe == ((0, 1, 2, 3, 4, 5, 6), (0, 1, 6, 5, 4, 3, 2)), sym_phe)
check("a tert-butyl group has 3! = 6 namings (the other atoms of Boc-aminohexanoyl have none)", len(side_chain_symmetries(BOC_AHX)) == 6)
check("an alkyl chain attached at one end has no symmetry (it cannot be turned round)", len(side_chain_symmetries("N[C@@H](CCC)C(=O)OP(=O)([O-])OCC")) == 1)
check("the phenol ring flips too, with its oxygen on the axis", len(side_chain_symmetries(TYR_ETHYL)) == 2)
check("every symmetry is a permutation of the side-chain positions and the identity is first", all(sorted(p) == list(range(len(p))) for p in side_chain_symmetries(BOC_AHX)) and side_chain_symmetries(BOC_AHX)[0] == tuple(range(12)))
check("the symmetries are cached by SMILES", side_chain_symmetries(PHE_ETHYL) is side_chain_symmetries(PHE_ETHYL))
sym_bad = []
for smiles in amp_smiles | by_chain:
    try:
        permutations = side_chain_symmetries(smiles)
        n = len(moieties_of(smiles).side_chain)
        if not (permutations[0] == tuple(range(n)) and all(sorted(p) == list(range(n)) for p in permutations) and len(set(permutations)) == len(permutations)):
            sym_bad.append(smiles)
    except ValueError as exc:
        sym_bad.append((smiles, str(exc)))
check(f"the symmetries of every ligand SMILES of the amp jobs can be found ({len(amp_smiles | by_chain)} distinct)", not sym_bad, sym_bad[:2])
check("a free amino acid has no side chain to compare (clear error)", raises(side_chain_symmetries, "N[C@@H](Cc1ccccc1)C(=O)O", text="acyl phosphate"))

# ---- the RMSD of two namings of a side chain
phe_side = coords0[list(phe.side_chain)]
flipped = phe_side[list(sym_phe[1])]  # the ring flipped: ortho and meta atoms swapped
check("a flipped ring is no move with the symmetries, and a big one without them", prm.side_chain_rmsd(phe_side, flipped, sym_phe) < 1e-9 and prm.side_chain_rmsd(phe_side, flipped, sym_phe[:1]) > 1.0)
check("a shift of the whole side chain is the RMSD, whatever the naming", abs(prm.side_chain_rmsd(phe_side, phe_side + [1.0, 0.0, 0.0], sym_phe) - 1.0) < 1e-9)


# ---- made-up seeds of one pair (the Phe-like dimer of Plan 1: the second chain has another atom order)
inverse = {k: i for i, k in enumerate(match)}  # atom of the first molecule -> its index in the second chain's molecule
side1 = list(moieties_of(smiles1).side_chain)


def seed_info(number, shift=(0.0, 0.0), flip=False, rigid=True, split=False, bump=None, low=False, trim=False):
    """A structure of the pair: the base geometry, optionally with the side chains shifted (A, per site), the rings flipped, everything
    moved rigidly (or the two protomers moved separately), the first ten residues of chain A displaced (with low or high pLDDT)."""
    lig0, lig1 = coords0.copy(), coords1.copy()
    for lig, indices, dx in ((lig0, list(phe.side_chain), shift[0]), (lig1, side1, shift[1])):
        lig[indices] += [dx, 0.0, 0.0]
    if flip:
        for lig, ortho, meta in ((lig0, (4, 8), (5, 7)), (lig1, (inverse[4], inverse[8]), (inverse[5], inverse[7]))):
            lig[list(ortho)] = lig[list(ortho)[::-1]]
            lig[list(meta)] = lig[list(meta)[::-1]]
    pa_, pb_ = points_a.copy(), points_b.copy()
    bfactors = None
    if bump is not None:
        pa_[:10] += bump
    if low:
        bfactors = {"A": [30.0] * 10 + [90.0] * (len(pa_) - 10), "B": [90.0] * len(pb_)}
    if trim:
        pa_ = pa_[:-1]
    if rigid:
        first = (Rotation.from_rotvec(np.random.default_rng(100 + number).normal(size=3)), np.random.default_rng(200 + number).normal(scale=20, size=3))
        second = first
        if split:
            second = (Rotation.from_rotvec(np.random.default_rng(300 + number).normal(size=3)), np.random.default_rng(400 + number).normal(scale=20, size=3))
        move = lambda xyz, motion: motion[0].apply(xyz) + motion[1]
        pa_, lig0 = move(pa_, first), move(lig0, first)
        pb_, lig1 = move(pb_, second), move(lig1, second)
    rel = f"plan4/seed-{number}.cif.gz"
    write_structure(rel, {"K": (elements0, lig0), "L": (elements1, lig1)}, {"A": pa_, "B": pb_}, None, None, bfactors)
    job = JobInfo(1, "amp", PHE_ETHYL, {"K": PHE_ETHYL, "L": smiles1},
                  (ChainInfo("A", "protein", 0), ChainInfo("B", "protein", 1), ChainInfo("K", "substrate", 0), ChainInfo("L", "substrate", 1)))
    return bm.StructureInfo(number, rel, job)


def pose_rmsd(*infos):
    return spec4.function(bm.PairContext(list(infos)))


base, moved_only, flipped_seed, shifted = seed_info(1), seed_info(2), seed_info(3, flip=True), seed_info(4, shift=(1.0, 2.0))
values = pose_rmsd(base, moved_only, flipped_seed, shifted)
# pairs in order (1,2) (1,3) (1,4) (2,3) (2,4) (3,4), site 0 then site 1 for each
check("four seeds give 6 pairs x 2 sites = 12 values", len(values) == 12, len(values))
check("a rigid motion of everything is no change (0)", max(abs(values[0]), abs(values[1])) < 0.01, values[:2])
check("a flipped ring is no change either (0, up to the ring's own distortion)", max(values[2:4]) < 0.1 and max(values[6:8]) < 0.1, (values[2:4], values[6:8]))
check("a side chain shifted by 1 A (site 0) and 2 A (site 1) is exactly that, aligned on the protein", np.allclose(values[4:6], [1.0, 2.0], atol=0.01) and np.allclose(values[8:10], [1.0, 2.0], atol=0.01), (values[4:6], values[8:10]))
check("... also when one of the two is the flipped one", np.allclose(values[10:12], [1.0, 2.0], atol=0.1), values[10:12])
check("each site uses its own chain's atom order: the same answer for the second chain, whose SMILES order differs", abs(values[5] - 2.0) < 0.01)

# the superposition uses the protein chain of the site, not the whole dimer
independent_motion = pose_rmsd(base, seed_info(5, split=True))
all_protein = np.vstack([points_a, points_b])
check("the two protomers moved apart from each other between seeds: the side chains still agree (aligned on their own chain)", len(independent_motion) == 2 and max(independent_motion) < 0.01, independent_motion)
second_structure = seed_info(5, split=True)
read_second = bm.StructureContext(second_structure)
protein_all = np.vstack([read_second.ca_data()[0]])
protein_base = np.vstack([bm.StructureContext(base).ca_data()[0]])
rotation_all, translation_all = bm.kabsch_transform(protein_all, protein_base)
wrong = prm.side_chain_rmsd(structure_sites(bm.StructureContext(base)).sites[0].part_coordinates("side_chain"),
                            structure_sites(read_second).sites[0].part_coordinates("side_chain") @ rotation_all.T + translation_all, side_chain_symmetries(PHE_ETHYL))
check("(a superposition on the whole dimer would have called that a move of several A: the test can tell)", wrong > 3.0, wrong)

# low-confidence residues are left out of the superposition
bump = np.array([30.0, -20.0, 25.0])
excluded = pose_rmsd(base, seed_info(6, bump=bump, low=True))
included = pose_rmsd(base, seed_info(7, bump=bump, low=False))
check("residues with a pLDDT below 50 (in either structure) are left out of the superposition", max(excluded) < 0.01, excluded)
check("(the same displacement with a high pLDDT does disturb the superposition of the site it is in, not the other)", included[0] > 0.3 and included[1] < 0.01, included)

# what cannot be compared is left out; one structure has no pair
check("chains with different numbers of residues are not compared (that site gives no value, the other still does)", len(pose_rmsd(base, seed_info(8, trim=True))) == 1)
key, result = workers.pair_task(("sidechain_pose_rmsd", "k", [base]))
check("a pair with one prediction has no value (an error that says so, as for seed_ca_rmsd)", result[0] == "error" and "no value" in result[1], result)
key, result = workers.pair_task(("sidechain_pose_rmsd", "k", [base, shifted]))
check("the worker returns the values of a pair as numbers", result[0] == "ok" and len(result[1]) == 2 and np.allclose(sorted(result[1]), [1.0, 2.0], atol=0.01), result)

# ================================================================ Plan 5: catalytic geometry
from core.boltz.metrics.metrics import catalytic_geometry as cgm  # noqa: E402
P5 = ["acyl_a76_oxygen_distance", "acyl_attack_angle", "mg_bound_sites"]
check("the three Plan 5 metrics are registered for amp jobs, per structure, at version 1, with their units",
      all(bm.REGISTRY[n].forms == ("amp",) and bm.REGISTRY[n].level == "structure" and bm.REGISTRY[n].version == 1 for n in P5)
      and [bm.REGISTRY[n].unit for n in P5] == ["A", "degrees", "sites"])
check("the Mg2+ distance is 5 A in the parameters of mg_bound_sites", bm.REGISTRY["mg_bound_sites"].parameters["max_distance_a"] == 5.0)
check("angle_degrees: a right angle, a straight line, 60 degrees, and the order of the arms does not matter",
      abs(cgm.angle_degrees(np.array([1.0, 0, 0]), np.zeros(3), np.array([0, 2.0, 0])) - 90) < 1e-9 and abs(cgm.angle_degrees(np.array([1.0, 0, 0]), np.zeros(3), np.array([-3.0, 0, 0])) - 180) < 1e-9
      and abs(cgm.angle_degrees(np.array([1.0, 0, 0]), np.zeros(3), np.array([0.5, np.sqrt(3) / 2, 0])) - 60) < 1e-9)


# ---- a made-up dimer with tRNA ends and Mg2+ ions at known places (the Phe-like case of Plan 1: the second chain has another atom order)
m_k, m_l = moieties_of(PHE_ETHYL), moieties_of(smiles1)
acyl = [coords0[m_k.acyl_carbon], coords1[m_l.acyl_carbon]]
carbonyl = [coords0[m_k.carbonyl_oxygen], coords1[m_l.carbonyl_oxygen]]
phosphorus = [coords0[m_k.phosphorus], coords1[m_l.phosphorus]]


def place(site, distance, angle):
    """A point `distance` from the acyl carbon of a site, at `angle` degrees from the carbonyl oxygen as seen from the carbon."""
    u = (carbonyl[site] - acyl[site]) / np.linalg.norm(carbonyl[site] - acyl[site])
    w = np.cross(u, [0.3, 0.5, 0.8])
    w /= np.linalg.norm(w)
    return acyl[site] + distance * (np.cos(np.radians(angle)) * u + np.sin(np.radians(angle)) * w)


def trna_chain(decoy_near, o2, o3):
    """Two residues: a first one with an O3' right next to the acyl carbon (it must be ignored) and the terminal A with O2' / O3'."""
    atoms_last = [a for a in (("O2'", "O", o2), ("O3'", "O", o3)) if a[2] is not None]
    return [("G", [("O3'", "O", decoy_near)]), ("A", atoms_last)]


def mg_chain(xyz):
    return [("MG", [("MG", "MG", xyz)])]


def catalytic_context(rel, tends, mgs, with_trna=True):
    extra = {}
    chains = [ChainInfo("A", "protein", 0), ChainInfo("B", "protein", 1), ChainInfo("K", "substrate", 0), ChainInfo("L", "substrate", 1)]
    for index, (chain_id, residues) in enumerate(tends.items() if with_trna else []):
        extra[chain_id] = residues
        chains.append(ChainInfo(chain_id, "trna", index))
    for index, (chain_id, xyz) in enumerate(mgs.items()):
        extra[chain_id] = mg_chain(xyz)
        chains.append(ChainInfo(chain_id, "mg", index))
    write_structure(rel, {"K": (elements0, coords0), "L": (elements1, coords1)}, {"A": points_a, "B": points_b}, None, None, None, extra)
    job = JobInfo(1, "amp", PHE_ETHYL, {"K": PHE_ETHYL, "L": smiles1}, tuple(chains))
    return bm.StructureContext(StructureInfo(1, rel, job))


o3_site0, o2_site0 = place(0, 2.9, 107.0), place(0, 3.4, 60.0)  # site 0: O3' is the nearer
o2_site1, o3_site1 = place(1, 2.6, 95.0), place(1, 3.3, 120.0)  # site 1: O2' is the nearer
tends = {"G": trna_chain(acyl[0] + [1.0, 0, 0], o2_site0, o3_site0), "H": trna_chain(acyl[1] + [1.0, 0, 0], o2_site1, o3_site1)}
mgs = {"I": phosphorus[1] + [2.1, 0, 0], "J": phosphorus[0] + [0, 2.5, 0]}  # the ion of the first Mg chain sits at the SECOND site and vice versa
ctx5 = catalytic_context("plan5/both.cif.gz", tends, mgs)
dist_v, dist_d = bm.REGISTRY[P5[0]].function(ctx5)
check("distance: the acyl carbon to the nearer of O2' / O3' of the last tRNA residue (site 0: 2.9 A, site 1: 2.6 A), the mean over the sites, the atom in the detail; a closer atom of an inner residue is ignored",
      np.allclose(dist_d["sites"], [2.9, 2.6], atol=0.01) and abs(dist_v - 2.75) < 0.01 and dist_d["oxygen"] == ["O3'", "O2'"], (dist_v, dist_d))
angle_v, angle_d = bm.REGISTRY[P5[1]].function(ctx5)
check("angle: the angle at the acyl carbon between that oxygen and the carbonyl oxygen (107 and 95 degrees), the mean over the sites", np.allclose(angle_d["sites"], [107.0, 95.0], atol=0.1) and abs(angle_v - 101.0) < 0.1, (angle_v, angle_d))
mg_v, mg_d = bm.REGISTRY[P5[2]].function(ctx5)
check("Mg2+: both sites hold one, although the ion of each is in the other protomer's chain (nearest ion, not chain index); the value is a count", mg_v == 2.0 and mg_d["sites"] == [1, 1] and mg_d["closest"] == [2.5, 2.1], mg_d)
ctx5b = catalytic_context("plan5/far.cif.gz", tends, {"I": phosphorus[1] + [2.1, 0, 0], "J": phosphorus[0] + [0, 12.0, 0]})
v, d = bm.REGISTRY[P5[2]].function(ctx5b)
check("an ion 12 A from the phosphorus does not count: one site bound, the nearest distance of each in the detail", v == 1.0 and d["sites"] == [0, 1] and d["closest"] == [12.0, 2.1], d)
ctx5c = catalytic_context("plan5/none.cif.gz", tends, {})
v, d = bm.REGISTRY[P5[2]].function(ctx5c)
check("a structure without any Mg2+ has 0 bound sites (a value, not a failure)", v == 0.0 and d == {"sites": [0, 0], "closest": [None, None]}, d)
check("... and its tRNA geometry is unaffected", np.allclose(bm.REGISTRY[P5[0]].function(ctx5c)[1]["sites"], [2.9, 2.6], atol=0.01))
no_oxygens = catalytic_context("plan5/noO.cif.gz", {"G": [("G", [("O3'", "O", acyl[0] + [1.0, 0, 0])]), ("A", [("C3'", "C", acyl[0] + [4.0, 0, 0])])]}, mgs)
check("a tRNA whose last residue has neither O2' nor O3' is a clear failure", raises(lambda c: bm.REGISTRY[P5[0]].function(c), no_oxygens, text="no O2' or O3'"))
no_trna = catalytic_context("plan5/notrna.cif.gz", {}, mgs, with_trna=False)
check("a structure without a tRNA is a clear failure for the tRNA metrics, but not for the Mg2+ count", raises(lambda c: bm.REGISTRY[P5[1]].function(c), no_trna, text="no O2' or O3'") and not raises(lambda c: bm.REGISTRY[P5[2]].function(c), no_trna))

# ---- real structures, and an independent calculation from the atoms with Biopython
t0 = time.time()
with Session(engine) as s:
    report5 = bm.compute_metrics(s, P5, limit=6, log=lambda msg: None)
elapsed5 = time.time() - t0
by5 = {r.name: r for r in report5.runs}
check("6 real structures: the three metrics calculated, none failed", all(by5[n].computed == 6 and by5[n].failed == 0 for n in P5) and not report5.failures, (report5.runs, report5.failures))
check(f"fast enough to run over thousands of structures ({elapsed5 / 6:.2f} s per structure for the three, including start-up)", elapsed5 / 6 < 5, elapsed5)
with Session(engine) as s:
    metric5 = {r.name: r for r in s.scalars(select(BoltzMetric))}
    rows5 = {n: {r.structure_id: r for r in s.scalars(select(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == metric5[n].id))} for n in P5}
check("a value per structure with the value of each site in the detail; distance and angle are means, the Mg2+ value is the count",
      all(set(rows5[n]) == set(ids) and all(len(r.detail["sites"]) == 2 for r in rows5[n].values()) for n in P5)
      and all(abs(rows5[P5[0]][i].value - sum(rows5[P5[0]][i].detail["sites"]) / 2) < 1e-2 and abs(rows5[P5[1]][i].value - sum(rows5[P5[1]][i].detail["sites"]) / 2) < 1e-2
              and rows5[P5[2]][i].value == sum(rows5[P5[2]][i].detail["sites"]) for i in ids))
check("the values are in range: distances above 1 A, angles 0 to 180 degrees, Mg2+ sites 0 to 2, the oxygen is O2' or O3'",
      all(min(rows5[P5[0]][i].detail["sites"]) > 1.0 and all(0 <= a <= 180 for a in rows5[P5[1]][i].detail["sites"]) and 0 <= rows5[P5[2]][i].value <= 2
          and set(rows5[P5[0]][i].detail["oxygen"]) <= {"O2'", "O3'"} for i in ids))
check("the stored detail stays small (under 200 bytes)", all(len(str(r.detail)) < 200 for n in P5 for r in rows5[n].values()))
# the first real structure, site 0, straight from Biopython's atoms
residues_last = [list(c0.model[chain_id])[-1] for chain_id in c0.chain_ids("trna")]
acyl_xyz = site0.coordinates[site0.moieties.acyl_carbon]
hydroxyls = {name: [res[name].coord for res in residues_last if name in res] for name in ("O2'", "O3'")}
nearest_name, nearest_xyz = min(((name, xyz) for name, xyzs in hydroxyls.items() for xyz in xyzs), key=lambda item: np.linalg.norm(item[1] - acyl_xyz))
carbonyl_xyz = site0.coordinates[site0.moieties.carbonyl_oxygen]
va, vb = nearest_xyz - acyl_xyz, carbonyl_xyz - acyl_xyz
independent_angle = float(np.degrees(np.arccos(va @ vb / np.linalg.norm(va) / np.linalg.norm(vb))))
mg_atoms = [a.coord for chain_id in c0.chain_ids("mg") for a in c0.model[chain_id].get_atoms()]
independent_mg = min(float(np.linalg.norm(m - site0.coordinates[site0.moieties.phosphorus])) for m in mg_atoms)
check("a real structure, site 0: distance, atom and angle equal a calculation straight from the tRNA atoms", abs(rows5[P5[0]][ids[0]].detail["sites"][0] - float(np.linalg.norm(va))) < 1e-3 and rows5[P5[0]][ids[0]].detail["oxygen"][0] == nearest_name
      and abs(rows5[P5[1]][ids[0]].detail["sites"][0] - independent_angle) < 1e-3, (rows5[P5[0]][ids[0]].detail, nearest_name, float(np.linalg.norm(va)), independent_angle))
check("a real structure, site 0: the nearest Mg2+ to the phosphorus is the one the detail says", abs(rows5[P5[2]][ids[0]].detail["closest"][0] - round(independent_mg, 1)) < 1e-9, (rows5[P5[2]][ids[0]].detail, independent_mg))

# ================================================================ local confidence: pLDDT of the residues near the active site (site_plddt_*)
from core.boltz.metrics.metrics import site_plddt as spm  # noqa: E402
P6 = [f"site_plddt_{c:g}a".replace(".", "p") for c in spm.SHELL_CUTOFFS_A]
check("one metric per cutoff: site_plddt_6a, _8a, _12a, for amp jobs, per structure, in pLDDT units, at version 1",
      P6 == ["site_plddt_6a", "site_plddt_8a", "site_plddt_12a"] and all(bm.REGISTRY[n].forms == ("amp",) and bm.REGISTRY[n].level == "structure" and bm.REGISTRY[n].version == 1
                                                                        and bm.REGISTRY[n].unit == "pLDDT (0-100)" for n in P6))
check("each says its cutoff, its shell and its score in the parameters", [bm.REGISTRY[n].parameters["cutoff_a"] for n in P6] == [6.0, 8.0, 12.0] and all("pLDDT" in bm.REGISTRY[n].parameters["score"] for n in P6))
check("site_mean / site_result leave a site without a value out (None), and refuse a structure where no site has one",
      site_result([5, None]) == (5.0, {"sites": [5, None]}) and site_mean([None, 7.5]) == 7.5 and raises(site_mean, [None, None], text="no active site"))

# ---- a made-up dimer with a different pLDDT on every residue (the Phe-like case of Plan 1)
while True:  # the pocket of Plan 1 reaches 8 A; more residues out to 14 A make the 8 and the 12 A shells differ (none within 4 A, none on a cutoff)
    outer_a, outer_b = points_around(coords0.mean(axis=0), 30, 9.0, 14.0), points_around(coords1.mean(axis=0), 20, 9.0, 14.0)
    margins = [abs(np.linalg.norm(pts[:, None, :] - lig[None, :, :], axis=2).min(axis=1) - c).min() for pts, lig in ((outer_a, coords0), (outer_b, coords1)) for c in (6.0, 8.0, 12.0)]
    if min(margins) > 0.02:
        break
pts6_a, pts6_b = np.vstack([points_a, outer_a]), np.vstack([points_b, outer_b])
plddt_a = [50.0 + k for k in range(len(pts6_a))]
plddt_b = [60.0 + 0.5 * k for k in range(len(pts6_b))]
write_structure("plan6/two-sites.cif.gz", {"K": (elements0, coords0), "L": (elements1, coords1)}, {"A": pts6_a, "B": pts6_b}, None, None, {"A": plddt_a, "B": plddt_b})
ctx6 = make_context("plan6/two-sites.cif.gz", {"K": PHE_ETHYL, "L": smiles1})
all_points6 = np.vstack([pts6_a, pts6_b])
all_plddt6 = np.array(plddt_a + plddt_b)


def brute_shell(ligand, cutoff):
    near = np.linalg.norm(all_points6[:, None, :] - ligand[None, :, :], axis=2).min(axis=1) <= cutoff
    return (float(all_plddt6[near].mean()) if near.any() else None), int(near.sum())


expected6 = {c: [brute_shell(coords0, c), brute_shell(coords1, c)] for c in spm.SHELL_CUTOFFS_A}
check("(the made-up shells are not trivial: they grow with the cutoff and the means differ)",
      all(expected6[c][0][1] > 0 and expected6[c][1][1] > 0 for c in expected6) and expected6[6.0][0][1] < expected6[12.0][0][1] and len({round(expected6[c][0][0], 3) for c in expected6}) == 3, expected6)
for cutoff, name in zip(spm.SHELL_CUTOFFS_A, P6):
    value, detail = bm.REGISTRY[name].function(ctx6)
    sites_expected = [e[0] for e in expected6[cutoff]]
    check(f"{name}: the mean pLDDT of the residues within {cutoff:g} A of each ligand, as the mean of the two sites, with the shell sizes in the detail",
          np.allclose(detail["sites"], sites_expected, atol=1e-3) and abs(value - np.mean(sites_expected)) < 1e-3 and detail["n_residues"] == [e[1] for e in expected6[cutoff]], (value, detail, expected6[cutoff]))
sites6 = structure_sites(ctx6)
big_mean, big_n = spm.shell_plddt(sites6.protein, sites6.sites[0].coordinates, 1e4)
check("with an enormous cutoff the shell is the whole protein: its mean is the global mean of the per-residue pLDDT (what complex_plddt is, without the tRNA and ligand)", big_n == len(all_plddt6) and abs(big_mean - all_plddt6.mean()) < 1e-9)
check("a site's shell takes the residues of either protomer (the chain B residue in site 0's pocket is in its 6 A shell)", expected6[6.0][0][1] == spm.shell_plddt(sites6.protein, sites6.sites[0].coordinates, 6.0)[1] and "B:26 ALA" in [sites6.protein.residue_labels[i] for i in sites6.protein.residues_near(sites6.sites[0].coordinates, 6.0)])

# ---- one site with an empty shell is left out; both empty is a clear failure
write_structure("plan6/one-far.cif.gz", {"K": (elements0, coords0), "L": (elements1, coords1 + np.array([5000.0, 0, 0]))}, {"A": pts6_a, "B": pts6_b[:-1]}, None, None, {"A": plddt_a, "B": plddt_b[:-1]})
ctx6_far = make_context("plan6/one-far.cif.gz", {"K": PHE_ETHYL, "L": smiles1})
value_far, detail_far = bm.REGISTRY["site_plddt_6a"].function(ctx6_far)
far_points, far_plddt = np.vstack([pts6_a, pts6_b[:-1]]), plddt_a + plddt_b[:-1]  # (the shell of site 0 takes the chain B residue in its pocket too)
site0_only = float(np.mean([far_plddt[k] for k in range(len(far_points)) if np.linalg.norm(far_points[k] - coords0, axis=1).min() <= 6.0]))
check("a site with no residue within the cutoff has no value and is left out of the mean (the other site's value is the structure's)", detail_far["sites"][1] is None and detail_far["n_residues"][1] == 0 and abs(value_far - site0_only) < 1e-3, detail_far)
write_structure("plan6/both-far.cif.gz", {"K": (elements0, coords0), "L": (elements1, coords1)}, {"A": pts6_a + 1000.0, "B": pts6_b + 1000.0}, None, None, {"A": plddt_a, "B": plddt_b})
ctx6_empty = make_context("plan6/both-far.cif.gz", {"K": PHE_ETHYL, "L": smiles1})
check("a structure where no protein residue is near either ligand fails with a clear message (no number to give)", raises(lambda c: bm.REGISTRY["site_plddt_12a"].function(c), ctx6_empty, text="no active site has a value"))

# ---- real structures
with Session(engine) as s:
    report6 = bm.compute_metrics(s, P6, limit=6, log=lambda msg: None)
by6 = {r.name: r for r in report6.runs}
check("6 real structures: the three metrics calculated, none failed", all(by6[n].computed == 6 and by6[n].failed == 0 for n in P6) and not report6.failures, (report6.runs, report6.failures))
with Session(engine) as s:
    metric6 = {r.name: r for r in s.scalars(select(BoltzMetric))}
    rows6 = {n: {r.structure_id: r for r in s.scalars(select(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == metric6[n].id))} for n in P6}
    complex_plddt = {i: s.get(BoltzStructure, i).complex_plddt for i in ids}
check("a value per structure, between 0 and 100, the mean of the two sites; the shells grow with the cutoff in every structure",
      all(set(rows6[n]) == set(ids) and all(0 < r.value <= 100 and len(r.detail["sites"]) == 2 for r in rows6[n].values()) for n in P6)
      and all(rows6[P6[0]][i].detail["n_residues"][0] < rows6[P6[1]][i].detail["n_residues"][0] < rows6[P6[2]][i].detail["n_residues"][0] for i in ids)
      and all(abs(rows6[n][i].value - np.mean(rows6[n][i].detail["sites"])) < 1e-2 for n in P6 for i in ids))
check("the stored detail stays small (under 200 bytes)", all(len(str(r.detail)) < 200 for n in P6 for r in rows6[n].values()))
check("(the local numbers are on the 0-100 scale of the B-factors; Boltz's global complex_plddt is on 0-1)", all(0 < complex_plddt[i] <= 1 for i in ids if complex_plddt[i] is not None))
# the assumption behind 'per-residue pLDDT': every atom of a residue carries the residue's value, so the mean over its atoms is the C-alpha's B-factor
ca_b = [res["CA"].get_bfactor() for chain_id in c0.chain_ids("protein") for res in c0.model[chain_id] if "CA" in res]
check("a real structure: the per-residue pLDDT is the B-factor of the residue's C-alpha (every atom of a residue carries it)", len(ca_b) == len(st0.protein.residue_plddt) and np.allclose(ca_b, st0.protein.residue_plddt, atol=1e-6))
# site 0 of the first real structure, straight from the atoms with a brute-force distance search
ligand_xyz = np.array([a.coord for a in c0.model[site0.ligand_chain].get_atoms()])
residue_min = []
for chain_id in c0.chain_ids("protein"):
    for res in c0.model[chain_id]:
        residue_min.append(float(np.linalg.norm(np.array([a.coord for a in res])[:, None, :] - ligand_xyz[None, :, :], axis=2).min()))
residue_min = np.array(residue_min)
for cutoff, name in zip(spm.SHELL_CUTOFFS_A, P6):
    near = residue_min <= cutoff
    check(f"a real structure, site 0: {name} equals the mean of the C-alpha B-factors of the residues within {cutoff:g} A (a brute-force search), {int(near.sum())} residues",
          abs(rows6[name][ids[0]].detail["sites"][0] - float(np.array(ca_b)[near].mean())) < 1e-3 and rows6[name][ids[0]].detail["n_residues"][0] == int(near.sum()), (rows6[name][ids[0]].detail, float(np.array(ca_b)[near].mean())))

# ---- real structures: one pair with 5 seeds (a job of the copy that has them; the other predictions are removed from the copy: this block is the last that needs structures)
_con = sqlite3.connect(DB)  # (set by set, without the foreign-key cascades: those take about a minute on a database with 26,000 structures)
_con.execute("pragma foreign_keys=off")
job5 = _con.execute("select p.job_id from boltz_prediction p join boltz_structure s on s.prediction_id=p.id join boltz_job j on j.id=p.job_id "
                    "where s.model_index=0 and j.substrate_form='amp' group by p.job_id having count(*) >= 5 order by p.job_id limit 1").fetchone()[0]
_con.execute("create temp table other_structures as select s.id as id from boltz_structure s join boltz_prediction p on p.id = s.prediction_id where p.job_id != ?", (job5,))
_con.execute("create index temp.ix_other_structures on other_structures(id)")
for _table in ("boltz_structure_metric", "boltz_affinity", "boltz_pair_metric_structure"):
    _con.execute(f"delete from {_table} where structure_id in (select id from temp.other_structures)")
_con.execute("delete from boltz_pair_metric where id not in (select pair_metric_id from boltz_pair_metric_structure)")  # (no cascades here)
_con.execute("delete from boltz_pair_summary_prediction where prediction_id in (select id from boltz_prediction where job_id != ?)", (job5,))
_con.execute("delete from boltz_pair_summary where id not in (select pair_summary_id from boltz_pair_summary_prediction)")
_con.execute("delete from boltz_structure where id in (select id from temp.other_structures)")
_con.execute("delete from boltz_prediction where job_id != ?", (job5,))
_con.commit()
_con.close()
with Session(engine) as s:
    for st in s.scalars(select(BoltzStructure)):
        (STORE / st.structure_path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REAL_STORE / st.structure_path, STORE / st.structure_path)
with Session(engine) as s:
    report4 = bm.compute_metrics(s, ["sidechain_pose_rmsd"], limit=1, log=lambda msg: None)
run4 = report4.runs[0]
check("a real pair: calculated, nothing failed", run4.pair_rows == 1 and run4.failed == 0 and not report4.failures, (run4, report4.failures))
with Session(engine) as s:
    metric4 = s.scalar(select(BoltzMetric).where(BoltzMetric.name == "sidechain_pose_rmsd"))
    row4 = s.scalar(select(BoltzPairMetric).where(BoltzPairMetric.metric_id == metric4.id))
    job_of_pair = s.get(BoltzJob, job5)
    seeds4 = [bm.StructureInfo.from_row(st) for pr in job_of_pair.predictions for st in pr.structures if st.model_index == 0]
    real_values = pose_rmsd(*seeds4)
check("the stored pair statistics are those of 5 seeds x 2 sites over 10 pairs = 20 values (mean, SD, min, max)",
      row4.n_predictions == len(seeds4) == 5 and row4.n == 20 and abs(row4.mean - np.mean(real_values)) < 1e-9 and abs(row4.value_max - max(real_values)) < 1e-9 and abs(row4.value_min - min(real_values)) < 1e-9, (row4.n, row4.mean))
check("a real pair's values are plausible side-chain RMSDs (0 to 15 A)", all(0 <= v < 15 for v in real_values), (min(real_values), max(real_values)))
# an independent calculation of the first value (seeds 1 and 2, site 0) with Biopython's superimposer and a brute-force symmetry search
from Bio.PDB import Superimposer  # noqa: E402
with Session(engine) as s:
    contexts = [bm.StructureContext(i) for i in seeds4[:2]]
    sites_two = [structure_sites(c) for c in contexts]
    chain0 = sites_two[0].sites[0].protein_chain
    cas = [[res["CA"] for res in c.model[chain0] if "CA" in res] for c in contexts]
    keep = [k for k in range(len(cas[0])) if cas[0][k].get_bfactor() >= 50 and cas[1][k].get_bfactor() >= 50]
    superimposer = Superimposer()
    superimposer.set_atoms([cas[0][k] for k in keep], [cas[1][k] for k in keep])
    rotation_b, translation_b = superimposer.rotran
    reference = sites_two[0].sites[0].part_coordinates("side_chain")
    candidate = sites_two[1].sites[0].part_coordinates("side_chain") @ rotation_b + translation_b  # Biopython's rotation acts on row vectors from the right
    best = min(float(np.sqrt(((reference - candidate[list(p)]) ** 2).sum(axis=1).mean())) for p in side_chain_symmetries(sites_two[0].sites[0].smiles))
check("the first value of a real pair equals Biopython's superimposer with a brute-force symmetry search", abs(real_values[0] - best) < 1e-6, (real_values[0], best))
with Session(engine) as s:
    again4 = bm.compute_metrics(s, ["sidechain_pose_rmsd"], dry_run=True, log=lambda msg: None)
check("a second dry run: that pair is current, nothing is left to do", again4.runs[0].state == "current" and again4.runs[0].todo == 0, (again4.runs[0].state, again4.runs[0].todo))


# ---------------------------------------------------------------- kabsch_transform
rg = np.random.default_rng(2)
points = rg.normal(scale=10, size=(40, 3))
rotation = Rotation.random(random_state=4)
moved = rotation.apply(points) + np.array([5.0, -3.0, 8.0])
R, t = bm.kabsch_transform(moved, points)
check("kabsch_transform recovers a rigid motion exactly and returns a proper rotation", np.allclose(moved @ R.T + t, points, atol=1e-9) and abs(np.linalg.det(R) - 1) < 1e-9)
noisy = moved + rg.normal(scale=0.5, size=moved.shape)
R, t = bm.kabsch_transform(noisy, points)
check("with noise the superposition has the RMSD of kabsch_rmsd", abs(np.sqrt(((noisy @ R.T + t - points) ** 2).sum(axis=1).mean()) - bm.kabsch_rmsd(noisy, points)) < 1e-9)
mirror = points * np.array([1.0, 1.0, -1.0])
R, t = bm.kabsch_transform(mirror, points)
check("a mirror image is not 'fixed' by a reflection: the rotation stays proper and agrees with kabsch_rmsd", abs(np.linalg.det(R) - 1) < 1e-9 and abs(np.sqrt(((mirror @ R.T + t - points) ** 2).sum(axis=1).mean()) - bm.kabsch_rmsd(mirror, points)) < 1e-9)

# ---------------------------------------------------------------- non-finite values are errors, not stored
spec = bm.REGISTRY[NAMES[0]]
import dataclasses  # noqa: E402
for label, value in (("nan", float("nan")), ("inf", float("inf"))):
    bm.REGISTRY["tmp_nonfinite"] = dataclasses.replace(spec, name="tmp_nonfinite", function=lambda c, v=value: (v, None))
    outcome = workers._evaluate_structure_metric("tmp_nonfinite", ctx)
    check(f"a structure metric that returns {label} is an error (the column is NOT NULL)", outcome[0] == "error" and "finite" in outcome[1], outcome)
bm.REGISTRY["tmp_nonfinite"] = dataclasses.replace(spec, name="tmp_nonfinite", function=lambda c: (1.5, None))
check("... a finite value is still fine", workers._evaluate_structure_metric("tmp_nonfinite", ctx) == ("ok", 1.5, None))
bm.REGISTRY["tmp_nonfinite"] = dataclasses.replace(spec, name="tmp_nonfinite", level="pair", function=lambda c: [1.0, float("nan")])
key, result = workers.pair_task(("tmp_nonfinite", "k", []))
check("a pair metric with a nan value is an error too", result[0] == "error" and "finite" in result[1], result)
del bm.REGISTRY["tmp_nonfinite"]

finish()
