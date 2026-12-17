from app.auth import cargar_usuarios
from conftest import _csrf, cliente


def test_formato_users_como_fi_on():
    assert cargar_usuarios("Usuario 1:contraseña1; Usuario 2:con:dos ;;") == {"Usuario 1": "contraseña1", "Usuario 2": "con:dos"}


def test_sin_sesion_redirige_y_api_401():
    c = cliente(entrar=False)
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"].startswith("/login")
    assert c.get("/api/analisis?rc=x").status_code == 401
    assert c.get("/static/app.css").status_code == 200
    assert c.get("/salud").status_code == 200


def test_login_incorrecto_y_logout():
    c = cliente(entrar=False)
    r = c.post("/login", data={"u": "Prueba", "p": "mala", "csrf": _csrf(c)})
    assert r.status_code == 401 and "incorrectos" in r.text
    c = cliente(u="ana lópez", p="otra:clave")  # el usuario no distingue mayúsculas
    assert c.get("/api/yo").json() == {"nombre": "Ana López"}
    assert c.get("/", follow_redirects=False).status_code == 200
    c.post("/logout")
    assert c.get("/", follow_redirects=False).status_code == 303
