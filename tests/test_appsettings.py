"""The settings of core.appsettings: the definitions, saving (database for the shared ones, config.json for the ones of the interface), checks of the values, the page endpoint and
that the code reads the settings where the constants were. AARS_DB_PATH = a scratch copy; the user folder of the test has a complete config.json."""
import json
import os
import sqlite3
import types
from pathlib import Path

from _helpers import ROOT, check, check_schema_matches_models, finish  # noqa: E402 (also puts the project root on sys.path)
DB = Path(os.environ["AARS_DB_PATH"])
assert DB.resolve() != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
os.chdir(ROOT)

from fastapi.testclient import TestClient  # noqa: E402

from app.main import app  # noqa: E402
from core import appsettings, paths  # noqa: E402
from core.appsettings import SettingError, get  # noqa: E402

client = TestClient(app)
check_schema_matches_models()

# ---------------------------------------------------------------- the definitions
keys = [d.key for d in appsettings.DEFINITIONS]
check("every setting is defined once, in a known group, kept in the database or in config.json", len(keys) == len(set(keys)) and all(d.group in appsettings.GROUPS and d.store in ("db", "ui") for d in appsettings.DEFINITIONS))
check("every default is accepted by its own setting", all(appsettings.coerce(d, d.default) == d.default for d in appsettings.DEFINITIONS))
check("both kinds of storage are used", {d.store for d in appsettings.DEFINITIONS} == {"db", "ui"})
check("the groups of the page are the groups of the settings, none empty", [g["name"] for g in appsettings.listing()["groups"]] == list(appsettings.GROUPS) and all(g["settings"] for g in appsettings.listing()["groups"]))

# ---------------------------------------------------------------- nothing saved: the defaults
check("without a saved value a setting has its default", get("boltz.sampling_steps") == 250 and get("runs.path_length_max_cm") == 1.0 and get("dashboard.default_score") == "ligand_iptm")
try:
    get("no.such_setting")
    check("an unknown key is refused", False)
except KeyError:
    check("an unknown key is refused", True)

# ---------------------------------------------------------------- saving: a shared one goes to the database, one of the interface to config.json
con = sqlite3.connect(DB)
check("the table is there and empty", con.execute("select count(*) from app_setting").fetchone()[0] == 0)
con.close()
before_config = json.loads(paths.config_path().read_text(encoding="utf-8"))
listing = appsettings.save({"boltz.sampling_steps": "300", "analysis.min_pairs": 20}, "TU")
con = sqlite3.connect(DB)
rows = {k: (json.loads(v), by) for k, v, by in con.execute("select key, value, updated_by from app_setting")}
con.close()
config = json.loads(paths.config_path().read_text(encoding="utf-8"))
check("a shared setting is a row of app_setting with the initials of who saved it", rows == {"boltz.sampling_steps": (300, "TU")}, rows)
check("a setting of the interface is in config.json, under 'settings', and the rest of the file is as it was",
      config.get("settings") == {"analysis.min_pairs": 20} and {k: v for k, v in config.items() if k != "settings"} == before_config, config)
check("the values are read back, typed", get("boltz.sampling_steps") == 300 and get("analysis.min_pairs") == 20 and isinstance(get("boltz.sampling_steps"), int))
item = {s["key"]: s for g in listing["groups"] for s in g["settings"]}
check("the listing says what is saved and what is the default", item["boltz.sampling_steps"]["value"] == 300 and not item["boltz.sampling_steps"]["is_default"]
      and item["boltz.sampling_steps"]["default"] == 250 and item["boltz.predictions_per_pair"]["is_default"] and item["analysis.min_pairs"]["store"] == "ui" and item["boltz.sampling_steps"]["store"] == "db")
appsettings.save({"boltz.sampling_steps": 310}, "TU")
con = sqlite3.connect(DB)
check("saving again changes the row", con.execute("select value from app_setting where key = 'boltz.sampling_steps'").fetchone()[0] == "310" and con.execute("select count(*) from app_setting").fetchone()[0] == 1)
con.close()
appsettings.save({"boltz.sampling_steps": None, "analysis.min_pairs": None})
con = sqlite3.connect(DB)
check("null puts a setting back to its default (the row and the entry are gone)", get("boltz.sampling_steps") == 250 and get("analysis.min_pairs") == 12 and con.execute("select count(*) from app_setting").fetchone()[0] == 0
      and "settings" not in json.loads(paths.config_path().read_text(encoding="utf-8")))
con.close()

# ---------------------------------------------------------------- the default is never stored
appsettings.save({"boltz.sampling_steps": 300, "analysis.min_pairs": 20}, "TU")
appsettings.save({"boltz.sampling_steps": "250", "analysis.min_pairs": 12.0}, "TU")
con = sqlite3.connect(DB)
check("saving the default removes the stored value (row and entry), whatever way it is written", con.execute("select count(*) from app_setting").fetchone()[0] == 0
      and "settings" not in json.loads(paths.config_path().read_text(encoding="utf-8")) and get("boltz.sampling_steps") == 250)
con.close()
appsettings.save({"boltz.predictions_per_pair": 5, "analysis.max_legend": 30})
con = sqlite3.connect(DB)
check("a value that equals the default is not stored in the first place", con.execute("select count(*) from app_setting").fetchone()[0] == 0 and "settings" not in json.loads(paths.config_path().read_text(encoding="utf-8")))
con.close()

# ---------------------------------------------------------------- what is refused (and nothing is saved when one value is wrong)
bad = {
    "text for a number": {"boltz.sampling_steps": "many"},
    "a fraction for a whole number": {"boltz.predictions_per_pair": 2.5},
    "below the minimum": {"boltz.sampling_steps": 0},
    "above the maximum": {"analysis.min_coverage": 1.5},
    "nothing for a number": {"boltz.sampling_steps": ""},
    "a choice that is not offered": {"boltz.missing_msa": "maybe"},
    "an empty text": {"boltz.default_campaign": "  "},
    "a setting that does not exist": {"nope": 1},
    "a path length range the wrong way round": {"runs.path_length_min_cm": 2.0},
    "not a number": {"boltz.sampling_steps": float("nan")},
}
for label, change in bad.items():
    try:
        appsettings.save(change)
        check(f"refused: {label}", False)
    except SettingError:
        check(f"refused: {label}", True)
try:
    appsettings.save({"boltz.sampling_steps": 400, "boltz.missing_msa": "maybe"})
except SettingError:
    pass
check("one wrong value saves none of them", get("boltz.sampling_steps") == 250)
check("a number may be typed with a decimal comma and as text", appsettings.coerce(appsettings.BY_KEY["runs.path_length_min_cm"], "0,3") == 0.3)

# ---------------------------------------------------------------- a stored value that is no longer valid reads as the default; no table, no settings file: the defaults
con = sqlite3.connect(DB)
con.execute("insert into app_setting (key, value) values ('boltz.sampling_steps', '0')")
con.commit()
con.close()
appsettings.forget()
check("a saved value outside the limits reads as the default", get("boltz.sampling_steps") == 250)
con = sqlite3.connect(DB)
con.execute("delete from app_setting")
con.commit()
con.close()
appsettings.forget()

# ---------------------------------------------------------------- the page endpoint
r = client.get("/api/ui/settings")
check("GET: the groups with their settings", r.status_code == 200 and len(r.json()["groups"]) == len(appsettings.GROUPS), r.text[:200])
r = client.post("/api/ui/settings", json={"changes": {"boltz.predictions_per_pair": "7", "upload.media": "TB", "dashboard.default_score": "iptm"}})
check("POST saves and answers with the new listing", r.status_code == 200 and get("boltz.predictions_per_pair") == 7 and get("upload.media") == "TB"
      and {s["key"]: s["value"] for g in r.json()["groups"] for s in g["settings"]}["boltz.predictions_per_pair"] == 7, r.text[:200])
r = client.post("/api/ui/settings", json={"changes": {"boltz.sampling_steps": 0}})
check("POST: a wrong value is a 400 with the reason", r.status_code == 400 and "Sampling steps" in r.json()["detail"], r.text)
r = client.post("/api/ui/settings", json={"changes": {"nope": 1}})
check("POST: an unknown setting is a 400", r.status_code == 400)

# ---------------------------------------------------------------- the code reads the settings where the constants were
from core.admin.tasks import TASKS  # noqa: E402
from core.cluster.settings import Settings  # noqa: E402
check("the job creator's settings start with the saved ones", Settings().predictions_per_pair == 7)
appsettings.save({"boltz.sampling_steps": 300, "boltz.missing_msa": "skip", "boltz.default_campaign": "my-campaign"})
creator = Settings()
check("... sampling steps, the policy for a missing MSA too", creator.sampling_steps == 300 and creator.missing_msa == "skip")
params = {p.name: p for t in TASKS for p in t.params}
check("the admin forms start with them", params["predictions"].start == "7" and params["sampling_steps"].start == "300" and params["missing_msa"].start == "skip")
from core.boltz.jobs import default_campaign  # noqa: E402
from core.cluster.selection import select_pairs  # noqa: E402
check("the default campaign is the setting", default_campaign() == "my-campaign" and any(p.setting == "boltz.default_campaign" for t in TASKS for p in t.params))
check("the pair selectors of a campaign use it", select_pairs.__defaults__ == (None,))
form = client.get("/api/ui/runs/upload-form").json()
check("the upload form starts with the settings of the interface", form["default_media"] == "TB" and form["default_plate_reader"] == "Spark" and form["default_incubation"] == "16-32 h"
      and form["default_ncaa_concentration_mm"] == 2.0)
from core.dashboard.filters import Filters  # noqa: E402
from starlette.datastructures import QueryParams  # noqa: E402
check("the dashboard's score starts with the setting", Filters().score == "iptm" and Filters.from_query(QueryParams('')).score == "iptm" and "score" not in Filters().query_string())

from core.run_ingest.ingest import RunIngestError, _check_path_length  # noqa: E402
plate = types.SimpleNamespace(format=96, name="Test plate")
parsed = types.SimpleNamespace(path_before_cm=0.41, path_after_cm=0.45, path_used_by_row_cm={"A": 0.43})
_check_path_length(plate, parsed)
appsettings.save({"runs.path_length_min_cm": 0.44})
try:
    _check_path_length(plate, parsed)
    check("the path length range is the setting (0.41 cm is now too short)", False)
except RunIngestError as exc:
    check("the path length range is the setting (0.41 cm is now too short)", "0.44-1 cm" in str(exc), exc)
appsettings.save({"runs.path_length_min_cm": None, "runs.path_length_max_cm": 0.42})
try:
    _check_path_length(plate, parsed)
    check("... and so is its upper end", False)
except RunIngestError:
    check("... and so is its upper end", True)

from core.boltz.metrics import default_workers  # noqa: E402
appsettings.save({"metrics.max_workers": 1})
check("the most workers by default is the setting", default_workers() == 1)

from core import setup  # noqa: E402
many = paths.user_dir() / "many"
for n in range(15):
    (many / f"f{n:02d}").mkdir(parents=True)
appsettings.save({"browser.max_folders": 10})
listing_folders = setup.browse(str(many))
check("the folder browser lists as many folders as the setting says", len(listing_folders["folders"]) == 10 and listing_folders["truncated"] is True)

# ---------------------------------------------------------------- scripts read them too (a fresh process: the defaults of the options are the settings)
import subprocess  # noqa: E402
import sys  # noqa: E402

appsettings.save({"boltz.predictions_per_pair": 9})
out = subprocess.run([sys.executable, str(ROOT / "scripts" / "create_euler_jobs.py"), "--help"], capture_output=True, text=True, encoding="utf-8", env=dict(os.environ))
check("create_euler_jobs.py --help runs with the settings", out.returncode == 0 and "boltz.predictions_per_pair" in out.stdout, out.stderr[-300:])
code = "from core.cluster.settings import Settings; print(Settings().predictions_per_pair)"
out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, cwd=str(ROOT), env=dict(os.environ))
check("another process reads the saved (shared) setting from the database", out.stdout.strip() == "9", out.stdout + out.stderr[-300:])

# ---------------------------------------------------------------- organisms and scaffolds
from core.organism_defaults import ORGANISM_COLORS, SPARE_COLORS, UNKNOWN_COLOR  # noqa: E402
from core.organisms import organism_color, organism_text_color  # noqa: E402

barkeri = "Methanosarcina barkeri"
mazei = "Methanosarcina mazei"
check("without settings the organisms have their built-in colours", organism_color(barkeri) == ORGANISM_COLORS[barkeri] and organism_color(None) == UNKNOWN_COLOR and organism_color("Brand new") in SPARE_COLORS)
settings_json = lambda: json.loads(paths.config_path().read_text(encoding="utf-8")).get("settings", {})
appsettings.save({"organisms.colors": {barkeri: "#ff0000", mazei: ORGANISM_COLORS[mazei].lower()}})
check("a colour is saved for the organism that differs only (upper case #RRGGBB), the unchanged one is not stored", settings_json().get("organisms.colors") == {barkeri: "#FF0000"}, settings_json())
check("... and the organism has it from then on (and a text colour that reads on it)", organism_color(barkeri) == "#FF0000" and organism_color(mazei) == ORGANISM_COLORS[mazei] and organism_text_color(barkeri) in ("#FFFFFF", "#111111"))
colors = {s["key"]: s for g in appsettings.listing()["groups"] for s in g["settings"]}["organisms.colors"]
check("the listing gives the colour of every organism now and the built-in ones as the default", colors["value"][barkeri] == "#FF0000" and colors["default"][barkeri] == ORGANISM_COLORS[barkeri]
      and list(colors["value"])[:len(ORGANISM_COLORS)] == list(ORGANISM_COLORS) and not colors["is_default"], colors["value"])
appsettings.save({"organisms.colors": {barkeri: "#00ff00", "Brand new": "#123456"}})
check("an organism that is not built in can have a colour, and is listed afterwards", organism_color("Brand new") == "#123456" and "Brand new" in {s["key"]: s for g in appsettings.listing()["groups"] for s in g["settings"]}["organisms.colors"]["value"])
appsettings.save({"organisms.colors": {barkeri: ORGANISM_COLORS[barkeri], "Brand new": organism_color("Brand new").lower()}})
appsettings.save({"organisms.colors": {barkeri: ORGANISM_COLORS[barkeri]}})
check("saving the built-in colours (an organism the setting names but that is back at its own colour) leaves nothing stored", "organisms.colors" not in settings_json() and organism_color(barkeri) == ORGANISM_COLORS[barkeri], settings_json())
for label, change in {"not a colour": {"organisms.unknown_color": "red"}, "a colour with the wrong length": {"organisms.colors": {barkeri: "#fff"}},
                      "colours that are not a map": {"organisms.colors": ["#ffffff"]}, "no spare colour": {"organisms.spare_colors": ""}, "a spare colour that is not one": {"organisms.spare_colors": "#ffffff, pink"}}.items():
    try:
        appsettings.save(change)
        check(f"refused: {label}", False)
    except SettingError:
        check(f"refused: {label}", True)
appsettings.save({"organisms.unknown_color": "#102030", "organisms.spare_colors": "#111111 #222222;#333333"})
check("the colour for an unknown organism and the spare colours are settings", organism_color(None) == "#102030" and organism_color("Brand new") in ("#111111", "#222222", "#333333")
      and get("organisms.spare_colors") == ["#111111", "#222222", "#333333"])
check("... both are stored (as a list for the spare colours)", {"organisms.unknown_color", "organisms.spare_colors"} <= set(settings_json()) and "organisms.colors" not in settings_json() and settings_json()["organisms.spare_colors"] == ["#111111", "#222222", "#333333"])
appsettings.save({"organisms.unknown_color": None, "organisms.spare_colors": None})

from core.mutation_map import track_svg  # noqa: E402
ticks = lambda: svg_labels(track_svg(300, [], [], from_background=True))
svg_labels = lambda svg: [t for t in re.findall(r'class="mm-track-text"[^>]*>(\d+)</text>', svg)]
import re  # noqa: E402
check("the mutation map axis has a tick every 50 residues (a sequence up to 600)", ticks() == ["1", "50", "100", "150", "200", "250", "300"], ticks())
appsettings.save({"mutations.tick_step": 100})
check("... as many as the setting says", ticks() == ["1", "100", "200", "300"], ticks())
appsettings.save({"mutations.long_from": 200, "mutations.tick_step_long": 150})
check("... and longer sequences have the other spacing", ticks() == ["1", "150", "300"], ticks())
appsettings.save({"mutations.tick_step": None, "mutations.long_from": None, "mutations.tick_step_long": None})

finish()
