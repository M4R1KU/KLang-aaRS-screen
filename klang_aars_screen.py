"""The program of the installed app. From a checkout: ``uv run python klang_aars_screen.py``.

    klang-aars-screen [app] [--port 8000]                                        the app in its own window (the default; Edge WebView2 on Windows, else the browser)
    klang-aars-screen serve [--host 127.0.0.1] [--port 8000] [--no-browser]      only the server: opens the default browser (the log is this window)
    klang-aars-screen upgrade-db [--yes]                                         bring the database to the schema this version needs, after a backup
    klang-aars-screen run-script scripts/<name>.py [arguments]                   run one of the project's scripts (what the admin page does)
    klang-aars-screen admin-worker <job folder>                                  run one admin job (started by the app itself)
    klang-aars-screen --version

The installed app ships two exes made from this file: ``KLang aaRS Screen.exe`` (no console window: the app's window; its log is a file in the user folder) and ``klang-aars-screen.exe``
(the same with a console, for the commands above). The installed app has no Python of its own to start, so the programs the app starts itself (the scripts of the admin page and their worker) are this program again
with ``run-script`` / ``admin-worker`` (``core/commands.py``).
"""

from __future__ import annotations

import argparse
import multiprocessing
import os
import runpy
import shutil
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

DEFAULT_PORT = 8000
PORT_TRIES = 20  # if the port is taken by something else, the next ones are tried


# -- the server --------------------------------------------------------------------------------------------------------


def _health(port: int, timeout: float = 1.0) -> dict | None:
    """What a running app on this port says about itself (None: nothing, or something that is not this app)."""
    import json

    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/health", timeout=timeout) as response:
            body = json.load(response)
    except (OSError, ValueError, urllib.error.URLError):
        return None
    return body if isinstance(body, dict) and body.get("app") == "klang-aars-screen" else None


def _port_free(host: str, port: int) -> bool:
    import socket

    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        try:
            sock.bind((host, port))
        except OSError:
            return False
    return True


def _open_browser_when_ready(url: str, port: int) -> None:
    for _ in range(100):  # up to ~20 s: the first start unpacks and imports a lot
        if _health(port, 0.5):
            webbrowser.open(url)
            return
        time.sleep(0.2)


def _has_console() -> bool:
    """Whether this process is run from a console / terminal. Windows: the console exe or Python started in a terminal (the window exe has none: its sys.stderr may still be set, so that says
    nothing). macOS and Linux: standard error is a terminal (an app opened from the Finder or the desktop menu has none)."""
    if os.name != "nt":
        return sys.stderr is not None and sys.stderr.isatty()
    import ctypes

    return bool(ctypes.windll.kernel32.GetConsoleWindow())


def _applescript_string(text: str) -> str:
    """`text` as an AppleScript string literal (quotes and backslashes escaped, a line break as ``return``)."""
    return " & return & ".join('"' + line.replace("\\", "\\\\").replace('"', '\\"') + '"' for line in text.split("\n"))


def _dialog_command(platform: str, title: str, text: str, question: bool, available=shutil.which) -> list[str] | None:
    """The command that shows a dialog on macOS (osascript) or Linux (zenity, else kdialog); None when this system has no way to (Windows uses its own call)."""
    if platform == "darwin":
        buttons = '{"No", "Yes"} default button "No" with icon caution' if question else '{"OK"} default button "OK" with icon stop'
        return ["osascript", "-e", f"display dialog {_applescript_string(text)} with title {_applescript_string(title)} buttons {buttons}"]
    if available("zenity"):
        return ["zenity", "--question" if question else "--error", "--no-markup", "--title", title, "--text", text, *(["--ok-label=Yes", "--cancel-label=No"] if question else [])]
    if available("kdialog"):
        return ["kdialog", "--title", title, "--yesno" if question else "--error", text]
    return None


def _dialog(title: str, text: str, *, question: bool = False) -> bool | None:
    """A message box (the app has no console in its window mode). True for OK / Yes, False for No or a closed box, None when this system cannot show one."""
    if sys.platform == "win32":
        import ctypes

        flags = 0x4 | 0x20 if question else 0x10  # MB_YESNO | MB_ICONQUESTION, or MB_OK | MB_ICONERROR
        return ctypes.windll.user32.MessageBoxW(0, text, title, flags) in (1, 6)  # IDOK, IDYES
    command = _dialog_command(sys.platform, title, text, question)
    if command is None:
        return None
    try:
        done = subprocess.run(command, capture_output=True, text=True, timeout=600)
    except (OSError, subprocess.SubprocessError):
        return None
    if not question:
        return True
    return done.returncode == 0 and (sys.platform != "darwin" or "button returned:Yes" in done.stdout)


class _Talk:
    """Says things to the user and asks questions: in the console, or (the window mode) in message boxes."""

    def __init__(self, gui: bool):
        self.gui = gui

    def say(self, text: str, *, error: bool = False) -> None:
        print(text, flush=True)
        if self.gui and error:
            from core.version import APP_NAME

            _dialog(APP_NAME, text)

    def ask(self, question: str) -> bool | None:
        """Yes or no; None when there is nobody to ask (no input: started without a terminal, or its input is closed)."""
        if self.gui:
            from core.version import APP_NAME

            return _dialog(APP_NAME, question, question=True)
        try:
            return input(question + " [y/N] ").strip().lower() in ("y", "yes")
        except (EOFError, OSError, RuntimeError):
            return None


def _check_schema(talk: _Talk, *, assume_yes: bool = False) -> bool:
    """Whether the app may start: the database has to be at the schema of this version. A database that is behind is upgraded after asking (and a backup); one that a newer
    version already upgraded is not touched. Nothing is checked while there is no usable data folder yet: the app then shows its setup page."""
    from core import migrations
    from core.user_config import ConfigError

    try:
        status = migrations.schema_status()
    except ConfigError:
        return True
    except Exception as exc:  # noqa: BLE001 (an unreadable file is the database's problem, said where it is used)
        print(f"Could not read the schema of the database: {exc}", flush=True)
        return True
    if status is None or status.up_to_date:
        return True
    if status.current is None:
        print(f"Note: {status.path} has no schema version (it was not made by this app's migrations); starting anyway.", flush=True)
        return True
    if status.too_old:
        talk.say(f"The database {status.path} is at schema {status.current}, from before the migrations were squashed into {status.head}.\n"
                 f"This version cannot upgrade it: bring it to {migrations.SQUASHED_AT} first with the version of the app from before the squash (see the Git history of migrations/versions/), "
                 "then start this one.", error=True)
        return False
    if status.ahead:
        talk.say(f"The database {status.path} was upgraded by a newer version of this app (schema {status.current}, this version knows {status.head}).\n"
                 "Install the newer version of the app; running this one on it could damage the data.", error=True)
        return False
    message = (f"The database {status.path} has an older schema ({status.current}) than this version of the app needs ({status.head}).\n"
               "Upgrading changes the database for everybody who uses it (it may be on a shared drive): they all need this version, or a newer one, afterwards.")
    if not assume_yes:
        answer = talk.ask(message + "\n\nBack up the database and upgrade it now?" if talk.gui else message + "\nBack up the database and upgrade it now?")
        if answer is None:
            print("\nRun `klang-aars-screen upgrade-db` to back it up and upgrade it.", flush=True)
        if not answer:
            return False
    backup = migrations.upgrade_database(backup=True)
    print(f"Upgraded to {migrations.head_revision()}" + (f"; the copy before the upgrade is {backup}" if backup else "") + ".", flush=True)
    return True


def _free_port(host: str, first: int) -> int | None:
    for candidate in range(first, first + PORT_TRIES):
        if _port_free(host, candidate):
            return candidate
    return None


def _log_to_file() -> None:
    """The window mode has no console: the log goes to a file in the user folder (and uvicorn's own log setup, which needs a console, is not used)."""
    import logging
    from logging.handlers import RotatingFileHandler

    from core.paths import user_dir

    folder = user_dir() / "logs"
    folder.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(folder / "klang-aars-screen.log", maxBytes=1_000_000, backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    logging.basicConfig(level=logging.INFO, handlers=[handler], force=True)


def app_window(args: argparse.Namespace) -> int:
    """The app in a window of its own: the server in a thread of this process and Edge WebView2 (through pywebview) showing it. Without a window system the browser is used."""
    try:
        import webview
    except ImportError:
        print("No window available here (pywebview is not installed): opening the app in the browser instead.", flush=True)
        args.host, args.no_browser = "127.0.0.1", False
        return serve(args)
    gui = not _has_console()  # the exe without a console window: the log is a file and the questions are message boxes
    if gui:
        _log_to_file()
    talk = _Talk(gui)
    port = _free_port("127.0.0.1", args.port)
    if port is None:
        talk.say(f"No free port from {args.port} to {args.port + PORT_TRIES - 1}.", error=True)
        return 1
    if not _check_schema(talk):
        return 2
    import uvicorn

    from app.main import app
    from core.paths import user_dir
    from core.version import APP_NAME, __version__

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="info", log_config=None if gui else uvicorn.config.LOGGING_CONFIG))
    thread = threading.Thread(target=server.run, name="server", daemon=True)
    thread.start()
    for _ in range(300):  # the first start unpacks and imports a lot
        if _health(port, 0.5) or not thread.is_alive():
            break
        time.sleep(0.2)
    if not _health(port, 1):
        talk.say("The app's server did not start" + (" (see the log in the logs folder of your user folder)." if gui else "."), error=True)
        return 1
    url = f"http://localhost:{port}/"
    webview.settings["ALLOW_DOWNLOADS"] = True  # the PDF reports and CSV files
    webview.create_window(f"{APP_NAME} {__version__}", url, width=1500, height=950, min_size=(900, 600))
    try:
        webview.start(storage_path=str(user_dir() / "webview"), private_mode=False)  # returns when the window is closed
    except Exception as exc:  # noqa: BLE001 (the WebView2 runtime is missing or cannot start: say so instead of a silent exit)
        server.should_exit = True
        talk.say(f"The window could not be opened: {exc}\n\nThe app needs the Microsoft Edge WebView2 runtime (https://go.microsoft.com/fwlink/p/?LinkId=2124703), "
                 "or start it as `klang-aars-screen serve` to use your browser instead.", error=True)
        return 1
    server.should_exit = True
    thread.join(timeout=10)
    return 0


def serve(args: argparse.Namespace) -> int:
    running = _health(args.port)
    url = f"http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{args.port}/"
    if running:
        print(f"KLang aaRS Screen is already running at {url}", flush=True)
        if not args.no_browser:
            webbrowser.open(url)
        return 0
    port = _free_port(args.host, args.port)
    if port is None:
        print(f"No free port from {args.port} to {args.port + PORT_TRIES - 1}; give another with --port.")
        return 1
    if not _check_schema(_Talk(False)):
        return 2
    import uvicorn

    from app.main import app
    from core.version import APP_NAME, __version__

    url = f"http://{'localhost' if args.host in ('127.0.0.1', '0.0.0.0') else args.host}:{port}/"
    print(f"{APP_NAME} {__version__} at {url}  (close this window or press Ctrl+C to stop)", flush=True)
    if not args.no_browser:
        threading.Thread(target=_open_browser_when_ready, args=(url, port), daemon=True).start()
    uvicorn.run(app, host=args.host, port=port, log_level="info")
    return 0


# -- the other commands ------------------------------------------------------------------------------------------------


def upgrade_db(args: argparse.Namespace) -> int:
    from core import migrations
    from core.user_config import ConfigError

    try:
        status = migrations.schema_status()
    except ConfigError as exc:
        print(exc)
        return 1
    if status is None:
        print("There is no database yet: choose the data folder in the app first.")
        return 1
    if status.up_to_date:
        print(f"{status.path} is at the newest schema ({status.head}).")
        return 0
    if status.too_old:
        print(f"{status.path} is at schema {status.current}, from before the migrations were squashed into {status.head}: this version cannot upgrade it.\n"
              f"Bring it to {migrations.SQUASHED_AT} first with the version of the app from before the squash (Git history of migrations/versions/); nothing was changed.")
        return 1
    if status.ahead:
        print(f"{status.path} was upgraded by a newer version of this app; nothing was changed.")
        return 1
    if not args.yes and not _Talk(False).ask(f"Back up {status.path} and upgrade it from {status.current} to {status.head}?"):
        return 1
    backup = migrations.upgrade_database(backup=True)
    print(f"Upgraded to {migrations.head_revision()}; the copy before the upgrade is {backup}.")
    return 0


def run_script(argv: list[str]) -> int:
    """Run a script of the project's ``scripts/`` folder as if ``python <script> <arguments>`` had been started."""
    from core.paths import PROJECT_ROOT

    if not argv:
        print("usage: klang-aars-screen run-script scripts/<name>.py [arguments]")
        return 2
    folder = (PROJECT_ROOT / "scripts").resolve()
    script = (PROJECT_ROOT / argv[0]).resolve()
    if script.parent != folder or script.suffix != ".py" or not script.is_file():
        print(f"{argv[0]} is not a script of this app.")
        return 2
    sys.argv = [str(script), *argv[1:]]
    sys.path.insert(0, str(folder))  # the scripts import their neighbour _bootstrap
    runpy.run_path(str(script), run_name="__main__")
    return 0


def admin_worker(argv: list[str]) -> int:
    if len(argv) != 1:
        print("usage: klang-aars-screen admin-worker <job folder>")
        return 2
    from core.admin.worker import run_job

    return run_job(Path(argv[0]))


# -- the command line --------------------------------------------------------------------------------------------------


def main(argv: list[str] | None = None) -> int:
    multiprocessing.freeze_support()  # worker processes of the installed app (the metric calculation) start this program again
    argv = list(sys.argv[1:] if argv is None else argv)
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # a cp1252 console must not choke on names with other characters
    if argv and argv[0] == "run-script":
        return run_script(argv[1:])
    if argv and argv[0] == "admin-worker":
        return admin_worker(argv[1:])

    from core.version import APP_NAME, __version__

    parser = argparse.ArgumentParser(prog="klang-aars-screen", description=f"{APP_NAME}: screening of aminoacyl-tRNA synthetases against substrates")
    parser.add_argument("--version", action="version", version=f"{APP_NAME} {__version__}")
    commands = parser.add_subparsers(dest="command")
    app_parser = commands.add_parser("app", help="the app in its own window (the default)")
    app_parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve_parser = commands.add_parser("serve", help="start the app (the default)")
    serve_parser.add_argument("--host", default="127.0.0.1", help="the address to listen on (default: this computer only)")
    serve_parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    serve_parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    upgrade_parser = commands.add_parser("upgrade-db", help="bring the database to the schema this version needs, after a backup")
    upgrade_parser.add_argument("--yes", action="store_true", help="do not ask")
    commands.add_parser("run-script", help="run a script of the project (what the admin page does)")
    commands.add_parser("admin-worker", help="run one admin job (started by the app itself)")
    if not argv or argv[0] not in ("app", "serve", "upgrade-db", "run-script", "admin-worker", "-h", "--help", "--version"):
        argv = ["app", *argv]  # `klang-aars-screen --port 8010` is `klang-aars-screen app --port 8010`
    args = parser.parse_args(argv)
    if args.command == "app":
        return app_window(args)
    if args.command == "serve":
        return serve(args)
    if args.command == "upgrade-db":
        return upgrade_db(args)
    return 2


if __name__ == "__main__":
    sys.exit(main())
