"""The settings of ``core.appsettings`` (the page below the name, initials and data folder of the settings page): every setting with its value, and saving changes.

The settings that scripts need too are saved in the database (``app_setting``, shared by everybody who uses it), the ones that only concern the user interface in the user's
``config.json``; the page shows which is which.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from core import appsettings, paths
from core.user_config import ConfigError

router = APIRouter(prefix="/api/ui/settings", tags=["ui"])


class Changes(BaseModel):
    changes: dict[str, Any]  # setting key -> new value; null puts the setting back to its default


@router.get("")
def settings_page() -> dict:
    return appsettings.listing()


@router.post("")
def save_settings(body: Changes) -> dict:
    try:
        initials = paths.user_config().initials or None
    except ConfigError:
        initials = None
    try:
        return appsettings.save(body.changes, initials)
    except appsettings.SettingError as exc:
        raise HTTPException(400, str(exc)) from exc
    except ConfigError as exc:
        raise HTTPException(503, str(exc)) from exc
