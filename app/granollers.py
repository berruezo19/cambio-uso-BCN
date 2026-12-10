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

from . import muc

NORMAS = "https://www.granollers.cat/sites/default/files/importades_d6/normativa/2012/11/normes_urbanistiques_tr_221006.pdf"
MODULO = 85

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

MUNICIPIO = muc.Municipio(
    slug="granollers", nombre="Granollers", ine="08096", plan="POUM de Granollers",
    normas_url=NORMAS, normas_label="Normas del POUM (PDF)", modulo=MODULO,
    reglas=tuple(REGLAS), datos="calificaciones_granollers.json",
    avisos_si=(),
)
evaluar = MUNICIPIO.evaluar
tabla = MUNICIPIO.tabla
