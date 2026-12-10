"""Une Catastro y PIU y decide si cabe el cambio de uso de local a vivienda.

Regla de densidad (criterio del estudio):
  superficie construida sobre rasante de toda la finca (suma de los inmuebles del Catastro, planta baja incluida,
  sin sótanos ni semisótanos) / módulo (80, 85 y 100 m²) = número máximo de viviendas.
  Cabe si viviendas actuales + 1 <= máximo.
Calificación: según calificaciones.py (zonas residenciales del PGM: sí; planes concretos: revisar; sistemas: no).
"""
from __future__ import annotations

import math
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import catastro, piu

MODULOS = (80, 85, 100)
AVISO_REGISTRO = ("En el Catastro este inmueble ya figura con uso residencial. Comprueba en el Registro de la "
                  "Propiedad (nota simple) que también conste como vivienda: si allí sigue como local, el cambio de "
                  "uso habrá que tramitarlo igualmente.")


def densidad(inmuebles: list[dict]) -> dict:
    sobre = [i for i in inmuebles if i["sobre_rasante"] is not False]
    dudosos = [i for i in inmuebles if i["sobre_rasante"] is None]
    sin_m2 = [i for i in sobre if i["m2"] is None]
    total = sum(i["m2"] or 0 for i in sobre)
    viviendas = len({(i["rc"], i["escalera"], i["planta"], i["puerta"]) if i.get("desglose") else (i["rc"],)
                     for i in inmuebles if catastro.es_vivienda(i["uso"])})
    modulos = []
    for m in MODULOS:
        exacto = total / m if m else 0
        maximo = math.floor(exacto + 1e-9)
        modulos.append({
            "modulo": m, "exacto": round(exacto, 2), "maximo": maximo,
            "libres": maximo - viviendas, "cabe": viviendas + 1 <= maximo,
        })
    return {
        "m2_sobre_rasante": round(total, 2),
        "m2_bajo_rasante": round(sum(i["m2"] or 0 for i in inmuebles if i["sobre_rasante"] is False), 2),
        "viviendas_actuales": viviendas,
        "inmuebles": len(inmuebles),
        "modulos": modulos,
        "avisos": (
            ([f"{len(dudosos)} inmueble(s) con planta no reconocida se han contado como sobre rasante: "
              + ", ".join(f"{i['planta'] or '¿?'} {i['puerta']}".strip() for i in dudosos[:6])] if dudosos else [])
            + ([f"{len(sin_m2)} inmueble(s) sin superficie en el Catastro (no suman)."] if sin_m2 else [])
        ),
    }


def veredicto(piu_res: dict | None, dens: dict | None, piso: dict | None) -> dict:
    motivos, avisos = [], []
    estado = "si"
    if piu_res is None:
        estado = "incompleto"
        motivos.append("No se ha podido comprobar la calificación urbanística en el PIU.")
    else:
        for c in piu_res["calificaciones"]:
            icono = {"si": "admite vivienda", "revisar": "a revisar", "no": "no admite vivienda"}[c["resultado"]]
            motivos.append(f"Calificación {c['clave']} ({icono}): {c['motivo']}")
        if not piu_res["calificaciones"]:
            motivos.append("El PIU no da ninguna calificación para la parcela.")
        if piu_res["resultado"] == "no":
            estado = "no"
        elif piu_res["resultado"] == "revisar":
            estado = "revisar"
        if piu_res["parcial"]:
            avisos.append(f"La parcela tiene varias calificaciones ({', '.join(piu_res['claves'])}). "
                          "Comprueba en el PIU cuál afecta al local.")

    if dens is None:
        if estado in ("si", "revisar"):
            estado = "incompleto"
        motivos.append("No se ha podido calcular la densidad (faltan los datos del Catastro).")
    else:
        cabe = [m["modulo"] for m in dens["modulos"] if m["cabe"]]
        if not cabe:
            if estado != "incompleto":
                estado = "no"
            motivos.append(f"Densidad: con {dens['viviendas_actuales']} viviendas actuales no cabe una más "
                           "con ninguno de los tres módulos.")
        elif len(cabe) < len(MODULOS):
            if estado == "si":
                estado = "depende"
            motivos.append(f"Densidad: cabe una vivienda más con el módulo de {' y '.join(map(str, cabe))} m², "
                           f"no con {' ni '.join(str(m) for m in MODULOS if m not in cabe)} m².")
        else:
            motivos.append("Densidad: cabe una vivienda más con los tres módulos (80, 85 y 100 m²).")

    if piso and catastro.es_vivienda(piso.get("uso", "")):
        avisos.append(AVISO_REGISTRO)
    if piu_res and piu_res.get("patrimonio"):
        avisos.append(f"La finca tiene {piu_res['patrimonio']} elemento(s) en el catálogo de patrimonio.")
    if piu_res and piu_res.get("suspensiones"):
        avisos.append(f"Hay {piu_res['suspensiones']} suspensión(es) de licencias que afectan a la parcela: revísalas.")
    titulos = {"si": "Sí se puede hacer el cambio de uso", "no": "No se puede hacer el cambio de uso",
               "depende": "Depende del módulo aplicable", "incompleto": "Faltan datos para decidir",
               "revisar": "Hay que revisar el plan urbanístico"}
    return {"estado": estado, "titulo": titulos[estado], "motivos": motivos, "avisos": avisos}


def _desglosar(inmuebles: list[dict], headers: dict, timeout: float) -> list[dict]:
    """Sustituye los inmuebles con planta no reconocida (edificios sin división horizontal) por su desglose."""
    dudosos = [i for i in inmuebles if i["sobre_rasante"] is None][:5]
    if not dudosos:
        return inmuebles
    out = []
    with httpx.Client(timeout=timeout, headers=headers, follow_redirects=True) as client:
        for i in inmuebles:
            partes = []
            if i in dudosos:
                try:
                    partes = catastro.desglose(client, i)
                except catastro.CatastroError:
                    partes = []
            out.extend(partes or [i])
    return out


def analizar(rc: str, timeout: float = 30) -> dict:
    rc = catastro.limpiar_rc(rc)
    if len(rc) not in (14, 18, 20):
        return {"error": "La referencia catastral tiene que tener 14 caracteres (finca) o 20 (inmueble)."}
    rc14 = rc[:14]
    headers = {"User-Agent": catastro.UA, "Accept": "application/json"}
    with httpx.Client(timeout=timeout, headers=headers, follow_redirects=True) as client:
        with ThreadPoolExecutor(2) as ex:
            f_cat = ex.submit(catastro.inmuebles_finca, client, rc14)
            f_piu = ex.submit(piu.consulta, client, rc14)
            inmuebles, err_cat = None, ""
            try:
                inmuebles = f_cat.result()
            except catastro.CatastroError as e:
                err_cat = str(e)
            piu_res, err_piu = None, ""
            try:
                piu_res = f_piu.result()
            except piu.PIUError as e:
                err_piu = str(e)

    piso = None
    if inmuebles and len(rc) >= 18:
        piso = next((i for i in inmuebles if i["rc"][:18] == rc[:18]), None)
    if inmuebles:
        inmuebles = _desglosar(inmuebles, headers, timeout)
    dens = densidad(inmuebles) if inmuebles else None
    return {
        "rc": rc, "rc14": rc14,
        "piso": piso,
        "piso_no_encontrado": bool(inmuebles) and len(rc) >= 18 and piso is None,
        "inmuebles": inmuebles or [],
        "catastro_error": err_cat,
        "catastro_url": catastro.url_sede(rc14),
        "piu": piu_res, "piu_error": err_piu,
        "densidad": dens,
        "veredicto": veredicto(piu_res, dens, piso),
    }
