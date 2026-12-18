"""The boltz_* tables: model and database agree, CHECK / UNIQUE / foreign-key constraints, cascades, JSON columns.
AARS_DB_PATH = a scratch copy of the test fixture (any revision at head; the test adds its own rows and removes its campaign)."""
import hashlib
import os
import sqlite3
from pathlib import Path

from _helpers import FIXTURE_DB, ROOT, check, finish, upgrade_to_head, check_schema_matches_models  # noqa: E402 (also puts the project root on sys.path)
SCRATCH = Path(os.environ["AARS_DB_PATH"])
SOURCE = FIXTURE_DB
assert SCRATCH.resolve() != SOURCE.resolve()
os.chdir(ROOT)

from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError



def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def boltz_counts(db):
    con = sqlite3.connect(db)
    names = [r[0] for r in con.execute("select name from sqlite_master where type='table' and name like 'boltz\\_%' escape '\\' order by 1")]
    counts = {t: con.execute(f'select count(*) from "{t}"').fetchone()[0] for t in names}
    con.close()
    return counts


source_hash = sha(SOURCE)
upgrade_to_head()  # a no-op on a migrated copy; makes the test work on an older copy too

check_schema_matches_models()

# ---- data, constraints, cascades (through the app's engine: foreign keys ON)
from core.db import SessionLocal, engine
from core.models import (BoltzAffinity, BoltzCampaign, BoltzChain, BoltzInputSequence, BoltzJob, BoltzMsa, BoltzPrediction,
                         BoltzStructure, Substrate, Synthetase, SynthetaseSequence)

start = boltz_counts(SCRATCH)
check("the base boltz tables exist", {"boltz_affinity", "boltz_campaign", "boltz_chain", "boltz_job", "boltz_msa", "boltz_prediction", "boltz_structure"} <= set(start), str(sorted(start)))

with SessionLocal() as s:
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
    syn = s.get(Synthetase, seq.synthetase_id)
    sub = s.scalars(select(Substrate).where(Substrate.smiles.is_not(None))).first()

    def make_job(campaign, name, **kw):
        values = dict(campaign=campaign, job_name=name, synthetase_id=syn.id, substrate_id=sub.id, protein_sequence_id=protein.id,
                      trna_sequence_id=trna.id, substrate_form="free", oligomeric_state="dimer", ligand_smiles=sub.smiles, msa_mode="cached")
        values.update(kw)
        return BoltzJob(**values)

    camp = BoltzCampaign(name="test-euler", source="euler", settings={"selector": "tested"})
    msa = BoltzMsa(input_sequence_id=protein.id, sequence_key="abc123", n_alignments=100)
    job = make_job(camp, "mw42__bock__dimer", msa=msa, seeds=[1, 2], boltz_args=["--use_potentials"], conditions={"id": "x"})
    job.chains = [BoltzChain(chain_id="A", role="protein", protomer_index=0), BoltzChain(chain_id="K", role="substrate", protomer_index=0)]
    pred = BoltzPrediction(job=job, seed=1, slurm_job_id="123", command=["boltz", "predict"])
    struct = BoltzStructure(prediction=pred, ligand_iptm=0.9, chains_ptm={"A": 0.8}, pair_chains_iptm={"A": {"K": 0.7}}, structure_path="x/y.cif.gz", structure_sha256="0" * 64)
    struct.affinity = BoltzAffinity(binder_chain_id="K", affinity_pred_value=-1.2)
    s.add_all([camp, msa, job, pred, struct])
    s.commit()
    job_id, syn_id, camp_id = job.id, syn.id, camp.id
    check("rows insert; server defaults apply", job.use_potentials == 0 and struct.model_index == 0 and job.imported_at is not None)
    check("relationships work both ways", s.get(BoltzStructure, struct.id).prediction.job.synthetase.id == syn_id and s.get(BoltzStructure, struct.id).affinity.affinity_pred_value == -1.2)
    check("JSON columns round-trip", s.get(BoltzStructure, struct.id).pair_chains_iptm == {"A": {"K": 0.7}} and s.get(BoltzJob, job_id).seeds == [1, 2])
    got = s.get(BoltzJob, job_id)
    check("a job has its protein and tRNA sequence rows and no outdated reason by default",
          got.protein_sequence.kind == "protein" and got.trna_sequence.id == trna.id and got.trna_sequence.kind == "rna" and got.outdated_reason is None)


def rejected(name, build):
    with SessionLocal() as s:
        try:
            s.add(build(s))
            s.commit()
            check(name, False, "was accepted")
        except IntegrityError:
            s.rollback()
            check(name, True)


with SessionLocal() as s:
    j = s.get(BoltzJob, job_id)
    seq_id, trna_id, sub_id = j.protein_sequence_id, j.trna_sequence_id, j.substrate_id
good = dict(synthetase_id=syn_id, substrate_id=sub_id, protein_sequence_id=seq_id, trna_sequence_id=trna_id, substrate_form="free",
            oligomeric_state="dimer", ligand_smiles="C", msa_mode="cached")
rejected("bad substrate_form", lambda s: BoltzJob(campaign_id=camp_id, job_name="a", **{**good, "substrate_form": "x"}))
rejected("bad oligomeric_state", lambda s: BoltzJob(campaign_id=camp_id, job_name="a", **{**good, "oligomeric_state": "pentamer"}))
rejected("bad msa_mode", lambda s: BoltzJob(campaign_id=camp_id, job_name="a", **{**good, "msa_mode": "x"}))
rejected("bad use_potentials", lambda s: BoltzJob(campaign_id=camp_id, job_name="a", use_potentials=2, **good))
rejected("duplicate (campaign, job_name)", lambda s: BoltzJob(campaign_id=camp_id, job_name="mw42__bock__dimer", **good))
rejected("job with a missing synthetase", lambda s: BoltzJob(campaign_id=camp_id, job_name="b", **{**good, "synthetase_id": 999999}))
rejected("job with a missing tRNA sequence", lambda s: BoltzJob(campaign_id=camp_id, job_name="b", **{**good, "trna_sequence_id": 999999}))
rejected("bad input sequence kind", lambda s: BoltzInputSequence(kind="dna", sequence="ACGT"))
rejected("duplicate input sequence", lambda s: BoltzInputSequence(kind="rna", sequence=s.get(BoltzInputSequence, trna_id).sequence))
rejected("bad campaign source", lambda s: BoltzCampaign(name="z", source="cloud"))
rejected("duplicate campaign name", lambda s: BoltzCampaign(name="test-euler", source="local"))
rejected("bad chain role", lambda s: BoltzChain(job_id=job_id, chain_id="Z", role="water"))
rejected("duplicate chain id in a job", lambda s: BoltzChain(job_id=job_id, chain_id="A", role="protein"))
rejected("duplicate (job, seed)", lambda s: BoltzPrediction(job_id=job_id, seed=1))
rejected("second affinity for a structure", lambda s: BoltzAffinity(structure_id=s.scalars(select(BoltzStructure).where(BoltzStructure.structure_path == "x/y.cif.gz")).first().id))
rejected("duplicate sequence_key", lambda s: BoltzMsa(sequence_key="abc123"))
with SessionLocal() as s:  # local runs have no seed: two NULL seeds are not blocked by SQLite (one prediction per local job by convention)
    s.add(BoltzPrediction(job_id=job_id, seed=None))
    s.commit()
    check("a NULL seed is allowed (local runs)", True)

with SessionLocal() as s:
    try:
        s.execute(text("delete from synthetase where id = :i"), {"i": syn_id})
        s.commit()
        check("deleting a synthetase used by a job is blocked", False)
    except IntegrityError:
        s.rollback()
        check("deleting a synthetase used by a job is blocked", True)

with SessionLocal() as s:
    try:
        s.execute(text("delete from boltz_input_sequence where id = :i"), {"i": trna_id})
        s.commit()
        check("deleting an input sequence used by a job is blocked", False)
    except IntegrityError:
        s.rollback()
        check("deleting an input sequence used by a job is blocked", True)

# ---- cascade: campaign -> everything below (counted against the state before this test added its rows)
with SessionLocal() as s:
    s.execute(text("insert into boltz_campaign (name, source) values ('tmp', 'local')"))
    s.commit()
engine.dispose()
con = sqlite3.connect(SCRATCH)
con.execute("pragma foreign_keys=on")
con.execute("delete from boltz_campaign where id = ?", (camp_id,))
con.commit()
con.close()
after = boltz_counts(SCRATCH)
check("deleting a campaign removes its jobs, chains, predictions, structures, affinities",
      all(after[t] == start[t] for t in ("boltz_job", "boltz_chain", "boltz_prediction", "boltz_structure", "boltz_affinity")), f"{start} -> {after}")
check("... but keeps the MSA row and the other campaigns", after["boltz_msa"] == start["boltz_msa"] + 1 and after["boltz_campaign"] == start["boltz_campaign"] + 1, f"{start} -> {after}")

engine.dispose()
check("the fixture file was not touched", sha(SOURCE) == source_hash)
finish()
