"""FastAPI-Anwendung: API unter /api, das gebaute Frontend (SPA) unter /."""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from .api import (auth, backup, calendar, companies, customers, defects, devices, export, imports, legend,
                  legend_tools, overview, photos, projects, protocol)
from .config import get_settings
from .core.middleware import BodySizeLimitMiddleware, CSRFMiddleware, SecurityHeadersMiddleware
from .db import engine

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    if settings.environment != "test":
        from .services.bootstrap import bootstrap

        bootstrap()
        from .services.analysis import recover_stale

        recover_stale()
        from .services.due import start_reminder_thread

        start_reminder_thread()
    yield


app = FastAPI(
    title="LegendenHelper",
    version=get_settings().app_version,
    lifespan=lifespan,
    docs_url="/api/docs" if settings.is_dev else None,
    redoc_url=None,
    openapi_url="/api/openapi.json" if settings.is_dev else None,
)

# Reihenfolge: zuletzt hinzugefügt = zuerst ausgeführt
app.add_middleware(CSRFMiddleware)
app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_upload_mb * 1024 * 1024)
app.add_middleware(SecurityHeadersMiddleware)

app.include_router(auth.router)
app.include_router(companies.router)
app.include_router(projects.router)
app.include_router(legend.router)
app.include_router(imports.router)
app.include_router(protocol.router)
app.include_router(export.router)
app.include_router(backup.router)
app.include_router(devices.router)
app.include_router(customers.router)
app.include_router(photos.router)
app.include_router(defects.router)
app.include_router(overview.router)
app.include_router(legend_tools.router)
app.include_router(calendar.router)


@app.get("/api/health")
def health() -> JSONResponse:
    try:
        with engine.connect() as c:
            c.execute(text("SELECT 1"))
        return JSONResponse({"status": "ok", "version": get_settings().app_version})
    except Exception:  # noqa: BLE001
        return JSONResponse({"status": "db_error"}, status_code=503)


@app.api_route("/api/{path:path}", methods=["GET", "POST", "PUT", "PATCH", "DELETE"], include_in_schema=False)
def api_not_found(path: str) -> JSONResponse:
    return JSONResponse({"detail": "Nicht gefunden."}, status_code=404)


# ---------------------------------------------------------------- Frontend (SPA)
_static = settings.static_dir
if (_static / "index.html").exists():
    if (_static / "assets").exists():
        app.mount("/assets", StaticFiles(directory=_static / "assets"), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def spa(full_path: str):
        candidate = (_static / full_path).resolve()
        if full_path and candidate.is_file() and _static.resolve() in candidate.parents:
            headers = {"Cache-Control": "no-cache"} if full_path in ("sw.js", "manifest.webmanifest") else None
            return FileResponse(candidate, headers=headers)
        return FileResponse(_static / "index.html", headers={"Cache-Control": "no-cache"})
