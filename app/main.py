from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, JSONResponse

from .analisis import analizar

STATIC = Path(__file__).parent / "static"
app = FastAPI(title="Cambio de uso BCN", docs_url=None, redoc_url=None)


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


@app.get("/api/analisis")
async def api_analisis(rc: str = Query(..., max_length=40)):
    res = await run_in_threadpool(analizar, rc)
    return JSONResponse(res, status_code=400 if "error" in res else 200)


@app.get("/salud")
def salud():
    return {"ok": True}
