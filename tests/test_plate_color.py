"""The colour of a plate (plate.color): every plate has a colour, the CHECK constraint keeps it to '#rrggbb', a new plate gets the next
palette colour or the one chosen, the plate editor changes it, and the colour is in the data of every page that shows a plate. AARS_DB_PATH = a scratch copy of the test fixture."""
import os
import re
import tempfile
from pathlib import Path

work = Path(tempfile.mkdtemp())

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select, text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.main import app  # noqa: E402
from core import plate_editor as editor  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import Plate, PlateWell, Run  # noqa: E402

HEX = re.compile(r"#[0-9a-f]{6}")
client = TestClient(app)
EDIT = "/api/ui/plate-editor"
check_schema_matches_models()

# --- every plate has a colour, in the order of the ids
with Session(engine) as db:
    plates = db.scalars(select(Plate).order_by(Plate.id)).all()
    n_plates = len(plates)
    colours = [p.color for p in plates]
check("every plate has a colour in the form #rrggbb", n_plates >= 4 and all(c and HEX.fullmatch(c) for c in colours), colours)
check("the palette is handed out in the order of the plate ids", colours == [editor.PLATE_COLORS[i % len(editor.PLATE_COLORS)] for i in range(n_plates)], colours)
# --- the constraint
with Session(engine) as db:
    first = db.scalars(select(Plate).order_by(Plate.id)).first().id
for bad in ("red", "#ABCDEF", "#12345", "#1234567", "2f9e44"):
    with Session(engine) as db:
        try:
            db.execute(text("UPDATE plate SET color = :c WHERE id = :i"), {"c": bad, "i": first})
            db.commit()
            ok = False
        except IntegrityError:
            db.rollback()
            ok = True
    check(f"the database refuses the colour {bad!r}", ok)
with Session(engine) as db:
    db.execute(text("UPDATE plate SET color = NULL WHERE id = :i"), {"i": first})
    db.commit()
    check("a plate may have no colour (it is shown in grey)", db.scalar(select(Plate.color).where(Plate.id == first)) is None)
    db.execute(text("UPDATE plate SET color = :c WHERE id = :i"), {"c": colours[0], "i": first})
    db.commit()

# --- the rules of the editor
check("check_color: lower case, '' = none", editor.check_color(" #2F9E44 ") == "#2f9e44" and editor.check_color("") is None and editor.check_color(None) is None)
for bad in ("green", "#12", "#gggggg", "2f9e44"):
    try:
        editor.check_color(bad)
        ok = False
    except editor.PlateEditError as exc:
        ok = "Colour" in str(exc)
    check(f"the editor refuses the colour {bad!r}", ok)
with Session(engine) as db:
    used = set(db.scalars(select(Plate.color)))
    free = [c for c in editor.PLATE_COLORS if c not in used]
    expected = free[0] if free else min(editor.PLATE_COLORS, key=[c for c in db.scalars(select(Plate.color))].count)
    check("the next colour is the first of the palette that no plate has", editor.next_plate_color(db) == expected, (editor.next_plate_color(db), expected))
    check("a plate without a colour is shown in grey", editor.plate_color(None) == editor.NO_PLATE_COLOR and editor.plate_color("#1c7ed6") == "#1c7ed6")

r = client.get(f"{EDIT}/palette").json()
check("palette endpoint: the palette and the colour a new plate starts with", r["palette"] == list(editor.PLATE_COLORS) and HEX.fullmatch(r["next"]), r)
r = client.post(EDIT, json={"name": "Colour test A"})
a = r.json()["id"]
with Session(engine) as db:
    colour_a = db.get(Plate, a).color
check("a new plate without a colour gets the next one of the palette", r.status_code == 200 and colour_a in editor.PLATE_COLORS, (r.status_code, colour_a))
r = client.post(EDIT, json={"name": "Colour test B", "color": "#ABCDEF"})
b = r.json()["id"]
with Session(engine) as db:
    check("a chosen colour is stored (lower case)", db.get(Plate, b).color == "#abcdef")
r = client.post(EDIT, json={"name": "Colour test C", "color": "blue"})
check("a bad colour makes no plate", r.status_code == 400 and "Colour" in r.json()["detail"], r.text)
with Session(engine) as db:
    check("... and nothing was stored", db.scalar(select(Plate).where(Plate.name == "Colour test C")) is None)
r = client.post(EDIT, json={"name": "Colour test D", "copy_from": a})
d = r.json()["id"]
with Session(engine) as db:
    colour_d = db.get(Plate, d).color
check("a copy has a colour of its own (the next free one), not the original's", colour_d in editor.PLATE_COLORS and colour_d != colour_a, (colour_a, colour_d))

page = client.get(f"{EDIT}/{b}").json()
check("the editor page has the plate's colour and the palette", page["plate"]["color"] == "#abcdef" and page["palette"] == list(editor.PLATE_COLORS), page["plate"])
body = {"name": "Colour test B", "abbreviation": None, "notes": None, "is_cryostock": False, "wells": [{"well": w, "role": v["role"], "synthetase_id": (v["synthetase"] or {}).get("id"), "control_label": v["control_label"], "control_rows": v["control_rows"], "reporters": {int(k): x for k, x in v["reporters"].items()}} for w, v in page["wells"].items()]}
r = client.post(f"{EDIT}/{b}", json={**body, "color": "#123456"})
check("saving the plate changes the colour", r.status_code == 200 and r.json()["plate"]["color"] == "#123456", r.text[:200])
r = client.post(f"{EDIT}/{b}", json=body)
check("saving without a colour keeps it", r.status_code == 200 and r.json()["plate"]["color"] == "#123456", r.text[:200])
r = client.post(f"{EDIT}/{b}", json={**body, "color": "nope"})
with Session(engine) as db:
    check("a bad colour is refused and the plate is unchanged", r.status_code == 400 and db.get(Plate, b).color == "#123456", r.text[:200])
for plate_id in (a, b, d):
    client.post(f"{EDIT}/{plate_id}/delete")
with Session(engine) as db:
    check("the test plates are deleted again", db.scalar(select(Plate).where(Plate.name.like("Colour test%"))) is None)

# --- the colour on every page that shows a plate
with Session(engine) as db:
    run = db.scalars(select(Run).where(Run.substrate_id.is_not(None)).order_by(Run.id)).first()
    run_id, plate_id, plate_color = run.id, run.plate_id, db.get(Plate, run.plate_id).color
    synthetase_id = db.scalar(select(PlateWell.synthetase_id).where(PlateWell.plate_id == plate_id, PlateWell.synthetase_id.is_not(None)))
    substrate_id = run.substrate_id
listing = {p["id"]: p for p in client.get("/api/ui/plates").json()}
check("plate list: every plate with its colour", len(listing) == n_plates and all(HEX.fullmatch(p["color"]) for p in listing.values()) and listing[plate_id]["color"] == plate_color)
check("plate page: the colour", client.get(f"/api/ui/plates/{plate_id}").json()["color"] == plate_color)
check("upload form: the colour of every plate", {p["id"]: p["color"] for p in client.get("/api/ui/runs/upload-form").json()["plates"]}[plate_id] == plate_color)
runs = client.get("/api/ui/runs").json()
check("runs page: the colour of the plate in every row and in the plate filter", next(r["plate_color"] for r in runs["items"] if r["id"] == run_id) == plate_color and {p["id"]: p["color"] for p in runs["plates"]}[plate_id] == plate_color)
check("run page: the colour of the plate", client.get(f"/api/ui/runs/{run_id}").json()["plate_color"] == plate_color)
badges = [b for s in client.get("/api/ui/substrates").json()["items"] if s["id"] == substrate_id for b in s["plates"]]
check("substrate list: the badges carry their plate's colour", badges and all(HEX.fullmatch(b["color"]) for b in badges) and plate_color in {b["color"] for b in badges}, badges)
items = {s["id"]: s for s in client.get("/api/ui/synthetases").json()["items"]}
check("synthetase list: the plates carry their colour", any(p["id"] == plate_id and p["color"] == plate_color for p in items[synthetase_id]["plates"]), items[synthetase_id]["plates"])
check("synthetase page: the placements carry the colour", any(p["plate_id"] == plate_id and p["plate_color"] == plate_color for p in client.get(f"/api/ui/synthetases/{synthetase_id}").json()["placements"]))
check("API: the plate has its colour", client.get(f"/api/plates/{plate_id}").json()["color"] == plate_color and all("color" in p for p in client.get("/api/plates").json()))

finish()
