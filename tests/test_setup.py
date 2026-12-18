"""The first-run setup (core/setup.py, app/routers/ui_setup.py, the gate in app/main.py): while name, initials and data folder are not all in the settings file
only the setup is served; what is typed is checked; a valid form writes config.json, and from then on the app uses the new data folder, also the engine of the
database that was opened before. AARS_DB_PATH = scratch copy of the test fixture (used as the content of the data folders here). Usage: test_setup.py <work dir>"""
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

SOURCE = Path(os.environ["AARS_DB_PATH"])
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)

# two data folders with a database each, told apart by the name of the substrate with id 1
first, second = WORK / "data1", WORK / "data2"
for folder, marker in ((first, "FIRST"), (second, "SECOND")):
    folder.mkdir()
    shutil.copy(SOURCE, folder / "klang_aaRS_screen.db")
    con = sqlite3.connect(folder / "klang_aaRS_screen.db")
    con.execute("update substrate set full_name = ? where id = 1", (marker,))
    con.commit()
    con.close()

# the settings of a new user: none (no AARS_* path of the data may point anywhere else)
user = WORK / "user"
os.environ["AARS_CONFIG_DIR"] = str(user)
os.environ.pop("AARS_USER_DIR", None)
for variable in ("AARS_DB_PATH", "AARS_DATA_DIR", "AARS_MSA_DIR", "AARS_ADMIN_DIR", "AARS_BOLTZ_STRUCTURE_DIR"):
    os.environ.pop(variable, None)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from core import db, paths, setup  # noqa: E402
from core.user_config import CONFIG_NAME  # noqa: E402

client = TestClient(app, client=("127.0.0.1", 50000))  # a request from this computer
config = user / CONFIG_NAME

# ---------------------------------------------------------------- nothing is set: only the setup is open
status = client.get("/api/ui/setup").json()
check("no settings file: the setup is required, all three are missing, no folder is suggested", not status["complete"] and status["missing"] == ["name", "initials", "data_dir"]
      and status["needs_database"] is True and "suggested_data_dir" not in status and status["data_dir"] == "" and status["config_path"] == str(config) and not config.exists(), status)
for path in ("/api/ui/dashboard", "/api/substrates", "/api/ui/substrates", "/boltz/structures/1/download", "/structures/1.svg", "/runs/1/report.pdf"):
    r = client.get(path)
    check(f"{path} waits for the setup (503, setup_required)", r.status_code == 503 and r.json().get("setup_required") is True, (r.status_code, r.text[:150]))
r = client.post("/api/ui/runs/upload", data={})
check("... an action too", r.status_code == 503, r.status_code)
check("the health check and the frontend are open", client.get("/api/health").status_code == 200 and client.get("/").status_code in (200, 503) and client.get("/admin").status_code in (200, 503))
check("a partly filled file is not enough", (user.mkdir(exist_ok=True) or True) and config.write_text(json.dumps({"name": "A", "initials": "A"}), encoding="utf-8") is not None
      and client.get("/api/ui/setup").json()["missing"] == ["data_dir"] and client.get("/api/ui/substrates").status_code == 503)

# ---------------------------------------------------------------- the folder browser
(WORK / "hidden-test").mkdir()
(WORK / ".hidden").mkdir()
(WORK / "Zeta").mkdir()
(WORK / "alpha").mkdir()
(WORK / "a-file.txt").write_text("x", encoding="utf-8")
r = client.get("/api/ui/setup/browse", params={"path": str(WORK)})
listing = r.json()
names = [f["name"] for f in listing["folders"]]
check("browse: the folders of a folder, sorted without regard to case, no files, no hidden folders", r.status_code == 200 and names == sorted(names, key=str.lower) and "alpha" in names and "Zeta" in names
      and "a-file.txt" not in names and ".hidden" not in names and listing["path"] == str(WORK) and listing["error"] is None, listing)
check("... each folder comes with the path to open it, the parent is given", all(Path(f["path"]) == WORK / f["name"] for f in listing["folders"]) and Path(listing["parent"]) == WORK.parent)
check("... it says whether klang_aaRS_screen.db is in the folder", client.get("/api/ui/setup/browse", params={"path": str(first)}).json()["has_database"] is True and listing["has_database"] is False)
home = client.get("/api/ui/setup/browse").json()
check("browse: without a path the home folder", Path(home["path"]) == Path.home() and home["error"] is None, home["path"])
gone = client.get("/api/ui/setup/browse", params={"path": str(WORK / "nowhere")}).json()
check("browse: a folder that is not there is an error in the answer, with no folders", "does not exist" in gone["error"] and gone["folders"] == [] and gone["has_database"] is False, gone)
isfile = client.get("/api/ui/setup/browse", params={"path": str(WORK / "a-file.txt")}).json()
check("browse: a file is not a folder", "not a folder" in isfile["error"] and isfile["folders"] == [])
drives = client.get("/api/ui/setup/browse", params={"computer": "true"}).json()
check("browse: the drives of the computer", drives["is_computer"] and len(drives["folders"]) >= 1 and drives["parent"] is None and all(f["path"] for f in drives["folders"]), drives)
top = Path(listing["path"]).anchor
root = client.get("/api/ui/setup/browse", params={"path": top}).json()
check("browse: above a drive (or the root) comes the list of drives, '' as the parent", root["parent"] == "" and root["error"] is None, (root["path"], root["parent"]))

# ---------------------------------------------------------------- what is typed is checked, nothing is written for a refusal
before = config.read_text(encoding="utf-8")
cases = [
    ({"name": "", "initials": "AL", "data_dir": str(first)}, "Name"),
    ({"name": "Ada", "initials": "", "data_dir": str(first)}, "Initials"),
    ({"name": "Ada", "initials": "X" * 11, "data_dir": str(first)}, "Initials"),
    ({"name": "Ada", "initials": "AL", "data_dir": ""}, "Data folder"),
    ({"name": "Ada", "initials": "AL", "data_dir": str(WORK / "nowhere")}, "does not exist"),
    ({"name": "Ada", "initials": "AL", "data_dir": str(WORK)}, "no klang_aaRS_screen.db"),
]
for form, expected in cases:
    r = client.post("/api/ui/setup", data=form)
    check(f"refused ({expected}): {{{', '.join(f'{k}={v!r:.20}' for k, v in form.items())}}}", r.status_code == 400 and expected in r.json()["detail"], (r.status_code, r.text[:200]))
check("... nothing was written or made", config.read_text(encoding="utf-8") == before and not (WORK / "nowhere").exists())

# ---------------------------------------------------------------- a valid form: written, complete, the app uses the folder
r = client.post("/api/ui/setup", data={"name": "  Ada Lovelace ", "initials": "AL", "data_dir": str(first)})
saved = json.loads(config.read_text(encoding="utf-8"))
check("saved: name and initials trimmed, the folder as an absolute path; the answer is the new status", r.status_code == 200 and r.json()["complete"] is True
      and saved == {"name": "Ada Lovelace", "initials": "AL", "data_dir": str(first)}, (r.status_code, saved))
check("the settings are complete and the paths follow them at once", setup.is_complete() and paths.data_dir() == first and paths.db_path() == first / "klang_aaRS_screen.db")
r = client.get("/api/ui/setup/browse", params={"path": str(WORK)})
check("browse: still served once the setup is finished (the settings page browses too)", r.status_code == 200 and r.json()["error"] is None, r.status_code)
remote = TestClient(app, client=("203.0.113.7", 50000)).get("/api/ui/setup/browse", params={"path": str(WORK)})
check("browse: not for a request from another computer", remote.status_code == 403 and "folders" not in remote.json(), remote.status_code)
r = client.get("/api/ui/substrates/1")
check("the data is served now, from the first data folder (the engine opened the new database)", r.status_code == 200 and "FIRST" in r.text, (r.status_code, r.text[:200]))
check("... the engine says so too", Path(db.engine.url.database) == first / "klang_aaRS_screen.db")

# ---------------------------------------------------------------- the settings page changes them later: the name alone leaves the folder and the data as they are
r = client.post("/api/ui/setup", data={"name": "Ada King", "initials": "AK", "data_dir": str(first)})
saved = json.loads(config.read_text(encoding="utf-8"))
check("changing name and initials only: saved, the data folder is the same, the data is still the first database",
      r.status_code == 200 and saved["name"] == "Ada King" and saved["initials"] == "AK" and saved["data_dir"] == str(first) and "FIRST" in client.get("/api/ui/substrates/1").text, saved)
check("... the status gives the saved values back (what the settings page shows)", client.get("/api/ui/setup").json()["name"] == "Ada King" and client.get("/api/ui/setup").json()["data_dir"] == str(first))
r = client.post("/api/ui/setup", data={"name": "", "initials": "AK", "data_dir": str(first)})
check("... an empty name is refused and the saved one stays", r.status_code == 400 and json.loads(config.read_text(encoding="utf-8"))["name"] == "Ada King")

# ---------------------------------------------------------------- the data folder can be changed; the engine that already holds connections follows
r = client.post("/api/ui/setup", data={"name": "Ada Lovelace", "initials": "AL", "data_dir": str(second)})
r2 = client.get("/api/ui/substrates/1")
check("a new data folder: the same engine now reads the second database", r.status_code == 200 and r2.status_code == 200 and "SECOND" in r2.text and "FIRST" not in r2.text, (r.status_code, r2.text[:200]))
check("... and the other single-folder paths follow", paths.msa_dir() == second / "msa" and paths.admin_dir() == second / "admin" and paths.boltz_structure_dir() == second / "boltz_structures")

# ---------------------------------------------------------------- the substrate drawings come from the current data folder
(second / "substrate_structures").mkdir()
(second / "substrate_structures" / "1.svg").write_text("<svg>second</svg>", encoding="utf-8")
(first / "substrate_structures").mkdir()
(first / "substrate_structures" / "1.svg").write_text("<svg>first</svg>", encoding="utf-8")
r = client.get("/structures/1.svg")
check("/structures serves the drawing of the current data folder", r.status_code == 200 and r.text == "<svg>second</svg>" and "svg" in r.headers["content-type"], (r.status_code, r.text[:50]))
check("... a path outside the folder is a 404", client.get("/structures/..%2Fklang_aaRS_screen.db").status_code == 404 and client.get("/structures/nothing.svg").status_code == 404)

# ---------------------------------------------------------------- what else was in the file stays; an unreadable file is replaced and said
saved = json.loads(config.read_text(encoding="utf-8"))
saved["later"] = {"x": 1}
config.write_text(json.dumps(saved), encoding="utf-8")
client.post("/api/ui/setup", data={"name": "Ada Lovelace", "initials": "AL", "data_dir": str(first)})
check("settings this version does not know are kept", json.loads(config.read_text(encoding="utf-8")).get("later") == {"x": 1})
config.write_text("{broken", encoding="utf-8")
os.utime(config, ns=(10**18, 10**18))
status = client.get("/api/ui/setup").json()
check("an unreadable file: the setup is asked for again, with the reason", not status["complete"] and "cannot be read" in (status["problem"] or "") and client.get("/api/ui/substrates").status_code == 503, status["problem"])
r = client.post("/api/ui/setup", data={"name": "Ada Lovelace", "initials": "AL", "data_dir": str(first)})
check("... and saving replaces it", r.status_code == 200 and json.loads(config.read_text(encoding="utf-8"))["data_dir"] == str(first))

# ---------------------------------------------------------------- the data folder is gone (the drive is not connected): said, not a new database
shutil.move(first, WORK / "first-away")
status = client.get("/api/ui/setup").json()
r = client.get("/api/ui/substrates")
check("a data folder that is not there: the setup says why; data requests answer 503 with the reason",
      not status["complete"] and "network drive" in (status["problem"] or "") and r.status_code == 503 and "network drive" in r.json()["detail"] and not first.exists(), (status["problem"], r.status_code))
check("... the page for the form is still served", client.get("/api/ui/setup").status_code == 200)
r = client.post("/api/ui/setup", data={"name": "Ada Lovelace", "initials": "AL", "data_dir": str(second)})
check("choosing another folder fixes it", r.status_code == 200 and client.get("/api/ui/substrates/1").status_code == 200)

# ---------------------------------------------------------------- the user folder: optional, and apart from config.json
mine = WORK / "my-own-folder"
mine.mkdir()
status = client.get("/api/ui/setup").json()
check("no user folder chosen: it is the settings folder, which holds config.json", status["user_dir"] == "" and status["effective_user_dir"] == str(user) == status["default_user_dir"]
      and status["user_dir_override"] is None and paths.user_dir() == user, status)
base = {"name": "Ada Lovelace", "initials": "AL", "data_dir": str(second)}
r = client.post("/api/ui/setup", data={**base, "user_dir": str(WORK / "no-such-folder")})
check("a user folder that does not exist is refused, nothing is written", r.status_code == 400 and "User folder" in r.json()["detail"] and "user_dir" not in json.loads(config.read_text(encoding="utf-8"))
      and not (WORK / "no-such-folder").exists(), (r.status_code, r.text[:200]))
r = client.post("/api/ui/setup", data={**base, "user_dir": str(mine)})
check("a user folder is saved apart from the settings file: config.json stays, the job folders and backups follow", r.status_code == 200 and r.json()["user_dir"] == str(mine)
      and r.json()["effective_user_dir"] == str(mine) and config.is_file() and not (mine / CONFIG_NAME).exists() and json.loads(config.read_text(encoding="utf-8"))["user_dir"] == str(mine)
      and paths.outputs_dir() == mine / "outputs" and paths.config_path() == config, (r.status_code, r.text[:200]))
r = client.post("/api/ui/setup", data={**base, "user_dir": str(user)})
check("choosing the settings folder itself as the user folder is the default: nothing is saved for it", r.status_code == 200 and r.json()["user_dir"] == "" and "user_dir" not in json.loads(config.read_text(encoding="utf-8")) and paths.user_dir() == user)
client.post("/api/ui/setup", data={**base, "user_dir": str(mine)})
r = client.post("/api/ui/setup", data=base)
check("saving without a user folder puts it back to the default", r.status_code == 200 and r.json()["user_dir"] == "" and paths.user_dir() == user)
os.environ["AARS_USER_DIR"] = str(WORK / "from-env")
check("AARS_USER_DIR is shown as winning over the settings", client.get("/api/ui/setup").json()["user_dir_override"] == str(WORK / "from-env") and paths.user_dir() == WORK / "from-env")
os.environ.pop("AARS_USER_DIR")

finish()
