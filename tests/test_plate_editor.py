"""The plate editor (core/plate_editor.py, app/routers/ui_plate_editor.py): making a plate (empty or a copy), editing its layout (synthetase, role, control rows, reporters),
the rules that keep stored runs right (a measured well keeps its synthetase and stays; a plate with runs is not deleted), when a plate is ready for an upload, and
an upload to a plate made in the editor. AARS_DB_PATH = a scratch copy of the test fixture."""
import os
import sqlite3
import tempfile
from pathlib import Path

work = Path(tempfile.mkdtemp())
os.environ["AARS_PLATEREADER_FILES_DIR"] = str(work / "platereader_files")

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.main import app  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import Plate, PlateWell, Run, Synthetase  # noqa: E402

client = TestClient(app)
EDIT = "/api/ui/plate-editor"
check_schema_matches_models()

with Session(engine) as db:
    kan2 = db.scalar(select(Plate).where(Plate.abbreviation == "Kan2")).id
    pcc = db.scalar(select(Plate).where(Plate.abbreviation.is_(None))).id
    synth_a, synth_b = [s.id for s in db.scalars(select(Synthetase).order_by(Synthetase.id).limit(2))]
    synth_names = {s.id: s.name for s in db.scalars(select(Synthetase).where(Synthetase.id.in_([synth_a, synth_b])))}


def page(plate_id):
    return client.get(f"{EDIT}/{plate_id}").json()


def layout(plate_id):
    return {w: (v["role"], v["synthetase"]["id"] if v["synthetase"] else None, v["control_label"], v["control_rows"], v["reporters"]) for w, v in page(plate_id)["wells"].items()}


def save(plate_id, wells, **props):
    p = page(plate_id)["plate"]
    body = {"name": p["name"], "abbreviation": p["abbreviation"], "notes": p["notes"], "is_cryostock": p["is_cryostock"], **props, "wells": wells}
    return client.post(f"{EDIT}/{plate_id}", json=body)


def as_wells(plate_id):
    """The layout of the page as the list the save takes."""
    return [{"well": w, "role": v["role"], "synthetase_id": v["synthetase"]["id"] if v["synthetase"] else None, "control_label": v["control_label"], "control_rows": v["control_rows"],
             "reporters": {int(k): x for k, x in v["reporters"].items()}} for w, v in page(plate_id)["wells"].items()]


# ---------------------------------------------------------------- a new plate: empty
r = client.post(EDIT, json={"name": "Editor plate", "abbreviation": "Ed1", "notes": "made in the test"})
check("a plate is made", r.status_code == 200, r.text)
new_id = r.json()["id"]
p = page(new_id)
check("it is empty, has no runs and is a plate of 96 wells that is not a cryostock plate", p["wells"] == {} and p["plate"]["n_runs"] == 0 and p["plate"]["format"] == 96 and not p["plate"]["is_cryostock"]
      and p["plate"]["abbreviation"] == "Ed1" and p["plate"]["notes"] == "made in the test")
check("... and not ready for an upload (nothing to measure)", p["problems"] and "no construct wells" in p["problems"][0], p["problems"])
for label, body in {"a name that is there already": {"name": "Editor plate"}, "an abbreviation that is there already": {"name": "Another", "abbreviation": "Ed1"},
                    "an abbreviation with a space": {"name": "Another", "abbreviation": "Ed 1"}, "no name": {"name": "  "}}.items():
    check(f"refused: {label}", client.post(EDIT, json=body).status_code == 400)

# ---------------------------------------------------------------- the layout: synthetases and roles, the rules
wells = [
    {"well": "A1", "role": "assigned_construct", "synthetase_id": synth_a},
    {"well": "A2", "role": "assigned_construct", "synthetase_id": synth_b},
    {"well": "B1", "role": "unmeasured", "synthetase_id": synth_a},
    {"well": "H1", "role": "wt_control", "control_label": "sfGFP ctrl", "control_rows": "a, b"},
    {"well": "H2", "role": "path_control", "control_rows": "A,B"},
    {"well": "H3", "role": "blank"},
]
r = save(new_id, wells)
check("the layout is saved", r.status_code == 200, r.text[:300])
saved = layout(new_id)
check("synthetase wells keep their synthetase and role; the control rows are written upper case without spaces; the label stays on the control",
      saved["A1"][:2] == ("assigned_construct", synth_a) and saved["B1"][:2] == ("unmeasured", synth_a) and saved["H1"] == ("wt_control", None, "sfGFP ctrl", "A,B", {}) and saved["H3"][0] == "blank", saved)
check("the page lists no other well", sorted(saved) == ["A1", "A2", "B1", "H1", "H2", "H3"])
for label, change in {
    "a construct well without a synthetase": {"well": "C1", "role": "assigned_construct"},
    "a control with a synthetase": {"well": "C1", "role": "path_control", "synthetase_id": synth_a},
    "an unknown role": {"well": "C1", "role": "pirate"},
    "a well that does not exist": {"well": "Z9", "role": "blank"},
    "rows with an invalid letter": {"well": "C1", "role": "path_control", "control_rows": "A,Q"},
    "a synthetase that does not exist": {"well": "C1", "role": "assigned_construct", "synthetase_id": 99999999},
    "a reporter slot that does not exist": {"well": "C1", "role": "blank", "reporters": {"3": 1}},
    "a reporter that does not exist": {"well": "C1", "role": "blank", "reporters": {"1": 99999999}},
}.items():
    r = save(new_id, wells + [change])
    check(f"refused: {label} (nothing changes)", r.status_code == 400 and layout(new_id) == saved, r.text[:200])
r = save(new_id, wells + [{"well": "A1", "role": "blank"}])
check("refused: a well twice in the layout", r.status_code == 400)
saved_rows = layout(new_id)["H1"][3]
r = save(new_id, wells[:-1] + [{"well": "C1", "role": "wt_control", "control_rows": "C"}])
check("rows and a label are only kept for controls (a blank well has none), a removed well is gone", r.status_code == 200 and "H3" not in layout(new_id) and layout(new_id)["C1"][3] == "C" and saved_rows == "A,B")
r = save(new_id, wells)
check("a role that does not suit is refused, but this layout saves again", r.status_code == 200)

# ---------------------------------------------------------------- ready for an upload: a wild type and a path control for every row that has constructs
p = page(new_id)
check("constructs in rows A and B, controls that serve only A and B: ready", p["problems"] == [], p["problems"])
more = wells + [{"well": "D4", "role": "assigned_construct", "synthetase_id": synth_b}]
r = save(new_id, more)
check("a construct in row D that no control serves: the problems name the row, for both controls", r.status_code == 200 and any("wild-type control well serves row D" in x for x in r.json()["problems"])
      and any("path-control well serves row D" in x for x in r.json()["problems"]), r.json()["problems"])
r = save(new_id, [w for w in more if w["well"] != "H1"])
check("no wild-type control at all", any("no wild-type control well" in x for x in r.json()["problems"]), r.json()["problems"])
check("the upload form and the plate list say so too", next(x for x in client.get("/api/ui/runs/upload-form").json()["plates"] if x["id"] == new_id)["problems"]
      and next(x for x in client.get("/api/ui/plates").json() if x["id"] == new_id)["problems"] and client.get(f"/api/ui/plates/{new_id}").json()["problems"])
save(new_id, wells)

# ---------------------------------------------------------------- reporters
with sqlite3.connect(DB) as c:
    rep_a, rep_b = [r[0] for r in c.execute("select id from reporter_plasmid order by id limit 2")]
check("wells that hold a reporter strain but have no primary reporter are listed (synthetase wells and wild-type controls; not path controls, blanks or the like)",
      page(new_id)["no_primary_reporter"] == ["A1", "A2", "B1", "H1"] and client.get(f"/api/ui/plates/{new_id}").json()["no_primary_reporter"] == ["A1", "A2", "B1", "H1"], page(new_id)["no_primary_reporter"])
r = save(new_id, [{**w, "reporters": {1: rep_a}} if w["well"] == "A1" else w for w in wells])
check("a secondary reporter alone is not a primary one", "A1" in page(new_id)["no_primary_reporter"])
r = save(new_id, [{**w, "reporters": {1: rep_a, 2: rep_b}} if w["well"] == "A1" else w for w in wells])
check("reporters of slot 1 and 2 are saved (slot 2 is the primary one)", r.status_code == 200 and layout(new_id)["A1"][4] == {"1": rep_a, "2": rep_b}, layout(new_id)["A1"])
with sqlite3.connect(DB) as c:
    primary = c.execute("select slot, is_primary from plate_well_reporter r join plate_well w on w.id = r.plate_well_id where w.plate_id = ? and w.well = 'A1' order by slot", (new_id,)).fetchall()
    c.execute("insert into plate_well_reporter_box (plate_well_id, slot, host_strain, box) select id, 2, 'K12', 'box 9' from plate_well where plate_id = ? and well = 'A1'", (new_id,))
check("only slot 2 is primary", primary == [(1, 0), (2, 1)], primary)
check("... and the well with one is not listed any more", "A1" not in page(new_id)["no_primary_reporter"] and "A2" in page(new_id)["no_primary_reporter"])
check("the cryostock plates have a primary reporter in every well that needs one, the PCC plate does not", page(kan2)["no_primary_reporter"] == [] and page(pcc)["no_primary_reporter"] != [])
r = save(new_id, [{**w, "reporters": {1: rep_a, 2: rep_a}} if w["well"] == "A1" else w for w in wells])
with sqlite3.connect(DB) as c:
    boxes = c.execute("select count(*) from plate_well_reporter_box b join plate_well w on w.id = b.plate_well_id where w.plate_id = ?", (new_id,)).fetchone()[0]
check("a changed reporter takes the storage box of its slot with it", r.status_code == 200 and layout(new_id)["A1"][4] == {"1": rep_a, "2": rep_a} and boxes == 0, boxes)
r = save(new_id, [{**w, "reporters": {1: rep_a}} if w["well"] == "A1" else w for w in wells])
check("a reporter that is left out is removed", layout(new_id)["A1"][4] == {"1": rep_a})

# ---------------------------------------------------------------- reporters only where a reporter strain is: synthetase wells and wild-type controls
for label, change in {"a blank well": {"well": "C2", "role": "blank", "reporters": {"2": rep_a}}, "a path control": {"well": "C2", "role": "path_control", "reporters": {"1": rep_a}}}.items():
    r = save(new_id, wells + [change])
    check(f"refused: reporters on {label} (it holds no reporter strain)", r.status_code == 400 and "no reporter strain" in r.json()["detail"], r.text[:200])
r = save(new_id, [{**w, "reporters": {2: rep_b}} if w["well"] == "H1" else w for w in wells])
check("a wild-type control can have reporters", r.status_code == 200 and layout(new_id)["H1"][4] == {"2": rep_b})
save(new_id, wells)

# ---------------------------------------------------------------- the reporters a synthetase had on other plates (to fill a plate in): one entry per different combination
r2 = client.post(EDIT, json={"name": "Editor plate 2", "abbreviation": "Ed2"})
second_id = r2.json()["id"]
save(new_id, [{**w, "reporters": {2: rep_a, 1: rep_b}} if w["well"] == "A1" else w for w in wells])
save(second_id, [{"well": "A1", "role": "assigned_construct", "synthetase_id": synth_a, "reporters": {2: rep_b}}])
found = client.post(f"{EDIT}/lookup/reporters", json={"synthetase_ids": [synth_a, synth_b], "exclude_plate_id": kan2}).json()["synthetases"]
combos = {(o["primary"], o["secondary"]): [p["name"] for p in o["plates"]] for o in found[str(synth_a)]}
check("a synthetase that is on two plates with different reporters has one entry for each, with its plates", combos.get((rep_a, rep_b)) and "Editor plate" in combos[(rep_a, rep_b)]
      and combos.get((rep_b, None)) and "Editor plate 2" in combos[(rep_b, None)], combos)
check("the plate that is being edited is left out", all(kan2 not in [p["id"] for p in o["plates"]] for options in found.values() for o in options))
only = client.post(f"{EDIT}/lookup/reporters", json={"synthetase_ids": [synth_a], "exclude_plate_id": second_id}).json()["synthetases"][str(synth_a)]
check("without the plate that has the other reporter, the combinations are those of the other plates", all(second_id not in [p["id"] for p in o["plates"]] for o in only) and any(o["primary"] == rep_a for o in only))
wild = client.post(f"{EDIT}/lookup/reporters", json={"synthetase_ids": [], "exclude_plate_id": pcc, "wild_type": True}).json()
check("the wild-type controls (no synthetase) have reporters on other plates too: one entry per combination, with its plates", wild["wild_type"] and wild["synthetases"] == {}
      and all(o["primary"] is not None and o["plates"] and pcc not in [p["id"] for p in o["plates"]] for o in wild["wild_type"]), wild)
check("the plates of a combination carry their abbreviation (the plate list of the editor shows that)", all("abbreviation" in p for o in wild["wild_type"] for p in o["plates"]) and any(p["abbreviation"] for o in wild["wild_type"] for p in o["plates"]))
check("... but only when they are asked for", client.post(f"{EDIT}/lookup/reporters", json={"synthetase_ids": [synth_a], "exclude_plate_id": pcc}).json()["wild_type"] == [])
check("a synthetase that is on no other plate has no entry", client.post(f"{EDIT}/lookup/reporters", json={"synthetase_ids": [99999999]}).json()["synthetases"] == {})
check("... and an empty list is fine", client.post(f"{EDIT}/lookup/reporters", json={"synthetase_ids": []}).json() == {"synthetases": {}, "wild_type": []})
client.post(f"{EDIT}/{second_id}/delete")
save(new_id, wells)

# ---------------------------------------------------------------- a copy, and a measured well
r = client.post(EDIT, json={"name": "Copy of Kan 2", "abbreviation": "KanCopy", "copy_from": kan2})
copy_id = r.json()["id"]
check("a copy has the layout of the plate it was made from, reporters included", layout(copy_id) == layout(kan2) and any(v[4] for v in layout(copy_id).values()))
check("... and is ready when the original is", page(copy_id)["problems"] == page(kan2)["problems"])

original = layout(kan2)
measured = [w for w, v in page(kan2)["wells"].items() if v["measured"]]
construct = next(w for w in measured if original[w][1] is not None)
check("the wells with measurements are marked", len(measured) > 20 and page(kan2)["plate"]["n_runs"] > 0)
r = save(kan2, [w for w in as_wells(kan2) if w["well"] != construct])
check("a well with measurements cannot be removed from the layout (nothing changes)", r.status_code == 400 and "measurements" in r.json()["detail"] and layout(kan2) == original, r.text[:200])
other = next(s for s in (synth_a, synth_b) if s != original[construct][1])
r = save(kan2, [{**w, "synthetase_id": other} if w["well"] == construct else w for w in as_wells(kan2)])
check("... nor can its synthetase be changed", r.status_code == 400 and "synthetase cannot be changed" in r.json()["detail"] and layout(kan2) == original, r.text[:200])
r = save(kan2, [{**w, "role": "unmeasured"} if w["well"] == construct else w for w in as_wells(kan2)])
check("... but its role can (as the plate page always allowed)", r.status_code == 200 and layout(kan2)[construct][0] == "unmeasured")
save(kan2, [{**w, "role": "assigned_construct"} if w["well"] == construct else w for w in as_wells(kan2)])
check("... and back", layout(kan2) == original)
r = save(kan2, as_wells(kan2), name="Renamed Kan 2", abbreviation="Kan2x")
check("the plate can be renamed", r.status_code == 200 and page(kan2)["plate"]["name"] == "Renamed Kan 2" and page(kan2)["plate"]["abbreviation"] == "Kan2x")
save(kan2, as_wells(kan2), name="Kan plate 2", abbreviation="Kan2")
check("... and back", page(kan2)["plate"]["name"] == "Kan plate 2")
r = save(kan2, as_wells(kan2), name="Kan plate 1")
check("a name another plate has is refused", r.status_code == 400 and page(kan2)["plate"]["name"] == "Kan plate 2")
check("a plate with runs cannot be deleted", client.post(f"{EDIT}/{kan2}/delete").status_code == 400 and client.get(f"{EDIT}/{kan2}").status_code == 200)

# ---------------------------------------------------------------- lookups
found = client.get(f"{EDIT}/lookup/synthetases", params={"q": synth_names[synth_a][:3]}).json()
check("synthetases are found by part of the name, with the colour of the organism", any(s["id"] == synth_a for s in found) and len(found) <= 30 and all("color" in s for s in found))
resolved = client.post(f"{EDIT}/lookup/resolve", json={"names": [synth_names[synth_a], synth_names[synth_b].lower(), "no such synthetase"]}).json()
check("names are resolved exactly (case is only ignored when that leaves one); an unknown one is null", resolved[synth_names[synth_a]]["id"] == synth_a and resolved["no such synthetase"] is None
      and resolved[synth_names[synth_b].lower()]["id"] == synth_b, resolved)
check("a plate that does not exist is a 404", client.get(f"{EDIT}/9999999").status_code == 404)

# ---------------------------------------------------------------- an upload to a plate made in the editor
from fake_exports import spark_bytes  # noqa: E402

xlsx = spark_bytes(DB, 14)  # the export of the Kan plate 2 no-ncAA run, rebuilt from the stored run
XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
r = client.post("/api/runs", data={"plate_id": str(copy_id), "condition_label": "no ncAA", "run_date": "2026-12-20"}, files={"file": ("run.xlsx", xlsx, XLSX)})
check("a run can be uploaded to the copy of a plate and is stored on it", r.status_code in (200, 201) and r.json()["run"]["plate_id"] == copy_id, r.text[:300])
r = client.post("/api/runs", data={"plate_id": str(new_id), "condition_label": "no ncAA", "run_date": "2026-12-20"}, files={"file": ("run.xlsx", xlsx, XLSX)})
check("a plate whose controls do not match the file refuses the upload with the reason", r.status_code == 422 and "path-control" in r.json()["detail"], (r.status_code, r.text[:200]))
check("after an upload the copy has a run and cannot be deleted; a plate without runs can", client.post(f"{EDIT}/{copy_id}/delete").status_code == 400 and client.post(f"{EDIT}/{new_id}/delete").status_code == 200
      and client.get(f"{EDIT}/{new_id}").status_code == 404)
with Session(engine) as db:
    check("deleting the plate took its wells with it", db.scalar(select(PlateWell.id).where(PlateWell.plate_id == new_id)) is None and db.get(Run, 1) is not None)
check_schema_matches_models()
finish()
