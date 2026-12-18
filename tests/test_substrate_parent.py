"""substrate.derived_from: the parent amino acid of a substrate (column, CHECK, the classification of the known substrates, the API and the pages).
AARS_DB_PATH = a scratch copy of a database of the current schema."""
import os
import sqlite3
from pathlib import Path

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)


from core.models.catalog import SUBSTRATE_PARENTS  # noqa: E402


def parents() -> dict[str, str | None]:
    with sqlite3.connect(DB) as c:
        return {r[0]: r[1] for r in c.execute("select coalesce(abbreviation, full_name), derived_from from substrate")}


# ---------------------------------------------------------------- the column and its CHECK
c = sqlite3.connect(DB)
check("substrate.derived_from is a nullable column", {r[1]: r[3] for r in c.execute("pragma table_info(substrate)")}.get("derived_from") == 0)
used = {r[0] for r in c.execute("select distinct derived_from from substrate where derived_from is not null")}
check("every value in use is one of the allowed parents", used <= set(SUBSTRATE_PARENTS), used - set(SUBSTRATE_PARENTS))
try:
    c.execute("update substrate set derived_from = 'glycine' where id = (select min(id) from substrate)")
    check("the database refuses a parent outside the list", False)
except sqlite3.IntegrityError:
    check("the database refuses a parent outside the list", True)
c.rollback()
c.execute("update substrate set derived_from = null where id = (select min(id) from substrate)")
check("a substrate may have no parent (NULL)", True)
c.rollback()
check("no substrate with a SMILES is left without a parent", c.execute("select count(*) from substrate where smiles is not null and derived_from is null").fetchone()[0] == 0)
c.close()
check_schema_matches_models()

# ---------------------------------------------------------------- the parent of the known substrates (by abbreviation)
p = parents()
expected = {
    "lysine": ["BocK", "AcK", "CbzK", "Pyl", "BocK-OH", "Hcit", "hArg·HCl", "AznL", "δ-thiol-Lys (Boc)", "TCOK", "SczK"],
    "phenylalanine": ["Phe", "4-AzF", "Bpa", "3-FF", "F5F", "1-NaA", "F-OH", "F-SH", "fluoro-Phe"],
    "tyrosine": ["ONBY", "OBnY", "3-NO2Y", "FSY", "EPOY1"],
    "tryptophan": ["1-MeW", "7FTrp"],
    "histidine": ["πMH", "τMH", "5NO2H"],
    "cysteine": ["Sac", "PCC", "MeC"],
    "methionine": ["MetO", "Eth"],
    "aspartate": ["ThioD", "PABD"],
    "glutamate": ["NPE-Glu"],
    "aliphatic": ["Abu", "Nle", "AHA", "cyclohexylalanine"],
    "arylalanine": ["2-ThiAla", "3PzA", "AzAla", "4OxzA"],
    "not_amino_acid": ["BocAhx", "3-PPA", "2-BMA"],
    None: ["Phe- and Tyr-derivates", "cysteine-lysine", "histidine and heterocycle", "azide", "Not specified"],
}
for parent, names in expected.items():
    wrong = {n: p.get(n, "missing") for n in names if p.get(n, "missing") != parent}
    check(f"derived from {parent}: {len(names)} known substrates", not wrong, wrong)
check("the panel 'Phe- and Tyr-derivates' (two parents) stays empty but 'Tyr-derivates' has one", p["Tyr-derivates"] == "tyrosine" and p["Phe- and Tyr-derivates"] is None)

with sqlite3.connect(DB) as c2:
    n_substrates = c2.execute("select count(*) from substrate").fetchone()[0]  # not len(parents()): two substrates can share a label

# ---------------------------------------------------------------- API and pages
from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402

client = TestClient(app)
rows = client.get("/api/substrates", params={"limit": 1000}).json()
by_name = {r["abbreviation"] or r["full_name"]: r["derived_from"] for r in rows}
check("the API list has derived_from for every substrate", len(rows) == n_substrates and by_name["BocK"] == "lysine" and by_name["Phe"] == "phenylalanine"
      and by_name["Not specified"] is None)
bock = next(r for r in rows if r["abbreviation"] == "BocK")
detail = client.get(f"/api/substrates/{bock['id']}").json()
check("the API detail has it", detail["derived_from"] == "lysine")
page = client.get(f"/api/ui/substrates/{bock['id']}").json()
check("the substrate page data has it", page["derived_from"] == "lysine")
nm = next(r for r in rows if r["abbreviation"] == "3-PPA")
check("the page data has 'not_amino_acid' (the page writes it without the underscore)", client.get(f"/api/ui/substrates/{nm['id']}").json()["derived_from"] == "not_amino_acid")
listing = client.get("/api/ui/substrates").json()["items"]
check("the substrate list has the column", {i["derived_from"] for i in listing} >= {"lysine", "phenylalanine"})

finish()
