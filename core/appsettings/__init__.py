"""The settings of the app (what used to be constants in many files): ``get("topic.name")`` reads one, the settings page lists and saves them.

    definitions.py  every setting: group, label, kind, default, limits and where it is kept ("db" = the app_setting table, shared and read by scripts;
                    "ui" = the user's config.json)
    store.py        reading and saving them
"""

from core.appsettings.definitions import BY_KEY, DEFINITIONS, GROUPS, Definition
from core.appsettings.store import SettingError, coerce, forget, get, listing, save

__all__ = ["BY_KEY", "DEFINITIONS", "GROUPS", "Definition", "SettingError", "coerce", "forget", "get", "listing", "save"]
