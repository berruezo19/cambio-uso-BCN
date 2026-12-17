"""Usuarios y ajustes. PostgreSQL si hay DATABASE_URL (p. ej. Neon); si no, SQLite local."""
from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

URL = os.environ.get("DATABASE_URL", "").strip()
ES_PG = URL.startswith(("postgres://", "postgresql://"))
SQLITE = os.environ.get("SQLITE_PATH", str(Path(__file__).resolve().parent.parent / "data" / "usuarios.db"))
_lock = threading.Lock()

ESQUEMA = """
CREATE TABLE IF NOT EXISTS cu_usuarios (
  id {pk},
  email TEXT NOT NULL UNIQUE,
  nombre TEXT NOT NULL DEFAULT '',
  hash TEXT NOT NULL,
  activo BOOLEAN NOT NULL DEFAULT TRUE,
  admin BOOLEAN NOT NULL DEFAULT FALSE,
  creado TEXT NOT NULL,
  ultimo_acceso TEXT
);
CREATE TABLE IF NOT EXISTS cu_ajustes (
  clave TEXT PRIMARY KEY,
  valor TEXT NOT NULL
);
"""


def ahora() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@contextmanager
def conexion():
    if ES_PG:
        import psycopg
        url = URL.replace("postgres://", "postgresql://", 1)
        with psycopg.connect(url, connect_timeout=15) as con:
            yield con
    else:
        Path(SQLITE).parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            con = sqlite3.connect(SQLITE)
            try:
                yield con
                con.commit()
            finally:
                con.close()


def _sql(q: str) -> str:
    return q.replace("?", "%s") if ES_PG else q


def ejecutar(q: str, params: tuple = ()) -> None:
    with conexion() as con:
        con.execute(_sql(q), params)


def filas(q: str, params: tuple = ()) -> list[dict]:
    with conexion() as con:
        cur = con.execute(_sql(q), params)
        cols = [c[0] for c in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def fila(q: str, params: tuple = ()) -> dict | None:
    r = filas(q, params)
    return r[0] if r else None


def iniciar() -> None:
    pk = "SERIAL PRIMARY KEY" if ES_PG else "INTEGER PRIMARY KEY AUTOINCREMENT"
    with conexion() as con:
        for stmt in ESQUEMA.format(pk=pk).split(";"):
            if stmt.strip():
                con.execute(stmt)


def ajuste(clave: str, defecto: str = "") -> str:
    r = fila("SELECT valor FROM cu_ajustes WHERE clave = ?", (clave,))
    return r["valor"] if r else defecto


def guardar_ajuste(clave: str, valor: str) -> None:
    if ES_PG:
        ejecutar("INSERT INTO cu_ajustes (clave, valor) VALUES (?, ?) "
                 "ON CONFLICT (clave) DO UPDATE SET valor = EXCLUDED.valor", (clave, valor))
    else:
        ejecutar("INSERT OR REPLACE INTO cu_ajustes (clave, valor) VALUES (?, ?)", (clave, valor))
