"""The PoseBusters metrics on real structures. AARS_DB_PATH = a scratch copy of the test fixture (at head)."""
import gzip
import io
import os
import shutil
import sqlite3
import sys
import time
from pathlib import Path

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
_con = sqlite3.connect(DB)  # the copy may already hold PoseBusters values (calculated on the live database): start without them
for _table in ("boltz_pair_metric", "boltz_structure_metric"):
    _con.execute(f"delete from {_table} where metric_id in (select id from boltz_metric where name like 'posebusters%')")
_con.commit()
_con.close()

import numpy as np
from Bio.PDB import MMCIFIO, MMCIFParser
from posebusters import PoseBusters
from rdkit import Chem
from sqlalchemy import select
from sqlalchemy.orm import Session

import core.boltz.metrics as bm
from core.boltz.metrics.metrics import posebusters as pbm
from core.db import engine
from core.models import BoltzJob, BoltzMetric, BoltzPairMetric, BoltzPrediction, BoltzStructure, BoltzStructureMetric

NAMES = ["posebusters_passed_fraction", "posebusters_all_passed"]

check("the two metrics are registered for ncAA-AMP (amp) jobs only", all(bm.REGISTRY[n].forms == ("amp",) and bm.REGISTRY[n].level == "structure" for n in NAMES))

# ---- which structures are to do: only those of amp jobs
c = sqlite3.connect(DB)
n_amp = c.execute("select count(*) from boltz_structure s join boltz_prediction p on p.id=s.prediction_id join boltz_job j on j.id=p.job_id where s.model_index=0 and j.substrate_form='amp'").fetchone()[0]
n_all = c.execute("select count(*) from boltz_structure where model_index=0").fetchone()[0]
c.close()
with Session(engine) as s:
    report = bm.compute_metrics(s, NAMES + ["ligand_plddt"], dry_run=True, log=lambda m: None)
by = {r.name: r for r in report.runs}
check("dry run: the PoseBusters metrics are to do for the structures of amp jobs only (not for the others)", by[NAMES[0]].todo == n_amp and by[NAMES[1]].todo == n_amp and 0 < n_amp, (by[NAMES[0]].todo, n_amp, n_all))
check("(this copy has structures of other forms too: the restriction is really exercised)", n_all > n_amp, (n_all, n_amp))

# ---- real structures: the first 5 amp structures (their files are copied into a temporary store)
with Session(engine) as s:
    ids = [i for (i,) in s.execute(select(BoltzStructure.id).join(BoltzPrediction).join(BoltzJob).where(BoltzStructure.model_index == 0, BoltzJob.substrate_form == "amp").order_by(BoltzStructure.id).limit(5))]
    paths = [s.get(BoltzStructure, i).structure_path for i in ids]
for rel in paths:
    (STORE / rel).parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(REAL_STORE / rel, STORE / rel)
con = sqlite3.connect(DB)  # only these structures stay in the scratch copy (their files are the only ones in the temporary store)
con.execute("pragma foreign_keys=on")
con.execute(f"delete from boltz_prediction where id not in (select prediction_id from boltz_structure where id in ({','.join(map(str, ids))}))")
con.commit()
con.close()
t0 = time.time()
with Session(engine) as s:
    report = bm.compute_metrics(s, NAMES, limit=5, log=lambda m: None)
elapsed = time.time() - t0
by = {r.name: r for r in report.runs}
check("5 real structures: all calculated, none failed", all(by[n].computed == 5 and by[n].failed == 0 for n in NAMES) and not report.failures, (report.runs, report.failures))
check(f"fast enough to run over thousands of structures ({elapsed / 5:.1f} s per structure for both metrics)", elapsed / 5 < 5, elapsed)

with Session(engine) as s:
    metric = {m.name: m for m in s.scalars(select(BoltzMetric))}
    frac = {r.structure_id: r for r in s.scalars(select(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == metric[NAMES[0]].id))}
    allp = {r.structure_id: r for r in s.scalars(select(BoltzStructureMetric).where(BoltzStructureMetric.metric_id == metric[NAMES[1]].id))}
    check("values are fractions between 0 and 1 and 0/1; the checks and the failed ones are in the detail",
          set(frac) == set(ids) and all(0 <= r.value <= 1 for r in frac.values()) and all(r.value in (0.0, 1.0) for r in allp.values())
          and all(set(r.detail["checks"]) == set(pbm.COUNTED_CHECKS) and r.detail["chain"] for r in frac.values()), [(r.value, r.detail) for r in list(frac.values())[:1]])
    check("all-passed equals 'no failed check' and the fraction equals passed / checks", all((allp[i].value == 1.0) == (frac[i].detail["failed"] == []) and abs(frac[i].value - (16 - len(frac[i].detail["failed"])) / 16) < 1e-9 for i in ids))
    check("metric definitions: parameters list the config and the counted checks", metric[NAMES[0]].parameters["config"] == "dock" and len(metric[NAMES[0]].parameters["checks"]) == 16)
    print("   results:", [(round(frac[i].value, 3), frac[i].detail["failed"]) for i in ids])

    # an independent run through files (SDF + PDB), the way PoseBusters is normally used
    structure = s.get(BoltzStructure, ids[0])
    ctx = bm.StructureContext(structure)
    mol = pbm.ligand_mol(ctx)
    sdf = WORK / "ligand.sdf"
    writer = Chem.SDWriter(str(sdf))
    writer.write(mol)
    writer.close()
    from Bio.PDB import PDBIO, Select
    keep = set(ctx.chain_ids("protein")) | set(ctx.chain_ids("mg"))

    class Chosen(Select):
        def accept_chain(self, chain):
            return chain.id in keep

    pdb = WORK / "protein.pdb"
    io_ = PDBIO()
    io_.set_structure(ctx.model.get_parent())
    io_.save(str(pdb), Chosen())
    table = PoseBusters(config="dock").bust(sdf, None, pdb)
    independent = {name: bool(table.iloc[0][name]) for name in pbm.COUNTED_CHECKS}
    check("an independent PoseBusters run on SDF and PDB files gives the same result for every check", independent == frac[ids[0]].detail["checks"], (independent, frac[ids[0]].detail["checks"]))

    # the fraction of valid poses is per structure (0 or 1); a pair's fraction is the mean over its structures, nothing is stored per pair
    n_pair = s.query(BoltzPairMetric).filter(BoltzPairMetric.metric_id == metric[NAMES[1]].id).count()
    flags = list(s.scalars(select(BoltzStructureMetric.value).where(BoltzStructureMetric.metric_id == metric[NAMES[1]].id)))
    check("posebusters_all_passed: one 0/1 value per structure, no pair rows", n_pair == 0 and len(flags) >= 1 and all(v in (0.0, 1.0) for v in flags), (n_pair, flags[:5]))

# ---- a deliberately bad pose: the ligand moved into the protein must fail the protein checks
with Session(engine) as s:
    base = s.get(BoltzStructure, ids[1])
    job = base.prediction.job
    binder = bm.StructureContext(base).binder_chain
    model = MMCIFParser(QUIET=True).get_structure("s", io.StringIO(gzip.decompress((STORE / base.structure_path).read_bytes()).decode()))[0]
    centre = np.mean([a.coord for a in model[bm.StructureContext(base).chain_ids("protein")[0]].get_atoms()], axis=0)
    ligand_centre = np.mean([a.coord for a in model[binder].get_atoms()], axis=0)
    for atom in model[binder].get_atoms():
        atom.coord = atom.coord - ligand_centre + centre  # into the middle of the protein
    io_cif = MMCIFIO()
    io_cif.set_structure(model.get_parent())
    tmp = WORK / "bad.cif"
    io_cif.save(str(tmp))
    rel = "bad/bad.cif.gz"
    (STORE / rel).parent.mkdir(parents=True)
    (STORE / rel).write_bytes(gzip.compress(tmp.read_bytes()))
    pred = BoltzPrediction(job_id=job.id, seed=-12345)
    s.add(pred)
    s.flush()
    bad = BoltzStructure(prediction_id=pred.id, model_index=0, structure_path=rel, structure_sha256="0" * 64)
    s.add(bad)
    s.commit()
    bad_id = bad.id
with Session(engine) as s:
    report = bm.compute_metrics(s, NAMES, log=lambda m: None)
with Session(engine) as s:
    detail = s.scalar(select(BoltzStructureMetric).where(BoltzStructureMetric.structure_id == bad_id, BoltzStructureMetric.metric_id == metric[NAMES[0]].id))
    flag = s.scalar(select(BoltzStructureMetric).where(BoltzStructureMetric.structure_id == bad_id, BoltzStructureMetric.metric_id == metric[NAMES[1]].id))
    check("a ligand moved into the protein fails: no clash / volume checks pass, all-passed is 0, the fraction is below 1",
          flag.value == 0.0 and detail.value < 1.0 and "minimum_distance_to_protein" in detail.detail["failed"] and "volume_overlap_with_protein" in detail.detail["failed"], detail.detail)
    check("... and its internal geometry checks still pass (the ligand itself was only moved)", "bond_lengths" not in detail.detail["failed"] and "bond_angles" not in detail.detail["failed"], detail.detail["failed"])

# ---- a job whose SMILES does not match the atoms in the structure: a failure for that structure, nothing stored
with Session(engine) as s:
    job = s.get(BoltzStructure, ids[2]).prediction.job
    job_id = job.id
    saved = (job.ligand_smiles_by_chain, job.ligand_smiles)
    first_chain = bm.StructureContext(s.get(BoltzStructure, ids[2])).binder_chain
    job.ligand_smiles_by_chain = {first_chain: "CC(=O)O"}
    s.commit()
    s.query(BoltzStructureMetric).filter(BoltzStructureMetric.structure_id == ids[2]).delete()
    s.commit()
with Session(engine) as s:
    report = bm.compute_metrics(s, NAMES, log=lambda m: None)
by = {r.name: r for r in report.runs}
with Session(engine) as s:
    stored = s.query(BoltzStructureMetric).filter(BoltzStructureMetric.structure_id == ids[2], BoltzStructureMetric.metric_id == metric[NAMES[0]].id).count()
check("a SMILES that does not fit the structure's atoms is a failure for that structure with a clear reason, nothing stored for it",
      by[NAMES[0]].failed == 1 and by[NAMES[0]].computed == 0 and any("atom order" in v for v in report.failures.values()) and stored == 0, (report.runs, report.failures))
with Session(engine) as s:
    job = s.get(BoltzJob, job_id)
    job.ligand_smiles_by_chain, job.ligand_smiles = saved
    s.commit()

# ---- nothing for free-form jobs and nothing is reported for them
c = sqlite3.connect(DB)
n_free_values = c.execute("select count(*) from boltz_structure_metric v join boltz_metric m on m.id=v.metric_id join boltz_structure s on s.id=v.structure_id join boltz_prediction p on p.id=s.prediction_id join boltz_job j on j.id=p.job_id where m.name like 'posebusters%' and j.substrate_form != 'amp'").fetchone()[0]
c.close()
check("no PoseBusters value for a job that is not ncAA-AMP", n_free_values == 0)

shutil.rmtree(WORK, ignore_errors=True)
finish()
