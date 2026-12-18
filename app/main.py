from __future__ import annotations

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse

from app.frontend import mount_frontend
from app.routers import (
    boltz_downloads,
    master,
    plates,
    reports,
    runs,
    substrates,
    synthetases,
    ui_admin,
    ui_dashboard,
    ui_atlas,
    ui_mutation_map,
    ui_plasmids,
    ui_plate_editor,
    ui_plates,
    ui_references,
    ui_runs,
    ui_settings,
    ui_setup,
    ui_substrates,
    ui_synthetases,
)
from core import setup
from core.paths import substrate_structures_dir
from core.version import __version__
from core.user_config import ConfigError

app = FastAPI(title="KLang aaRS Screen")


# What is served while the settings (name, initials, data folder) are not complete: the frontend, which then shows the setup page, and these.
OPEN_WHILE_SETUP = ("/api/health", "/api/ui/setup", "/api/ui/setup/browse")
DATA_PREFIXES = ("/api/", "/structures/", "/boltz/")  # (and the PDF reports of /runs/..., see needs_setup)


def needs_setup(path: str) -> bool:
    """Whether the request reads or writes data: those wait for the setup."""
    if path in OPEN_WHILE_SETUP:
        return False
    return path.startswith(DATA_PREFIXES) or (path.startswith("/runs/") and path.endswith(".pdf"))


@app.middleware("http")
async def require_setup(request: Request, call_next):
    if needs_setup(request.url.path) and not setup.is_complete():
        return JSONResponse({"detail": "The setup is not finished: enter your name, initials and the data folder first.", "setup_required": True}, status_code=503)
    return await call_next(request)


@app.exception_handler(ConfigError)
async def settings_unusable(_request: Request, exc: ConfigError):
    """The data folder is set but not there (e.g. the network drive is not connected): say so; reloading the page shows the setup."""
    return JSONResponse({"detail": str(exc), "setup_required": True}, status_code=503)


@app.get("/structures/{name:path}", include_in_schema=False)
def substrate_structure(name: str):
    """The substrate drawings (SVG) of the data folder. The folder is looked up on each request: the data folder can change while the app runs."""
    base = substrate_structures_dir().resolve()
    path = (base / name).resolve()
    if base not in path.parents or not path.is_file():
        raise HTTPException(404, "Not found")
    return FileResponse(path)


# the JSON API (/api/...): the resources, and the page data the SolidJS frontend reads (/api/ui/...)
app.include_router(synthetases.router)
app.include_router(master.router)
app.include_router(substrates.router)
app.include_router(plates.router)
app.include_router(runs.router)
app.include_router(ui_synthetases.router)
app.include_router(ui_substrates.router)
app.include_router(ui_plate_editor.router)
app.include_router(ui_plates.router)
app.include_router(ui_runs.router)
app.include_router(ui_references.router)
app.include_router(ui_atlas.router)
app.include_router(ui_mutation_map.router)
app.include_router(ui_admin.router)
app.include_router(ui_dashboard.router)
app.include_router(ui_plasmids.router)
app.include_router(ui_setup.router)
app.include_router(ui_settings.router)
# downloads
app.include_router(boltz_downloads.router)
app.include_router(reports.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "app": "klang-aars-screen", "version": __version__}


mount_frontend(app)  # the SolidJS app: every other address (last, so it never shadows a route above)
