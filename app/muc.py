"""Mapa Urbanístic de Catalunya (MUC): calificación urbanística de un punto, para los municipios sin portal propio.

El servicio de la Diputació de Barcelona da, para cada polígono, la calificación armonizada (R2, A1, SV...) y la
descripción del Ayuntamiento. Cada municipio tiene su módulo (granollers.py, franqueses.py) con las reglas de su
planeamiento: con la descripción se reconoce la clave municipal y si admite vivienda.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import httpx

URL = "https://gissrv.diba.cat/arcgis/rest/services/CARTOBASE/MUC/MapServer/1/query"
DATA = Path(__file__).parent / "data"


class MUCError(Exception):
    pass


@dataclass(frozen=True)
class Municipio:
    slug: str
    nombre: str
    ine: str
    plan: str            # "POUM de Granollers"
    normas_url: str
    normas_label: str
    modulo: int          # m² por vivienda
    reglas: tuple        # (patrón, resultado, clave, motivo)
    datos: str           # fichero de app/data con todas las calificaciones del municipio
    avisos_si: tuple = field(default_factory=tuple)  # avisos cuando alguna calificación admite vivienda

    def evaluar(self, codigo: str, descripcion: str) -> dict:
        d = (descripcion or "").strip()
        for pat, res, clave, motivo in self.reglas:
            if re.search(pat, d, re.I):
                return {"resultado": res, "clave_poum": clave, "motivo": motivo}
        if (codigo or "").upper().startswith(("S", "N")):
            return {"resultado": "no", "clave_poum": "", "motivo": "Sistema o suelo no urbanizable: no admite vivienda."}
        return {"resultado": "revisar", "clave_poum": "",
                "motivo": f"Calificación sin criterio definido: revisa el {self.plan}."}

    def tabla(self) -> list[dict]:
        rows = json.loads((DATA / self.datos).read_text(encoding="utf-8"))
        out = []
        for r in rows:
            ev = self.evaluar(r["codigo"], r["descripcion"])
            out.append({"clave": ev["clave_poum"] or r["codigo"], "descripcion": r["descripcion"],
                        "plan": f"MUC {r['codigo']}", "ambitos": "", "resultado": ev["resultado"],
                        "motivo": ev["motivo"]})
        return out


def _query(client: httpx.Client, x: float, y: float, distancia: float = 0) -> list[dict]:
    params = {"geometry": f"{x},{y}", "geometryType": "esriGeometryPoint", "inSR": "25831",
              "spatialRel": "esriSpatialRelIntersects", "outFields": "C_QUAL_MUC,D_QUAL_AJT,CODI_INE",
              "returnGeometry": "false", "f": "json"}
    if distancia:
        params.update(distance=str(distancia), units="esriSRUnit_Meter")
    try:
        r = client.get(URL, params=params)
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise MUCError(f"El Mapa Urbanístic de Catalunya no respondió ({type(e).__name__}).") from e
    if data.get("error"):
        raise MUCError("El Mapa Urbanístic de Catalunya devolvió un error.")
    return [f["attributes"] for f in data.get("features") or []]


def consulta(client: httpx.Client, mun: Municipio, x: float, y: float, direccion: str = "") -> dict:
    """Calificación en el centro de la parcela (coordenadas ETRS89 UTM 31N, EPSG:25831)."""
    feats = _query(client, x, y)
    aproximada = False
    if not feats:
        # el centro de la parcela cae en un hueco del mapa: se busca alrededor y se prefieren las zonas a los sistemas
        cerca = _query(client, x, y, 8)
        zonas = [f for f in cerca if not (f.get("C_QUAL_MUC") or "").upper().startswith(("S", "N"))]
        feats, aproximada = (zonas or cerca), True
    if not feats:
        raise MUCError("El Mapa Urbanístic de Catalunya no tiene calificación en ese punto.")
    vistos, califs = set(), []
    for f in feats:
        key = (f.get("C_QUAL_MUC"), f.get("D_QUAL_AJT"))
        if key in vistos:
            continue
        vistos.add(key)
        ev = mun.evaluar(f.get("C_QUAL_MUC", ""), f.get("D_QUAL_AJT", ""))
        clave = ev["clave_poum"] or (f.get("C_QUAL_MUC") or "")
        califs.append({
            "clave": clave, "descripcion": (f.get("D_QUAL_AJT") or "").strip(),
            "plan": f"{mun.plan} · MUC {f.get('C_QUAL_MUC', '')}", "detalle": "",
            "resultado": ev["resultado"], "motivo": ev["motivo"],
        })
    resultados = {c["resultado"] for c in califs}
    return {
        "fuente": "MUC", "municipio": mun.nombre, "plan_nombre": mun.plan, "normas_label": mun.normas_label,
        "direccion": direccion, "superficie_parcela": None, "codigo_parcela": "",
        "calificaciones": califs, "claves": [c["clave"] for c in califs],
        "resultado": "si" if "si" in resultados else "revisar" if "revisar" in resultados else "no",
        "cumple": "si" in resultados, "parcial": "si" in resultados and len(resultados) > 1,
        "aproximada": aproximada, "patrimonio": 0, "suspensiones": 0, "url": mun.normas_url,
        "avisos": list(mun.avisos_si) if "si" in resultados else [],
    }
