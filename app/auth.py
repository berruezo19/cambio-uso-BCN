"""Acceso como en Fi-On: usuarios en la variable de entorno USERS ("Usuario 1:contraseña1;Usuario 2:contraseña2")."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from html import escape
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

router = APIRouter()
PUBLICAS = ("/static/", "/login", "/salud", "/favicon")


def cargar_usuarios(texto: str | None = None) -> dict[str, str]:
    texto = os.environ.get("USERS", "") if texto is None else texto
    users = {}
    for parte in texto.split(";"):
        parte = parte.strip()
        if ":" in parte:
            u, pw = parte.split(":", 1)
            if u.strip():
                users[u.strip()] = pw
    return users


USERS = cargar_usuarios()
if not USERS:
    print("Aviso: no hay usuarios en USERS; nadie podrá entrar.")


def _igual(a: str, b: str) -> bool:
    return hmac.compare_digest(hashlib.sha256(a.encode()).digest(), hashlib.sha256(b.encode()).digest())


def _buscar(nombre: str) -> str | None:
    """Nombre exacto del usuario (sin distinguir mayúsculas)."""
    n = nombre.strip().lower()
    return next((u for u in USERS if u.lower() == n), None)


def usuario(request: Request) -> str | None:
    u = request.session.get("u")
    if u and u in USERS:
        return u
    if u:
        request.session.clear()  # si se borra el usuario de USERS, se cierra su sesión
    return None


def csrf(request: Request) -> str:
    t = request.session.get("csrf")
    if not t:
        t = request.session["csrf"] = secrets.token_urlsafe(24)
    return t


_fallos: dict[str, list[float]] = {}


def _bloqueado(k: str) -> bool:
    t = time.time()
    _fallos[k] = [x for x in _fallos.get(k, []) if t - x < 900]
    return len(_fallos[k]) >= 8


async def proteger(request: Request, call_next):
    path = request.url.path
    if path.startswith(PUBLICAS) or usuario(request):
        return await call_next(request)
    if path.startswith("/api/"):
        return JSONResponse({"error": "Tienes que iniciar sesión."}, status_code=401)
    dest = path + (f"?{request.url.query}" if request.url.query else "")
    return RedirectResponse(f"/login?next={quote(dest)}", status_code=303)


def _siguiente(n: str) -> str:
    return n if n.startswith("/") and not n.startswith("//") else "/"


# ---------- plantillas ----------
HEAD = """<!doctype html><html lang="es"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex,nofollow">
<title>{titulo} · Propia Cambio de uso</title>
<link rel="icon" href="/static/favicon.svg" type="image/svg+xml">
<link rel="apple-touch-icon" href="/static/apple-touch-icon.png">
<link rel="manifest" href="/static/manifest.webmanifest">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Plus+Jakarta+Sans:wght@400;500;600;700;800&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/static/app.css?v=2"><link rel="stylesheet" href="/static/cambio.css?v=3">
</head><body>"""
FOOT = """<footer class="site-foot"><span>© 2026 Propia Real Estate</span><span>·</span><a href="https://propiarealestate.es" target="_blank" rel="noopener">propiarealestate.es</a><span>·</span><span>Herramienta interna</span></footer></body></html>"""
BRAND = """<div class="brand brand-lg"><img src="/static/logo.svg" alt="" class="brand-logo"><span class="brand-name">Propia</span><span class="brand-sub">Cambio de uso</span></div>"""


def _flash(msg: str, error: bool = True) -> str:
    return f'<div class="flash{" error" if error else ""}">{escape(msg)}</div>' if msg else ""


def _pagina_acceso(titulo: str, cuerpo: str) -> HTMLResponse:
    return HTMLResponse(HEAD.format(titulo=escape(titulo)) +
                        f'<main class="wrap"><div class="login">{BRAND}{cuerpo}</div></main>' + FOOT)


def _pagina_login(request: Request, nombre: str = "", nxt: str = "/", msg: str = "", status: int = 200):
    cuerpo = f"""{_flash(msg)}
  <div class="panel"><h2>Iniciar sesión</h2>
    <form method="post" action="/login">
      <input type="hidden" name="csrf" value="{csrf(request)}"><input type="hidden" name="next" value="{escape(nxt)}">
      <div class="field"><label>Usuario</label><input name="u" value="{escape(nombre)}" required autofocus autocomplete="username"></div>
      <div class="field"><label>Contraseña</label><input name="p" type="password" required autocomplete="current-password"></div>
      <button class="btn primary" style="width:100%;justify-content:center">Entrar</button>
    </form></div>
  <p class="muted small">Acceso solo para usuarios autorizados. Si no tienes usuario, pídeselo a Propia.</p>"""
    html = HEAD.format(titulo="Acceso") + f'<main class="wrap"><div class="login">{BRAND}{cuerpo}</div></main>' + FOOT
    return HTMLResponse(html, status_code=status)


@router.get("/login", response_class=HTMLResponse)
def login_get(request: Request, next: str = "/"):
    if usuario(request):
        return RedirectResponse(_siguiente(next), status_code=303)
    return _pagina_login(request, nxt=_siguiente(next))


@router.post("/login")
def login_post(request: Request, u: str = Form(""), p: str = Form(""), next: str = Form("/"),
               csrf_t: str = Form("", alias="csrf")):
    nxt = _siguiente(next)
    if not csrf_t or not hmac.compare_digest(csrf_t, request.session.get("csrf", "")):
        return _pagina_login(request, u, nxt, "La sesión ha caducado. Vuelve a intentarlo.", 400)
    k = request.client.host if request.client else "?"
    if _bloqueado(k):
        return _pagina_login(request, u, nxt, "Demasiados intentos. Espera 15 minutos y vuelve a probar.", 429)
    nombre = _buscar(u)
    if not nombre or not _igual(p, USERS[nombre]):
        _fallos.setdefault(k, []).append(time.time())
        return _pagina_login(request, u, nxt, "Usuario o contraseña incorrectos.", 401)
    _fallos.pop(k, None)
    request.session.clear()
    request.session["u"] = nombre
    return RedirectResponse(nxt, status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@router.get("/api/yo")
def yo(request: Request):
    return {"nombre": usuario(request)}
