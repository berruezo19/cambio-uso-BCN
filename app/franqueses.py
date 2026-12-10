"""Les Franqueses del Vallès: calificación del Mapa Urbanístic de Catalunya y criterio del PGO municipal.

Normativa: Text refós de la Revisió del Pla General d'Ordenació (PGO), con la Modificació puntual en relació a la
densitat d'habitatges i a l'ús residencial en planta baixa (aprobación definitiva CTU Arc Metropolità 3-10-2024 y
7-2-2025, DOGC núm. 9367 de 10-3-2025, exp. 2024/083858/B):
  Art. 56.bis  En suelo urbano, viviendas máximas por parcela = techo residencial plurifamiliar / 80 m²,
               redondeado al entero más próximo. Se aplica en la Zona I (illa tancada) y en la Zona II
               (perímetres reguladors) solo para edificios plurifamiliares. No en la Zona III (unifamiliar)
               ni en sectores con plan parcial que fija el número de viviendas.
  Art. 173.3   El techo previsto para otros usos (p. ej. un local) solo puede pasar a vivienda si son viviendas
               con protección oficial y calificación específica (superficie media > 70 m²; en locales existentes
               de menos de 140 m², hasta 2 viviendas protegidas). Estas viviendas no computan en el 56.bis.
  Art. 77.2    Condiciones de las viviendas en planta baja (acceso por zonas comunes, ventilación, patio de manzana).
"""
from __future__ import annotations

from . import muc

NORMAS = ("https://planejamenturbanisme.territori.gencat.cat/rpucportal/AppJava/cercaExpedient.do"
          "?reqCode=veureFitxa&codiPublic=2024/83858/B&set-locale=ca")
MODULO = 80

_PB = ("Vivienda en planta baja: solo si la sots-zona del PGO admite el uso residencial en esa planta. Si el local "
       "es techo previsto para otros usos, solo puede pasar a vivienda con protección oficial (art. 173.3: superficie "
       "media > 70 m²; en locales de menos de 140 m², hasta 2 viviendas protegidas).")

REGLAS = [
    (r"^Zona comercial", "no", "",
     "Zona comercial en manzana cerrada: no admite vivienda (el PGO le asigna usos comerciales y terciarios)."),
    (r"illa tancada", "si", "I",
     "Zona I del PGO (residencial en manzana cerrada): admite vivienda plurifamiliar. Densidad: techo residencial / "
     "80 m², redondeado al entero más próximo (art. 56.bis)."),
    (r"per[ií]metres reguladors", "si", "II",
     "Zona II del PGO (perímetros reguladores predefinidos): admite vivienda; el máximo de viviendas del art. 56.bis "
     "(80 m²) solo se aplica a edificios plurifamiliares."),
    (r"unifamiliar", "no", "III", "Zona III del PGO (residencial unifamiliar): solo vivienda unifamiliar."),
    (r"dotacional", "no", "", "Sistema de vivienda dotacional pública: no admite vivienda libre."),
    (r"^Zona residencial( C)?$", "revisar", "",
     "Sector residencial con plan parcial: el número máximo de viviendas lo fija el plan parcial (art. 56 y 238.bis)."),
    (r"Congost", "revisar", "", "Sector del Pla parcial Congost Est: depende del plan parcial."),
    (r"^Sistema|Sòl|Àrea|Aparcament|no urbanitzable|Industries en", "no", "",
     "Sistema (viario, espacios libres, equipamientos...) o suelo no urbanizable: no admite vivienda."),
    (r"industrial|comercial", "no", "",
     "Zona industrial o comercial: no admite vivienda (salvo transformación prevista por el PGO: revísalo)."),
]

MUNICIPIO = muc.Municipio(
    slug="franqueses", nombre="Les Franqueses del Vallès", ine="08086", plan="PGO de les Franqueses",
    normas_url=NORMAS, normas_label="Normas del PGO (registro de planeamiento)", modulo=MODULO,
    reglas=tuple(REGLAS), datos="calificaciones_franqueses.json",
    avisos_si=(_PB,),
)
evaluar = MUNICIPIO.evaluar
tabla = MUNICIPIO.tabla
