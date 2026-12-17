from __future__ import annotations

from pathlib import Path

import os
import secrets

from fastapi import FastAPI, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware

from . import auth
from .analisis import analizar
from .analisis import MUNICIPIOS_MUC
from .calificaciones import tabla

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Propia · Cambio de uso", docs_url=None, redoc_url=None)
app.mount("/static", StaticFiles(directory=STATIC), name="static")
app.include_router(auth.router)
app.add_middleware(BaseHTTPMiddleware, dispatch=auth.proteger)
app.add_middleware(SessionMiddleware, secret_key=os.environ.get("SESSION_SECRET") or os.environ.get("SECRET_KEY") or secrets.token_hex(32),
                   session_cookie="cambio_sesion", max_age=60 * 60 * 24 * 30, same_site="lax",
                   https_only=os.environ.get("SESSION_HTTPS_ONLY") == "1")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/analisis")
async def api_analisis(rc: str = Query(..., max_length=40)):
    res = await run_in_threadpool(analizar, rc)
    return JSONResponse(res, status_code=400 if "error" in res else 200)


@app.get("/calificaciones")
def pagina_calificaciones():
    return FileResponse(STATIC / "calificaciones.html")


@app.get("/api/calificaciones")
def api_calificaciones(municipio: str = "barcelona"):
    cfg = MUNICIPIOS_MUC.get(municipio.lower())
    return cfg.tabla() if cfg else tabla()


@app.get("/salud")
def salud():
    return {"ok": True}
