"""Reading and saving the settings of ``definitions.py``.

A "db" setting is a row of ``app_setting``; a "ui" setting is an entry of the ``settings`` object in the user's ``config.json`` (the other keys of the file are kept).
A setting that was never saved has its default. Reading never fails because of the storage: a database without the table (an older one), a data folder that is not
there or a settings file that cannot be read give the defaults, because code that reads a setting (a script, a figure) must still run; saving does fail with a message.
Values are checked on the way in and on the way out: a saved value that is no longer valid (a limit that was tightened) reads as the default.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import replace
from typing import Any

from sqlalchemy import func, text

from core import paths
from core.appsettings.definitions import BY_KEY, DEFINITIONS, GROUPS, Definition
from core.user_config import ConfigError, UserConfig, write_config

CACHE_SECONDS = 5.0  # another computer's change is seen after this long (the settings of this process at once)
UI_KEY = "settings"  # the object in config.json


class SettingError(ValueError):
    """A value the setting does not accept (said to the user as it is)."""


_db_cache: dict[str, Any] = {"at": 0.0, "database": None, "values": {}}


def forget() -> None:
    """Read the settings again at the next use."""
    _db_cache.update(at=0.0, database=None, values={})
    paths.forget_config()


# -- checking a value ------------------------------------------------------------------------------------------------------------------------------


def coerce(definition: Definition, raw: Any) -> Any:
    """The value as the setting's type; raises SettingError (with the setting's label) for something it does not accept."""
    label = definition.label
    kind = definition.kind
    if kind in ("int", "float"):
        if isinstance(raw, bool) or raw is None or (isinstance(raw, str) and not raw.strip()):
            raise SettingError(f"{label}: enter a number.")
        try:
            number = float(str(raw).strip().replace(",", ".")) if isinstance(raw, str) else float(raw)
        except (TypeError, ValueError):
            raise SettingError(f"{label}: '{raw}' is not a number.") from None
        if number != number or number in (float("inf"), float("-inf")):
            raise SettingError(f"{label}: enter a finite number.")
        if kind == "int":
            if number != int(number):
                raise SettingError(f"{label}: enter a whole number.")
            value: Any = int(number)
        else:
            value = number
        if definition.minimum is not None and value < definition.minimum:
            raise SettingError(f"{label}: at least {definition.minimum:g}.")
        if definition.maximum is not None and value > definition.maximum:
            raise SettingError(f"{label}: at most {definition.maximum:g}.")
        return value
    if kind == "choice":
        value = "" if raw is None else str(raw).strip()
        choices = definition.choice_list()
        if value not in choices:
            raise SettingError(f"{label}: choose one of {', '.join(choices)}.")
        return value
    if kind == "color":
        return _hex_color(label, raw)
    if kind == "colors":
        parts = [p for p in re.split(r"[,;\s]+", raw) if p] if isinstance(raw, str) else list(raw or [])
        if not parts:
            raise SettingError(f"{label}: enter at least one colour.")
        if len(parts) > 24:
            raise SettingError(f"{label}: at most 24 colours.")
        return [_hex_color(label, part) for part in parts]
    if kind == "colormap":
        return _color_overrides(label, raw)
    value = "" if raw is None else str(raw).strip()
    if not value and not definition.allow_empty:
        raise SettingError(f"{label}: enter a value.")
    if len(value) > 500 or any(ord(c) < 32 for c in value):
        raise SettingError(f"{label}: at most 500 characters on one line.")
    return value


def _hex_color(label: str, raw: Any) -> str:
    text = "" if raw is None else str(raw).strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", text):
        raise SettingError(f"{label}: '{text}' is not a colour (write it as #RRGGBB).")
    return text.upper()


def _color_overrides(label: str, raw: Any) -> dict[str, str]:
    """From the colour of organisms by name (as the settings page sends it: every organism it lists, or only some) the ones that differ from the built-in colour,
    which is all that is stored."""
    from core.organisms import base_color  # not at import: core.organisms reads the settings

    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            raise SettingError(f"{label}: the colours are not valid.") from None
    if not isinstance(raw, dict):
        raise SettingError(f"{label}: the colours are not valid.")
    result: dict[str, str] = {}
    for name, color in raw.items():
        if not isinstance(name, str) or not name.strip() or len(name) > 200:
            raise SettingError(f"{label}: an organism name is empty or too long.")
        color = _hex_color(f"{label} ({name})", color)
        if color.upper() != base_color(name).upper():
            result[name] = color
    return dict(sorted(result.items()))


def _organism_names(extra: Any = ()) -> list[str]:
    """The organisms the colour setting lists: the built-in ones, then the others of the parent scaffolds and tRNAs in the database, then those only the setting knows."""
    from core.organism_defaults import ORGANISM_COLORS

    names = list(ORGANISM_COLORS)
    found: set[str] = set(extra)
    try:
        from core import db
        with db.engine.connect() as connection:
            for table in ("parent_scaffold", "trna"):
                found.update(r[0] for r in connection.execute(text(f"select distinct organism from {table} where organism is not null and organism != ''")))
    except Exception:  # noqa: BLE001 - no database yet: the built-in organisms
        pass
    return names + sorted(found - set(names))


def _shown(definition: Definition, value: Any) -> Any:
    """A value as the settings page shows it (a list of colours as the text of its input; the colour of every organism for the colour map)."""
    if definition.kind == "colors":
        return ", ".join(value)
    return value


def _valid_or_default(definition: Definition, raw: Any) -> Any:
    try:
        return coerce(definition, raw)
    except SettingError:
        return definition.default


# -- the two places ---------------------------------------------------------------------------------------------------------------------------------


def _ui_values() -> dict[str, Any]:
    try:
        saved = paths.user_config().extra.get(UI_KEY)
    except ConfigError:
        return {}
    return saved if isinstance(saved, dict) else {}


def _db_values() -> dict[str, Any]:
    from core import db  # not at import: core.db needs the paths, and the code that reads a setting is imported by almost everything

    now = time.monotonic()
    database = str(db.engine.url.database)
    if _db_cache["database"] == database and now - _db_cache["at"] < CACHE_SECONDS:
        return _db_cache["values"]
    values: dict[str, Any] = {}
    try:
        with db.engine.connect() as connection:
            for key, value in connection.execute(text("select key, value from app_setting")):
                try:
                    values[key] = json.loads(value)
                except ValueError:
                    continue
    except Exception:  # noqa: BLE001 - no table yet (older database), no data folder, a locked file: the defaults
        values = {}
    _db_cache.update(at=now, database=database, values=values)
    return values


def get(key: str) -> Any:
    """The value of a setting (its default when it was not saved or the saved value is no longer valid). An unknown key is a mistake in the code."""
    definition = BY_KEY[key]
    saved = _ui_values() if definition.store == "ui" else _db_values()
    if key not in saved:
        return definition.default
    return _valid_or_default(definition, saved[key])


# -- what the settings page shows and saves ---------------------------------------------------------------------------------------------------------


def _colormap_item(saved: dict) -> tuple[dict, dict]:
    """(the colour of every organism now, the colour of every organism without the setting)."""
    from core.organisms import base_color, organism_color

    names = _organism_names(saved.get("organisms.colors") or {})
    return {n: organism_color(n) for n in names}, {n: base_color(n) for n in names}


def listing() -> dict:
    """Every setting with its value, default and where it is kept, in the groups of the settings page."""
    ui, db_saved = _ui_values(), _db_values()
    groups = []
    for name, description in GROUPS.items():
        items = []
        for d in (d for d in DEFINITIONS if d.group == name):
            saved = ui if d.store == "ui" else db_saved
            value = _valid_or_default(d, saved[d.key]) if d.key in saved else d.default
            default = d.default
            if d.kind == "colormap":
                value, default = _colormap_item(saved)
            items.append(
                {
                    "key": d.key, "label": d.label, "help": d.help, "kind": d.kind, "store": d.store, "unit": d.unit,
                    "value": _shown(d, value), "default": _shown(d, default), "is_default": d.key not in saved,
                    "minimum": d.minimum, "maximum": d.maximum, "choices": list(d.choice_list()) if d.kind == "choice" else None,
                }
            )
        groups.append({"name": name, "description": description, "settings": items})
    return {"groups": groups}


def _check_together(checked: dict[str, Any]) -> None:
    """Rules between settings: `checked` holds the new values (None = back to the default), the other settings are as they are now."""
    def current(key: str) -> Any:
        if key in checked:
            return BY_KEY[key].default if checked[key] is None else checked[key]
        return get(key)

    if current("runs.path_length_min_cm") >= current("runs.path_length_max_cm"):
        raise SettingError("Path length: the shortest accepted path length must be less than the longest.")


def save(changes: dict[str, Any], initials: str | None = None) -> dict:
    """Save the values (setting key -> new value). Only values that differ from the default are stored: ``None``, or a value equal to the default, puts the setting back to its
    default (a stored one is removed). Everything is checked first, nothing is saved when one is wrong."""
    checked: dict[str, Any] = {}
    for key, raw in changes.items():
        if key not in BY_KEY:
            raise SettingError(f"There is no setting '{key}'.")
        definition = BY_KEY[key]
        value = None if raw is None else coerce(definition, raw)
        checked[key] = None if value == definition.default else value  # the default is never stored: it removes what was saved
    _check_together(checked)

    ui_changes = {k: v for k, v in checked.items() if BY_KEY[k].store == "ui"}
    db_changes = {k: v for k, v in checked.items() if BY_KEY[k].store == "db"}
    if db_changes:
        _save_db(db_changes, initials)
    if ui_changes:
        _save_ui(ui_changes)
    forget()
    return listing()


def _save_db(changes: dict[str, Any], initials: str | None) -> None:
    from core import db
    from core.models import AppSetting

    try:
        with db.SessionLocal() as session:
            for key, value in changes.items():
                row = session.get(AppSetting, key)
                if value is None:
                    if row is not None:
                        session.delete(row)
                elif row is None:
                    session.add(AppSetting(key=key, value=json.dumps(value), updated_by=initials or None))
                else:
                    row.value, row.updated_by = json.dumps(value), initials or None
                    row.updated_at = func.now()  # type: ignore[assignment]
            session.commit()
    except ConfigError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise SettingError(f"The settings could not be saved in the database: {exc}") from exc


def _save_ui(changes: dict[str, Any]) -> None:
    path = paths.config_path()
    try:
        config = paths.user_config()
    except ConfigError:
        config = UserConfig()
    saved = dict(config.extra.get(UI_KEY) or {}) if isinstance(config.extra.get(UI_KEY), dict) else {}
    for key, value in changes.items():
        if value is None:
            saved.pop(key, None)
        else:
            saved[key] = value
    extra = {k: v for k, v in config.extra.items() if k != UI_KEY}
    if saved:
        extra[UI_KEY] = saved
    write_config(path, replace(config, extra=extra))
    paths.forget_config()
