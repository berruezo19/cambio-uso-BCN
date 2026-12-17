from conftest import _csrf, cliente


def test_sin_sesion_redirige_y_api_401():
    c = cliente(registrar=False)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert c.get("/api/analisis?rc=x").status_code == 401
    assert c.get("/static/app.css").status_code == 200
    assert c.get("/salud").status_code == 200


def test_registro_con_codigo_incorrecto():
    c = cliente(registrar=False)
    r = c.post("/registro", data={"nombre": "X", "email": "x@ejemplo.com", "password": "clave-segura",
                                  "password2": "clave-segura", "codigo": "MAL", "csrf": _csrf(c, "/registro")})
    assert "código de invitación no es correcto" in r.text
    assert c.get("/", follow_redirects=False).status_code == 303


def test_registro_login_logout_y_admin():
    c = cliente()  # el primero (o uno de los primeros) es administrador
    assert c.get("/api/yo").json()["email"].endswith("@ejemplo.com")
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 200
    c.post("/logout")
    assert c.get("/", follow_redirects=False).status_code == 303
    c2 = cliente(registrar=False)
    email = "login@ejemplo.com"
    c2.post("/registro", data={"nombre": "L", "email": email, "password": "clave-segura", "password2": "clave-segura",
                               "codigo": "prueba1", "csrf": _csrf(c2, "/registro")})
    c2.post("/logout")
    r = c2.post("/login", data={"email": email, "password": "mala-clave", "csrf": _csrf(c2, "/login")})
    assert "incorrectos" in r.text
    r = c2.post("/login", data={"email": email.upper(), "password": "clave-segura", "csrf": _csrf(c2, "/login")},
                follow_redirects=False)
    assert r.status_code == 303
    assert c2.get("/api/yo").status_code == 200
    # Un usuario normal no entra en /usuarios
    assert c2.get("/usuarios", follow_redirects=False).status_code == 303


def test_admin_cambia_codigo_y_desactiva():
    from app import db
    c = cliente()
    yo = c.get("/api/yo").json()["email"]
    db.ejecutar("UPDATE cu_usuarios SET admin = ? WHERE email = ?", (True, yo))
    otro = cliente()
    otro_email = otro.get("/api/yo").json()["email"]
    pag = c.get("/usuarios")
    assert pag.status_code == 200 and otro_email in pag.text
    uid = db.fila("SELECT id FROM cu_usuarios WHERE email = ?", (otro_email,))["id"]
    c.post(f"/usuarios/{uid}/activo", data={"csrf": _csrf(c, "/usuarios")})
    assert otro.get("/api/yo").status_code == 401
    c.post("/usuarios/codigo", data={"codigo": "NUEVO9", "csrf": _csrf(c, "/usuarios")})
    assert "NUEVO9" in c.get("/usuarios").text
    db.guardar_ajuste("codigo_invitacion", "PRUEBA1")
