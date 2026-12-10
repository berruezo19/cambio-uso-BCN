"""¿Admite la calificación urbanística el cambio de uso de local a vivienda?

Criterio por familias de claves del Pla General Metropolità (PGM) y de los planes que lo desarrollan. Resultado:
  si       zona residencial donde la vivienda es un uso admitido (se aplica después el cálculo de densidad)
  revisar  depende del plan concreto (volumetría específica, remodelación, vivienda protegida, 22@, planes
           con claves propias...): hay que leer la normativa del plan que se cita en el PIU
  no       sistemas (viario, parques, equipamientos...) y zonas industriales o de actividad sin vivienda

Para cambiar el criterio de una clave, añádela a EXCEPCIONES (la clave tal como sale en el PIU).
La lista completa de claves del PIU está en data/claves_piu.json (796 claves, sacada de la búsqueda avanzada).
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

DATA = Path(__file__).parent / "data" / "claves_piu.json"

# Excepciones por patrón (sobre la clave sin paréntesis). Tienen prioridad sobre las familias.
EXCEPCIONES: list[tuple[str, str, str]] = [
    (r"^12n", "revisar", "Casco antiguo de nueva planta para vivienda protegida: vivienda solo en régimen protegido."),
    (r"^13h", "revisar", "Densificación semiintensiva para vivienda social: solo vivienda protegida."),
    (r"^15s", "revisar", "Conjunto protegido de patrimonio arquitectónico: depende de la protección."),
    (r"^18a", "si", "Volumetría específica de uso residencial plurifamiliar."),
    (r"^18e(?!l)", "si", "Subzona edificable destinada básicamente a viviendas."),
    (r"^18el", "no", "Subzona de espacios libres."),
    (r"^12ht", "no", "Subzona hotelera de casco antiguo."),
    (r"^11h", "revisar", "Centro direccional Diagonal Mar, ámbito reservado a vivienda: depende del plan."),
    (r"^7d$", "revisar", "Equipamiento compatible con la vivienda: depende del plan."),
    (r"^7E$", "revisar", "Suelo ocupado por edificación residencial a catalogar: depende del plan."),
    (r"^C/7b", "revisar", "Zona con vivienda libre y equipamiento: depende del plan."),
    (r"^D1\*$", "revisar", "Isla cerrada, mantenimiento (uso vivienda): depende del plan."),
]

# Si la clave o su descripción indican vivienda protegida / social / dotacional, una zona residencial pasa a revisar.
PROTEGIDA = re.compile(r"(-|\b)hs\b|hp|HP|protecci[oó] p[uú]blica|habitatge (social|protegit|p[uú]blic)|"
                       r"protegit|social|reallotjament|dotacional", re.I)

# Familias por prefijo de la clave, de la más concreta a la más general.
FAMILIAS: list[tuple[str, str, str]] = [
    (r"^12", "si", "Casco antiguo (zona 12): zona residencial."),
    (r"^13", "si", "Densificación urbana (zona 13): zona residencial."),
    (r"^15", "si", "Conservación de la estructura urbana y edificatoria (zona 15): zona residencial."),
    (r"^14", "revisar", "Remodelación (zona 14): depende del plan de remodelación."),
    (r"^16", "revisar", "Renovación urbana / rehabilitación (zona 16): depende del plan."),
    (r"^17", "revisar", "Renovación urbana con transformación de uso (zona 17): pendiente de plan."),
    (r"^18", "revisar", "Volumetría específica (zona 18): depende de los usos que fije el plan."),
    (r"^20", "revisar", "Edificación aislada / unifamiliar (zona 20): normalmente una vivienda por parcela."),
    (r"^21", "revisar", "Zona de ciudad jardín (zona 21): depende de la tipología."),
    (r"^22@|^22$", "revisar", "Zona 22@ de actividades: la vivienda solo se admite en casos concretos del plan."),
    (r"^22", "no", "Zona industrial o de actividad económica (zona 22): no admite vivienda."),
    (r"^23", "revisar", "Zona de vivienda en régimen de protección: solo vivienda protegida."),
    (r"^10", "no", "Zona de dotación hotelera."),
    (r"^11", "no", "Centro direccional (zona 11): uso terciario."),
    (r"^31", "revisar", "Área de edificación sujeta a unidad de proyecto: depende del plan."),
    (r"^1[a-c]|^1\.|^1$|^\[?1b", "no", "Sistema portuario."),
    (r"^3$|^SF$", "no", "Sistema ferroviario."),
    (r"^4", "no", "Sistema de servicios técnicos."),
    (r"^5|^RV$|^vial$|^eix", "no", "Sistema viario."),
    (r"^6|^C$|^C1$|^JU$|^VP$|^espai|^PAS$|^J$", "no", "Sistema de espacios libres (parques y jardines)."),
    (r"^7|^HD|^B1$|^D$|^E1$|^Centre|^Poliesportiu", "no", "Sistema de equipamientos o alojamiento dotacional."),
    (r"^8|^[Vv]pr$", "no", "Verde privado protegido."),
    (r"^9$|^PS$", "no", "Protección de sistemas generales."),
    (r"^2[5-9]|^PF|^SH$", "no", "Sistema forestal, cementerios o hidrográfico."),
    (r"^Z|^G5$", "no", "Zona terciaria, logística o de servicios."),
]


def normalizar(clave: str) -> str:
    s = (clave or "").strip()
    s = re.sub(r"^\((.*)\)$", r"\1", s)
    return s.strip()


def evaluar(clave: str, descripcion: str = "") -> dict:
    """{'clave', 'resultado': si|revisar|no, 'motivo', 'en_tramite'}"""
    c = normalizar(clave)
    en_tramite = c != (clave or "").strip()
    res = None
    for pat, r, m in EXCEPCIONES:
        if re.search(pat, c):
            res, motivo = r, m
            break
    if res is None:
        res, motivo = "revisar", "Clave propia de un plan concreto: revisa la normativa del plan en el PIU."
        for pat, r, m in FAMILIAS:
            if re.search(pat, c):
                res, motivo = r, m
                break
        if res == "si" and (PROTEGIDA.search(c) or PROTEGIDA.search(descripcion or "")):
            res, motivo = "revisar", motivo.rstrip(".") + ", pero de vivienda protegida o con protección: revísalo."
        elif res == "si" and "/" in c:
            res, motivo = "revisar", motivo.rstrip(".") + ", combinada con un sistema (viario, espacio libre o equipamiento): revisa qué parte afecta al local."
        elif res == "si" and "@" in c:
            res, motivo = "revisar", motivo.rstrip(".") + ", dentro del ámbito 22@: revisa las condiciones de uso del plan."
    if en_tramite:
        motivo += " La clave aparece entre paréntesis en el PIU: compruébalo en la ficha."
        if res == "si":
            res = "revisar"
    return {"clave": clave, "resultado": res, "motivo": motivo, "en_tramite": en_tramite}


@lru_cache(maxsize=1)
def tabla() -> list[dict]:
    rows = json.loads(DATA.read_text(encoding="utf-8"))
    for r in rows:
        r.update({k: v for k, v in evaluar(r["clave"], r["descripcion"]).items() if k != "clave"})
    return rows
