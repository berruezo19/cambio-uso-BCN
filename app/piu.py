"""PIU, Portal d'Informació Urbanística de l'Ajuntament de Barcelona (servicios públicos del propio portal)."""
from __future__ import annotations

import httpx

BASE = "https://ajuntament.barcelona.cat/informaciourbanistica/cerca/service"
WEB = "https://ajuntament.barcelona.cat/informaciourbanistica/cerca/es/fitxa/{rc}/--/--/pa/"
UA = "Mozilla/5.0 (compatible; CambioUsoBCN/1.0)"
CLAVES_VALIDAS = {"13a", "13b"}


class PIUError(Exception):
    pass


def _get(client: httpx.Client, path: str) -> dict:
    try:
        r = client.get(f"{BASE}/{path}", params={"format": "json"})
    except httpx.HTTPError as e:
        raise PIUError(f"El PIU no respondió ({type(e).__name__}).") from e
    if r.status_code != 200 or not r.text.strip():
        raise PIUError(f"El PIU no devolvió datos (HTTP {r.status_code}).")
    try:
        return r.json()
    except ValueError as e:
        raise PIUError("El PIU devolvió una respuesta que no se entiende.") from e


def consulta(client: httpx.Client, rc14: str) -> dict:
    det = (_get(client, f"DetallElementUrbanistic/{rc14}/--/--/pa") or {}).get("pa") or {}
    ident = det.get("identificacio_parcela") or {}
    if not ident:
        raise PIUError("El PIU no encuentra esa parcela. Revisa la referencia catastral.")
    qu = (_get(client, f"ElementsPa/{rc14}/--/--/qu") or {}).get("qu") or {}
    elems = qu.get("elements") or []
    if isinstance(elems, dict):
        elems = [elems]
    califs = [{
        "clave": (e.get("c_codi") or e.get("c_clau1") or "").strip(),
        "descripcion": (e.get("c_descripcio") or "").strip(),
        "plan": (e.get("c_codi_pla") or "").strip(),
        "detalle": (e.get("c_detall") or "").strip(),
    } for e in elems]
    claves = [c["clave"] for c in califs]
    validas = [c for c in claves if c.lower() in CLAVES_VALIDAS]

    def total(k):
        return int((det.get(k) or {}).get("total_elements") or 0)

    return {
        "direccion": ident.get("adreca", ""),
        "superficie_parcela": ident.get("sup_pa"),
        "codigo_parcela": ident.get("codi_parcela", ""),
        "calificaciones": califs,
        "claves": claves,
        "cumple": bool(validas),
        "parcial": bool(validas) and len(validas) < len(claves),
        "patrimonio": total("cp"),
        "suspensiones": total("su"),
        "url": WEB.format(rc=rc14),
    }
