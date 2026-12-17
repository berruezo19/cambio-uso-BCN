"""Acceso: registro con código de invitación, inicio de sesión y administración de usuarios."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
import secrets
import time
from html import escape
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse

from . import db

router = APIRouter()
ADMIN_EMAILS = {e.strip().lower() for e in os.environ.get("ADMIN_EMAILS", "").split(",") if e.strip()}
MIN_PW = 8
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PUBLICAS = ("/static/", "/login", "/registro", "/salud", "/favicon")


# ---------- contraseñas ----------
def hash_pw(pw: str) -> str:
    sal = secrets.token_bytes(16)
    h = hashlib.scrypt(pw.encode(), salt=sal, n=2**14, r=8, p=1, dklen=32)
    return f"scrypt${sal.hex()}${h.hex()}"


def check_pw(pw: str, guardado: str) -> bool:
    try:
        _, sal, h = guardado.split("$")
        calc = hashlib.scrypt(pw.encode(), salt=bytes.fromhex(sal), n=2**14, r=8, p=1, dklen=32)
        return hmac.compare_digest(calc.hex(), h)
    except (ValueError, TypeError):
        return False


# ---------- código de invitación ----------
def codigo_invitacion() -> str:
    c = db.ajuste("codigo_invitacion")
    if not c:
        c = os.environ.get("INVITE_CODE", "").strip() or secrets.token_hex(3).upper()
        db.guardar_ajuste("codigo_invitacion", c)
    return c


# ---------- sesión ----------
def usuario(request: Request) -> dict | None:
    uid = request.session.get("uid")
    if not uid:
        return None
    u = db.fila("SELECT id, email, nombre, activo, admin FROM cu_usuarios WHERE id = ?", (uid,))
    if not u or not u["activo"]:
        request.session.clear()
        return None
    u["admin"] = bool(u["admin"])
    return u


def csrf(request: Request) -> str:
    t = request.session.get("csrf")
    if not t:
        t = request.session["csrf"] = secrets.token_urlsafe(24)
    return t


def csrf_ok(request: Request, token: str) -> bool:
    return bool(token) and hmac.compare_digest(token, request.session.get("csrf", ""))


_intentos: dict[str, list[float]] = {}


def _limitado(clave: str, maximo: int = 8, ventana: int = 600) -> bool:
    t = time.time()
    lst = [x for x in _intentos.get(clave, []) if t - x < ventana]
    _intentos[clave] = lst
    return len(lst) >= maximo


def _fallo(clave: str) -> None:
    _intentos.setdefault(clave, []).append(time.time())


async def proteger(request: Request, call_next):
    path = request.url.path
    if path.startswith(PUBLICAS) or path in ("/manifest.webmanifest",):
        return await call_next(request)
    if usuario(request) is None:
        if path.startswith("/api/"):
            return JSONResponse({"error": "Tienes que iniciar sesión."}, status_code=401)
        dest = path + (f"?{request.url.query}" if request.url.query else "")
        return RedirectResponse(f"/login?next={quote(dest)}", status_code=303)
    return await call_next(request)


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


def _form_login(request, email="", nxt="/", msg="", ok=""):
    return _pagina_acceso("Acceso", f"""
  {_flash(msg)}{_flash(ok, False)}
  <div class="panel"><h2>Iniciar sesión</h2>
    <form method="post" action="/login">
      <input type="hidden" name="csrf" value="{csrf(request)}"><input type="hidden" name="next" value="{escape(nxt)}">
      <div class="field"><label>Correo</label><input name="email" type="email" value="{escape(email)}" required autofocus autocomplete="username"></div>
      <div class="field"><label>Contraseña</label><input name="password" type="password" required autocomplete="current-password"></div>
      <button class="btn primary" style="width:100%;justify-content:center">Entrar</button>
    </form></div>
  <p class="muted small">¿No tienes cuenta? <a href="/registro?next={quote(nxt)}">Regístrate con tu código de invitación</a>.</p>""")


def _form_registro(request, nombre="", email="", codigo="", nxt="/", msg=""):
    return _pagina_acceso("Registro", f"""
  {_flash(msg)}
  <div class="panel"><h2>Crear cuenta</h2>
    <form method="post" action="/registro">
      <input type="hidden" name="csrf" value="{csrf(request)}"><input type="hidden" name="next" value="{escape(nxt)}">
      <div class="field"><label>Nombre</label><input name="nombre" value="{escape(nombre)}" required autocomplete="name"></div>
      <div class="field"><label>Correo</label><input name="email" type="email" value="{escape(email)}" required autocomplete="email"></div>
      <div class="field"><label>Contraseña (mínimo {MIN_PW} caracteres)</label><input name="password" type="password" minlength="{MIN_PW}" required autocomplete="new-password"></div>
      <div class="field"><label>Repite la contraseña</label><input name="password2" type="password" minlength="{MIN_PW}" required autocomplete="new-password"></div>
      <div class="field"><label>Código de invitación</label><input name="codigo" value="{escape(codigo)}" required autocomplete="off"></div>
      <button class="btn primary" style="width:100%;justify-content:center">Crear cuenta y entrar</button>
    </form></div>
  <p class="muted small">El código de invitación te lo da Propia. ¿Ya tienes cuenta? <a href="/login?next={quote(nxt)}">Inicia sesión</a>.</p>""")


# ---------- rutas ----------
@router.get("/login", response_class=HTMLResponse)
def login_get(request: Request, next: str = "/"):
    if usuario(request):
        return RedirectResponse(_siguiente(next), status_code=303)
    return _form_login(request, nxt=_siguiente(next))


@router.post("/login")
def login_post(request: Request, email: str = Form(""), password: str = Form(""),
               next: str = Form("/"), csrf_t: str = Form("", alias="csrf")):
    email = email.strip().lower()
    nxt = _siguiente(next)
    if not csrf_ok(request, csrf_t):
        return _form_login(request, email, nxt, "La sesión ha caducado. Vuelve a intentarlo.")
    clave = f"login:{email}"
    if _limitado(clave):
        return _form_login(request, email, nxt, "Demasiados intentos. Espera unos minutos.")
    u = db.fila("SELECT id, hash, activo FROM cu_usuarios WHERE email = ?", (email,))
    if not u or not check_pw(password, u["hash"]):
        _fallo(clave)
        return _form_login(request, email, nxt, "Correo o contraseña incorrectos.")
    if not u["activo"]:
        return _form_login(request, email, nxt, "Tu cuenta está desactivada. Habla con Propia.")
    db.ejecutar("UPDATE cu_usuarios SET ultimo_acceso = ? WHERE id = ?", (db.ahora(), u["id"]))
    request.session.clear()
    request.session["uid"] = u["id"]
    return RedirectResponse(nxt, status_code=303)


@router.get("/registro", response_class=HTMLResponse)
def registro_get(request: Request, next: str = "/"):
    if usuario(request):
        return RedirectResponse(_siguiente(next), status_code=303)
    return _form_registro(request, nxt=_siguiente(next))


@router.post("/registro")
def registro_post(request: Request, nombre: str = Form(""), email: str = Form(""), password: str = Form(""),
                  password2: str = Form(""), codigo: str = Form(""), next: str = Form("/"),
                  csrf_t: str = Form("", alias="csrf")):
    nombre, email, codigo, nxt = nombre.strip()[:80], email.strip().lower()[:120], codigo.strip(), _siguiente(next)

    def error(m):
        return _form_registro(request, nombre, email, codigo, nxt, m)

    if not csrf_ok(request, csrf_t):
        return error("La sesión ha caducado. Vuelve a intentarlo.")
    ip = request.client.host if request.client else "?"
    if _limitado(f"reg:{ip}", maximo=10):
        return error("Demasiados intentos. Espera unos minutos.")
    if not hmac.compare_digest(codigo.upper(), codigo_invitacion().upper()):
        _fallo(f"reg:{ip}")
        return error("El código de invitación no es correcto.")
    if not nombre or not EMAIL_RE.match(email):
        return error("Escribe tu nombre y un correo válido.")
    if len(password) < MIN_PW:
        return error(f"La contraseña debe tener al menos {MIN_PW} caracteres.")
    if password != password2:
        return error("Las dos contraseñas no coinciden.")
    if db.fila("SELECT id FROM cu_usuarios WHERE email = ?", (email,)):
        return error("Ya hay una cuenta con ese correo. Inicia sesión.")
    hay_admin = db.fila("SELECT id FROM cu_usuarios WHERE admin = ?", (True,))
    es_admin = email in ADMIN_EMAILS or (not ADMIN_EMAILS and not hay_admin)
    db.ejecutar("INSERT INTO cu_usuarios (email, nombre, hash, activo, admin, creado, ultimo_acceso) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)", (email, nombre, hash_pw(password), True, es_admin, db.ahora(), db.ahora()))
    u = db.fila("SELECT id FROM cu_usuarios WHERE email = ?", (email,))
    request.session.clear()
    request.session["uid"] = u["id"]
    return RedirectResponse(nxt, status_code=303)


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/login", status_code=303)


@router.get("/api/yo")
def yo(request: Request):
    u = usuario(request)
    return {"nombre": u["nombre"], "email": u["email"], "admin": u["admin"]}


# ---------- administración ----------
def _nav(u: dict, activa: str) -> str:
    def a(href, txt):
        return f'<a href="{href}"{" class=on" if activa == href else ""}>{txt}</a>'
    return f"""<header class="top"><div class="top-in">
  <a class="brand" href="/"><img src="/static/logo.svg" alt="" class="brand-logo"><span class="brand-name">Propia</span><span class="brand-sub">Cambio de uso</span></a>
  <nav class="nav">{a("/", "Análisis")}{a("/calificaciones", "Calificaciones")}{a("/usuarios", "Usuarios")}
  <form method="post" action="/logout" class="nav-out"><button class="btn ghost sm" title="{escape(u["email"])}">Salir</button></form></nav>
</div></header>"""


def _usuarios_html(request: Request, u: dict, msg: str = "", error: bool = False) -> HTMLResponse:
    t = csrf(request)
    lista = db.filas("SELECT id, email, nombre, activo, admin, creado, ultimo_acceso FROM cu_usuarios ORDER BY creado")
    rows = []
    for x in lista:
        yo_mismo = x["id"] == u["id"]

        def boton(accion, txt, cls="ghost"):
            return (f'<form method="post" action="/usuarios/{x["id"]}/{accion}" style="display:inline">'
                    f'<input type="hidden" name="csrf" value="{t}"><button class="btn {cls} sm">{txt}</button></form>')
        acciones = "" if yo_mismo else " ".join([
            boton("activo", "Desactivar" if x["activo"] else "Activar"),
            boton("admin", "Quitar admin" if x["admin"] else "Hacer admin"),
            boton("clave", "Nueva contraseña"),
            boton("borrar", "Borrar", "danger"),
        ])
        estado = ('<span class="b green">Activo</span>' if x["activo"] else '<span class="b red">Desactivado</span>')
        if x["admin"]:
            estado += ' <span class="b amber">Admin</span>'
        rows.append(f"<tr><td>{escape(x['nombre'])}{' (tú)' if yo_mismo else ''}</td><td>{escape(x['email'])}</td>"
                    f"<td>{estado}</td><td>{(x['creado'] or '')[:10]}</td><td>{(x['ultimo_acceso'] or '')[:16].replace('T', ' ')}</td>"
                    f"<td>{acciones}</td></tr>")
    aviso_bd = "" if db.ES_PG else _flash("Sin base de datos externa (DATABASE_URL): los usuarios se borran cada vez que Render actualiza la app.")
    cuerpo = f"""{_nav(u, "/usuarios")}<main class="wrap">
  <div class="hero"><h1>Usuarios</h1><div class="muted small">Quién puede entrar en la app</div></div>
  {aviso_bd}{_flash(msg, error)}
  <div class="panel"><h2>Código de invitación</h2>
    <p>Comparte este código con quien quieras que se registre en <b>/registro</b>:</p>
    <p style="font-size:26px;font-weight:800;letter-spacing:2px">{escape(codigo_invitacion())}</p>
    <form method="post" action="/usuarios/codigo" class="search codigo">
      <input type="hidden" name="csrf" value="{t}">
      <input name="codigo" placeholder="Nuevo código (vacío = uno al azar)" maxlength="40" autocomplete="off">
      <button class="btn">Cambiar código</button></form>
    <p class="muted small">Al cambiarlo, el anterior deja de servir para registrarse. Las cuentas ya creadas siguen funcionando.</p></div>
  <div class="panel"><h2>{len(lista)} usuarios</h2><div class="tbl-wrap"><table class="tbl">
    <thead><tr><th>Nombre</th><th>Correo</th><th>Estado</th><th>Alta</th><th>Último acceso</th><th></th></tr></thead>
    <tbody>{"".join(rows)}</tbody></table></div></div>
</main>"""
    return HTMLResponse(HEAD.format(titulo="Usuarios") + cuerpo + FOOT)


def _admin(request: Request) -> dict | None:
    u = usuario(request)
    return u if u and u["admin"] else None


@router.get("/usuarios", response_class=HTMLResponse)
def usuarios_get(request: Request):
    u = _admin(request)
    if not u:
        return RedirectResponse("/", status_code=303)
    return _usuarios_html(request, u)


@router.post("/usuarios/codigo")
def usuarios_codigo(request: Request, codigo: str = Form(""), csrf_t: str = Form("", alias="csrf")):
    u = _admin(request)
    if not u or not csrf_ok(request, csrf_t):
        return RedirectResponse("/", status_code=303)
    nuevo = re.sub(r"\s+", "", codigo)[:40] or secrets.token_hex(3).upper()
    db.guardar_ajuste("codigo_invitacion", nuevo)
    return _usuarios_html(request, u, "Código de invitación cambiado.")


@router.post("/usuarios/{uid}/{accion}")
def usuarios_accion(request: Request, uid: int, accion: str, csrf_t: str = Form("", alias="csrf")):
    u = _admin(request)
    if not u or not csrf_ok(request, csrf_t):
        return RedirectResponse("/", status_code=303)
    x = db.fila("SELECT id, email, activo, admin FROM cu_usuarios WHERE id = ?", (uid,))
    if not x or x["id"] == u["id"]:
        return _usuarios_html(request, u, "No se puede hacer eso.", True)
    if accion == "activo":
        db.ejecutar("UPDATE cu_usuarios SET activo = ? WHERE id = ?", (not x["activo"], uid))
        msg = f"{x['email']}: {'desactivado' if x['activo'] else 'activado'}."
    elif accion == "admin":
        db.ejecutar("UPDATE cu_usuarios SET admin = ? WHERE id = ?", (not x["admin"], uid))
        msg = f"{x['email']}: {'ya no es' if x['admin'] else 'ahora es'} administrador."
    elif accion == "clave":
        nueva = secrets.token_urlsafe(8)
        db.ejecutar("UPDATE cu_usuarios SET hash = ? WHERE id = ?", (hash_pw(nueva), uid))
        msg = f"Nueva contraseña de {x['email']}: {nueva}  (pásasela; podrá entrar con ella)"
    elif accion == "borrar":
        db.ejecutar("DELETE FROM cu_usuarios WHERE id = ?", (uid,))
        msg = f"{x['email']}: borrado."
    else:
        return _usuarios_html(request, u, "Acción desconocida.", True)
    return _usuarios_html(request, u, msg)
