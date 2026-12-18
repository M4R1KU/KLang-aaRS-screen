"""First-run setup: the settings the app cannot work without (name, initials, data folder), and saving them; the user folder is optional.

``status()`` says what the setup page shows; ``is_complete()`` is the cheap check the server makes before every request; ``save()`` checks what the
user typed, writes ``config.json`` in the settings folder and points the whole app at the new data folder (the settings are read again, the database
engine opens the new database from now on: ``core.db.switch_database``). Scripts need no switch: they read the settings each time they start.
"""

from __future__ import annotations

import os
from pathlib import Path

from core import db, paths
from core.appsettings import get
from core.paths import DATABASE_NAME
from core.user_config import ConfigError, UserConfig, write_config
from core.version import __version__

REQUIRED = ("name", "initials", "data_dir")  # all three have to be in the settings file
MAX_NAME, MAX_INITIALS = 100, 10


def _needs_database() -> bool:
    """The data folder has to hold the database (not when AARS_DB_PATH puts the database somewhere else)."""
    return not os.environ.get("AARS_DB_PATH")


class SetupError(ValueError):
    """What the user typed cannot be used (the message says why)."""


def _config_or_none() -> tuple[UserConfig | None, str | None]:
    try:
        return paths.user_config(), None
    except ConfigError as exc:
        return None, str(exc)


def is_complete() -> bool:
    """Whether the settings file has everything that is required (no look at the disk beyond the file itself)."""
    config, _problem = _config_or_none()
    return config is not None and all(getattr(config, field) for field in REQUIRED)


def status() -> dict:
    """What the setup page needs: the current values, the folder to suggest, and why the setup is asked for."""
    config, problem = _config_or_none()
    config = config or UserConfig()
    missing = [field for field in REQUIRED if not getattr(config, field)]
    if not problem and not missing:
        try:
            paths.data_dir()
        except ConfigError as exc:  # set, but the folder is not there (a network drive that is not connected)
            problem = str(exc)
    return {
        "complete": not missing and not problem,
        "missing": missing,
        "problem": problem,
        "name": config.name,
        "initials": config.initials,
        "data_dir": config.data_dir,  # what was saved before (shown when it cannot be used; the form never starts with it)
        "user_dir": config.user_dir,  # what was saved ("" = the settings folder)
        "effective_user_dir": str(paths.user_dir()),  # where the job folders, models and backups really are
        "default_user_dir": str(paths.config_dir()),
        "user_dir_override": os.environ.get("AARS_USER_DIR") or None,  # set in the environment: it wins over the settings file
        "needs_database": _needs_database(),  # the data folder has to hold klang_aaRS_screen.db
        "config_path": str(paths.config_path()),
        "version": __version__,
        "data_dir_override": os.environ.get("AARS_DATA_DIR") or None,  # set in the environment: it wins over the settings file
    }


def _data_dir_from(text: str) -> Path:
    """The folder the user typed, checked (absolute; a relative path is relative to the settings folder)."""
    if not text:
        raise SetupError("Data folder: enter the folder that holds the database.")
    path = Path(os.path.expandvars(os.path.expanduser(text)))
    if not path.is_absolute():
        path = paths.config_dir() / path
    path = Path(os.path.normpath(path))  # not resolve(): that turns a mapped network drive (Z:) into its UNC path
    if not path.is_dir():
        raise SetupError(f"Data folder: {path} does not exist (is the network drive connected?).")
    if _needs_database() and not (path / DATABASE_NAME).is_file():
        raise SetupError(f"Data folder: {path} has no {DATABASE_NAME}. Choose the folder that holds the database.")
    return path


def _user_dir_from(text: str) -> str:
    """What is saved for the user folder: "" for the default (nothing typed, or the settings folder itself), else the folder typed, checked to be there."""
    if not text:
        return ""
    path = Path(os.path.expandvars(os.path.expanduser(text)))
    if not path.is_absolute():
        path = paths.config_dir() / path
    path = Path(os.path.normpath(path))
    if not path.is_dir():
        raise SetupError(f"User folder: {path} does not exist. Choose an existing folder, or leave it empty to use {paths.config_dir()}.")
    same = paths.inside(path, paths.config_dir()) and paths.inside(paths.config_dir(), path)
    return "" if same else str(path)


def save(name: str, initials: str, data_dir: str, user_dir: str = "") -> dict:
    """Check the settings, write them and make the app use them. Raises SetupError (nothing is written). `user_dir` is optional: empty = the settings folder."""
    name, initials, data_dir, user_dir = (name or "").strip(), (initials or "").strip(), (data_dir or "").strip(), (user_dir or "").strip()
    if not name:
        raise SetupError("Name: enter your name.")
    if len(name) > MAX_NAME:
        raise SetupError(f"Name: at most {MAX_NAME} characters.")
    if not initials:
        raise SetupError("Initials: enter your initials.")
    if len(initials) > MAX_INITIALS:
        raise SetupError(f"Initials: at most {MAX_INITIALS} characters.")
    folder = _data_dir_from(data_dir)
    user_folder = _user_dir_from(user_dir)

    config, _problem = _config_or_none()  # a file that cannot be read is replaced; what else was in a readable one stays
    config = config or UserConfig()
    config.name, config.initials, config.data_dir, config.user_dir = name, initials, str(folder), user_folder
    write_config(paths.config_path(), config)
    paths.forget_config()
    db.switch_database()
    return status()


# -- the folder browser of the setup page --------------------------------------------------------------------------


def _hidden(entry: os.DirEntry) -> bool:
    if entry.name.startswith((".", "$")):
        return True
    attributes = getattr(entry.stat(follow_symlinks=False), "st_file_attributes", 0)  # Windows: hidden or system folders
    return bool(attributes & 0x2 or attributes & 0x4)


def _computer() -> dict:
    """The top of the browser: the drives of this computer (Windows, mapped network drives included) or the root folder."""
    drives = list(os.listdrives()) if hasattr(os, "listdrives") else [str(Path(Path.home().anchor or "/"))]
    return {"path": "", "parent": None, "is_computer": True, "has_database": False, "error": None,
            "folders": [{"name": drive, "path": drive} for drive in drives]}


def browse(path: str = "", computer: bool = False) -> dict:
    """The folders inside `path` for the folder browser (the home folder when none is given; `computer`: the drives instead). A folder that cannot be
    opened is answered with `error` and no folders. For the folder browser of the setup and settings pages (``app/routers/ui_setup.py``, which serves it to this computer only)."""
    if computer:
        return _computer()
    folder = Path(os.path.normpath(os.path.expandvars(os.path.expanduser(path)))) if path.strip() else Path.home()
    if not folder.is_absolute():
        folder = Path(os.path.normpath(Path.home() / folder))
    error = None
    folders: list[dict] = []
    try:
        with os.scandir(folder) as entries:
            for entry in entries:
                try:
                    if entry.is_dir() and not _hidden(entry):
                        folders.append({"name": entry.name, "path": str(folder / entry.name)})
                except OSError:
                    continue  # one entry that cannot be read does not hide the others
        folders.sort(key=lambda item: item["name"].lower())
    except FileNotFoundError:
        error = f"{folder} does not exist."
    except NotADirectoryError:
        error = f"{folder} is not a folder."
    except OSError as exc:
        error = f"{folder} cannot be opened ({exc.strerror or exc})."
    parent = folder.parent if folder.parent != folder else None
    limit = get("browser.max_folders")
    return {
        "path": str(folder),
        "parent": str(parent) if parent else "",  # "": above a drive comes the list of drives
        "is_computer": False,
        "has_database": error is None and (folder / DATABASE_NAME).is_file(),
        "error": error,
        "folders": folders[:limit],
        "truncated": len(folders) > limit,
    }
