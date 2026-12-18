"""What the installed app (packaging/, the Windows installer) relies on: the paths of a frozen app, the commands the app starts itself, the launcher (serve, upgrade-db,
run-script), the schema check against the migrations, the tasks and projections that need optional packages, and that nothing the installer leaves out is imported at module level.
AARS_DB_PATH = scratch copy of the test fixture. Usage: test_packaging.py <work dir>"""
import ast
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from _helpers import ROOT, check, finish  # noqa: E402 (also puts the project root on sys.path)

DB = Path(os.environ["AARS_DB_PATH"]).resolve()
assert DB != (ROOT / "data" / "klang_aaRS_screen.db").resolve()
WORK = Path(sys.argv[1]).resolve()
shutil.rmtree(WORK, ignore_errors=True)
WORK.mkdir(parents=True)

from core import migrations  # noqa: E402
from core.admin.tasks import TASKS, AdminTask  # noqa: E402
from core.version import APP_NAME, __version__  # noqa: E402

# ---------------------------------------------------------------- the version and the packaging files
pyproject = (ROOT / "pyproject.toml").read_text(encoding="utf-8")
check("the version of the app is the one in pyproject.toml", re.search(r'^version = "([^"]+)"', pyproject, re.M).group(1) == __version__, __version__)
for name in ("klang_aars_screen.spec", "installer.iss", "build.ps1", "README.md"):
    check(f"packaging/{name} exists", (ROOT / "packaging" / name).is_file())
spec = (ROOT / "packaging" / "klang_aars_screen.spec").read_text(encoding="utf-8")
ico = (ROOT / "packaging" / "icon.ico").read_bytes()
check("the icon: an ico with the sizes Windows uses, a png and the favicon of the frontend (served from its build)", ico[:4] == b"\x00\x00\x01\x00" and int.from_bytes(ico[4:6], "little") >= 7 and (ROOT / "packaging" / "icon.png").is_file()
      and (ROOT / "frontend" / "public" / "favicon.png").is_file() and 'href="/favicon.png"' in (ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
      and "icon=ICON" in spec and "SetupIconFile=icon.ico" in (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8"))
for resource in ("frontend/dist", "migrations", "cluster", "scripts", "alembic.ini"):
    check(f"the frozen app carries {resource}", resource in spec)
check("the app is named KLang aaRS Screen in its window, installer and shortcuts, and the spec makes a window exe and a console exe", APP_NAME == "KLang aaRS Screen" and 'name="KLang aaRS Screen"' in spec and "console=False" in spec and "console=True" in spec
      and '#define AppName "KLang aaRS Screen"' in (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8") and "WebView2" in (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8"))
check("the installer installs for the current user, leaves the settings and data alone and takes its version from the build", "PrivilegesRequired=lowest" in (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
      and "AppVersion" in (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8") and "UninstallDelete" not in (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8"))

# nothing that the spec leaves out may be imported when a module is loaded (inside a function is fine: the task that needs it is marked unavailable)
excluded = set(re.search(r"excludes = \[(.*?)\]", spec, re.S).group(1).replace('"', "").replace("\n", "").replace(" ", "").split(",")) - {""}
offenders = []
for folder in ("core", "app"):
    for path in (ROOT / folder).rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in tree.body:  # module level only
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else ([node.module or ""] if isinstance(node, ast.ImportFrom) and node.level == 0 else [])
            for name in names:
                if name.split(".")[0] in excluded:
                    offenders.append((str(path.relative_to(ROOT)), name))
check("no module of core/ or app/ imports a package the installer leaves out when it is loaded", not offenders, offenders)
check("the launcher imports nothing of them either", not any(n.split(".")[0] in excluded for node in ast.parse((ROOT / "klang_aars_screen.py").read_text(encoding="utf-8")).body
                                                         for n in ([a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else [])))

# ---------------------------------------------------------------- a frozen app: where things are
env = {k: v for k, v in os.environ.items() if not k.startswith("AARS_")}
cfg = WORK / "cfg"
resources = WORK / "resources"
resources.mkdir()
code = ("import sys; sys.frozen = True; sys._MEIPASS = sys.argv[1]\n"
        "from core import paths, commands\nfrom pathlib import Path\n"
        "print(paths.FROZEN, paths.PROJECT_ROOT, paths.default_data_dir(), paths.work_dir(), paths.FRONTEND_DIST)\n"
        "print(commands.script_command('scripts/x.py'))\nprint(commands.worker_command(Path('job')))\n")
run = subprocess.run([sys.executable, "-c", code, str(resources)], cwd=ROOT, env={**env, "AARS_CONFIG_DIR": str(cfg), "PYTHONPATH": str(ROOT)}, capture_output=True, text=True)
lines = run.stdout.strip().splitlines()
check("a frozen app: the project's files are where PyInstaller unpacks them, the default data folder and the working folder are the user's, not the install folder",
      run.returncode == 0 and lines[0] == f"True {resources} {cfg / 'data'} {cfg} {resources / 'frontend' / 'dist'}", run.stdout + run.stderr[-300:])
check("... and its own programs are the console exe of the launcher (run-script / admin-worker), beside the window exe", lines[1] == str([str(Path(sys.executable).with_name("klang-aars-screen.exe")), "run-script", "scripts/x.py"]) and lines[2] == str([str(Path(sys.executable).with_name("klang-aars-screen.exe")), "admin-worker", "job"]), lines[1:])
from core import commands, paths  # noqa: E402

check("from a checkout the default data folder is data/ of the project, the working folder is the project, the commands are Python's",
      not paths.FROZEN and paths.default_data_dir() == ROOT / "data" and paths.work_dir() == ROOT and commands.script_command("scripts/x.py") == [sys.executable, str(ROOT / "scripts" / "x.py")]
      and commands.worker_command(Path("j")) == [sys.executable, "-m", "core.admin.worker", "j"])

# ---------------------------------------------------------------- tasks and projections that need optional packages
fake = AdminTask(id="x", title="x", description="", script="scripts/generate_structure_images.py", requires=("definitely_not_installed_package", "json"))
check("a task whose optional package is missing is unavailable, and says which", not fake.available and fake.missing_packages == ["definitely_not_installed_package"]
      and "definitely_not_installed_package" in fake.unavailable_reason and "json" not in fake.unavailable_reason)
check("a task without requirements is available when its script is there", AdminTask(id="y", title="y", description="", script="scripts/generate_structure_images.py").available
      and AdminTask(id="z", title="z", description="", script="scripts/nope.py").unavailable_reason == "the script is not available yet")
needing = {t.id: t.requires for t in TASKS if t.requires}
check("the tasks that need the optional packages are marked (the MSA cache, the structure metrics, the ESMC embeddings)", set(needing) == {"msa-cache", "boltz-metrics", "esmc-embeddings"}, needing)
check("in the developer install every task is available", all(t.available for t in TASKS), [(t.id, t.unavailable_reason) for t in TASKS if not t.available])

import importlib.util  # noqa: E402

from core import atlas  # noqa: E402

check("the atlas offers UMAP when its package is there", ("umap" in atlas.available_methods()) == (importlib.util.find_spec("umap") is not None) and {"pca", "tsne"} <= set(atlas.available_methods()))
real_find_spec = importlib.util.find_spec
importlib.util.find_spec = lambda name, *a, **k: None if name == "umap" else real_find_spec(name, *a, **k)
try:
    check("... and leaves it out when it is not", set(atlas.available_methods()) == {"pca", "tsne"})
    try:
        atlas.project(None, "umap")
        check("... a projection that is not available is refused", False)
    except ValueError as exc:
        check("... a projection that is not available is refused", "umap" in str(exc))
finally:
    importlib.util.find_spec = real_find_spec

# ---------------------------------------------------------------- the schema against the migrations
from alembic import command  # noqa: E402

os.environ["AARS_USER_DIR"] = str(WORK / "user")
os.environ["AARS_CONFIG_DIR"] = str(WORK / "cfg-test")
status = migrations.schema_status()
check("a database at the newest revision is up to date", status is not None and status.up_to_date and status.current == migrations.head_revision() and not status.behind and not status.ahead and not status.too_old, status)
os.environ["AARS_DB_PATH"] = str(WORK / "none.db")
check("a missing database file is no status (nothing to say yet)", migrations.schema_status() is None)
os.environ["AARS_DB_PATH"] = str(DB)

# the migrations are one baseline: the earlier ones were squashed into it
versions = sorted((ROOT / "migrations" / "versions").glob("*.py"))
check("the migrations are the one baseline revision, d4a1e7b3c952, and the squashed ones are known as legacy", [v.name for v in versions] == ["d4a1e7b3c952_baseline.py"]
      and migrations.head_revision() == migrations.SQUASHED_AT == "d4a1e7b3c952" and len(migrations.LEGACY_REVISIONS) == 31 and migrations.SQUASHED_AT not in migrations.LEGACY_REVISIONS)

fresh = WORK / "fresh.db"
os.environ["AARS_DB_PATH"] = str(fresh)
command.upgrade(migrations.alembic_config(), "head")
command.check(migrations.alembic_config())  # the models and the schema the baseline builds agree
with sqlite3.connect(fresh) as c_fresh, sqlite3.connect(DB) as c_test:
    names = lambda c: {r[0] for r in c.execute("select name from sqlite_master where name not like 'sqlite_%' and name != 'alembic_version'")}
    check("an empty database upgraded to the baseline gets every table and index of the real one, and no data", names(c_fresh) == names(c_test) and len(names(c_fresh)) == 78
          and c_fresh.execute("select count(*) from synthetase").fetchone()[0] == 0 and c_fresh.execute("select version_num from alembic_version").fetchone()[0] == migrations.SQUASHED_AT)
command.downgrade(migrations.alembic_config(), "base")
with sqlite3.connect(fresh) as c_fresh:
    check("... and the baseline goes back to nothing", c_fresh.execute("select count(*) from sqlite_master where name not like 'sqlite_%' and name != 'alembic_version'").fetchone()[0] == 0)
os.environ["AARS_DB_PATH"] = str(DB)

# a version of the app with one more revision than this one (a copy of the migrations with a revision added; AARS_MIGRATIONS_DIR)
future = WORK / "migrations-future"
shutil.copytree(ROOT / "migrations", future, ignore=shutil.ignore_patterns("__pycache__"))
(future / "versions" / "e0e0e0e0e0e0_future.py").write_text(
    'revision = "e0e0e0e0e0e0"\ndown_revision = "d4a1e7b3c952"\nbranch_labels = None\ndepends_on = None\nfrom alembic import op\n\n\ndef upgrade():\n    op.execute("create table future_table (id integer primary key)")\n\n\n'
    'def downgrade():\n    op.execute("drop table future_table")\n', encoding="utf-8")
at_baseline = WORK / "at-baseline.db"
shutil.copy(DB, at_baseline)
os.environ["AARS_MIGRATIONS_DIR"] = str(future)
status = migrations.schema_status()
check("when the app has a newer revision the database is behind", status.behind and not status.up_to_date and not status.ahead and status.known and status.head == "e0e0e0e0e0e0" and status.current == migrations.SQUASHED_AT, status)
backup = migrations.upgrade_database()
check("upgrading makes a backup first (a readable copy at the old revision) and reaches the newest revision", migrations.schema_status().up_to_date and backup is not None and backup.is_file()
      and backup.parent == paths.backups_dir() and migrations.database_revision(backup) == migrations.SQUASHED_AT, backup)
del os.environ["AARS_MIGRATIONS_DIR"]
status = migrations.schema_status()
check("a database a newer version of the app upgraded is 'ahead' (this one does not touch it)", status.ahead and not status.behind and not status.known and not status.too_old, status)
shutil.copy(at_baseline, DB)
con = sqlite3.connect(DB)
con.execute("update alembic_version set version_num = ?", (sorted(migrations.LEGACY_REVISIONS)[0],))
con.commit()
con.close()
status = migrations.schema_status()
check("a database from before the squash is 'too old': not ahead, not behind, this version does not touch it", status.too_old and not status.ahead and not status.behind and not status.up_to_date, status)
shutil.copy(at_baseline, DB)

# ---------------------------------------------------------------- the launcher's pieces
import io  # noqa: E402
import socket  # noqa: E402

import klang_aars_screen  # noqa: E402

real_stdin = sys.stdin
sys.stdin = io.StringIO("")
check("a question with nobody to ask (input closed) is None, not an error", klang_aars_screen._Talk(False).ask("Upgrade?") is None)
sys.stdin = io.StringIO("y\n")
check("... and 'y' is a yes", klang_aars_screen._Talk(False).ask("Upgrade?") is True)
sys.stdin = io.StringIO("no\n")
check("... anything else a no", klang_aars_screen._Talk(False).ask("Upgrade?") is False)
sys.stdin = real_stdin
holder = socket.socket()
holder.bind(("127.0.0.1", 8841))
holder.listen(1)
check("the console check answers yes or no (the window exe has no console, so it logs to a file and asks in message boxes)", isinstance(klang_aars_screen._has_console(), bool))
check("a port that is taken is skipped, a free one is taken as it is", klang_aars_screen._free_port("127.0.0.1", 8841) == 8842 and klang_aars_screen._free_port("127.0.0.1", 8843) == 8843)
holder.close()
check("the window is the default command; `serve` is the browser", "app" in subprocess.run([sys.executable, str(ROOT / "klang_aars_screen.py"), "--help"], capture_output=True, text=True, env={**env, "PYTHONIOENCODING": "utf-8"}).stdout
      and subprocess.run([sys.executable, str(ROOT / "klang_aars_screen.py"), "app", "--help"], capture_output=True, text=True, env=env).returncode == 0)

# ---------------------------------------------------------------- macOS and Linux: the commands, the dialogs and the packaging files
exe_dir = Path("/opt/app")
check("Windows: the console exe next to the window exe", commands.console_program(str(exe_dir / "KLang aaRS Screen.exe"), "win32") == str(exe_dir / "klang-aars-screen.exe"))
check("macOS: the console program next to the app's own inside the bundle, else the program itself", commands.console_program(str(exe_dir / "KLang aaRS Screen"), "darwin", exists=lambda p: True) == str(exe_dir / "klang-aars-screen")
      and commands.console_program(str(exe_dir / "KLang aaRS Screen"), "darwin", exists=lambda p: False) == str(exe_dir / "KLang aaRS Screen"))
check("Linux: the one program is its own console program", commands.console_program(str(exe_dir / "klang-aars-screen"), "linux", exists=lambda p: False) == str(exe_dir / "klang-aars-screen"))
check("an AppleScript string escapes quotes and backslashes and writes line breaks as return", klang_aars_screen._applescript_string('say "hi"\nback\\slash') == '"say \\"hi\\"" & return & "back\\\\slash"', klang_aars_screen._applescript_string('say "hi"\nback\\slash'))
mac_question = klang_aars_screen._dialog_command("darwin", "T", "Upgrade?", True)
mac_error = klang_aars_screen._dialog_command("darwin", "T", "Broken", False)
check("macOS dialogs go through osascript: a yes / no question defaulting to No, an OK box for an error", mac_question[:2] == ["osascript", "-e"] and 'buttons {"No", "Yes"} default button "No"' in mac_question[2]
      and 'buttons {"OK"}' in mac_error[2])
check("Linux dialogs: zenity first, else kdialog, else none (the app then says what to run instead of asking)", klang_aars_screen._dialog_command("linux", "T", "x", True, available=lambda n: n == "zenity")[0] == "zenity"
      and "--question" in klang_aars_screen._dialog_command("linux", "T", "x", True, available=lambda n: n == "zenity") and "--error" in klang_aars_screen._dialog_command("linux", "T", "x", False, available=lambda n: n == "zenity")
      and klang_aars_screen._dialog_command("linux", "T", "x", True, available=lambda n: n == "kdialog")[0] == "kdialog" and klang_aars_screen._dialog_command("linux", "T", "x", True, available=lambda n: False) is None)
check("zenity text is not read as markup", "--no-markup" in klang_aars_screen._dialog_command("linux", "T", "<b>x</b>", False, available=lambda n: n == "zenity"))
for name in ("build-macos.sh", "build-linux.sh", "entitlements.plist", "icon.icns", "linux/install.sh", "linux/klang-aars-screen.desktop"):
    check(f"packaging/{name} exists", (ROOT / "packaging" / name).is_file())
check("the macOS icon is an icns file", (ROOT / "packaging" / "icon.icns").read_bytes()[:4] == b"icns")
import xml.etree.ElementTree as ET  # noqa: E402

entitlements = ET.parse(ROOT / "packaging" / "entitlements.plist").getroot()
check("the entitlements file is valid and lets the frozen Python run under the hardened runtime", entitlements.tag == "plist" and "com.apple.security.cs.allow-unsigned-executable-memory" in ET.tostring(entitlements, encoding="unicode")
      and "com.apple.security.cs.disable-library-validation" in ET.tostring(entitlements, encoding="unicode"))
check("the spec builds a .app bundle on macOS (local networking allowed for the web view, optional signing), one program on Linux", "BUNDLE(" in spec and "NSAllowsLocalNetworking" in spec and "CODESIGN_IDENTITY" in spec and "icon.icns" in spec
      and 'sys.platform == "darwin"' in spec and 'name="klang-aars-screen", console=True, **FLAGS' in spec)
check("pywebview is a dependency on Windows and macOS only (Linux uses the browser)", "pywebview>=5.3; sys_platform == 'win32' or sys_platform == 'darwin'" in pyproject)
desktop = (ROOT / "packaging" / "linux" / "klang-aars-screen.desktop").read_text(encoding="utf-8")
check("the Linux menu entry runs in a terminal (its log; closing it stops the app) and has its placeholders", "Terminal=true" in desktop and "@EXEC@" in desktop and "@ICON@" in desktop and "Name=KLang aaRS Screen" in desktop)
bash = shutil.which("bash")
if bash:
    for script in ("build-macos.sh", "build-linux.sh", "linux/install.sh"):
        done = subprocess.run([bash, "-n", str(ROOT / "packaging" / script)], capture_output=True, text=True)
        check(f"packaging/{script} is valid shell", done.returncode == 0, done.stderr[-200:])

# ---------------------------------------------------------------- the launcher as a program
launcher = [sys.executable, str(ROOT / "klang_aars_screen.py")]
run_env = {**env, "AARS_DB_PATH": str(DB), "AARS_USER_DIR": str(WORK / "user"), "AARS_CONFIG_DIR": str(WORK / "cfg-test"), "PYTHONIOENCODING": "utf-8"}
(WORK / "cfg-test").mkdir(exist_ok=True)
(WORK / "cfg-test" / "config.json").write_text(json.dumps({"name": "T", "initials": "T", "data_dir": str(DB.parent)}), encoding="utf-8")


def launch(*args, stdin=subprocess.DEVNULL, timeout=120):
    return subprocess.run([*launcher, *args], cwd=WORK, env=run_env, stdin=stdin, capture_output=True, text=True, timeout=timeout)


r = launch("--version")
check("--version", r.returncode == 0 and r.stdout.strip() == f"{APP_NAME} {__version__}", r.stdout + r.stderr[-200:])
r = launch("run-script", "scripts/generate_ncaa_amp_smiles.py", "--dry-run")
check("run-script runs a script of the project with its arguments, from any folder", r.returncode == 0 and "Traceback" not in r.stderr, r.stdout[-200:] + r.stderr[-300:])
check("... and refuses anything that is not one of them", launch("run-script", "scripts/nope.py").returncode == 2 and launch("run-script", "../core/paths.py").returncode == 2
      and launch("run-script", "core/paths.py").returncode == 2 and launch("run-script").returncode == 2)
check("admin-worker without a job folder says how to use it", launch("admin-worker").returncode == 2)
r = launch("upgrade-db")
check("upgrade-db on a database at the newest schema changes nothing", r.returncode == 0 and "newest schema" in r.stdout, r.stdout + r.stderr[-200:])
run_env_future = {**run_env, "AARS_MIGRATIONS_DIR": str(future)}
r = subprocess.run([*launcher, "serve", "--no-browser", "--port", "8791"], cwd=WORK, env=run_env_future, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
check("serve refuses a database that is behind when it cannot ask (no terminal), and says what to run", r.returncode == 2 and "older schema" in r.stdout and "upgrade-db" in r.stdout, r.stdout + r.stderr[-200:])
r = subprocess.run([*launcher, "upgrade-db", "--yes"], cwd=WORK, env=run_env_future, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=120)
check("upgrade-db --yes backs up and upgrades", r.returncode == 0 and "Upgraded to e0e0e0e0e0e0" in r.stdout and len(list(paths.backups_dir().glob("*-before-upgrade-*.db"))) >= 2, r.stdout + r.stderr[-300:])
r = launch("serve", "--no-browser", "--port", "8791")
check("the app that does not know that revision refuses the database, and says a newer version upgraded it", r.returncode == 2 and "newer version" in r.stdout, r.stdout + r.stderr[-200:])
check("... upgrade-db changes nothing there either", launch("upgrade-db").returncode == 1)
shutil.copy(at_baseline, DB)
con = sqlite3.connect(DB)
con.execute("update alembic_version set version_num = ?", (sorted(migrations.LEGACY_REVISIONS)[0],))
con.commit()
con.close()
r = launch("serve", "--no-browser", "--port", "8791")
check("a database from before the squash: serve says which version of the app has to upgrade it first", r.returncode == 2 and "squashed" in r.stdout and migrations.SQUASHED_AT in r.stdout, r.stdout + r.stderr[-200:])
r = launch("upgrade-db", "--yes")
check("... and upgrade-db does not touch it", r.returncode == 1 and "squashed" in r.stdout and migrations.database_revision(DB) == sorted(migrations.LEGACY_REVISIONS)[0], r.stdout)
shutil.copy(at_baseline, DB)

# serve: the app answers, a second start finds the first, the port that is taken is skipped
port = 8791
server = subprocess.Popen([*launcher, "serve", "--no-browser", "--port", str(port)], cwd=WORK, env=run_env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    health = None
    for _ in range(150):
        try:
            health = json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=1))
            break
        except OSError:
            time.sleep(0.4)
    check("serve starts the app: /api/health names it and its version", health == {"status": "ok", "app": "klang-aars-screen", "version": __version__}, health)
    page = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=5).read().decode("utf-8", "replace")
    check("... and the frontend is served", "<div id=\"root\"" in page or "<script" in page)
    again = launch("serve", "--no-browser", "--port", str(port))
    check("a second start finds the running app instead of starting another", again.returncode == 0 and "already running" in again.stdout, again.stdout)
finally:
    server.terminate()
    try:
        server.wait(timeout=20)
    except subprocess.TimeoutExpired:
        server.kill()
import socket  # noqa: E402

blocker = socket.socket()
blocker.bind(("127.0.0.1", 8801))
blocker.listen(1)
other = subprocess.Popen([*launcher, "serve", "--no-browser", "--port", "8801"], cwd=WORK, env=run_env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    found = None
    for _ in range(150):
        try:
            found = json.load(urllib.request.urlopen("http://127.0.0.1:8802/api/health", timeout=1))
            break
        except OSError:
            time.sleep(0.4)
    check("a port that something else uses is skipped: the app takes the next one", found is not None and found["app"] == "klang-aars-screen", found)
finally:
    other.terminate()
    try:
        other.wait(timeout=20)
    except subprocess.TimeoutExpired:
        other.kill()
    blocker.close()

finish()
