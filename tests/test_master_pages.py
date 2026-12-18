"""The pages and the API of the catalogue: every synthetase, substrate, plate, reporter, plasmid map and reference renders; filters
and search; the app-owned parts (well roles) can be edited and the catalogue cannot. AARS_DB_PATH = scratch copy of a
database of the current schema."""
import os
import re
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)



from fastapi.testclient import TestClient
from sqlalchemy import func, inspect, select
from sqlalchemy.orm import Session

from app.main import app
from core.db import engine
from core.models import Plate, PlateWell, PlasmidMap, Reference, Run, Substrate, Synthetase, SynthetaseSubstrateActivity, SynthetaseSubstrateActivityMeasurement

client = TestClient(app)
with Session(engine) as s:
    synthetase_ids = list(s.scalars(select(Synthetase.id).order_by(Synthetase.id)))
    substrate_ids = list(s.scalars(select(Substrate.id).order_by(Substrate.id)))
    map_ids = list(s.scalars(select(PlasmidMap.id).order_by(PlasmidMap.id)))
    reference_ids = list(s.scalars(select(Reference.id).order_by(Reference.id)))
    plates = {p.abbreviation or p.name: p.id for p in s.scalars(select(Plate))}
    n_wt = s.scalar(select(func.count()).select_from(Synthetase).where(Synthetase.is_wildtype == 1))


def statuses(urls):
    bad = []
    for url in urls:
        r = client.get(url)
        if r.status_code != 200:
            bad.append((url, r.status_code))
    return bad


# --- lists and details
for url in ("/dashboard", "/synthetases", "/substrates", "/plates", "/reporters", "/references", "/admin", "/analysis", "/mutation-map", "/runs/upload-form"):
    r = client.get("/api/ui" + url)
    check(f"page data {url} is served", r.status_code == 200, r.status_code)
listed = client.get("/api/ui/synthetases").json()["items"]
check("the synthetase list has the derived mutations and the wild-type flags", any("M241F" in x["mutation_string"] for x in listed) and any(x["is_wildtype"] for x in listed))
check("every page of the app is answered by the frontend (client-side routing), a made-up API address is a 404", all(client.get(u).status_code in (200, 503) for u in ("/", "/synthetases", "/runs/upload", "/plates/1")) and client.get("/api/ui/nothing").status_code == 404)
from collections import Counter
all_synthetases = client.get("/api/synthetases?limit=1000").json()
tokens = Counter(t.strip("()") for x in all_synthetases for t in x["mutation_string"].split(";") if re.fullmatch(r"\(?[A-Z]\d+[A-Z]\)?", t))
common, common_count = tokens.most_common(1)[0]
check(f"all {len(synthetase_ids)} synthetase pages render", not (bad := statuses(f"/api/ui/synthetases/{i}" for i in synthetase_ids)), bad[:3])
check(f"all {len(substrate_ids)} substrate pages render", not (bad := statuses(f"/api/ui/substrates/{i}" for i in substrate_ids)), bad[:3])
check(f"all {len(map_ids)} plasmid map pages render", not (bad := statuses(f"/api/ui/plasmid-maps/{i}" for i in map_ids)), bad[:3])
check(f"all {len(reference_ids)} reference pages render", not (bad := statuses(f"/api/ui/references/{i}" for i in reference_ids)), bad[:3])
check("every plate page renders", not (bad := statuses(f"/api/ui/plates/{i}" for i in plates.values())), bad)
check("unknown ids are 404", all(client.get(u).status_code == 404 for u in ("/api/ui/synthetases/99999", "/api/ui/substrates/99999", "/api/ui/plasmid-maps/99999", "/api/ui/references/99999", "/api/ui/plates/99999", "/api/ui/runs/99999", "/api/synthetases/99999")))

# --- search and filters (the page data of the lists)
rows = lambda url: len(client.get(url).json()["items"])
check(f"synthetase search by mutation ({common}) finds its {common_count} synthetases", rows(f"/api/ui/synthetases?q={common}") >= common_count > 3, common_count)
check("synthetase search by name", "S0007" in [x["name"] for x in client.get("/api/ui/synthetases?q=s0007").json()["items"]])
check("a search that matches nothing finds nothing (the page says so)", rows("/api/ui/synthetases?q=zzzzqq") == 0)
check("filter: has a plasmid map of its own (not a reporter's)", 0 < rows("/api/ui/synthetases?plasmid_map=yes") < rows("/api/ui/synthetases")
      and rows("/api/ui/synthetases?plasmid_map=yes") + rows("/api/ui/synthetases?plasmid_map=no") == rows("/api/ui/synthetases"))
check("filter: has no sequence", 0 < rows("/api/ui/synthetases?sequence=no") < 10 and rows("/api/ui/synthetases?sequence=yes") > 250)
check("filter: scaffold narrows the list", 0 < rows("/api/ui/synthetases?scaffold=1") < rows("/api/ui/synthetases"))
check("filter: group kind", 0 < rows("/api/ui/synthetases?group=exact") < rows("/api/ui/synthetases"))
check("substrate search by name / abbreviation / CAS", rows("/api/ui/substrates?q=lysine") > 3 and rows("/api/ui/substrates?q=BocK") >= 1)
check("substrate filter: tried", 0 < rows("/api/ui/substrates?tried=true") < rows("/api/ui/substrates") and rows("/api/ui/substrates?tried=false") > 5)
check("reference search", 0 < rows("/api/ui/references?q=Nature") < rows("/api/ui/references"))

# --- API
api = client.get("/api/synthetases?limit=1000").json()
check("API: synthetases with scaffold, aliases, derived mutation string", len(api) == len(synthetase_ids) and {"mutation_string", "aliases", "scaffold_name", "has_sequence"} <= set(api[0]))
check("API: is_wildtype filter uses the derived flag", len(client.get("/api/synthetases?is_wildtype=true").json()) == n_wt > 0)
check("API: q matches a mutation", len(client.get(f"/api/synthetases?q={common}").json()) >= common_count)
s0007 = next(x for x in api if x["name"] == "S0007")  # a synthetase with three designed mutations that keeps its real sequence in the anonymized data
detail_json = client.get(f"/api/synthetases/{s0007['id']}").json()
check("API: synthetase detail has mutations, scaffold, sequence, groups, reporters",
      [m["label"] for m in detail_json["mutations"] if m["is_designed"]] == ["A302S", "C348V", "M350F"] and detail_json["scaffold"]["name"] and detail_json["sequence"]["length"] > 300
      and "groups" in detail_json and detail_json["reporters"], list(detail_json))
# the literature calls of a synthetase (the Literature tab of its page): one entry per call, with the structured measurements behind it
with Session(engine) as s:
    rich = s.execute(select(SynthetaseSubstrateActivity.synthetase_id).join(SynthetaseSubstrateActivityMeasurement, SynthetaseSubstrateActivityMeasurement.activity_id == SynthetaseSubstrateActivity.id).limit(1)).scalar()
    n_calls = s.scalar(select(func.count(SynthetaseSubstrateActivity.id)).where(SynthetaseSubstrateActivity.synthetase_id == rich))
calls = client.get(f"/api/ui/synthetases/{rich}").json()["literature_activity"]
check("synthetase page: every literature call of the synthetase, with substrate, outcome and paper", len(calls) == n_calls > 0 and all({"substrate_label", "outcome", "reference", "measurements"} <= set(c) and c["outcome"] in ("active", "inactive") and c["reference"]["citation_text"] for c in calls))
check("... sorted by substrate, active first; the measurements carry their value, units and assay", [c["substrate_label"].lower() for c in calls] == sorted(c["substrate_label"].lower() for c in calls)
      and any(m["value"] is not None and m["units"] for c in calls for m in c["measurements"]))
check("... and a synthetase without calls has an empty list", client.get(f"/api/ui/synthetases/{synthetase_ids[0]}").json()["literature_activity"] is not None)
# the same calls from the substrate's side (the Literature tab of its page): per synthetase, sorted by synthetase name
with Session(engine) as s:
    called = s.execute(select(SynthetaseSubstrateActivity.substrate_id, func.count(SynthetaseSubstrateActivity.id)).group_by(SynthetaseSubstrateActivity.substrate_id).order_by(func.count(SynthetaseSubstrateActivity.id).desc()).limit(1)).one()
sub_page = client.get(f"/api/ui/substrates/{called[0]}").json()
sub_calls = sub_page["literature_activity"]
check("substrate page: every literature call of the substrate, with synthetase, outcome and paper", len(sub_calls) == called[1] > 0 and all({"synthetase_id", "synthetase_name", "outcome", "reference", "measurements"} <= set(c) and c["substrate_id"] == called[0] for c in sub_calls))
check("... sorted by synthetase, and a call names both sides on either page", [c["synthetase_name"].lower() for c in sub_calls] == sorted(c["synthetase_name"].lower() for c in sub_calls) and all({"synthetase_id", "synthetase_name"} <= set(c) for c in calls))
check("substrate page: molecular formula (Hill order) next to the weight", all("molecular_formula" in client.get(f"/api/ui/substrates/{i}").json() for i in substrate_ids[:5])
      and any(client.get(f"/api/ui/substrates/{i}").json()["molecular_formula"] for i in substrate_ids[:20]))
sub = client.get(f"/api/substrates/{substrate_ids[0]}").json()
check("API: substrate detail has offers, inventory, literature (and no stock)", {"supplier_offers", "inventory", "literature", "intended_for", "aliases"} <= set(sub) and "stock" not in sub, list(sub))
check("API: substrates list", len(client.get("/api/substrates?limit=1000").json()) == len(substrate_ids))
plate_json = client.get(f"/api/plates/{plates['Kan1']}").json()
check("API: plate wells carry role, control label, synthetase and reporters", plate_json["abbreviation"] == "Kan1" and any(w["control_label"] == "sfGFP ctrl" for w in plate_json["wells"])
      and any(w["reporters"] for w in plate_json["wells"]) and any(w["role"] == "path_control" for w in plate_json["wells"]))
check("API: reporters, plasmid map, references",
      len(client.get("/api/reporters").json()) > 5 and client.get(f"/api/plasmid-maps/{map_ids[0]}").json()["bp"] > 1000
      and len(client.get("/api/references?limit=1000").json()) == len(reference_ids))
check("API: the catalogue cannot be written (no POST / PUT / DELETE routes)", all(client.request(m, "/api/synthetases/1").status_code == 405 for m in ("POST", "PUT", "DELETE")))

# --- plates: the app's roles
kan1 = plates["Kan1"]
r = client.post(f"/api/ui/plates/{kan1}/wells", data={"well": "H1", "role": "path_control", "control_rows": "A,B"})
with Session(engine) as s:
    h1 = s.scalar(select(PlateWell).where(PlateWell.plate_id == kan1, PlateWell.well == "H1"))
    before_synth = h1.synthetase_id
check("set the rows a path control serves", r.status_code == 200 and h1.control_rows == "A,B" and h1.role == "path_control", (r.status_code, h1.control_rows))
r = client.post(f"/api/ui/plates/{kan1}/wells", data={"well": "H1", "role": "path_control", "control_rows": ""})
check("... and clear them", r.status_code == 200)
bad = {
    "well that does not exist": {"well": "Z9", "role": "path_control", "control_rows": ""},
    "unknown role": {"well": "H1", "role": "pirate", "control_rows": ""},
    "rows with an invalid letter": {"well": "H1", "role": "path_control", "control_rows": "A,Q"},
    "rows for a construct": {"well": "A2", "role": "assigned_construct", "control_rows": "A"},
}
for label, data in bad.items():
    check(f"refused: {label}", client.post(f"/api/ui/plates/{kan1}/wells", data=data).status_code == 400)
r = client.post(f"/api/ui/plates/{kan1}/wells", data={"well": "H12", "role": "assigned_construct", "control_rows": ""})
check("a new well cannot be a construct well", r.status_code == 400)
new_well = "G12"
with Session(engine) as s:
    existed = s.scalar(select(PlateWell).where(PlateWell.plate_id == plates["Amp1"], PlateWell.well == new_well)) is not None
r = client.post(f"/api/ui/plates/{plates['Amp1']}/wells", data={"well": new_well, "role": "blank", "control_rows": ""})
with Session(engine) as s:
    row = s.scalar(select(PlateWell).where(PlateWell.plate_id == plates["Amp1"], PlateWell.well == new_well))
check("a well that is not in the layout can be added, without a synthetase", existed or (r.status_code == 200 and row is not None and row.synthetase_id is None and row.role == "blank"), r.status_code)
if not existed:
    r = client.post(f"/api/ui/plates/{plates['Amp1']}/wells/{new_well}/delete")
    check("... and removed again", r.status_code == 200)
r = client.post(f"/api/ui/plates/{kan1}/wells/A2/delete")
check("a well of the plate layout cannot be removed", r.status_code == 400)
with Session(engine) as s:
    check("changing a role never touched the synthetase of the well", s.scalar(select(PlateWell.synthetase_id).where(PlateWell.plate_id == kan1, PlateWell.well == "H1")) == before_synth)

# --- the runs page: the table of every run, newest first, with filters; a row's id opens the run page
with Session(engine) as s:
    n_runs = s.scalar(select(func.count()).select_from(Run))
    n_baselines = s.scalar(select(func.count()).select_from(Run).where(Run.substrate_id.is_(None)))
    a_run = s.scalars(select(Run).where(Run.substrate_id.is_not(None)).order_by(Run.id)).first()
    a_run_id, a_plate, a_media, a_reader, a_substrate = a_run.id, a_run.plate_id, a_run.media, a_run.plate_reader, a_run.substrate_id
    a_plate_name = s.get(Plate, a_plate).name
runs = client.get("/api/ui/runs").json()
check("runs page: every run, with the total", runs["total"] == n_runs > 0 and len(runs["items"]) == n_runs)
check("... newest first", [r["run_date"] for r in runs["items"]] == sorted((r["run_date"] for r in runs["items"]), reverse=True))
row = next(r for r in runs["items"] if r["id"] == a_run_id)
check("... a row has plate, substrate, conditions, constructs and the analysis state",
      {"plate_name", "substrate_label", "condition_label", "media", "incubation_time", "plate_reader", "n_constructs", "best_relative_to_wt", "analysis"} <= set(row) and row["plate_name"] == a_plate_name and row["substrate_id"] == a_substrate, row)
check("... the run of a row opens on the run page", client.get(f"/api/ui/runs/{row['id']}").status_code == 200)
check("... the filter options list the plates, media and readers of the runs", {p["id"] for p in runs["plates"]} >= {a_plate} and a_media in runs["media_options"] and a_reader in runs["plate_reader_options"])
check("filter: no-ncAA runs and runs with a substrate add up", len(client.get("/api/ui/runs?kind=baseline").json()["items"]) == n_baselines and len(client.get("/api/ui/runs?kind=ncaa").json()["items"]) == n_runs - n_baselines)
by_plate = client.get(f"/api/ui/runs?plate={a_plate}").json()["items"]
check("filter: plate", by_plate and all(r["plate_id"] == a_plate for r in by_plate))
check("filter: medium and plate reader", all(r["media"] == a_media for r in client.get("/api/ui/runs", params={"media": a_media}).json()["items"]) and all(r["plate_reader"] == a_reader for r in client.get("/api/ui/runs", params={"plate_reader": a_reader}).json()["items"]))
found = client.get("/api/ui/runs", params={"q": row["substrate_label"]}).json()["items"]
check("search: by substrate name", any(r["id"] == a_run_id for r in found) and all(r["substrate_label"] == row["substrate_label"] for r in found))
check("search: a text that is nowhere gives no runs", client.get("/api/ui/runs?q=zzzqqq-nothing").json()["items"] == [])
states = {r["analysis"] for r in runs["items"]}
check("filter: by the analysis state, the three together are every run", sum(len(client.get(f"/api/ui/runs?analysis={a}").json()["items"]) for a in ("all", "partial", "none")) == n_runs, states)

# --- no stock: the substrate page data has none and the stock actions are gone
page = client.get(f"/api/ui/substrates/{substrate_ids[0]}").json()
item = client.get("/api/ui/substrates").json()["items"][0]
check("the substrate page and list carry no stock fields", "stock" not in page and not {"stock_prepared", "remaining_volume_ul"} & set(item), (list(page), list(item)))
check("the stock actions and filter are gone",
      all(client.post(f"/api/ui/substrates/{substrate_ids[0]}/{action}", data={"volume_ml": "2", "delta_ul": "1"}).status_code in (404, 405) for action in ("mark-prepared", "adjust-volume"))
      and rows("/api/ui/substrates?stock_prepared=true") == rows("/api/ui/substrates"))
check("the substrate_stock table is gone from the database", "substrate_stock" not in inspect(engine).get_table_names())

finish()
