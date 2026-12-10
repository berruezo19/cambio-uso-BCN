"""Granollers: calificación urbanística del Mapa Urbanístic de Catalunya (MUC) y criterio del POUM de Granollers.

El MUC (Generalitat, servicio de la Diputació de Barcelona) da para cada polígono la calificación armonizada
(R2, R3, A1, SV...) y la descripción del Ayuntamiento, que permite reconocer la clave del POUM:
  1A  Zona residencial en illa tancada, façana estreta   (art. 192: plurifamiliar solo con fachada >= 10 m;
                                                          viviendas = superficie de vivienda / 85)
  1B  Zona residencial en illa tancada, façana ampla     (art. 195: viviendas = techo de vivienda sobre rasante / 85,
                                                          65 en vivienda protegida)
  1C  Zona residencial plurifamiliar alineada a vial     (art. 198-200: como la 1B, con subtipos 1C1...1C11)
  2   Zona unifamiliar en fileres; 3 Zona residencial unifamiliar aïllada; 4 Zona industrial
En las tres zonas residenciales plurifamiliares, la fracción igual o superior a 0,50 se redondea hacia arriba.
Normas: POUM de Granollers, text refós 2012.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

import httpx

MUC = "https://gissrv.diba.cat/arcgis/rest/services/CARTOBASE/MUC/MapServer/1/query"
INE = "08096"
NORMAS = "https://www.granollers.cat/sites/default/files/importades_d6/normativa/2012/11/normes_urbanistiques_tr_221006.pdf"
DATA = Path(__file__).parent / "data" / "calificaciones_granollers.json"
MODULO = 85


class MUCError(Exception):
    pass


# (patrón sobre la descripción del Ayuntamiento, resultado, clave POUM, motivo). El primero que encaja manda.
REGLAS: list[tuple[str, str, str, str]] = [
    (r"illa tancada.*fa[çc]ana estreta", "si", "1A",
     "Clave 1A del POUM (manzana cerrada, fachada estrecha): admite vivienda. El plurifamiliar solo con fachada "
     "de 10 m o más (art. 192); con menos, solo unifamiliar o bifamiliar."),
    (r"illa tancada.*fa[çc]ana ampla.*protegit", "revisar", "1B",
     "Clave 1B con vivienda protegida: la densidad es de 1 vivienda / 65 m² y solo en régimen protegido (art. 195.3)."),
    (r"illa tancada.*fa[çc]ana ampla", "si", "1B",
     "Clave 1B del POUM (manzana cerrada, fachada ancha): admite vivienda plurifamiliar en parcelas que cumplen "
     "la mínima (art. 195 y 197)."),
    (r"plurifamiliar alineada a vial", "si", "1C",
     "Clave 1C del POUM (plurifamiliar alineada a vial): admite vivienda (art. 201). Densidad como la 1B, pero "
     "algunos subtipos tienen la suya (p. ej. 1C9: 1 vivienda / 95 m²): compruébalo."),
    (r"illa tancada", "revisar", "",
     "Manzana cerrada procedente de un planeamiento anterior: revisa la densidad en el plan de origen."),
    (r"unifamiliar en fileres|unifam\. en filera", "revisar", "2",
     "Zona unifamiliar en hileras (clave 2): una vivienda cada 7 m de fachada; normalmente no admite viviendas nuevas."),
    (r"unifamiliar a[iï]llada|ciutat jard|bifamiliar", "no", "3",
     "Zona residencial unifamiliar (clave 3): solo vivienda unifamiliar (art. 209)."),
    (r"terciari|hoteler", "no", "", "Zona terciaria u hotelera: no admite vivienda."),
    (r"bloc a[iï]llat|plurifam\. en bloc|volumetria espec", "revisar", "",
     "Edificación en bloque aislado u ordenación específica: depende del plan de origen."),
    (r"transformaci[oó] opcional de l.[uú]s industrial", "revisar", "",
     "Zona de transformación opcional del uso industrial: depende del plan."),
    (r"^Sistema|Sistema d|protecci[oó]|no urbanitzable|Urbanitzable",
     "no", "", "Sistema (viario, espacios libres, equipamientos...) o suelo no urbanizable: no admite vivienda."),
    (r"industrial|comercial|terciari|serveis|hoteler|equipament privat|activitat econ",
     "no", "", "Zona industrial, terciaria, hotelera o de servicios: no admite vivienda."),
    (r"^Zona de transformaci|^Zona de conservaci|Desenvolupament residencial|Ordenaci[oó] espec[ií]fica",
     "revisar", "", "Zona con ordenación propia (transformación, conservación o sector): depende del plan."),
]


def evaluar(codigo: str, descripcion: str) -> dict:
    d = (descripcion or "").strip()
    for pat, res, clave, motivo in REGLAS:
        if re.search(pat, d, re.I):
            return {"resultado": res, "clave_poum": clave, "motivo": motivo}
    if (codigo or "").upper().startswith(("S", "N")):
        return {"resultado": "no", "clave_poum": "", "motivo": "Sistema o suelo no urbanizable: no admite vivienda."}
    return {"resultado": "revisar", "clave_poum": "", "motivo": "Calificación sin criterio definido: revisa el POUM."}


def _query(client: httpx.Client, x: float, y: float, distancia: float = 0) -> list[dict]:
    params = {"geometry": f"{x},{y}", "geometryType": "esriGeometryPoint", "inSR": "25831",
              "spatialRel": "esriSpatialRelIntersects", "outFields": "C_QUAL_MUC,D_QUAL_AJT,CODI_INE",
              "returnGeometry": "false", "f": "json"}
    if distancia:
        params.update(distance=str(distancia), units="esriSRUnit_Meter")
    try:
        r = client.get(MUC, params=params)
        data = r.json()
    except (httpx.HTTPError, ValueError) as e:
        raise MUCError(f"El Mapa Urbanístic de Catalunya no respondió ({type(e).__name__}).") from e
    if data.get("error"):
        raise MUCError("El Mapa Urbanístic de Catalunya devolvió un error.")
    return [f["attributes"] for f in data.get("features") or []]


def consulta(client: httpx.Client, x: float, y: float, direccion: str = "") -> dict:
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
        ev = evaluar(f.get("C_QUAL_MUC", ""), f.get("D_QUAL_AJT", ""))
        clave = ev["clave_poum"] or (f.get("C_QUAL_MUC") or "")
        califs.append({
            "clave": clave, "descripcion": (f.get("D_QUAL_AJT") or "").strip(),
            "plan": f"POUM de Granollers · MUC {f.get('C_QUAL_MUC', '')}", "detalle": "",
            "resultado": ev["resultado"], "motivo": ev["motivo"],
        })
    resultados = {c["resultado"] for c in califs}
    return {
        "fuente": "MUC", "municipio": "Granollers",
        "direccion": direccion, "superficie_parcela": None, "codigo_parcela": "",
        "calificaciones": califs, "claves": [c["clave"] for c in califs],
        "resultado": "si" if "si" in resultados else "revisar" if "revisar" in resultados else "no",
        "cumple": "si" in resultados, "parcial": "si" in resultados and len(resultados) > 1,
        "aproximada": aproximada, "patrimonio": 0, "suspensiones": 0, "url": NORMAS,
    }


@lru_cache(maxsize=1)
def tabla() -> list[dict]:
    rows = json.loads(DATA.read_text(encoding="utf-8"))
    out = []
    for r in rows:
        ev = evaluar(r["codigo"], r["descripcion"])
        out.append({"clave": ev["clave_poum"] or r["codigo"], "descripcion": r["descripcion"],
                    "plan": f"MUC {r['codigo']}", "ambitos": "", "resultado": ev["resultado"], "motivo": ev["motivo"]})
    return out
