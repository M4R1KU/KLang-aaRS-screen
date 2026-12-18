"""The first-run setup (``core/setup.py``): what the page shows and the form that saves the settings. These (the status, the form and the folder browser) are the
only data routes that are open while the settings are incomplete (``app/main.py`` answers every other one with 503)."""

from __future__ import annotations

from fastapi import APIRouter, Form, HTTPException, Query, Request

from core import setup

router = APIRouter(prefix="/api/ui/setup", tags=["ui"])


@router.get("")
def setup_page() -> dict:
    return setup.status()


@router.post("")
def save_setup(name: str = Form(""), initials: str = Form(""), data_dir: str = Form(""), user_dir: str = Form("")) -> dict:
    try:
        return setup.save(name, initials, data_dir, user_dir)
    except setup.SetupError as exc:
        raise HTTPException(400, str(exc)) from exc


LOCAL_CLIENTS = ("127.0.0.1", "::1")


@router.get("/browse")
def browse_folders(request: Request, path: str = Query(""), computer: bool = Query(False)) -> dict:
    """The folders of the computer the server runs on, for the folder browser of the setup and settings pages. Only for requests from this computer: if the server
    is reachable from elsewhere, nobody else gets to list its folders."""
    if request.client is None or request.client.host not in LOCAL_CLIENTS:
        raise HTTPException(403, "The folder browser is only available on the computer the server runs on.")
    return setup.browse(path, computer)
