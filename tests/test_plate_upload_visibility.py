"""plate.show_in_upload: every plate starts offered, the CHECK keeps it to 0/1, a new plate can be left out of the upload form and the plate
editor changes it (without it the setting is kept), the upload form offers only the plates that are shown while the plate list and pages still have them all. AARS_DB_PATH = a scratch copy of the test fixture."""
import os
from pathlib import Path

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
from core.models import Plate  # noqa: E402

client = TestClient(app)
EDIT = "/api/ui/plate-editor"
check_schema_matches_models()

with Session(engine) as db:
    flags = db.scalars(select(Plate.show_in_upload).order_by(Plate.id)).all()
    n_plates = len(flags)
check("every plate is offered in the upload form to begin with", n_plates >= 4 and set(flags) == {1}, flags)

# --- the constraint
for bad in (2, -1):
    with Session(engine) as db:
        try:
            db.execute(text("UPDATE plate SET show_in_upload = :v WHERE id = (SELECT MIN(id) FROM plate)"), {"v": bad})
            db.commit()
            ok = False
        except IntegrityError:
            db.rollback()
            ok = True
    check(f"the database refuses show_in_upload = {bad}", ok)
# --- making and editing a plate
r = client.post(EDIT, json={"name": "Visibility A"})
a = r.json()["id"]
r = client.post(EDIT, json={"name": "Visibility B", "show_in_upload": False})
b = r.json()["id"]
with Session(engine) as db:
    check("a new plate is offered unless it is switched off", db.get(Plate, a).show_in_upload == 1 and db.get(Plate, b).show_in_upload == 0)
page = client.get(f"{EDIT}/{b}").json()
check("the editor page has the setting", page["plate"]["show_in_upload"] is False and client.get(f"{EDIT}/{a}").json()["plate"]["show_in_upload"] is True)


def save(plate_id, **extra):
    body = {"name": client.get(f"{EDIT}/{plate_id}").json()["plate"]["name"], "abbreviation": None, "notes": None, "is_cryostock": False, "wells": [], **extra}
    return client.post(f"{EDIT}/{plate_id}", json=body)


r = save(b, show_in_upload=True)
check("saving can switch it on", r.status_code == 200 and r.json()["plate"]["show_in_upload"] is True, r.text[:200])
r = save(b)
check("saving without it keeps the setting", r.status_code == 200 and r.json()["plate"]["show_in_upload"] is True)
r = save(b, show_in_upload=False)
check("... and can switch it off again", r.status_code == 200 and r.json()["plate"]["show_in_upload"] is False)
with Session(engine) as db:
    p = db.get(Plate, b)
    editor.update_plate(db, p, p.name, p.abbreviation, p.notes, bool(p.is_cryostock))
    db.commit()
    check("update_plate without the argument keeps it", p.show_in_upload == 0)

# --- where it matters
form = {p["id"] for p in client.get("/api/ui/runs/upload-form").json()["plates"]}
check("the upload form offers the plates that are shown and not the ones that are not", a in form and b not in form and len(form) == n_plates + 1, (a, b, form))
listing = {p["id"]: p for p in client.get("/api/ui/plates").json()}
check("the plate list still has every plate, with the setting", a in listing and b in listing and listing[b]["show_in_upload"] is False and listing[a]["show_in_upload"] is True)
check("the plate page and the API have the setting", client.get(f"/api/ui/plates/{b}").json()["show_in_upload"] is False and client.get(f"/api/plates/{b}").json()["show_in_upload"] is False and all("show_in_upload" in p for p in client.get("/api/plates").json()))
for plate_id in (a, b):
    client.post(f"{EDIT}/{plate_id}/delete")
with Session(engine) as db:
    check("the test plates are deleted again", db.scalar(select(Plate).where(Plate.name.like("Visibility%"))) is None)
check_schema_matches_models()
finish()
