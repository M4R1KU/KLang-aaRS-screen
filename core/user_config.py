"""The user's settings file (``config.json``, always in the application-data folder of the operating system, see ``core.paths.config_dir``).

Settings:
    name        the user's name
    initials    the user's initials
    data_dir    the shared data folder (database, structures, MSAs, admin runs); empty = the ``data/`` folder of the project.
                A relative path is relative to the folder of the config file; ``~`` is the home folder.
    user_dir    the user's own folder (job folders, model weights, backups); empty = the folder of the config file.
                The same rules for relative paths as ``data_dir``.

This module only reads and writes the file; where it is, and what the settings mean for the folders, is decided in ``core.paths``.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

CONFIG_NAME = "config.json"


class ConfigError(Exception):
    """The settings cannot be used (reported to the user as they are)."""


@dataclass
class UserConfig:
    name: str = ""
    initials: str = ""
    data_dir: str = ""  # as written in the file; core.paths.data_dir() turns it into a folder
    user_dir: str = ""  # as written in the file (empty = the folder of the file); core.paths.user_dir() turns it into a folder
    extra: dict = field(default_factory=dict)  # settings this version does not know: kept when the file is written again

    def as_json(self) -> dict:
        return {"name": self.name, "initials": self.initials, "data_dir": self.data_dir, **({"user_dir": self.user_dir} if self.user_dir else {}), **self.extra}


def read_config(path: Path) -> UserConfig:
    """The settings of the file; the defaults when there is no file. A file that cannot be read is an error (never silently the defaults:
    the data folder is one of the settings, and a wrong one would be a different database)."""
    if not path.is_file():
        return UserConfig()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))  # a file saved by Notepad or PowerShell starts with a byte-order mark
    except (OSError, ValueError) as exc:
        raise ConfigError(f"the settings file {path} cannot be read: {exc}") from exc
    if not isinstance(raw, dict):
        raise ConfigError(f"the settings file {path} must hold a JSON object, e.g. {{\"name\": \"...\", \"initials\": \"...\", \"data_dir\": \"...\"}}")
    values = {}
    for key in ("name", "initials", "data_dir", "user_dir"):
        value = raw.get(key, "")
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise ConfigError(f"the settings file {path}: '{key}' must be text")
        values[key] = value.strip()
    return UserConfig(**values, extra={k: v for k, v in raw.items() if k not in values})


def write_config(path: Path, config: UserConfig) -> None:
    """Write the settings (the folder is made if needed)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(config.as_json(), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    tmp.replace(path)
