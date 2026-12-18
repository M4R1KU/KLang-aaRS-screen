"""The folders (core/paths.py, core/user_config.py): the settings folder (default per operating system, AARS_CONFIG_DIR) with config.json, the user folder (in the
settings file, AARS_USER_DIR, else the settings folder), the shared data folder (AARS_DATA_DIR, the settings file, else data/ of the project) and what lives in each; the single
AARS_* overrides still win; a data folder that is set but missing is an error. Needs no database. Usage: test_paths.py <work dir>"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)

from core import paths  # noqa: E402
from core.user_config import CONFIG_NAME, ConfigError, UserConfig, read_config, write_config  # noqa: E402

# ---------------------------------------------------------------- the default user folder of each operating system
home = Path("/home/someone")
check("Windows: %LOCALAPPDATA%\\KLang aaRS Screen", paths.default_user_dir("win32", {"LOCALAPPDATA": "C:/Users/me/AppData/Local"}, home) == Path("C:/Users/me/AppData/Local") / paths.APP_NAME)
check("... without the variable: AppData/Local of the home folder", paths.default_user_dir("win32", {}, home) == home / "AppData" / "Local" / paths.APP_NAME)
check("macOS: ~/Library/Application Support/KLang aaRS Screen", paths.default_user_dir("darwin", {}, home) == home / "Library" / "Application Support" / paths.APP_NAME)
check("Linux: ~/.local/share/KLang aaRS Screen", paths.default_user_dir("linux", {}, home) == home / ".local" / "share" / paths.APP_NAME)
check("... $XDG_DATA_HOME if set", paths.default_user_dir("linux", {"XDG_DATA_HOME": "/xdg"}, home) == Path("/xdg") / paths.APP_NAME)
check("this machine: the default is below the home folder or the application data (no override set here)", "AARS_CONFIG_DIR" in os.environ or paths.default_user_dir().name == paths.APP_NAME)

# ---------------------------------------------------------------- the folder of the old name is adopted
adopt = WORK / "adopt"
(adopt / paths.LEGACY_APP_NAME).mkdir(parents=True)
(adopt / paths.LEGACY_APP_NAME / "config.json").write_text('{"name": "Old"}', encoding="utf-8")
(adopt / paths.LEGACY_APP_NAME / "backups").mkdir()
new_folder = adopt / paths.APP_NAME
check("the folder of the old name is renamed to the new one, with what is in it", paths._adopt_legacy_folder(new_folder) == new_folder and not (adopt / paths.LEGACY_APP_NAME).exists()
      and (new_folder / "config.json").read_text(encoding="utf-8") == '{"name": "Old"}' and (new_folder / "backups").is_dir())
both = WORK / "both"
(both / paths.LEGACY_APP_NAME).mkdir(parents=True)
(both / paths.APP_NAME).mkdir()
check("where both exist the new one is used and the old one is left alone", paths._adopt_legacy_folder(both / paths.APP_NAME) == both / paths.APP_NAME and (both / paths.LEGACY_APP_NAME).is_dir())
check("where neither exists nothing is made", paths._adopt_legacy_folder(WORK / "none" / paths.APP_NAME) == WORK / "none" / paths.APP_NAME and not (WORK / "none").exists())

# ---------------------------------------------------------------- the settings file
user = WORK / "user"
os.environ["AARS_CONFIG_DIR"] = str(user)
os.environ.pop("AARS_USER_DIR", None)
os.environ.pop("AARS_DATA_DIR", None)
for variable in ("AARS_DB_PATH", "AARS_MSA_DIR", "AARS_BOLTZ_STRUCTURE_DIR", "AARS_ADMIN_DIR"):
    os.environ.pop(variable, None)
check("AARS_CONFIG_DIR moves the settings folder; the settings file is config.json in it; the user folder is the same folder until it is set apart",
      paths.config_dir() == user and paths.config_path() == user / CONFIG_NAME == user / "config.json" and paths.user_dir() == user)
check("without a file: the defaults (nothing is written)", paths.user_config() == UserConfig() and not user.exists())
write_config(user / CONFIG_NAME, UserConfig(name="Ada Lovelace", initials="AL", data_dir="", extra={"later": 1}))
check("a written file is read back (and what this version does not know is kept)", read_config(user / CONFIG_NAME) == UserConfig("Ada Lovelace", "AL", "", "", {"later": 1})
      and json.loads((user / CONFIG_NAME).read_text(encoding="utf-8"))["later"] == 1)
check("user_config() picks it up", paths.user_config().name == "Ada Lovelace" and paths.user_config().initials == "AL")
(user / CONFIG_NAME).write_text(json.dumps({"name": "B", "initials": "B", "data_dir": ""}), encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(10**18, 10**18))  # another time stamp: the cache is dropped
check("... and again when the file changed", paths.user_config().name == "B")
(user / CONFIG_NAME).write_bytes(b"\xef\xbb\xbf" + json.dumps({"name": "Bom", "initials": "B", "data_dir": ""}).encode("utf-8"))
os.utime(user / CONFIG_NAME, ns=(12 * 10**17, 12 * 10**17))
check("a settings file with a byte-order mark (saved by Notepad or PowerShell) is read", read_config(user / CONFIG_NAME).name == "Bom")
for bad, what in (("{not json", "invalid JSON"), ("[1, 2]", "not an object"), ('{"name": 5}', "a setting that is not text")):
    (user / CONFIG_NAME).write_text(bad, encoding="utf-8")
    os.utime(user / CONFIG_NAME, ns=(2 * 10**18, 2 * 10**18))
    try:
        paths.user_config()
        check(f"a settings file with {what} is an error", False)
    except ConfigError as exc:
        check(f"a settings file with {what} is an error (not silently the defaults)", str(user / CONFIG_NAME) in str(exc), exc)

# ---------------------------------------------------------------- the data folder
(user / CONFIG_NAME).write_text(json.dumps({"name": "x", "initials": "x"}), encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(3 * 10**18, 3 * 10**18))
check("default: data/ of the project", paths.data_dir() == ROOT / "data")
check("... the database, the structures, the drawings, the MSAs and the admin runs are in it",
      paths.db_path() == ROOT / "data" / "klang_aaRS_screen.db" and paths.boltz_structure_dir() == ROOT / "data" / "boltz_structures"
      and paths.substrate_structures_dir() == ROOT / "data" / "substrate_structures" and paths.msa_dir() == ROOT / "data" / "msa" and paths.admin_dir() == ROOT / "data" / "admin")
shared = WORK / "shared"
shared.mkdir()
(user / CONFIG_NAME).write_text(json.dumps({"data_dir": str(shared)}), encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(4 * 10**18, 4 * 10**18))
check("data_dir of the settings file moves all of it", paths.data_dir() == shared and paths.db_path() == shared / "klang_aaRS_screen.db" and paths.msa_dir() == shared / "msa"
      and paths.admin_dir() == shared / "admin" and paths.boltz_structure_dir() == shared / "boltz_structures" and paths.substrate_structures_dir() == shared / "substrate_structures")
(user / "rel").mkdir()
(user / CONFIG_NAME).write_text(json.dumps({"data_dir": "rel"}), encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(5 * 10**18, 5 * 10**18))
check("a relative data_dir is relative to the settings folder", paths.data_dir() == user / "rel")
(user / CONFIG_NAME).write_text(json.dumps({"data_dir": str(WORK / "not-mounted")}), encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(6 * 10**18, 6 * 10**18))
try:
    paths.db_path()
    check("a data folder that does not exist is an error (an unmounted drive is not a new database)", False)
except ConfigError as exc:
    check("a data folder that does not exist is an error (an unmounted drive is not a new database)", "not-mounted" in str(exc) and "network drive" in str(exc) and not (WORK / "not-mounted").exists(), exc)
other = WORK / "other"
other.mkdir()
os.environ["AARS_DATA_DIR"] = str(other)
check("AARS_DATA_DIR wins over the settings file", paths.data_dir() == other and paths.db_path() == other / "klang_aaRS_screen.db")
os.environ["AARS_MSA_DIR"] = str(WORK / "msa-here")
os.environ["AARS_ADMIN_DIR"] = str(WORK / "admin-here")
os.environ["AARS_DB_PATH"] = str(WORK / "x.db")
os.environ["AARS_BOLTZ_STRUCTURE_DIR"] = str(WORK / "structs-here")
check("the single overrides still win over the data folder", paths.msa_dir() == WORK / "msa-here" and paths.admin_dir() == WORK / "admin-here" and paths.db_path() == WORK / "x.db"
      and paths.boltz_structure_dir() == WORK / "structs-here" and paths.data_dir() == other)

# ---------------------------------------------------------------- the user's own folders
check("job folders: outputs/<campaign> in the user folder", paths.outputs_dir() == user / "outputs" and paths.campaign_out_dir("euler") == user / "outputs" / "euler")
check("backups: backups/ in the user folder", paths.backups_dir() == user / "backups")
check("nothing was made on disk by asking for paths", not (user / "outputs").exists() and not (user / "backups").exists() and not (WORK / "msa-here").exists())

# ---------------------------------------------------------------- the user folder apart from the settings file
elsewhere = WORK / "elsewhere"
elsewhere.mkdir()
(user / CONFIG_NAME).write_text(json.dumps({"name": "A", "initials": "A", "user_dir": str(elsewhere)}), encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(7 * 10**18, 7 * 10**18))
check("user_dir of the settings file moves the user folder, not the settings file", paths.user_dir() == elsewhere and paths.config_path() == user / CONFIG_NAME and paths.config_dir() == user)
check("... job folders, models and backups follow it", paths.outputs_dir() == elsewhere / "outputs" and paths.campaign_out_dir("euler") == elsewhere / "outputs" / "euler"
      and paths.models_dir() == elsewhere / "models" and paths.backups_dir() == elsewhere / "backups")
check("... and both folders may be written to", {str(r) for r in paths.writable_roots()} >= {str(user), str(elsewhere)})
check("user_dir is read back and written again", read_config(user / CONFIG_NAME).user_dir == str(elsewhere) and UserConfig(user_dir="x").as_json()["user_dir"] == "x"
      and "user_dir" not in UserConfig().as_json())
(user / CONFIG_NAME).write_text(json.dumps({"user_dir": "mine"}), encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(8 * 10**18, 8 * 10**18))
check("a relative user_dir is relative to the settings folder", paths.user_dir() == user / "mine")
(user / CONFIG_NAME).write_text(json.dumps({"user_dir": str(elsewhere)}), encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(9 * 10**18, 9 * 10**18))
env_user = WORK / "env-user"
os.environ["AARS_USER_DIR"] = str(env_user)
check("AARS_USER_DIR wins over the settings file", paths.user_dir() == env_user and paths.config_path() == user / CONFIG_NAME)
os.environ.pop("AARS_USER_DIR")
(user / CONFIG_NAME).write_text("{not json", encoding="utf-8")
os.utime(user / CONFIG_NAME, ns=(11 * 10**18, 11 * 10**18))
check("an unreadable settings file leaves the user folder at the settings folder (the file itself is reported where the settings are needed)", paths.user_dir() == user)
check("nothing was made on disk by asking for the user folder", not (elsewhere / "outputs").exists() and not (env_user).exists())

# ---------------------------------------------------------------- a fresh process: a missing data folder does not stop the import, the first connection reports it
env = {k: v for k, v in os.environ.items() if not k.startswith("AARS_")}
env.update({"AARS_CONFIG_DIR": str(user), "PYTHONIOENCODING": "utf-8"})
(user / CONFIG_NAME).write_text(json.dumps({"data_dir": str(WORK / "not-mounted")}), encoding="utf-8")
code = "import core.db as d\nprint('imported')\ntry:\n    d.engine.connect()\nexcept Exception as e:\n    print(type(e).__name__, e)"
run = subprocess.run([sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True)
check("a missing data folder: importing the database module works (so the app can start and ask), the first connection reports the folder and makes no database",
      run.returncode == 0 and "imported" in run.stdout and "ConfigError" in run.stdout and "does not exist" in run.stdout and not (WORK / "not-mounted").exists(), run.stdout + run.stderr[-300:])
(user / CONFIG_NAME).write_text(json.dumps({"data_dir": str(shared)}), encoding="utf-8")
run = subprocess.run([sys.executable, "-c", "import core.db as d; print(d.engine.url.database)"], cwd=ROOT, env=env, capture_output=True, text=True)
check("... with the folder there, the database is in it", run.returncode == 0 and Path(run.stdout.strip()) == shared / "klang_aaRS_screen.db", run.stdout + run.stderr[-300:])

finish()
