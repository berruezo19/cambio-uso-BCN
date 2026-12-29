from __future__ import annotations

from pathlib import Path

import asyncio
import os
import secrets

from fastapi import FastAPI, Query
from fastapi.concurrency import run_in_threadpool
from fastapi import Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.middleware.sessions import SessionMiddleware

from . import auth, informe
from .catastro import limpiar_rc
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


@app.get("/api/informe")
async def api_informe(request: Request, rc: str = Query(..., max_length=40)):
    """Informe de viabilidad en PDF con el mismo análisis que la pantalla, más la localización y el plano."""
    rc_l = limpiar_rc(rc)
    res, loc = await asyncio.gather(run_in_threadpool(analizar, rc_l),
                                    run_in_threadpool(informe.localizacion, rc_l[:14]))
    if "error" in res:
        return JSONResponse(res, status_code=400)
    pdf = await run_in_threadpool(informe.generar, res, loc, auth.usuario(request) or "")
    nombre = f"informe-cambio-uso-{res['rc']}.pdf"
    return Response(pdf, media_type="application/pdf",
                    headers={"Content-Disposition": f'attachment; filename="{nombre}"'})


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
