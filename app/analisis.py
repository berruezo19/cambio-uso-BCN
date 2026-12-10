"""Une Catastro y PIU y decide si cabe el cambio de uso de local a vivienda.

Regla de densidad (criterio del estudio):
  superficie construida sobre rasante de toda la finca (detalle de cada inmueble en el Catastro, planta baja incluida,
  sin sótanos ni semisótanos, y sin zonas comunes, terrazas ni comercios) / módulo (80, 85 y 100 m²; en Granollers
  y Les Franqueses, el de su planeamiento) = número máximo de viviendas.
  Cabe si viviendas actuales + 1 <= máximo.
Calificación: según calificaciones.py (zonas residenciales del PGM: sí; planes concretos: revisar; sistemas: no).
"""
from __future__ import annotations

import math
import re
from concurrent.futures import ThreadPoolExecutor

import httpx

from . import catastro, franqueses, granollers, muc, piu

MODULOS = (80, 85, 100)
# Municipios que se consultan en el Mapa Urbanístic de Catalunya, con un único módulo y redondeo al entero más
# próximo (fracción >= 0,50 hacia arriba): Granollers 85 m² (POUM art. 192 y 195), Les Franqueses 80 m² (PGO art. 56.bis)
MUNICIPIOS_MUC = {m.slug: m for m in (granollers.MUNICIPIO, franqueses.MUNICIPIO)}



# No suman para la densidad aunque estén sobre rasante: zonas comunes, terrazas (y porches) y comercios
EXCLUIDOS = (("zonas comunes", r"COMUN"), ("terrazas", r"TERRAZA|PORCHE"), ("comercios", r"^COMERCI"))


def excluido(uso: str) -> str:
    u = (uso or "").strip().upper()
    return next((nombre for nombre, pat in EXCLUIDOS if re.search(pat, u)), "")


def densidad(inmuebles: list[dict], modulos_m2: tuple = MODULOS, redondeo: str = "abajo",
             local_rc: str = "") -> dict:
    """local_rc: el local que se quiere convertir (referencia de 20). Suma aunque sea un comercio; los demás
    comercios de la finca no."""
    for i in inmuebles:
        i["excluido"] = excluido(i["uso"]) if i["sobre_rasante"] is not False else ""
        i["es_local"] = bool(local_rc) and i["rc"] == local_rc
        if i["es_local"] and i["excluido"] == "comercios":
            i["excluido"] = ""
    sobre = [i for i in inmuebles if i["sobre_rasante"] is not False and not i["excluido"]]
    dudosos = [i for i in inmuebles if i["sobre_rasante"] is None]
    sin_m2 = [i for i in sobre if i["m2"] is None]
    total = sum(i["m2"] or 0 for i in sobre)
    excl = {n: round(sum(i["m2"] or 0 for i in inmuebles if i["excluido"] == n), 2) for n, _ in EXCLUIDOS}
    sin_detalle = {i["rc"] for i in inmuebles if not i.get("detalle") and not i["excluido"]}
    viviendas = len({(i["rc"], i["escalera"], i["planta"], i["puerta"]) if i.get("desglose") else (i["rc"],)
                     for i in inmuebles if catastro.es_vivienda(i["uso"])})
    modulos = []
    for m in modulos_m2:
        exacto = total / m if m else 0
        maximo = math.floor(exacto + 0.5) if redondeo == "medio" else math.floor(exacto + 1e-9)
        modulos.append({
            "modulo": m, "exacto": round(exacto, 2), "maximo": maximo,
            "libres": maximo - viviendas, "cabe": viviendas + 1 <= maximo,
        })
    return {
        "m2_sobre_rasante": round(total, 2),
        "m2_excluidos": excl,
        "m2_bajo_rasante": round(sum(i["m2"] or 0 for i in inmuebles if i["sobre_rasante"] is False), 2),
        "viviendas_actuales": viviendas,
        "inmuebles": len(inmuebles),
        "modulos": modulos,
        "redondeo": redondeo,
        "avisos": (
            ([f"{len(dudosos)} inmueble(s) con planta no reconocida se han contado como sobre rasante: "
              + ", ".join(f"{i['planta'] or '¿?'} {i['puerta']}".strip() for i in dudosos[:6])] if dudosos else [])
            + ([f"{len(sin_m2)} inmueble(s) sin superficie en el Catastro (no suman)."] if sin_m2 else [])
            + ([f"{len(sin_detalle)} inmueble(s) sin detalle en el Catastro: sus m² incluyen su parte de zonas "
                "comunes y terrazas."] if sin_detalle else [])
        ),
    }


def veredicto(piu_res: dict | None, dens: dict | None, piso: dict | None, fuente: str = "el PIU") -> dict:
    motivos, avisos = [], []
    estado = "si"
    if piu_res is None:
        estado = "incompleto"
        motivos.append(f"No se ha podido comprobar la calificación urbanística en {fuente}.")
    else:
        for c in piu_res["calificaciones"]:
            icono = {"si": "admite vivienda", "revisar": "a revisar", "no": "no admite vivienda"}[c["resultado"]]
            motivos.append(f"Calificación {c['clave']} ({icono}): {c['motivo']}")
        if not piu_res["calificaciones"]:
            motivos.append(f"{fuente[0].upper() + fuente[1:]} no da ninguna calificación para la parcela.")
        if piu_res["resultado"] == "no":
            estado = "no"
        elif piu_res["resultado"] == "revisar":
            estado = "revisar"
        if piu_res["parcial"]:
            avisos.append(f"La parcela tiene varias calificaciones ({', '.join(piu_res['claves'])}). "
                          f"Comprueba en {fuente} cuál afecta al local.")
        avisos.extend(piu_res.get("avisos") or [])
        if piu_res.get("aproximada"):
            avisos.append("El centro de la parcela no cae dentro de ninguna zona del mapa urbanístico: la calificación "
                          "se ha tomado de la zona más cercana. Compruébala en el plano de ordenación.")

    if dens is None:
        if estado in ("si", "revisar"):
            estado = "incompleto"
        motivos.append("No se ha podido calcular la densidad (faltan los datos del Catastro).")
    elif not dens["m2_sobre_rasante"]:
        if estado in ("si", "revisar"):
            estado = "incompleto"
        motivos.append("Densidad: el Catastro no da superficie construida sobre rasante (¿solar sin edificar?). "
                       "Calcula el techo con el planeamiento.")
    else:
        todos = [m["modulo"] for m in dens["modulos"]]
        cabe = [m for m in todos if any(x["modulo"] == m and x["cabe"] for x in dens["modulos"])]
        varios = len(todos) > 1
        if not cabe:
            if estado != "incompleto":
                estado = "no"
            motivos.append(f"Densidad: con {dens['viviendas_actuales']} viviendas actuales no cabe una más "
                           + ("con ninguno de los módulos." if varios else f"con el módulo de {todos[0]} m²."))
        elif len(cabe) < len(todos):
            if estado == "si":
                estado = "depende"
            motivos.append(f"Densidad: cabe una vivienda más con el módulo de {' y '.join(map(str, cabe))} m², "
                           f"no con {' ni '.join(str(m) for m in todos if m not in cabe)} m².")
        else:
            motivos.append("Densidad: cabe una vivienda más con " + (
                f"los módulos de {', '.join(map(str, todos[:-1]))} y {todos[-1]} m²." if varios
                else f"el módulo de {todos[0]} m²."))

    if piu_res and piu_res.get("patrimonio"):
        avisos.append(f"La finca tiene {piu_res['patrimonio']} elemento(s) en el catálogo de patrimonio.")
    if piu_res and piu_res.get("suspensiones"):
        avisos.append(f"Hay {piu_res['suspensiones']} suspensión(es) de licencias que afectan a la parcela: revísalas.")
    titulos = {"si": "Sí se puede hacer el cambio de uso", "no": "No se puede hacer el cambio de uso",
               "depende": "Depende del módulo aplicable", "incompleto": "Faltan datos para decidir",
               "revisar": "Hay que revisar el plan urbanístico"}
    return {"estado": estado, "titulo": titulos[estado], "motivos": motivos, "avisos": avisos}


def _detallar(inmuebles: list[dict], headers: dict, timeout: float) -> list[dict]:
    """Sustituye cada inmueble por sus construcciones (vivienda, comercio, elementos comunes, terraza...), para
    poder excluir de la densidad las zonas comunes, las terrazas y los comercios. Si el Catastro no da el detalle
    de un inmueble, se queda con su total."""
    def uno(i):
        if len(i["rc"]) < 18:
            return [i]
        try:
            return catastro.desglose(client, i) or [i]
        except catastro.CatastroError:
            return [i]
    with httpx.Client(timeout=timeout, headers=headers, follow_redirects=True) as client:
        with ThreadPoolExecutor(6) as ex:
            partes = list(ex.map(uno, inmuebles))
    return [p for ps in partes for p in ps]


def _muc(mun: muc.Municipio, rc14: str, headers: dict, timeout: float,
         coords: dict | None = None) -> tuple[dict | None, str]:
    """Calificación de la finca en el Mapa Urbanístic de Catalunya, con el criterio del municipio."""
    try:
        with httpx.Client(timeout=timeout, headers=headers, follow_redirects=True) as client:
            coords = coords or catastro.coordenadas(client, rc14)
            if coords["x"] is None or coords["y"] is None:
                return None, "El Catastro no da las coordenadas de la parcela."
            return muc.consulta(client, mun, coords["x"], coords["y"], coords["direccion"]), ""
    except catastro.CatastroError as e:
        return None, f"No se ha podido situar la parcela en el mapa: {e}"
    except muc.MUCError as e:
        return None, str(e)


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

    # municipio: el que da el Catastro; si el Catastro falla y el PIU no conoce la finca, por las coordenadas
    nombre_mun = inmuebles[0]["municipio"] if inmuebles else ""
    coords = None
    if not inmuebles and not (piu_res and piu_res["calificaciones"]):
        try:
            with httpx.Client(timeout=timeout, headers=headers, follow_redirects=True) as client:
                coords = catastro.coordenadas(client, rc14)
            nombre_mun = coords["municipio"]
        except catastro.CatastroError:
            pass
    mun = catastro.municipio(nombre_mun) or ("" if nombre_mun else "barcelona")

    calif, err_calif, fuente = piu_res, err_piu, "el PIU"
    cfg = MUNICIPIOS_MUC.get(mun)
    if cfg:
        calif, err_calif = _muc(cfg, rc14, headers, timeout, coords)
        fuente = f"el mapa urbanístico ({cfg.plan})"
    elif mun != "barcelona":
        calif, fuente = None, "el planeamiento municipal"
        err_calif = (f"La finca está en {nombre_mun.title()}. La app solo comprueba la calificación urbanística "
                     "de Barcelona (PIU), Granollers (POUM) y Les Franqueses del Vallès (PGO).")

    piso = None
    if inmuebles and len(rc) >= 18:
        piso = next((i for i in inmuebles if i["rc"][:18] == rc[:18]), None)
    if inmuebles:
        inmuebles = _detallar(inmuebles, headers, timeout)
    local_rc = piso["rc"] if piso else ""
    if cfg:
        dens = densidad(inmuebles, (cfg.modulo,), "medio", local_rc) if inmuebles else None
    else:
        dens = densidad(inmuebles, local_rc=local_rc) if inmuebles else None
    return {
        "rc": rc, "rc14": rc14,
        "municipio_slug": cfg.slug if cfg else mun,
        "municipio": cfg.nombre if cfg else "Barcelona" if mun == "barcelona" else nombre_mun.title(),
        "piso": piso,
        # el aviso de comprobar el Registro (nota simple) se muestra en la tarjeta del inmueble
        "aviso_registro": bool(piso) and catastro.es_vivienda(piso.get("uso", "")),
        "piso_no_encontrado": bool(inmuebles) and len(rc) >= 18 and piso is None,
        "inmuebles": inmuebles or [],
        "catastro_error": err_cat,
        "catastro_url": catastro.url_sede(rc14, *((inmuebles[0]["cod_del"], inmuebles[0]["cod_mun"]) if inmuebles else ())),
        "piu": calif, "piu_error": err_calif,
        "densidad": dens,
        "veredicto": veredicto(calif, dens, piso, fuente),
    }
