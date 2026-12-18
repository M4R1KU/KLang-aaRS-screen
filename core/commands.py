"""How the app starts its own programs: the admin tasks (a script of ``scripts/`` each) and the worker that runs them.

From a checkout that is ``python scripts/<name>.py`` and ``python -m core.admin.worker``. The installed app has no Python to start: its one program is the launcher
(``klang_aars_screen.py``), which runs a script (``klang-aars-screen run-script scripts/<name>.py``) or the worker (``klang-aars-screen admin-worker <job folder>``) when it is asked to.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from core.paths import FROZEN, PROJECT_ROOT

CONSOLE_PROGRAM = "klang-aars-screen"  # the console program of the installed app, next to the one that shows the window


def console_program(executable: str, platform: str | None = None, exists=os.path.exists) -> str:
    """The program of the installed app that runs scripts and the worker, found beside `executable` (the one that is running).

    Windows: the window exe has no console and so cannot be the child whose output is captured, so it is the console exe ``klang-aars-screen.exe`` next to it. macOS: the program next
    to the app's own inside the .app bundle (``Contents/MacOS``). Linux: the app is one program (a terminal is the console), so it is itself."""
    platform = platform or sys.platform
    sibling = Path(executable).with_name(CONSOLE_PROGRAM + (".exe" if platform == "win32" else ""))
    return str(sibling) if platform == "win32" or exists(sibling) else executable


def _program() -> str:
    return console_program(sys.executable)


def script_command(script: str) -> list[str]:
    """The command that runs a script of the project (`script`: its path relative to the project, e.g. ``scripts/cache_msas.py``); arguments are added by the caller."""
    if FROZEN:
        return [_program(), "run-script", script]
    return [sys.executable, str(PROJECT_ROOT / script)]


def worker_command(job_dir: Path) -> list[str]:
    """The command that runs the admin worker for a job folder."""
    if FROZEN:
        return [_program(), "admin-worker", str(job_dir)]
    return [sys.executable, "-m", "core.admin.worker", str(job_dir)]
