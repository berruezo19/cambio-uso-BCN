"""Catastro (Sede Electrónica del Catastro): datos públicos de todos los inmuebles de una finca.

Una sola consulta con la referencia de 14 caracteres (la parcela) devuelve cada inmueble de la finca con su
dirección, planta, puerta, uso y superficie construida. No se consultan titulares ni valores.
"""
from __future__ import annotations

import re
import time

import httpx

BASE = "https://ovc.catastro.meh.es/OVCServWeb/OVCWcfCallejero"
UA = "Mozilla/5.0 (compatible; CambioUsoBCN/1.0; consulta de datos catastrales publicos)"
SEDE = "https://www1.sedecatastro.gob.es/CYCBienInmueble/OVCListaBienes.aspx?{mun}rc1={pc1}&rc2={pc2}"

TIPOS_VIA = {
    "CL": "Calle", "AV": "Avenida", "PZ": "Plaza", "PS": "Paseo", "PJ": "Pasaje", "RB": "Rambla",
    "TR": "Travesía", "VI": "Vía", "RD": "Ronda", "CR": "Carretera", "BJ": "Bajada", "CM": "Camino",
    "GV": "Gran Vía", "PG": "Polígono", "PQ": "Parque", "JR": "Jardines", "CU": "Cuesta",
}


class CatastroError(Exception):
    pass


def limpiar_rc(rc: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", rc or "").upper()


_cache: dict[tuple, tuple[float, dict]] = {}
CACHE_SEG = 12 * 3600


def _get(client: httpx.Client, path: str, params: dict, tries: int = 6) -> dict:
    """GET al Catastro con reintentos. El servicio corta conexiones a menudo (ReadError, RemoteProtocolError):
    cada intento abre una conexión nueva (Connection: close) y las respuestas buenas se guardan 12 h."""
    key = (path, tuple(sorted(params.items())))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SEG:
        return hit[1]
    last = ""
    for i in range(tries):
        try:
            r = client.get(f"{BASE}/{path}", params=params, headers={"Connection": "close"})
            if r.status_code == 200:
                data = r.json()
                _cache[key] = (time.time(), data)
                if len(_cache) > 2000:
                    _cache.pop(next(iter(_cache)))
                return data
            last = f"HTTP {r.status_code}"
        except (httpx.HTTPError, ValueError) as e:
            last = type(e).__name__
        if i < tries - 1:
            time.sleep(min(1 + i, 4))
    raise CatastroError(f"El Catastro no respondió ({last}). Prueba de nuevo en unos minutos.")


def planta(pt: str) -> tuple[float | None, str]:
    """Código de planta del Catastro -> (número aproximado, tipo)."""
    s = (pt or "").strip().upper()
    if s in {"", "--"}:
        return None, "desconocida"
    if s in {"EN", "ENT", "E"}:
        return 0.5, "entresuelo"
    if s in {"PR", "PRL", "PPL"}:
        return 1.0, "principal"
    if s in {"BJ", "BX", "PB", "B", "0", "00", "LO", "LC"}:
        return 0.0, "baja"
    if s in {"AT", "ATC", "SA", "SAT", "SOB"}:
        return 99.0, "atico"
    if s in {"SS", "SM"}:
        return -0.5, "semisotano"
    if s.startswith("-") or s in {"ST", "S1", "S2", "S3", "SO", "SOT"}:
        return -1.0, "sotano"
    m = re.match(r"^0*(\d+)$", s)
    if m:
        n = float(m.group(1))
        return n, "baja" if n == 0 else "planta"
    return None, "desconocida"


def sobre_rasante(pt: str) -> bool | None:
    """True / False, o None si el código de planta no se reconoce."""
    _, tipo = planta(pt)
    if tipo == "desconocida":
        return None
    return tipo not in {"sotano", "semisotano"}


def _num(v) -> float | None:
    s = str(v or "").strip().replace(".", "").replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return None


def _inmueble(item: dict) -> dict:
    rc = item.get("rc") or (item.get("idbi") or {}).get("rc") or {}
    dt = item.get("dt") or {}
    lourb = ((dt.get("locs") or {}).get("lous") or {}).get("lourb") or {}
    d = lourb.get("dir") or {}
    li = lourb.get("loint") or {}
    debi = item.get("debi") or {}
    tv = (d.get("tv") or "").strip()
    pt = str(li.get("pt") or "").strip()
    return {
        "rc": "".join(rc.get(k, "") for k in ("pc1", "pc2", "car", "cc1", "cc2")),
        "tipo_via": TIPOS_VIA.get(tv, tv),
        "calle": (d.get("nv") or "").strip().title(),
        "numero": str(d.get("pnp") or "").strip(),
        "escalera": str(li.get("es") or "").strip(),
        "planta": pt,
        "puerta": str(li.get("pu") or "").strip(),
        "cp": str(lourb.get("dp") or "").strip(),
        "municipio": (dt.get("nm") or "").strip(),
        # códigos del Catastro (delegación y municipio) para el enlace a la Sede
        "cod_del": str((dt.get("loine") or {}).get("cp") or "").strip(),
        "cod_mun": str(dt.get("cmc") or "").strip(),
        "uso": (debi.get("luso") or "").strip(),
        "m2": _num(debi.get("sfc")),
        "anio": int(debi["ant"]) if str(debi.get("ant", "")).strip().isdigit() else None,
        "sobre_rasante": sobre_rasante(pt),
    }


def inmuebles_finca(client: httpx.Client, rc14: str) -> list[dict]:
    data = _get(client, "COVCCallejero.svc/json/Consulta_DNPRC", {"RefCat": rc14})
    res = data.get("consulta_dnprcResult") or {}
    errs = res.get("lerr") or []
    if isinstance(errs, dict):
        errs = errs.get("err") or [errs]
    if isinstance(errs, dict):
        errs = [errs]
    if res.get("bico"):
        return [_inmueble(res["bico"].get("bi") or {})]
    items = (res.get("lrcdnp") or {}).get("rcdnp") or []
    if isinstance(items, dict):
        items = [items]
    if not items:
        msg = "; ".join(str(e.get("des", "")) for e in errs if isinstance(e, dict)) or "Referencia no encontrada"
        raise CatastroError(f"Catastro: {msg}.")
    return [_inmueble(i) for i in items]


def desglose(client: httpx.Client, inm: dict) -> list[dict]:
    """Detalle de un inmueble: cada construcción (vivienda, comercio, elementos comunes, terraza...) con su planta,
    puerta y superficie. Sirve para separar zonas comunes y terrazas, y para los edificios sin división horizontal
    (un solo inmueble con planta «OD»), donde cada construcción es una vivienda o local distinto."""
    data = _get(client, "COVCCallejero.svc/json/Consulta_DNPRC", {"RefCat": inm["rc"]})
    lcons = ((data.get("consulta_dnprcResult") or {}).get("bico") or {}).get("lcons") or []
    if isinstance(lcons, dict):
        lcons = [lcons]
    sin_division = inm["sobre_rasante"] is None
    out = []
    for c in lcons:
        li = ((c.get("dt") or {}).get("lourb") or {}).get("loint") or {}
        lcd = (c.get("lcd") or "").strip()
        comunes = "COMUN" in lcd.upper()
        pt = str(li.get("pt") or "").strip() or ("" if comunes else inm["planta"])
        out.append({
            **inm,
            "escalera": str(li.get("es") or "").strip() or inm["escalera"],
            "planta": pt, "puerta": str(li.get("pu") or "").strip() or ("" if comunes else inm["puerta"]),
            "uso": lcd.capitalize(),
            "m2": _num((c.get("dfcons") or {}).get("stl")),
            # los elementos comunes no indican planta: se cuentan sobre rasante, como en la ficha del inmueble
            "sobre_rasante": True if comunes and not pt else sobre_rasante(pt),
            "desglose": sin_division,   # cada vivienda del desglose cuenta como una vivienda
            "detalle": True,
        })
    return out


def coordenadas(client: httpx.Client, rc14: str) -> dict:
    """Centro de la parcela en ETRS89 UTM 31N (EPSG:25831) y dirección con el municipio."""
    data = _get(client, "COVCCoordenadas.svc/json/Consulta_CPMRC", {"SRS": "EPSG:25831", "RefCat": rc14})
    coords = ((data.get("Consulta_CPMRCResult") or {}).get("coordenadas") or {}).get("coord") or []
    if isinstance(coords, dict):
        coords = [coords]
    if not coords:
        raise CatastroError("Catastro: no hay coordenadas para esa referencia.")
    c = coords[0]
    geo = c.get("geo") or {}
    ldt = (c.get("ldt") or "").strip()
    m = re.search(r"\s([A-ZÀ-Ü' .-]+?)\s*\(([A-ZÀ-Ü ]+)\)\s*$", ldt)
    def coord(v):  # aquí el punto es decimal ("441079.96"), no separador de miles
        try:
            return float(str(v).strip())
        except (TypeError, ValueError):
            return None
    return {"x": coord(geo.get("xcen")), "y": coord(geo.get("ycen")), "direccion": ldt,
            "municipio": m.group(1).strip() if m else ""}


def municipio(nombre: str) -> str:
    n = (nombre or "").upper()
    if "GRANOLLERS" in n:
        return "granollers"
    if "FRANQUESES" in n:
        return "franqueses"
    if "BARCELONA" in n:
        return "barcelona"
    return ""


def url_sede(rc14: str, cod_del: str = "", cod_mun: str = "") -> str:
    mun = f"del={int(cod_del)}&muni={int(cod_mun)}&" if cod_del.isdigit() and cod_mun.isdigit() else ""
    return SEDE.format(mun=mun, pc1=rc14[:7], pc2=rc14[7:14])


def es_vivienda(uso: str) -> bool:
    u = (uso or "").strip().lower()
    return u.startswith("residencial") or u.startswith("vivienda")


WMS = "https://ovc.catastro.meh.es/Cartografia/WMS/ServidorWMS.aspx"


def plano(client: httpx.Client, x: float, y: float, radio: float = 70, px: int = 800, tries: int = 4) -> bytes | None:
    """Plano catastral (PNG) centrado en el punto (ETRS89 UTM 31N). None si el Catastro no lo da."""
    params = {"SERVICE": "WMS", "VERSION": "1.1.1", "REQUEST": "GetMap", "LAYERS": "Catastro", "STYLES": "",
              "SRS": "EPSG:25831", "BBOX": f"{x - radio:.1f},{y - radio:.1f},{x + radio:.1f},{y + radio:.1f}",
              "WIDTH": str(px), "HEIGHT": str(px), "FORMAT": "image/png"}
    key = ("WMS", tuple(sorted(params.items())))
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < CACHE_SEG:
        return hit[1]
    for i in range(tries):
        try:
            r = client.get(WMS, params=params, headers={"Connection": "close", "Accept": "image/png"})
            if r.status_code == 200 and r.content[:4] == b"\x89PNG":
                _cache[key] = (time.time(), r.content)
                return r.content
        except httpx.HTTPError:
            pass
        if i < tries - 1:
            time.sleep(1 + i)
    return None


def utm_a_latlon(x: float, y: float, huso: int = 31) -> tuple[float, float]:
    """ETRS89 UTM (hemisferio norte) -> latitud y longitud (grados)."""
    import math
    a, f, k0 = 6378137.0, 1 / 298.257222101, 0.9996
    e2 = f * (2 - f)
    ep2 = e2 / (1 - e2)
    xx, m = x - 500000.0, y / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2 ** 2 / 64 - 5 * e2 ** 3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))
    p1 = (mu + (3 * e1 / 2 - 27 * e1 ** 3 / 32) * math.sin(2 * mu) + (21 * e1 ** 2 / 16 - 55 * e1 ** 4 / 32) * math.sin(4 * mu)
          + (151 * e1 ** 3 / 96) * math.sin(6 * mu) + (1097 * e1 ** 4 / 512) * math.sin(8 * mu))
    n1 = a / math.sqrt(1 - e2 * math.sin(p1) ** 2)
    t1, c1 = math.tan(p1) ** 2, ep2 * math.cos(p1) ** 2
    r1 = a * (1 - e2) / (1 - e2 * math.sin(p1) ** 2) ** 1.5
    d = xx / (n1 * k0)
    lat = p1 - (n1 * math.tan(p1) / r1) * (d ** 2 / 2 - (5 + 3 * t1 + 10 * c1 - 4 * c1 ** 2 - 9 * ep2) * d ** 4 / 24
                                           + (61 + 90 * t1 + 298 * c1 + 45 * t1 ** 2 - 252 * ep2 - 3 * c1 ** 2) * d ** 6 / 720)
    lon = (d - (1 + 2 * t1 + c1) * d ** 3 / 6 + (5 - 2 * c1 + 28 * t1 - 3 * c1 ** 2 + 8 * ep2 + 24 * t1 ** 2) * d ** 5 / 120) / math.cos(p1)
    return math.degrees(lat), (huso - 1) * 6 - 180 + 3 + math.degrees(lon)
