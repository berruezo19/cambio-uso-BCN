import os
import sys

os.environ["USERS"] = "Prueba:clave-segura;Ana López:otra:clave"
sys.path.insert(0, os.path.dirname(__file__))

from fastapi.testclient import TestClient  # noqa: E402


def _csrf(c: TestClient) -> str:
    import re
    return re.search(r'name="csrf" value="([^"]+)"', c.get("/login").text).group(1)


def cliente(entrar: bool = True, u: str = "Prueba", p: str = "clave-segura") -> TestClient:
    """Cliente de pruebas con la sesión ya iniciada."""
    from app.main import app
    c = TestClient(app)
    if entrar:
        r = c.post("/login", data={"u": u, "p": p, "csrf": _csrf(c)}, follow_redirects=False)
        assert r.status_code == 303, r.text[:300]
    return c
