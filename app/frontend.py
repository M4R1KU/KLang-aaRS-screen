"""Serves the built SolidJS app (frontend/dist, made by `npm run build` in frontend/).

The app is a client-routed single page: every address that is not an API route, a download or a built file answers with index.html and the
router in the browser picks the page. The built files (hashed, so they can be cached for ever) are served from /assets. Without a build the
server says what to do instead.
"""

from __future__ import annotations

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles

from core.paths import FRONTEND_DIST

# addresses that belong to the server: a wrong one is a 404, not the app
SERVER_PREFIXES = ("api/", "assets/", "structures/", "boltz/")


def mount_frontend(app: FastAPI) -> bool:
    """Mount the built frontend; False when there is no build (the server then says how to make one)."""
    index = FRONTEND_DIST / "index.html"
    built = index.is_file()
    if built:
        app.mount("/assets", StaticFiles(directory=str(FRONTEND_DIST / "assets")), name="frontend-assets")

    @app.get("/{path:path}", include_in_schema=False)
    def frontend_page(path: str):
        if path.startswith(SERVER_PREFIXES) or path.endswith((".pdf", ".csv")):
            raise HTTPException(404, "Not found")
        if not built:
            return PlainTextResponse("The frontend is not built: run `npm install` and `npm run build` in frontend/ (or `npm run dev` for development).", status_code=503)
        file = (FRONTEND_DIST / path).resolve()
        if path and FRONTEND_DIST.resolve() in file.parents and file.is_file():  # favicon, robots.txt ...
            return FileResponse(file)
        # the build is read on every request, so `npm run build` takes effect without restarting the server
        return FileResponse(index, headers={"Cache-Control": "no-cache"})

    return built
