"""Boltz metric tables and the compute framework. AARS_DB_PATH = a scratch copy of the test fixture."""
import dataclasses
import gzip
import os
import shutil
import sqlite3
import statistics
import subprocess
import sys
from pathlib import Path

import numpy as np

from _helpers import ROOT, check, finish, upgrade_to_head, check_schema_matches_models  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
STORE = WORK / "store"
STORE.mkdir(parents=True)
os.environ["AARS_BOLTZ_STRUCTURE_DIR"] = str(STORE)
os.chdir(ROOT)



con = sqlite3.connect(DB)
con.execute("pragma foreign_keys=on")
for t in ("boltz_pair_metric", "boltz_structure_metric", "boltz_metric", "boltz_pair_summary", "boltz_affinity", "boltz_structure", "boltz_prediction", "boltz_chain", "boltz_job", "boltz_msa", "boltz_campaign"):
    try:
        con.execute(f"delete from {t}")
    except sqlite3.OperationalError:
        pass
con.commit()
con.close()
upgrade_to_head()
check_schema_matches_models()

from Bio.PDB import MMCIFIO
from Bio.PDB.Atom import Atom
from Bio.PDB.Chain import Chain
from Bio.PDB.Model import Model
from Bio.PDB.Residue import Residue
from Bio.PDB.Structure import Structure
from scipy.spatial.transform import Rotation
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

import core.boltz.metrics as bm
from core.boltz.metrics.values import delete_unlinked_pair_metrics
from core.db import engine
from core.models import (BoltzCampaign, BoltzChain, BoltzInputSequence, BoltzJob, BoltzMetric, BoltzPairMetric, BoltzPairMetricStructure, BoltzPrediction, BoltzStructure, BoltzStructureMetric,
                         Substrate, SynthetaseSequence)

rng = np.random.default_rng(7)
N_RES = 20
OFFSETS = np.array([[0, 0, 0], [1.4, 0, 0], [2.5, 0, 0], [2.5, 1.2, 0]], dtype=float)  # N, CA, C, O
ATOM_NAMES = ["N", "CA", "C", "O"]
ELEMENTS = ["N", "C", "C", "O"]


def protein_coordinates():
    """chain A at y=0, chain B at y=3: residue r at x = 10 r."""
    return {c: np.array([[10.0 * r, 3.0 * ci, 0.0] + off for r in range(1, N_RES + 1) for off in [0]] , dtype=float) for ci, c in enumerate("AB")}


def build_cif(path, ligand_dy, ligand_bfactors, transform=None, noise=0.0, protein_b=90.0, floppy=False):
    """An mmCIF with two protein chains, and two ligand chains (K near residue 3 of A and B, L far away). Returns the CA coordinates."""
    structure = Structure("s")
    model = Model(0)
    structure.add(model)
    ca = []
    for ci, chain_id in enumerate("AB"):
        chain = Chain(chain_id)
        model.add(chain)
        for r in range(1, N_RES + 1):
            residue = Residue((" ", r, " "), "ALA", " ")
            base = np.array([10.0 * r, 3.0 * ci, 0.0])
            low = floppy and ci == 0 and r <= 2  # a low-confidence region, somewhere else in every seed
            if low:
                base = base + rng.normal(scale=30.0, size=3)
            for name, element, off in zip(ATOM_NAMES, ELEMENTS, OFFSETS):
                xyz = base + off
                if noise:
                    xyz = xyz + rng.normal(scale=noise, size=3)
                if transform is not None:
                    xyz = transform[0].apply(xyz) + transform[1]
                residue.add(Atom(name, xyz, 30.0 if low else protein_b, 1.0, " ", f" {name} ", 0, element))
                if name == "CA":
                    ca.append(xyz)
            chain.add(residue)
    for chain_id, dx in (("K", 0.0), ("L", 500.0)):
        chain = Chain(chain_id)
        model.add(chain)
        residue = Residue(("H_LIG", 1, " "), "LIG", " ")
        for k, (name, element, b) in enumerate(zip(("C1", "C2", "O1"), ("C", "C", "O"), ligand_bfactors)):
            xyz = np.array([30.0 + 0.5 * k + dx, ligand_dy, 0.0])
            if transform is not None and chain_id == "K":
                xyz = transform[0].apply(xyz) + transform[1]
            residue.add(Atom(name, xyz, b, 1.0, " ", f" {name} ", 0, element))
        chain.add(residue)
    io = MMCIFIO()
    io.set_structure(structure)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    io.save(str(tmp))
    path.write_bytes(gzip.compress(tmp.read_bytes()))
    tmp.unlink()
    return np.array(ca)


with Session(engine) as s:
    seq = s.scalars(select(SynthetaseSequence)).first()

    def input_sequence(kind, sequence):
        row = s.scalar(select(BoltzInputSequence).where(BoltzInputSequence.kind == kind, BoltzInputSequence.sequence == sequence))
        if row is None:
            row = BoltzInputSequence(kind=kind, sequence=sequence)
            s.add(row)
            s.flush()
        return row

    protein = input_sequence("protein", seq.sequence)
    trna = input_sequence("rna", "GGGAACCUGAUCAUGUAGAUCGAAUGGACUCUAAAUCCGUUCAGCCGGGUUAGAUUCCCGGGGUUUCCGCCA")
    syn_id = seq.synthetase_id
    sub_ids = [i for (i,) in s.execute(select(Substrate.id).where(Substrate.smiles.is_not(None)).limit(2))]
    campaign = BoltzCampaign(name="metrics-test", source="euler")
    s.add(campaign)
    s.flush()
    camp_id = campaign.id
    coords_by_structure = {}
    structure_ids = {}  # (pair index, seed) -> structure id

    def add_pair(pair_index, substrate_id, n_pred, ligand_dys, geometry_noise):
        job = BoltzJob(campaign_id=camp_id, job_name=f"pair{pair_index}", synthetase_id=syn_id, substrate_id=substrate_id, protein_sequence_id=protein.id, trna_sequence_id=trna.id,
                       substrate_form="free", oligomeric_state="dimer", ligand_smiles="C", msa_mode="cached")
        job.chains = [BoltzChain(chain_id="A", role="protein", protomer_index=0), BoltzChain(chain_id="B", role="protein", protomer_index=1),
                      BoltzChain(chain_id="K", role="substrate", protomer_index=0), BoltzChain(chain_id="L", role="substrate", protomer_index=1)]
        s.add(job)
        s.flush()
        for k in range(n_pred):
            p = BoltzPrediction(job=job, seed=k + 1)
            rel = f"metrics-test/pair{pair_index}/seed-{k + 1}.cif.gz"
            transform = (Rotation.from_rotvec(rng.normal(size=3)), rng.normal(scale=20, size=3))  # every seed sits somewhere else
            ca = build_cif(STORE / rel, ligand_dys[k], (70.0 + k, 80.0 + k, 90.0 + k), transform=transform, noise=geometry_noise, floppy=(pair_index == 1))
            st = BoltzStructure(prediction=p, model_index=0, structure_path=rel, structure_sha256="0" * 64, confidence_score=0.5)
            s.add(st)
            s.flush()
            coords_by_structure[st.id] = ca
            structure_ids[(pair_index, k + 1)] = st.id
            # a lower-ranked model of the same prediction: not used
            s.add(BoltzStructure(prediction=p, model_index=1, structure_path=rel, structure_sha256="0" * 64, confidence_score=0.1))
        s.commit()

    add_pair(1, sub_ids[0], 5, [0.0, 0.0, 0.0, -2.5, -10.0], 0.3)
    add_pair(2, sub_ids[1], 3, [0.0, 0.0, 0.0], 0.0)

# ---------------------------------------------------------------- tables, constraints
with Session(engine) as s:
    m = BoltzMetric(name="x", level="structure")
    s.add(m)
    s.commit()
    for name, build in [
        ("bad metric level", lambda: BoltzMetric(name="y", level="galaxy")),
        ("duplicate metric name", lambda: BoltzMetric(name="x", level="pair")),
        ("duplicate (structure, metric) value", lambda: [BoltzStructureMetric(structure_id=structure_ids[(1, 1)], metric_id=m.id, value=1.0), BoltzStructureMetric(structure_id=structure_ids[(1, 1)], metric_id=m.id, value=2.0)]),
        ("a structure in two pair rows of the same metric", lambda: [BoltzPairMetric(metric_id=m.id, n_predictions=1, n=1, mean=1, value_min=1, value_max=1,
                                                                                     structures=[BoltzPairMetricStructure(structure_id=structure_ids[(1, 1)], metric_id=m.id)]) for _ in range(2)]),
    ]:
        try:
            made = build()
            s.add_all(made if isinstance(made, list) else [made])
            s.commit()
            check("rejected: " + name, False)
        except IntegrityError:
            s.rollback()
            check("rejected: " + name, True)
    s.execute(text("delete from boltz_metric where name = 'x'"))
    s.commit()

# ---------------------------------------------------------------- dry run
with Session(engine) as s:
    report = bm.compute_metrics(s, dry_run=True, log=lambda m: None)
c = sqlite3.connect(DB)
n_rows = [c.execute(f"select count(*) from {t}").fetchone()[0] for t in ("boltz_metric", "boltz_structure_metric", "boltz_pair_metric")]
c.close()
by_name = {r.name: r for r in report.runs}
check("dry run: writes nothing, reports 8 structures per structure metric and 2 pairs for the pair metric",
      n_rows == [0, 0, 0] and by_name["ligand_plddt"].todo == 8 and by_name["ligand_pocket_contacts"].todo == 8 and by_name["seed_ca_rmsd"].todo == 2 and by_name["ligand_plddt"].state == "new", (n_rows, report.runs))
try:
    with Session(engine) as s:
        bm.compute_metrics(s, ["no_such_metric"], log=lambda m: None)
    check("an unknown metric name is an error that lists the available ones", False)
except bm.MetricError as exc:
    check("an unknown metric name is an error that lists the available ones", "ligand_plddt" in str(exc))

# ---------------------------------------------------------------- one structure missing from the store; calculate everything
missing = STORE / "metrics-test" / "pair2" / "seed-3.cif.gz"
saved = missing.read_bytes()
missing.unlink()
with Session(engine) as s:
    report = bm.compute_metrics(s, log=lambda m: None)
by_name = {r.name: r for r in report.runs}
check("a structure file that is not in the store is a failure for that structure only, the rest is calculated",
      by_name["ligand_plddt"].computed == 7 and by_name["ligand_plddt"].failed == 1 and by_name["ligand_pocket_contacts"].computed == 7 and any("not in the structure store" in v for v in report.failures.values()), (report.runs, report.failures))
check("... and for the pair metric of that pair", by_name["seed_ca_rmsd"].pair_rows == 1 and by_name["seed_ca_rmsd"].failed == 1 and any("seed_ca_rmsd pair" in k for k in report.failures))

with Session(engine) as s:
    metrics = {m.name: m for m in s.scalars(select(BoltzMetric))}
    check("metric definitions stored: level, unit, version, parameters", metrics["seed_ca_rmsd"].parameters == {"min_plddt": 50.0} and metrics["ligand_pocket_contacts"].parameters == {"cutoff_a": 4.0} and metrics["seed_ca_rmsd"].level == "pair" and metrics["ligand_plddt"].unit == "pLDDT (0-100)" and all(m.version == 1 for m in metrics.values()))
    vals = {(k[0], k[1]): s.scalar(select(BoltzStructureMetric).where(BoltzStructureMetric.structure_id == sid, BoltzStructureMetric.metric_id == metrics["ligand_plddt"].id)) for k, sid in structure_ids.items()}
    check("ligand_plddt: the mean B-factor of the binder's atoms (70+k, 80+k, 90+k -> 80+k)", all(abs(vals[(1, k)].value - (80.0 + k - 1)) < 1e-6 for k in range(1, 6)) and vals[(1, 1)].detail == {"chain": "K", "n_atoms": 3}, [(k, v.value if v else None) for k, v in vals.items()][:4])
    contacts = {k: s.scalar(select(BoltzStructureMetric).where(BoltzStructureMetric.structure_id == structure_ids[(1, k)], BoltzStructureMetric.metric_id == metrics["ligand_pocket_contacts"].id)) for k in range(1, 6)}
    check("ligand_pocket_contacts: residues within 4 A of the binder (A:3 and B:3 close, one or none when it moves away) with the residue list as detail",
          [c.value for c in contacts.values()] == [2, 2, 2, 1, 0] and contacts[1].detail["residues"] == ["A:3 ALA", "B:3 ALA"] and contacts[4].detail["residues"] == ["A:3 ALA"] and contacts[5].detail["residues"] == [], [(c.value, c.detail) for c in contacts.values()])
    check("the lower-ranked models of the predictions are not used", s.query(BoltzStructureMetric).count() == 14)

    def pair_row(metric, pair_index):
        job = s.scalar(select(BoltzJob).where(BoltzJob.job_name == f"pair{pair_index}"))
        return s.scalar(select(BoltzPairMetric)  # the row whose structures belong to the job of the pair
                        .join(BoltzPairMetricStructure, BoltzPairMetricStructure.pair_metric_id == BoltzPairMetric.id)
                        .join(BoltzStructure, BoltzStructure.id == BoltzPairMetricStructure.structure_id)
                        .join(BoltzPrediction, BoltzPrediction.id == BoltzStructure.prediction_id)
                        .where(BoltzPairMetric.metric_id == metrics[metric].id, BoltzPrediction.job_id == job.id).limit(1))

    check("a structure metric has no pair rows: boltz_pair_metric holds only the values of pair-level metrics",
          pair_row("ligand_pocket_contacts", 1) is None and pair_row("ligand_plddt", 2) is None
          and s.query(BoltzPairMetric).join(BoltzMetric).filter(BoltzMetric.level == "structure").count() == 0
          and s.query(BoltzPairMetric).join(BoltzMetric).filter(BoltzMetric.level == "pair").count() == 1)
    # pair metric against an independent calculation (scipy's rotation alignment)
    expected = []
    ids = [structure_ids[(1, k)] for k in range(1, 6)]
    for i in range(5):
        for j in range(i + 1, 5):
            ca_i, ca_j = coords_by_structure[ids[i]][2:], coords_by_structure[ids[j]][2:]  # without the 2 low-confidence residues of chain A
            a = ca_i - ca_i.mean(axis=0)
            b = ca_j - ca_j.mean(axis=0)
            _, rssd = Rotation.align_vectors(a, b)
            expected.append(rssd / np.sqrt(len(a)))
    rmsd_row = pair_row("seed_ca_rmsd", 1)
    check("seed_ca_rmsd: 10 values for 5 predictions, mean/SD/min/max equal an independent superposition",
          rmsd_row.n == 10 and abs(rmsd_row.mean - np.mean(expected)) < 2e-3 and abs(rmsd_row.sd - np.std(expected, ddof=1)) < 2e-3 and abs(rmsd_row.value_min - min(expected)) < 2e-3 and abs(rmsd_row.value_max - max(expected)) < 2e-3 and 0.1 < rmsd_row.mean < 1.0,  # mmCIF keeps 3 decimals
          (vars(rmsd_row), np.mean(expected)))

# ---------------------------------------------------------------- incremental: only what is missing
missing.write_bytes(saved)
with Session(engine) as s:
    report = bm.compute_metrics(s, log=lambda m: None)
by_name = {r.name: r for r in report.runs}
check("the missing structure is calculated on the next run, nothing else is redone",
      by_name["ligand_plddt"].computed == 1 and by_name["ligand_plddt"].todo == 1 and by_name["seed_ca_rmsd"].todo == 1 and not report.failures and by_name["ligand_plddt"].state == "current", (report.runs, report.failures))
with Session(engine) as s:
    check("... and the pair rows are still only those of the pair metric", s.query(BoltzPairMetric).join(BoltzMetric).filter(BoltzMetric.level == "structure").count() == 0)
with Session(engine) as s:
    report = bm.compute_metrics(s, log=lambda m: None)
check("a run with nothing new calculates nothing", all(r.todo == 0 and r.computed == 0 for r in report.runs), report.runs)

# ---------------------------------------------------------------- the pair rows are linked to their structures
with Session(engine) as s:
    row1 = s.scalar(select(BoltzPairMetric).join(BoltzMetric).where(BoltzMetric.name == "seed_ca_rmsd", BoltzPairMetric.n_predictions == 5))
    row2 = s.scalar(select(BoltzPairMetric).join(BoltzMetric).where(BoltzMetric.name == "seed_ca_rmsd", BoltzPairMetric.n_predictions == 3))
    check("a pair row is linked to the top-ranked structures of the predictions of its pair, and to nothing else",
          row1 is not None and sorted(l.structure_id for l in row1.structures) == sorted(structure_ids[(1, k)] for k in range(1, 6))
          and row2 is not None and sorted(l.structure_id for l in row2.structures) == sorted(structure_ids[(2, k)] for k in range(1, 4)))
    check("... each link repeats the metric of its row", all(l.metric_id == row1.metric_id for l in row1.structures))
    wrong_metric = s.scalar(select(BoltzMetric.id).where(BoltzMetric.name == "ligand_plddt"))
    row1_id, structure_of_pair2 = row1.id, structure_ids[(2, 1)]
c = sqlite3.connect(DB)
c.execute("pragma foreign_keys=on")
try:
    c.execute("insert into boltz_pair_metric_structure (pair_metric_id, structure_id, metric_id) values (?, ?, ?)", (row1_id, structure_of_pair2, wrong_metric))
    rejected = False
except sqlite3.IntegrityError:
    rejected = True
c.close()
check("rejected: a link that names another metric than its pair row (the foreign key covers row and metric)", rejected)

# a sixth prediction arrives: the pair metric is recalculated, the structure metrics only for the new structure
with Session(engine) as s:
    job = s.scalar(select(BoltzJob).where(BoltzJob.job_name == "pair1"))
    p = BoltzPrediction(job=job, seed=6)
    rel = "metrics-test/pair1/seed-6.cif.gz"
    ca = build_cif(STORE / rel, -2.5, (70.0, 80.0, 90.0), transform=(Rotation.from_rotvec(rng.normal(size=3)), rng.normal(scale=20, size=3)), noise=0.3, floppy=True)
    st = BoltzStructure(prediction=p, model_index=0, structure_path=rel, structure_sha256="0" * 64)
    s.add(st)
    s.commit()
with Session(engine) as s:
    report = bm.compute_metrics(s, log=lambda m: None)
by_name = {r.name: r for r in report.runs}
check("a new prediction: one new structure value per structure metric, the pair metric of that pair recalculated", by_name["ligand_plddt"].computed == 1 and by_name["seed_ca_rmsd"].pair_rows == 1 and by_name["seed_ca_rmsd"].todo == 1, report.runs)
with Session(engine) as s:
    row = s.scalar(select(BoltzPairMetric).join(BoltzMetric).where(BoltzMetric.name == "seed_ca_rmsd", BoltzPairMetric.n_predictions == 6))
    check("... now over 15 values for 6 predictions", row is not None and row.n == 15, row and vars(row))

# a row that lost one of its structures is out of date, whatever the number of its predictions says; a row without structures is removed
c = sqlite3.connect(DB)
c.execute("pragma foreign_keys=on")
c.execute("delete from boltz_pair_metric_structure where structure_id = (select min(l.structure_id) from boltz_pair_metric_structure l "
          "join boltz_pair_metric p on p.id = l.pair_metric_id where p.n_predictions = 6)")
c.commit()
c.close()
with Session(engine) as s:
    dry = bm.compute_metrics(s, ["seed_ca_rmsd"], dry_run=True, log=lambda m: None)
check("a pair row that lost one of its structures is out of date: the structures are compared, not their number", dry.runs[0].todo == 1, dry.runs)
c = sqlite3.connect(DB)
c.execute("pragma foreign_keys=on")
c.execute("delete from boltz_pair_metric_structure where pair_metric_id = (select id from boltz_pair_metric where n_predictions = 3)")
c.commit()
unlinked_before = c.execute("select count(*) from boltz_pair_metric where id not in (select pair_metric_id from boltz_pair_metric_structure)").fetchone()[0]
c.close()
with Session(engine) as s:
    report = bm.compute_metrics(s, ["seed_ca_rmsd"], log=lambda m: None)
c = sqlite3.connect(DB)
check("a run removes the rows that are linked to no structure and calculates both pairs again",
      unlinked_before == 1 and c.execute("select count(*) from boltz_pair_metric where id not in (select pair_metric_id from boltz_pair_metric_structure)").fetchone()[0] == 0
      and report.runs[0].pair_rows == 2 and sorted(r[0] for r in c.execute("select n_predictions from boltz_pair_metric")) == [3, 6], (report.runs, unlinked_before))
c.close()

# ---------------------------------------------------------------- interrupted / limited, then continued
with Session(engine) as s:
    for t in (BoltzPairMetric, BoltzStructureMetric):
        s.query(t).delete()
    s.commit()
with Session(engine) as s:
    report = bm.compute_metrics(s, ["ligand_plddt"], limit=3, log=lambda m: None)
    first = s.query(BoltzStructureMetric).count()
    pairs_after_limit = s.query(BoltzPairMetric).join(BoltzMetric).filter(BoltzMetric.name == "ligand_plddt").count()
with Session(engine) as s:
    report2 = bm.compute_metrics(s, ["ligand_plddt"], log=lambda m: None)
    total = s.query(BoltzStructureMetric).count()
check("--limit calculates only a part (3 structures); the next run continues with the rest (9 in total)",
      first == 3 and report2.runs[0].computed == 6 and total == 9 and pairs_after_limit == 0, (first, report2.runs, total))

# ---------------------------------------------------------------- a new method version recomputes
spec = bm.REGISTRY["ligand_plddt"]
bm.REGISTRY["ligand_plddt"] = dataclasses.replace(spec, version=2, function=lambda ctx: (1.0, None))
with Session(engine) as s:
    report = bm.compute_metrics(s, ["ligand_plddt"], dry_run=True, log=lambda m: None)
check("dry run before the version change: reported as outdated, nothing dropped", report.runs[0].state == "outdated" and report.runs[0].todo == 9 and sqlite3.connect(DB).execute("select count(*) from boltz_structure_metric").fetchone()[0] == 9, report.runs)
with Session(engine) as s:
    report = bm.compute_metrics(s, ["ligand_plddt"], log=lambda m: None)
    values = {v for (v,) in s.execute(select(BoltzStructureMetric.value).join(BoltzMetric).where(BoltzMetric.name == "ligand_plddt"))}
    version = s.scalar(select(BoltzMetric.version).where(BoltzMetric.name == "ligand_plddt"))
check("a raised version drops the old values and recomputes all of them with the new method", report.runs[0].state == "outdated" and values == {1.0} and version == 2 and report.runs[0].computed == 9, (report.runs, values, version))
bm.REGISTRY["ligand_plddt"] = spec
with Session(engine) as s:
    report = bm.compute_metrics(s, ["ligand_plddt"], recompute=True, log=lambda m: None)
    values = {round(v, 3) for (v,) in s.execute(select(BoltzStructureMetric.value).join(BoltzMetric).where(BoltzMetric.name == "ligand_plddt"))}
check("--recompute redoes the values even with an unchanged version", report.runs[0].state == "outdated" and 1.0 not in values and report.runs[0].computed == 9, values)

# ---------------------------------------------------------------- the same values from worker processes
def values_snapshot():
    c = sqlite3.connect(DB)
    structure = c.execute("select v.structure_id, m.name, v.value, v.detail from boltz_structure_metric v join boltz_metric m on m.id=v.metric_id order by 1, 2").fetchall()
    pair = c.execute(  # the pair of a row is read through its first structure; the linked structure ids are part of the comparison
        "select m.name, j.campaign_id, j.synthetase_id, j.substrate_id, j.substrate_form, j.oligomeric_state, p.n_predictions, p.n, p.mean, p.sd, p.value_min, p.value_max, "
        "(select group_concat(structure_id) from (select structure_id from boltz_pair_metric_structure where pair_metric_id = p.id order by 1)) "
        "from boltz_pair_metric p join boltz_metric m on m.id = p.metric_id "
        "join boltz_pair_metric_structure l on l.pair_metric_id = p.id and l.structure_id = (select min(structure_id) from boltz_pair_metric_structure where pair_metric_id = p.id) "
        "join boltz_structure st on st.id = l.structure_id join boltz_prediction pr on pr.id = st.prediction_id join boltz_job j on j.id = pr.job_id "
        "order by 1, 2, 3, 4, 5, 6").fetchall()
    c.close()
    return structure, pair


with Session(engine) as s:
    for table in (BoltzPairMetric, BoltzStructureMetric):
        s.query(table).delete()
    s.commit()
with Session(engine) as s:
    sequential = bm.compute_metrics(s, workers=1, log=lambda m: None)
single = values_snapshot()
check("(reference) one process calculated everything", len(single[0]) > 10 and len(single[1]) >= 2 and not sequential.failures, (len(single[0]), len(single[1]), sequential.failures))
with Session(engine) as s:
    for table in (BoltzPairMetric, BoltzStructureMetric):
        s.query(table).delete()
    s.commit()
p = subprocess.run([sys.executable, str(ROOT / "scripts" / "compute_boltz_metrics.py"), "--workers", "3"], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
parallel = values_snapshot()
check("3 worker processes: the script reports them and finishes without failures", p.returncode == 0 and "3 worker process(es)" in p.stdout and "FAILED" not in p.stdout, p.stdout[-600:])
check("3 worker processes: every structure value, detail and pair statistic equals the one-process result",
      parallel[0] == single[0] and parallel[1] == single[1], (len(parallel[0]), len(single[0]), len(parallel[1]), len(single[1])))
p = subprocess.run([sys.executable, str(ROOT / "scripts" / "compute_boltz_metrics.py"), "--workers", "3"], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("a second parallel run has nothing to do", p.returncode == 0 and all(" 0 structure(s) to do" in l or " 0 pair(s) to do" in l for l in p.stdout.splitlines() if l.startswith("[calculated")), p.stdout[-400:])
# a metric that fails in a worker (its file is missing) is reported, the others are calculated
bad_path = STORE / "metrics-test" / "pair2" / "seed-1.cif.gz"
bad_bytes = bad_path.read_bytes()
bad_path.unlink()
with Session(engine) as s:
    for table in (BoltzPairMetric, BoltzStructureMetric):
        s.query(table).delete()
    s.commit()
p = subprocess.run([sys.executable, str(ROOT / "scripts" / "compute_boltz_metrics.py"), "--workers", "3"], env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("a failure inside a worker is reported with its reason, the other structures are calculated and stored", p.returncode == 1 and "not in the structure store" in p.stdout and len(values_snapshot()[0]) == len(single[0]) - 2, p.stdout[-500:])
bad_path.write_bytes(bad_bytes)

# ---------------------------------------------------------------- cascades
with Session(engine) as s:
    n_before = s.query(BoltzStructureMetric).count()
c = sqlite3.connect(DB)
c.execute("pragma foreign_keys=on")
c.execute("delete from boltz_prediction where job_id = (select id from boltz_job where job_name = 'pair2')")
c.commit()
n_after = c.execute("select count(*) from boltz_structure_metric").fetchone()[0]
check("deleting predictions removes their metric values", n_after < n_before, (n_before, n_after))
c.execute("delete from boltz_campaign where name = 'metrics-test'")
c.commit()
check("deleting the campaign removes the structure values and the links of the pair rows; the metric definitions stay",
      c.execute("select count(*) from boltz_pair_metric_structure").fetchone()[0] == 0 and c.execute("select count(*) from boltz_structure_metric").fetchone()[0] == 0 and c.execute("select count(*) from boltz_metric").fetchone()[0] == len(bm.REGISTRY))
c.close()
with Session(engine) as s:
    removed = delete_unlinked_pair_metrics(s)
    s.commit()
c = sqlite3.connect(DB)
check("... the pair rows that are left without structures are removed by delete_unlinked_pair_metrics", removed > 0 and c.execute("select count(*) from boltz_pair_metric").fetchone()[0] == 0, removed)
c.close()

# ---------------------------------------------------------------- script and Admin task
env = dict(os.environ)
script = str(ROOT / "scripts" / "compute_boltz_metrics.py")
p = subprocess.run([sys.executable, script, "--list"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("--list shows the metrics and their state", p.returncode == 0 and "seed_ca_rmsd" in p.stdout and "ligand_plddt" in p.stdout, p.stdout)
p = subprocess.run([sys.executable, script, "--metric", "nope"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("script: an unknown metric exits with the error and the available names", p.returncode == 1 and "unknown metric" in p.stdout and "ligand_plddt" in p.stdout, p.stdout)
p = subprocess.run([sys.executable, script, "--dry-run", "--metric", "ligand_plddt"], env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True, encoding="utf-8")
check("script: dry run", p.returncode == 0 and "Dry run" in p.stdout and "would calculate" in p.stdout, p.stdout)
import core.admin as admin
task = admin.get_task("boltz-metrics")
args, clean = task.build_args({"metric": "ligand_plddt,seed_ca_rmsd", "limit": "10"})
check("Admin task is registered with a dry run and its options become script arguments", task.available and task.has_dry_run and args == ["--metric=ligand_plddt,seed_ca_rmsd", "--limit=10"], args)

shutil.rmtree(WORK, ignore_errors=True)
finish()
