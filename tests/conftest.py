import os
import sys
import tempfile

_tmp = tempfile.mkdtemp()
os.environ["SQLITE_PATH"] = os.path.join(_tmp, "usuarios.db")
os.environ.pop("DATABASE_URL", None)
os.environ["INVITE_CODE"] = "PRUEBA1"
sys.path.insert(0, os.path.dirname(__file__))

from fastapi.testclient import TestClient  # noqa: E402

_n = [0]


def cliente(registrar: bool = True) -> TestClient:
    """Cliente de pruebas con una cuenta nueva ya iniciada."""
    from app.main import app
    c = TestClient(app)
    if registrar:
        _n[0] += 1
        csrf = _csrf(c, "/registro")
        r = c.post("/registro", data={"nombre": "Prueba", "email": f"u{_n[0]}@ejemplo.com", "password": "clave-segura",
                                      "password2": "clave-segura", "codigo": "PRUEBA1", "csrf": csrf})
        assert r.status_code == 200 and "Crear cuenta" not in r.text, r.text[:500]
    return c


def _csrf(c: TestClient, path: str) -> str:
    import re
    return re.search(r'name="csrf" value="([^"]+)"', c.get(path).text).group(1)
