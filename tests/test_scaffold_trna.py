"""parent_scaffold_trna (revision b5d8f2a3c617) and the tRNA a synthetase gets from it (core/prediction/trna.py).
AARS_DB_PATH = a scratch copy of a database of the current schema (run_all.py brings it to head)."""
import os
import sqlite3
from pathlib import Path

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from core.db import SessionLocal  # noqa: E402
from core.models import ParentScaffold, Synthetase, Trna  # noqa: E402
from core.prediction.errors import BoltzError  # noqa: E402
from core.prediction.trna import synthetases_with_trna, trna_for_synthetase  # noqa: E402

c = sqlite3.connect(DB)
links = c.execute("select p.name, t.lab_class from parent_scaffold_trna l join parent_scaffold p on p.id = l.parent_scaffold_id join trna t on t.id = l.trna_id").fetchall()
by_name = {}
for name, lab in links:
    by_name.setdefault(name, set()).add(lab)
check("the scaffolds that are on plates are linked to the tRNA of their reporters",
      by_name.get("Methanosarcina barkeri PylRS") == {"Mb"} and by_name.get("Methanosarcina mazei PylRS") == {"Mb"} and by_name.get("Methanomethylophilus alvus PylRS") == {"Ma"}
      and by_name.get("Methanocaldococcus jannaschii TyrRS") == {"Mj"} and by_name.get("ISO4-G1 PylRS") == {"G1"}, by_name)
check("every scaffold that has plate wells has a link", c.execute(
    "select count(*) from parent_scaffold p where p.id in (select s.parent_scaffold_id from synthetase s join plate_well w on w.synthetase_id = s.id) "
    "and p.id not in (select parent_scaffold_id from parent_scaffold_trna)").fetchone()[0] == 0)
check("the link's key is (scaffold, tRNA)", c.execute("select count(*) - count(distinct parent_scaffold_id || '-' || trna_id) from parent_scaffold_trna").fetchone()[0] == 0)

# a synthetase without wells gets the tRNA of its scaffold; one with wells keeps the one of its reporters
with SessionLocal() as session:
    no_wells = session.execute(
        __import__("sqlalchemy").text(
            "select s.id, s.parent_scaffold_id from synthetase s where not exists (select 1 from plate_well w where w.synthetase_id = s.id) "
            "and s.parent_scaffold_id in (select parent_scaffold_id from parent_scaffold_trna) limit 1")).first()
    if no_wells is None:  # a fixture without imported synthetases: make one
        scaffold = session.query(ParentScaffold).filter(ParentScaffold.id.in_([r[0] for r in c.execute("select parent_scaffold_id from parent_scaffold_trna")])).first()
        synthetase = Synthetase(name="test synthetase without wells", parent_scaffold_id=scaffold.id)
        session.add(synthetase)
        session.flush()
        no_wells = (synthetase.id, scaffold.id)
    sid, scaffold_id = no_wells
    trna, source = trna_for_synthetase(session, sid)
    expected = c.execute("select min(trna_id) from parent_scaffold_trna where parent_scaffold_id = ?", (scaffold_id,)).fetchone()[0]
    check("a synthetase without wells gets the (smallest) tRNA of its parent scaffold", trna.id == expected and source.startswith("parent scaffold"), (trna.id, expected, source))
    check("it counts as having a tRNA", sid in synthetases_with_trna(session))
    with_wells = c.execute("select s.id from synthetase s join plate_well w on w.synthetase_id = s.id join plate_well_reporter r on r.plate_well_id = w.id and r.is_primary = 1 join reporter_plasmid rp on rp.id = r.reporter_plasmid_id where rp.trna_id is not null limit 1").fetchone()[0]
    trna2, source2 = trna_for_synthetase(session, with_wells)
    check("a synthetase with wells still gets the tRNA of its primary reporter", source2.startswith("primary reporter"), source2)
    bare = c.execute(
        "select s.id from synthetase s where not exists (select 1 from plate_well w where w.synthetase_id = s.id) "
        "and (s.parent_scaffold_id is null or s.parent_scaffold_id not in (select parent_scaffold_id from parent_scaffold_trna)) limit 1").fetchone()
    if bare is None:  # the fixture has no such synthetase: a scaffold without a tRNA
        scaffold = ParentScaffold(name="test scaffold without a tRNA", oligomeric_state="monomer")
        session.add(scaffold)
        session.flush()
        synthetase = Synthetase(name="test synthetase without wells and tRNA", parent_scaffold_id=scaffold.id)
        session.add(synthetase)
        session.flush()
        bare = (synthetase.id,)
    try:
        trna_for_synthetase(session, bare[0])
        check("no wells and no scaffold tRNA is an error", False)
    except BoltzError as error:
        check("no wells and no scaffold tRNA is an error", "no tRNA" in str(error), str(error))
    session.rollback()
# an imported synthetase (no wells) of an existing scaffold gets the tRNA of its scaffold, here the Mj tRNA of the M. jannaschii TyrRS
imported = c.execute("select s.id from synthetase s join parent_scaffold p on p.id = s.parent_scaffold_id where p.name = 'Methanocaldococcus jannaschii TyrRS' and not exists (select 1 from plate_well w where w.synthetase_id = s.id) limit 1").fetchone()
if imported is not None:
    with SessionLocal() as session:
        trna, source = trna_for_synthetase(session, imported[0])
        check("a M. jannaschii TyrRS without wells gets the Mj tRNA through its scaffold", trna.lab_class == "Mj" and trna.organism == "Methanocaldococcus jannaschii" and source.startswith("parent scaffold"), (trna.lab_class, trna.organism, source))
check("the four lab tRNAs have their organism", c.execute("select count(*) from trna where lab_class is not null and organism is not null").fetchone()[0] == 4)
check_schema_matches_models()
finish()
