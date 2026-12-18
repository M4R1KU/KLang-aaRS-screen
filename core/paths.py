"""Where things live on disk: the project folders, the settings folder and the two base folders the settings and the environment can move.

**The data folder** (``data_dir()``) is shared: it is meant to live on a network drive. It holds the database, the Boltz structures, the substrate
drawings, the MSA cache, the runs of the admin tasks and the xlsx files of the plate-reader runs. Where it is, in this order:

    AARS_DATA_DIR       environment variable
    data_dir            in the settings file (see below)
    data/               the folder of the project (the default; in the installed app: ``data/`` in the settings folder)

A data folder that is set but does not exist is an error (an unmounted drive must not turn into a new, empty database).

**The settings folder** (``config_dir()``) is the folder for application data of the user of the operating system (Windows ``%LOCALAPPDATA%\\KLang aaRS Screen``, macOS
``~/Library/Application Support/KLang aaRS Screen``, Linux ``$XDG_DATA_HOME/KLang aaRS Screen`` = ``~/.local/share/KLang aaRS Screen``; the folder of the old name ``aaRS-explorer`` is renamed to it on first use). It holds the settings file ``config.json``
(name, initials, data folder, user folder; ``core.user_config``) and is the only thing that has to be there: the file is always found in this one place, because it says where
the rest is. Only ``AARS_CONFIG_DIR`` moves it (for tests and scripts that must not touch the real settings).

**The user folder** (``user_dir()``) is the user's own: the job folders made for the cluster (``outputs/<campaign>/``), downloaded model weights and the database backups.
It may be anywhere (a bigger disk, say); where it is, in this order:

    AARS_USER_DIR       environment variable
    user_dir            in the settings file
    the settings folder (the default)

Single folders can still be moved on their own; these are read each time a path is asked for (except the database, which the engine needs at import),
so a test or a script can set them before calling:

    AARS_DB_PATH                the SQLite file (default: klang_aaRS_screen.db in the data folder)
    AARS_MSA_DIR                cache of precomputed MSAs (default: msa/ in the data folder)
    AARS_BOLTZ_STRUCTURE_DIR    store of the imported, gzipped Boltz structures (default: boltz_structures/ in the data folder)
    AARS_ADMIN_DIR              runs of the admin tasks (default: admin/ in the data folder)
    AARS_PLATEREADER_FILES_DIR  the xlsx copies of the stored plate-reader runs (default: platereader_files/ in the data folder)
    AARS_EMBEDDINGS_DIR         the CSV files with the protein language model embeddings of the synthetases (default: embeddings/ in the data folder)
    AARS_MODELS_DIR             downloaded model weights (default: models/ in the user folder)

**Where files may be written.** Nothing is written outside the settings folder, the data folder and the user folder (and the folders the ``AARS_*`` variables name). Every place where
something typed, read from a file or taken from the database becomes (part of) the path of a file the app writes or deletes goes through the functions at the end of this
module: ``safe_name`` (one path segment: a campaign, a job, a file name), ``safe_join`` (a relative path below a folder) and ``confine`` (a whole folder, e.g. ``--out``);
they raise ``PathError``. ``writable_roots()`` lists the folders that are allowed.

Not here: the defaults that belong to one feature only and have no override (the runner files in ``core/cluster``).
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

from core.user_config import CONFIG_NAME, ConfigError, UserConfig, read_config

APP_NAME = "KLang aaRS Screen"  # the name of the folder in the application data of the user
LEGACY_APP_NAME = "aaRS-explorer"  # what that folder was called before the app had its name: it is renamed to the new one the first time it is looked for

FROZEN = bool(getattr(sys, "frozen", False))  # the installed app (PyInstaller), not a checkout
# where the project's own files are: the source folder, or in the installed app the folder its resources were unpacked to (frontend/dist, migrations, cluster, scripts, alembic.ini)
PROJECT_ROOT = Path(getattr(sys, "_MEIPASS", None) or Path(__file__).resolve().parent.parent) if FROZEN else Path(__file__).resolve().parent.parent
DATABASE_NAME = "klang_aaRS_screen.db"  # the database file in the data folder
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"  # the built SolidJS app (npm run build in frontend/); not in Git


def _from_environment(variable: str, default: Path) -> Path:
    configured = os.environ.get(variable)
    return Path(configured) if configured else default


# -- the user folder and the settings ---------------------------------------------------------------------------


def default_user_dir(platform: str | None = None, environ: dict | None = None, home: Path | None = None) -> Path:
    """The folder for the application data of the user, on this operating system (the arguments are for the tests)."""
    platform = platform or sys.platform
    environ = os.environ if environ is None else environ
    home = home or Path.home()
    if platform.startswith("win"):
        return Path(environ.get("LOCALAPPDATA") or home / "AppData" / "Local") / APP_NAME
    if platform == "darwin":
        return home / "Library" / "Application Support" / APP_NAME
    return Path(environ.get("XDG_DATA_HOME") or home / ".local" / "share") / APP_NAME


_adopted: dict[Path, Path] = {}


def _adopt_legacy_folder(folder: Path) -> Path:
    """The settings folder to use: `folder`, unless only the folder of the old name is there - then that is renamed to `folder` (settings, job folders and backups are kept); where it cannot be
    renamed (a program has it open) the old one is used as it is. Done once per run."""
    if folder not in _adopted:
        legacy = folder.parent / LEGACY_APP_NAME
        result = folder
        if not folder.exists() and legacy.is_dir():
            try:
                legacy.rename(folder)
            except OSError:
                result = legacy
        _adopted[folder] = result
    return _adopted[folder]


def config_dir() -> Path:
    """The folder of the settings file: the application-data folder of the operating system (``AARS_CONFIG_DIR`` moves it, for tests)."""
    configured = os.environ.get("AARS_CONFIG_DIR")
    return Path(configured) if configured else _adopt_legacy_folder(default_user_dir())


def config_path() -> Path:
    return config_dir() / CONFIG_NAME


def default_data_dir() -> Path:
    """The data folder when none is set: ``data/`` of the project, or in the installed app (whose own folder is not for data) ``data/`` in the settings folder."""
    return config_dir() / "data" if FROZEN else PROJECT_ROOT / "data"


def work_dir() -> Path:
    """The working folder of the programs the app starts: the project (its scripts expect to be run from there), or in the installed app the user folder."""
    return user_dir() if FROZEN else PROJECT_ROOT


def user_dir() -> Path:
    """The user's own folder (see the module's docstring). Not checked for existence: what is written there makes it."""
    configured = os.environ.get("AARS_USER_DIR")
    if not configured:
        try:
            configured = user_config().user_dir
        except ConfigError:
            configured = ""  # an unreadable settings file is reported where the settings are needed; the folders still work
    if not configured:
        return config_dir()
    path = Path(os.path.expandvars(os.path.expanduser(configured)))
    return path if path.is_absolute() else config_dir() / path


_config_cache: dict[Path, tuple[int | None, UserConfig]] = {}


def forget_config() -> None:
    """Read the settings file again at the next use (after it was written)."""
    _config_cache.clear()


def user_config() -> UserConfig:
    """The settings of the user (read again when the file changed; the defaults when there is none)."""
    path = config_path()
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        stamp = None
    cached = _config_cache.get(path)
    if cached is None or cached[0] != stamp:
        cached = (stamp, read_config(path))
        _config_cache[path] = cached
    return cached[1]


# -- the data folder and what is in it --------------------------------------------------------------------------


def data_dir() -> Path:
    """The shared data folder (see the module's docstring)."""
    chosen, source = os.environ.get("AARS_DATA_DIR"), "AARS_DATA_DIR"
    if not chosen:
        chosen, source = user_config().data_dir, f"'data_dir' in {config_path()}"
    if not chosen:
        return default_data_dir()
    path = Path(os.path.expandvars(os.path.expanduser(chosen)))
    if not path.is_absolute():
        path = config_dir() / path
    if not path.is_dir():
        raise ConfigError(f"the data folder {path} ({source}) does not exist; is the network drive connected?")
    return path


def db_path() -> Path:
    return _from_environment("AARS_DB_PATH", data_dir() / DATABASE_NAME)


def boltz_structure_dir() -> Path:
    return _from_environment("AARS_BOLTZ_STRUCTURE_DIR", data_dir() / "boltz_structures")


def substrate_structures_dir() -> Path:
    """The generated substrate drawings (SVG)."""
    return data_dir() / "substrate_structures"


def msa_dir() -> Path:
    return _from_environment("AARS_MSA_DIR", data_dir() / "msa")


def admin_dir() -> Path:
    return _from_environment("AARS_ADMIN_DIR", data_dir() / "admin")


def platereader_files_dir() -> Path:
    """The copies of the plate-reader xlsx files of the stored runs, each under its full name (core.run_ingest.files)."""
    return _from_environment("AARS_PLATEREADER_FILES_DIR", data_dir() / "platereader_files")


def embeddings_dir() -> Path:
    """The embeddings of the synthetases made by a protein language model (core.esmc_embeddings): CSV files, one per model."""
    return _from_environment("AARS_EMBEDDINGS_DIR", data_dir() / "embeddings")


# -- the user's own folders -------------------------------------------------------------------------------------


def models_dir() -> Path:
    """Downloaded model weights (ESMC-6B is 25 GB, so they stay on the computer that runs the model, not in the shared data folder)."""
    return _from_environment("AARS_MODELS_DIR", user_dir() / "models")


def outputs_dir() -> Path:
    """Where the job folders for the cluster are made: one folder per campaign."""
    return user_dir() / "outputs"


def campaign_out_dir(campaign: str) -> Path:
    """The default job folder of a campaign (the campaign name is one folder name: nothing that leads out of the outputs folder)."""
    return outputs_dir() / safe_name(campaign, "campaign name")


def backups_dir() -> Path:
    return user_dir() / "backups"


# -- where files may be written ---------------------------------------------------------------------------------


class PathError(ValueError):
    """A path that would lead outside the folders the app may write to, or a name that cannot be a file or folder name (reported to the user as it is)."""


MAX_NAME_LENGTH = 200
_RESERVED_NAMES = {"CON", "PRN", "AUX", "NUL", *(f"COM{n}" for n in range(1, 10)), *(f"LPT{n}" for n in range(1, 10))}  # Windows devices: not files, with any extension


def safe_name(name: object, what: str = "name") -> str:
    """`name` itself if it can be one file or folder name below another folder, else PathError. Refused: empty, '.' and '..', a path separator (slash or backslash), a colon (a drive
    or a Windows data stream), control characters, a name that ends in a space or a dot (Windows drops them, so two names become one), a Windows device name (CON, NUL ...)
    and names over 200 characters."""
    if not isinstance(name, str) or not name:
        raise PathError(f"{what}: it is empty")
    if name in (".", ".."):
        raise PathError(f"{what} '{name}' is not allowed")
    if any(c in name for c in ("/", chr(92), ":")) or any(ord(c) < 32 or ord(c) == 127 for c in name):
        raise PathError(f"{what} {name!r} must not contain a path separator, a colon or control characters")
    if name != name.rstrip(" ."):
        raise PathError(f"{what} {name!r} must not end in a space or a dot")
    if name.split(".")[0].rstrip().upper() in _RESERVED_NAMES:
        raise PathError(f"{what} {name!r} is a reserved name")
    if len(name) > MAX_NAME_LENGTH:
        raise PathError(f"{what} is longer than {MAX_NAME_LENGTH} characters")
    return name


def _compare_key(path: Path | str) -> str:
    """The path as it is compared: links resolved (a link inside a folder that leads out of it is outside), the case as the file system sees it."""
    return os.path.normcase(os.path.realpath(path))


def inside(path: Path | str, root: Path | str) -> bool:
    """Whether `path` is `root` or below it (links resolved, so a link that leads out does not count)."""
    path_key, root_key = _compare_key(path), _compare_key(root)
    try:
        return os.path.commonpath([path_key, root_key]) == root_key
    except ValueError:  # another drive, or one of them relative
        return False


def writable_roots() -> list[Path]:
    """The folders the app may write to: the settings folder, the user folder, the data folder and the folders that an AARS_* variable names."""
    roots = [config_dir(), user_dir()]
    try:
        roots.append(data_dir())
    except ConfigError:
        pass  # the data folder is not there: nothing can be written to it, and the rest still can
    for variable in ("AARS_MSA_DIR", "AARS_ADMIN_DIR", "AARS_BOLTZ_STRUCTURE_DIR", "AARS_PLATEREADER_FILES_DIR", "AARS_EMBEDDINGS_DIR", "AARS_MODELS_DIR"):
        if os.environ.get(variable):
            roots.append(Path(os.environ[variable]))
    unique: dict[str, Path] = {}
    for root in roots:
        unique.setdefault(_compare_key(root), root)
    return list(unique.values())


def confine(path: Path | str, what: str = "folder", roots: list[Path] | None = None) -> Path:
    """`path` (made tidy: '..' and '.' folded away) if it is one of the writable folders or below one, else PathError. The path has to be absolute."""
    tidy = Path(os.path.normpath(path))
    if not tidy.is_absolute():
        raise PathError(f"{what} {tidy} must be an absolute path")
    allowed = writable_roots() if roots is None else roots
    if not any(inside(tidy, root) for root in allowed):
        raise PathError(f"{what} {tidy} is outside the folders the app may write to ({', '.join(str(r) for r in allowed)})")
    return tidy


def safe_join(root: Path | str, *relative: str, what: str = "path", follow_last: bool = True) -> Path:
    """`root` with the relative path(s) added, every segment checked by `safe_name`: slash and backslash separate segments inside a given string (as in a structure path
    from the database, 'euler/job/seed-1.cif.gz'), and the result has to be below `root` (links resolved). PathError otherwise. `follow_last=False`: the last segment is not resolved, so a file that is itself a
    link can be removed as a link (only the folder it is in has to be below `root`): use it for deleting."""
    segments = [segment for part in relative for segment in part.replace("\\", "/").split("/")]
    if not segments:
        raise PathError(f"{what}: it is empty")
    path = Path(root).joinpath(*(safe_name(segment, what) for segment in segments))
    if not inside(path if follow_last else path.parent, root):
        raise PathError(f"{what} {path} leads out of {root}")
    return path


def resolve_user_path(text: str, relative_to: Path) -> Path:
    """A folder typed on a command line or in a form: '~' is the home folder, a relative path is relative to `relative_to` (not to wherever the script was started)."""
    path = Path(os.path.expanduser(text))
    return path if path.is_absolute() else relative_to / path
