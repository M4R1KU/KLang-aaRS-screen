"""plate.owner: the Kan and Amp plates belong to LAB and the PCC plate to XY, the editor's rules (a new plate gets the initials of the
user, an edit keeps the owner, '' clears it, at most 20 characters), and the owner in the data of the plate list, the plate page, the editor and the API. AARS_DB_PATH = a scratch copy of the test fixture
(the test runner gives it the settings of 'Test User', initials TU)."""
import os
from pathlib import Path

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import select  # noqa: E402
from sqlalchemy.orm import Session  # noqa: E402

from app.main import app  # noqa: E402
from core import plate_editor as editor  # noqa: E402
from core.db import engine  # noqa: E402
from core.models import Plate  # noqa: E402

client = TestClient(app)
EDIT = "/api/ui/plate-editor"
check_schema_matches_models()


def owners() -> dict:
    with Session(engine) as db:
        return {p.name: p.owner for p in db.scalars(select(Plate).order_by(Plate.id))}


start = owners()
lab = {n: o for n, o in start.items() if n.startswith(("Kan", "Amp"))}
check("the Kan and Amp plates belong to LAB", len(lab) == 4 and set(lab.values()) == {"LAB"}, start)
check("the PCC plate belongs to its user (XY in the anonymized data)", start.get("PCC-only plate") == "XY", start)

# --- the rules
check("check_owner: trimmed, '' is none", editor.check_owner("  XY ") == "XY" and editor.check_owner("") is None and editor.check_owner(None) is None)
try:
    editor.check_owner("x" * 21)
    ok = False
except editor.PlateEditError as exc:
    ok = "Owner" in str(exc)
check("check_owner refuses more than 20 characters", ok)

# --- new plates and edits
check("the palette endpoint has the owner a new plate starts with (the initials of the user)", client.get(f"{EDIT}/palette").json()["owner"] == "TU")
a = client.post(EDIT, json={"name": "Owner A"}).json()["id"]
b = client.post(EDIT, json={"name": "Owner B", "owner": "  JD "}).json()["id"]
c = client.post(EDIT, json={"name": "Owner C", "owner": ""}).json()["id"]
now = owners()
check("a new plate gets the initials of the user", now["Owner A"] == "TU", now)
check("... or the owner that was typed (trimmed)", now["Owner B"] == "JD", now)
check("... or none when it is cleared", now["Owner C"] is None, now)
r = client.post(EDIT, json={"name": "Owner D", "owner": "y" * 21})
check("a too long owner makes no plate", r.status_code == 400 and "Owner" in r.json()["detail"] and "Owner D" not in owners(), r.text)
check("the editor page has the owner", client.get(f"{EDIT}/{b}").json()["plate"]["owner"] == "JD")


def save(plate_id, **extra):
    plate = client.get(f"{EDIT}/{plate_id}").json()["plate"]
    return client.post(f"{EDIT}/{plate_id}", json={"name": plate["name"], "abbreviation": None, "notes": None, "is_cryostock": False, "wells": [], **extra})


r = save(b, owner="XY")
check("saving changes the owner", r.status_code == 200 and r.json()["plate"]["owner"] == "XY", r.text[:200])
r = save(b)
check("saving without one keeps it", r.status_code == 200 and r.json()["plate"]["owner"] == "XY")
r = save(b, owner="")
check("saving '' clears it", r.status_code == 200 and r.json()["plate"]["owner"] is None)
r = save(b, owner="z" * 21)
check("a too long owner is refused on save", r.status_code == 400 and "Owner" in r.json()["detail"])

# --- the owner in the data of the pages
with Session(engine) as db:
    kan1 = db.scalar(select(Plate).where(Plate.abbreviation == "Kan1")).id
listing = {p["id"]: p for p in client.get("/api/ui/plates").json()}
check("plate list: every plate with its owner", listing[kan1]["owner"] == "LAB" and listing[a]["owner"] == "TU" and all("owner" in p for p in listing.values()))
check("plate page and API: the owner", client.get(f"/api/ui/plates/{kan1}").json()["owner"] == "LAB" and client.get(f"/api/plates/{kan1}").json()["owner"] == "LAB" and all("owner" in p for p in client.get("/api/plates").json()))
for plate_id in (a, b, c):
    client.post(f"{EDIT}/{plate_id}/delete")
check("the test plates are deleted again", not any(n.startswith("Owner ") for n in owners()))
check_schema_matches_models()
finish()
