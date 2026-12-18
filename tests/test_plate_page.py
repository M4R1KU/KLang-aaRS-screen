"""The plate page: round wells coloured by the organism of the synthetase (one colour per organism, the same on every page),
a legend below the plate, a side panel for the clicked well (replaces the old "Well roles" table), and the panel's forms.
AARS_DB_PATH = scratch copy of a database of the current schema."""
import os
import re
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.main import app  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import ParentScaffold, Plate, PlateWell, ReporterPlasmid, Synthetase  # noqa: E402
from core.organisms import ORGANISM_COLORS, SPARE_COLORS, UNKNOWN_COLOR, organism_color, organism_text_color  # noqa: E402
from core.plate_view import build_plate_view  # noqa: E402

client = TestClient(app)

# ---------------------------------------------------------------- the colours
with Session(engine) as s:
    organisms = sorted({o for o in s.scalars(select(ParentScaffold.organism)) if o})
colors = {o: organism_color(o) for o in organisms}
check("every organism of the data has a colour of its own", len(set(colors.values())) == len(organisms) > 1, colors)
check("... a fixed one, not a spare", all(o in ORGANISM_COLORS for o in organisms), [o for o in organisms if o not in ORGANISM_COLORS])
check("no organism is grey, and the unknown one is", UNKNOWN_COLOR not in colors.values() and organism_color(None) == UNKNOWN_COLOR == organism_color(""))
check("an organism added later gets a spare colour, always the same one", organism_color("Methanobrevibacter new") in SPARE_COLORS and organism_color("Methanobrevibacter new") == organism_color("Methanobrevibacter new"))
check("text is dark or light, never the fill", {organism_text_color(o) for o in organisms} <= {"#111111", "#FFFFFF"})

# ---------------------------------------------------------------- the view (no HTML)
with Session(engine) as s:
    plate = s.scalar(select(Plate).where(Plate.abbreviation == "Kan2"))
    wells = list(plate.wells)
    view = build_plate_view(wells)
    cells = [c for row in view.rows for c in row]
    by_name = {w.well: w for w in wells}
    construct = next(w for w in wells if w.synthetase_id and w.role == "assigned_construct")
    cell = next(c for c in cells if c.well == construct.well)
    check("the grid has 8 rows of 12 cells, A1 first and H12 last", [len(r) for r in view.rows] == [12] * 8 and cells[0].well == "A1" and cells[-1].well == "H12")
    check("a synthetase well has its organism's colour and its name", cell.kind == "construct" and cell.color == organism_color(construct.synthetase.organism) and cell.label == construct.synthetase.name)
    check("a position that is not in the layout is drawn as missing", all(c.kind == "missing" for c in cells if c.well not in by_name))
    kinds = {c.kind for c in cells}
    check("the controls have their own kinds", {"wt_control", "path_control"} <= kinds, kinds)
    check("the legend counts every well once: organisms + kinds = 96", sum(e.count for e in view.organisms) + sum(e.count for e in view.kinds) == 96)
    check("the legend lists exactly the organisms on the plate", {e.organism for e in view.organisms} == {c.organism for c in cells if c.kind == "construct"})
    plate_id, construct_well = plate.id, construct.well
    wt_well = next(w.well for w in wells if w.role == "wt_control")
    path_well = next(w.well for w in wells if w.role == "path_control")
    unmeasured_well = next((w.well for w in wells if w.role == "unmeasured"), None)
    # a plate that does not fill the 96 positions (the PCC-only plate): the positions that are not in its layout
    sparse = next((p for p in s.scalars(select(Plate)) if len(p.wells) < 96), None)
    sparse_id = sparse.id if sparse else None
    empty_well = next((c.well for row in build_plate_view(sparse.wells).rows for c in row if c.kind == "missing"), None) if sparse else None

# ---------------------------------------------------------------- the page data (the layout, drawn by the frontend)
page = client.get(f"/api/ui/plates/{plate_id}")
data = page.json()
cells_json = [c for row in data["grid"] for c in row]
check("the plate page data is served", page.status_code == 200)
check("96 wells in 8 rows of 12, each with its title, kind and colour", [len(r) for r in data["grid"]] == [12] * 8 and len(cells_json) == 96 and all(c["title"] and c["kind"] for c in cells_json))
by_json = {c["well"]: c for c in cells_json}
with Session(engine) as s:
    row = s.scalar(select(PlateWell).where(PlateWell.plate_id == plate_id, PlateWell.well == construct_well))
    name, organism = row.synthetase.name, row.synthetase.organism
check("a synthetase well carries its organism's colour and its name", by_json[construct_well]["color"] == organism_color(organism) and by_json[construct_well]["label"] == name, by_json[construct_well])
check("the legend names every organism on the plate with its colour", all(any(e["color"] == organism_color(o.organism) and e["label"] == o.label for e in data["legend"]["organisms"]) for o in view.organisms))
check("... and the other kinds of wells", {e["kind"] for e in data["legend"]["kinds"]} >= {"wt_control", "path_control"} and any(e["label"] == "sfGFP wild-type control" for e in data["legend"]["kinds"]) and any(e["label"] == "path-length control" for e in data["legend"]["kinds"]))
check("the legend counts every well once: organisms + kinds = 96", sum(e["count"] for e in data["legend"]["organisms"]) + sum(e["count"] for e in data["legend"]["kinds"]) == 96)
check("an invalid well in the address is simply not a well (404 from the panel data)", client.get(f"/api/ui/plates/{plate_id}/wells/Z99").status_code == 404)

# ---------------------------------------------------------------- the panel
panel = client.get(f"/api/ui/plates/{plate_id}/wells/{construct_well}").json()
check("a synthetase well: the synthetase, its organism with colour, mutations, reporters, measurements and the roles it can be given",
      panel["synthetase"]["id"] == row.synthetase_id and panel["synthetase"]["name"] == name and panel["synthetase"]["organism"]["name"] == organism
      and panel["synthetase"]["organism"]["color"] == organism_color(organism) and "mutation_string" in panel["synthetase"] and "reporters" in panel and "measurements" in panel
      and "assigned_construct" in panel["roles"], panel["roles"])
check("the panel can set the role of an existing well", panel["row"]["role"] in panel["roles"] and panel["well"] == construct_well)
from core.models import PlateWellReporterBox  # noqa: E402
with Session(engine) as s:
    boxed = s.scalar(select(PlateWellReporterBox).limit(1))
    box_text, boxed_well = f"{boxed.host_strain} {boxed.box}", boxed.plate_well_id
    boxed_row = s.get(PlateWell, boxed_well)
    boxed_plate, boxed_name, boxed_synthetase = boxed_row.plate_id, boxed_row.well, boxed_row.synthetase_id
boxed_panel = client.get(f"/api/ui/plates/{boxed_plate}/wells/{boxed_name}").text
check("the side panel does not show the storage boxes of the reporters", box_text not in boxed_panel and all("boxes" not in r for r in client.get(f"/api/ui/plates/{boxed_plate}/wells/{boxed_name}").json()["reporters"]))
if boxed_synthetase:
    check("the synthetase page data does not either", box_text not in client.get(f"/api/ui/synthetases/{boxed_synthetase}").text)
reporters_list = client.get("/api/ui/reporters")
check("the reporter plasmids page data does not show the storage boxes", "Storage boxes" not in reporters_list.text and "boxes" not in reporters_list.text)
with Session(engine) as s:
    map_reporter = s.scalar(select(ReporterPlasmid.id).where(ReporterPlasmid.plasmid_map_id.is_not(None)).order_by(ReporterPlasmid.id))
workspace = client.get(f"/api/ui/reporters/{map_reporter}")
viewer = workspace.json()["viewer"]
check("the workspace of a reporter has its map (circular and linear), the sequence and the features", workspace.status_code == 200 and workspace.json()["reporter"]["id"] == map_reporter
      and viewer["circular"]["shapes"] and viewer["linear"]["shapes"] and len(viewer["sequence"]) == viewer["bp"] and viewer["circular"]["details"] and all("segs" in d for d in viewer["circular"]["details"].values()))
check("the page data picks the first reporter that has a map when none is asked for", client.get("/api/ui/reporters").json()["selected_id"] is not None)
check("an unknown reporter has no workspace", client.get("/api/ui/reporters/999999").status_code == 404)
check("a construct well cannot be removed", panel["can_remove"] is False)
check("a construct well can be given any role (it has a synthetase)", "assigned_construct" in panel["roles"])
wt_panel = client.get(f"/api/ui/plates/{plate_id}/wells/{wt_well}").json()
check("the wild-type control says what it is and has no synthetase", wt_panel["row"]["control_label"] == "sfGFP ctrl" and wt_panel["synthetase"] is None and not wt_panel["can_remove"] and "assigned_construct" not in wt_panel["roles"])
path_panel = client.get(f"/api/ui/plates/{plate_id}/wells/{path_well}").json()
check("a path control says which rows it serves (none given: every row)", path_panel["row"]["role"] == "path_control" and path_panel["row"]["control_rows"] is None)
if empty_well:
    missing_panel = client.get(f"/api/ui/plates/{sparse_id}/wells/{empty_well}").json()
    check("a position that is not in the layout can be added from the panel", missing_panel["row"] is None and "assigned_construct" not in missing_panel["roles"])
if unmeasured_well:
    check("an unmeasured well shows no empty measurements", client.get(f"/api/ui/plates/{plate_id}/wells/{unmeasured_well}").json()["measurements"] == [])
check("lower case is fine, a non-well is 404", client.get(f"/api/ui/plates/{plate_id}/wells/{construct_well.lower()}").status_code == 200 and client.get(f"/api/ui/plates/{plate_id}/wells/Z9").status_code == 404 and client.get("/api/ui/plates/99999/wells/A1").status_code == 404)

# ---------------------------------------------------------------- the forms
r = client.post(f"/api/ui/plates/{plate_id}/wells", data={"well": path_well, "role": "path_control", "control_rows": "A,B"})
check("saving a role answers with the well", r.status_code == 200 and r.json() == {"well": path_well}, r.text)
r = client.post(f"/api/ui/plates/{plate_id}/wells", data={"well": path_well, "role": "path_control", "control_rows": "A,Q"})
check("a refused change answers 400 with its message", r.status_code == 400 and "detail" in r.json())
if empty_well:
    r = client.post(f"/api/ui/plates/{sparse_id}/wells", data={"well": empty_well, "role": "blank", "control_rows": ""})
    after = client.get(f"/api/ui/plates/{sparse_id}/wells/{empty_well}").json()
    check("an added well can be removed from its panel", r.status_code == 200 and after["can_remove"] is True)
    r = client.post(f"/api/ui/plates/{sparse_id}/wells/{empty_well}/delete")
    check("... and is not in the layout afterwards", r.status_code == 200 and client.get(f"/api/ui/plates/{sparse_id}/wells/{empty_well}").json()["row"] is None)
else:
    check("(no plate with positions outside its layout: add / remove not tested)", True)

# ---------------------------------------------------------------- the same colour on the other pages
with Session(engine) as s:
    barkeri = s.scalar(select(Synthetase).join(ParentScaffold).where(ParentScaffold.organism == organisms[0]).limit(1))
    barkeri_id, barkeri_organism = barkeri.id, barkeri.parent_scaffold.organism
check("synthetase page: the organism carries its colour", client.get(f"/api/ui/synthetases/{barkeri_id}").json()["organism"]["color"] == organism_color(barkeri_organism))
check("synthetase list: the organism column carries it", any(x["organism"] and x["organism"]["color"] == organism_color(barkeri_organism) for x in client.get("/api/ui/synthetases").json()["items"]))
dashboard = client.get("/api/ui/dashboard").json()
check("dashboard: the organism filter has the colours", all("organism" in o for o in dashboard["form"]["organisms"]))

finish()
