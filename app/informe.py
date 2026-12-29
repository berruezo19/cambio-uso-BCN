"""Informe de viabilidad de cambio de uso en PDF."""
from __future__ import annotations

import io
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.platypus import (Image, Paragraph, SimpleDocTemplate, Spacer, Table,
                                TableStyle)
from xml.sax.saxutils import escape

from . import catastro

STATIC = Path(__file__).parent / "static"
ACCENT = colors.HexColor("#e8336d")
ACCENT2 = colors.HexColor("#a64bf4")
INK = colors.HexColor("#111827")
INK2 = colors.HexColor("#374151")
MUTED = colors.HexColor("#6b7280")
LINE = colors.HexColor("#e5e7eb")
SURF = colors.HexColor("#faf8fb")
LINK = colors.HexColor("#b5246f")
ESTADOS = {
    "si": ("#047857", "#ecfdf5", "#a7f3d0"),
    "depende": ("#b45309", "#fffbeb", "#fde68a"),
    "revisar": ("#b45309", "#fffbeb", "#fde68a"),
    "incompleto": ("#b45309", "#fffbeb", "#fde68a"),
    "no": ("#b91c1c", "#fef2f2", "#fecaca"),
}
RES = {"si": "Admite vivienda", "revisar": "Revisar plan", "no": "No admite vivienda"}

ST = {
    "h1": ParagraphStyle("h1", fontName="Helvetica-Bold", fontSize=17, leading=21, textColor=INK, spaceAfter=2),
    "sub": ParagraphStyle("sub", fontName="Helvetica", fontSize=9, leading=12, textColor=MUTED),
    "h2": ParagraphStyle("h2", fontName="Helvetica-Bold", fontSize=12, leading=15, textColor=ACCENT,
                         spaceBefore=12, spaceAfter=6),
    "p": ParagraphStyle("p", fontName="Helvetica", fontSize=9, leading=12.5, textColor=INK2, alignment=TA_LEFT),
    "pb": ParagraphStyle("pb", fontName="Helvetica-Bold", fontSize=9, leading=12.5, textColor=INK),
    "small": ParagraphStyle("small", fontName="Helvetica", fontSize=7.5, leading=10, textColor=MUTED),
    "cell": ParagraphStyle("cell", fontName="Helvetica", fontSize=8, leading=10, textColor=INK2),
    "cellb": ParagraphStyle("cellb", fontName="Helvetica-Bold", fontSize=8, leading=10, textColor=INK),
    "lab": ParagraphStyle("lab", fontName="Helvetica", fontSize=7.5, leading=9.5, textColor=MUTED),
    "val": ParagraphStyle("val", fontName="Helvetica-Bold", fontSize=9.5, leading=12, textColor=INK),
}


def _e(v) -> str:
    return escape("" if v is None else str(v))


def _n(v, dec: int = 0) -> str:
    if v is None:
        return "—"
    s = f"{v:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


def _link(url: str, texto: str) -> str:
    return f'<link href="{_e(url)}" color="#b5246f"><u>{_e(texto)}</u></link>'


def _tabla(filas, anchos, cabecera=True, zebra=True):
    t = Table(filas, colWidths=anchos, repeatRows=1 if cabecera else 0)
    estilo = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5), ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 3.5), ("BOTTOMPADDING", (0, 0), (-1, -1), 3.5),
        ("LINEBELOW", (0, 0), (-1, -1), 0.4, LINE),
    ]
    if cabecera:
        estilo += [("BACKGROUND", (0, 0), (-1, 0), SURF), ("LINEBELOW", (0, 0), (-1, 0), 0.8, LINE)]
    t.setStyle(TableStyle(estilo))
    return t


def _ficha(pares, cols=3, ancho=180 * mm):
    """Rejilla de etiqueta / valor."""
    celdas = [[Paragraph(_e(k), ST["lab"]), Paragraph(v if isinstance(v, str) and v.startswith("<") else _e(v or "—"), ST["val"])]
              for k, v in pares]
    filas = []
    for i in range(0, len(celdas), cols):
        fila = celdas[i:i + cols]
        fila += [["", ""]] * (cols - len(fila))
        filas.append([[c[0], c[1]] for c in fila])
    t = Table(filas, colWidths=[ancho / cols] * cols)
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 0)]))
    return t


def _caja(contenido, estado: str, ancho=180 * mm):
    ink, bg, line = ESTADOS.get(estado, ESTADOS["incompleto"])
    t = Table([[contenido]], colWidths=[ancho])
    t.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, -1), colors.HexColor(bg)),
                           ("BOX", (0, 0), (-1, -1), 0.8, colors.HexColor(line)),
                           ("LEFTPADDING", (0, 0), (-1, -1), 10), ("RIGHTPADDING", (0, 0), (-1, -1), 10),
                           ("TOPPADDING", (0, 0), (-1, -1), 8), ("BOTTOMPADDING", (0, 0), (-1, -1), 8)]))
    return t


def _plano(png: bytes, lado=82 * mm):
    """Plano catastral con una marca en el centro de la parcela."""
    from PIL import Image as PImage, ImageDraw
    im = PImage.open(io.BytesIO(png)).convert("RGB")
    w, hh = im.size
    c, dr = (w // 2, hh // 2), ImageDraw.Draw(im)
    col = (232, 51, 109)
    dr.ellipse([c[0] - 22, c[1] - 22, c[0] + 22, c[1] + 22], outline=col, width=5)
    for a, b in (((-36, 0), (-12, 0)), ((12, 0), (36, 0)), ((0, -36), (0, -12)), ((0, 12), (0, 36))):
        dr.line([c[0] + a[0], c[1] + a[1], c[0] + b[0], c[1] + b[1]], fill=col, width=4)
    dr.ellipse([c[0] - 4, c[1] - 4, c[0] + 4, c[1] + 4], fill=col)
    out = io.BytesIO()
    im.save(out, "PNG")
    out.seek(0)
    t = Table([[Image(out, width=lado, height=lado)]], colWidths=[lado], rowHeights=[lado])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.6, LINE), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                           ("RIGHTPADDING", (0, 0), (-1, -1), 0), ("TOPPADDING", (0, 0), (-1, -1), 0),
                           ("BOTTOMPADDING", (0, 0), (-1, -1), 0)]))
    return t


def localizacion(rc14: str, timeout: float = 30) -> dict:
    """Coordenadas de la parcela y plano catastral. Lo que falle queda en None."""
    out = {"x": None, "y": None, "lat": None, "lon": None, "plano": None}
    headers = {"User-Agent": catastro.UA, "Accept": "application/json"}
    try:
        with httpx.Client(timeout=timeout, headers=headers, follow_redirects=True) as client:
            c = catastro.coordenadas(client, rc14)
            if c["x"] is not None and c["y"] is not None:
                out.update(x=c["x"], y=c["y"])
                out["lat"], out["lon"] = catastro.utm_a_latlon(c["x"], c["y"])
                out["plano"] = catastro.plano(client, c["x"], c["y"])
    except (catastro.CatastroError, httpx.HTTPError):
        pass
    return out


def _pie(canvas, doc):
    canvas.saveState()
    w, h = A4
    canvas.setFillColor(ACCENT)
    canvas.rect(0, h - 4, w, 4, stroke=0, fill=1)
    canvas.setFont("Helvetica", 7.5)
    canvas.setFillColor(MUTED)
    canvas.drawString(15 * mm, 10 * mm, "Propia Real Estate · propiarealestate.es · Informe orientativo de viabilidad")
    canvas.drawRightString(w - 15 * mm, 10 * mm, f"{doc.rc} · Página {doc.page}")
    canvas.restoreState()


def generar(r: dict, loc: dict, usuario: str = "") -> bytes:
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=14 * mm,
                            bottomMargin=17 * mm, title=f"Informe de viabilidad de cambio de uso · {r['rc']}",
                            author="Propia Real Estate")
    doc.rc = r["rc"]
    W = 180 * mm
    piso, p, d, v = r.get("piso"), r.get("piu"), r.get("densidad"), r["veredicto"]
    muc = bool(p and p.get("fuente") == "MUC")
    bcn = r.get("municipio_slug") == "barcelona"
    ahora = datetime.now(ZoneInfo("Europe/Madrid"))
    h = []

    # ---------- cabecera ----------
    logo = STATIC / "icon-192.png"
    marca = [Paragraph('<font color="#111827"><b>Propia</b></font> <font size="9" color="#b0124a">Cambio de uso</font>',
                       ParagraphStyle("m", fontName="Helvetica-Bold", fontSize=15, leading=18))]
    cab = Table([[Image(str(logo), 11 * mm, 11 * mm) if logo.exists() else "", marca,
                  Paragraph(f"Fecha: {ahora:%d/%m/%Y %H:%M}" + (f"<br/>Elaborado por: {_e(usuario)}" if usuario else ""),
                            ParagraphStyle("f", parent=ST["small"], alignment=2))]],
                colWidths=[14 * mm, 100 * mm, 66 * mm])
    cab.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "MIDDLE"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                             ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    h += [cab, Spacer(1, 6 * mm),
          Paragraph("Informe de viabilidad de cambio de uso de local a vivienda", ST["h1"])]
    dir_txt = ""
    if piso:
        dir_txt = f"{piso['tipo_via']} {piso['calle']} {piso['numero']}".strip()
        extra = " ".join(x for x in (f"Esc. {piso['escalera']}" if piso["escalera"] else "",
                                     f"Planta {piso['planta']}" if piso["planta"] else "",
                                     f"Puerta {piso['puerta']}" if piso["puerta"] else "") if x)
        dir_txt += (", " + extra if extra else "") + f" · {piso['cp']} {r.get('municipio') or piso['municipio']}"
    elif p:
        dir_txt = f"{p.get('direccion', '')} · {r.get('municipio', '')}"
    h.append(Paragraph(f"Referencia catastral <b>{_e(r['rc'])}</b>" + (f" · {_e(dir_txt)}" if dir_txt else ""), ST["sub"]))
    h.append(Spacer(1, 5 * mm))

    # ---------- resultado ----------
    ink = ESTADOS.get(v["estado"], ESTADOS["incompleto"])[0]
    contenido = [Paragraph(f'<font color="{ink}"><b>Resultado: {_e(v["titulo"])}</b></font>',
                           ParagraphStyle("r", fontName="Helvetica-Bold", fontSize=13, leading=16, spaceAfter=4))]
    contenido += [Paragraph("• " + _e(m), ST["p"]) for m in v["motivos"]]
    if v["avisos"]:
        contenido.append(Spacer(1, 3))
        contenido += [Paragraph("<b>Aviso:</b> " + _e(a), ST["p"]) for a in v["avisos"]]
    h.append(_caja(contenido, v["estado"], W))

    # ---------- 1. inmueble ----------
    h.append(Paragraph("1. Identificación del inmueble (Catastro)", ST["h2"]))
    if piso:
        pares = [("Referencia catastral del inmueble", piso["rc"]), ("Referencia catastral de la finca", r["rc14"]),
                 ("Municipio", r.get("municipio") or piso["municipio"]),
                 ("Vía", f"{piso['tipo_via']} {piso['calle']}".strip()), ("Número", piso["numero"]),
                 ("Código postal", piso["cp"]), ("Escalera", piso["escalera"]), ("Planta", piso["planta"]),
                 ("Puerta", piso["puerta"]), ("Uso actual", piso["uso"]),
                 ("Superficie construida", f"{_n(piso['m2'])} m²" if piso["m2"] is not None else "—"),
                 ("Año de construcción", piso["anio"])]
    else:
        pares = [("Referencia catastral de la finca", r["rc14"]), ("Municipio", r.get("municipio")),
                 ("Dirección", p.get("direccion") if p else "")]
    h.append(_ficha(pares, 3, W))
    if r.get("aviso_registro"):
        h.append(Paragraph("El inmueble ya figura con uso residencial en el Catastro: compruébese en el Registro de la "
                           "Propiedad (nota simple) que también conste como vivienda.", ST["small"]))
    h.append(Paragraph(_link(r["catastro_url"], "Consulta en la Sede Electrónica del Catastro"), ST["small"]))

    # ---------- 2. localización ----------
    h.append(Paragraph("2. Localización y geolocalización", ST["h2"]))
    texto = []
    if loc.get("x") is not None:
        texto.append(Paragraph(f"<b>Coordenadas del centro de la parcela</b><br/>"
                               f"ETRS89 UTM huso 31N: X {_n(loc['x'], 1)} · Y {_n(loc['y'], 1)}<br/>"
                               f"Latitud / longitud: {loc['lat']:.6f}, {loc['lon']:.6f}", ST["p"]))
        texto.append(Spacer(1, 6))
        gmaps = f"https://www.google.com/maps/search/?api=1&query={loc['lat']:.6f},{loc['lon']:.6f}"
    else:
        texto.append(Paragraph("El Catastro no ha devuelto las coordenadas de la parcela.", ST["p"]))
        gmaps = ""
    if p:
        texto.append(Paragraph(f"<b>Parcela</b><br/>{_e(p.get('direccion'))}"
                               + (f"<br/>Código de parcela: {_e(p['codigo_parcela'])}" if p.get("codigo_parcela") else "")
                               + (f"<br/>Superficie de solar: {_n(p['superficie_parcela'], 2)} m²" if p.get("superficie_parcela") else ""),
                               ST["p"]))
        texto.append(Spacer(1, 6))
        etiqueta = "Ficha de la parcela en el Portal d'Informació Urbanística (PIU)" if not muc else (p.get("normas_label") or "Normativa")
        texto.append(Paragraph(_link(p["url"], etiqueta), ST["p"]))
    if gmaps:
        texto.append(Paragraph(_link(gmaps, "Ver la ubicación en el mapa"), ST["p"]))
    if loc.get("plano"):
        img_t = _plano(loc["plano"])
        plano = Table([[img_t], [Paragraph("Plano catastral (© D. G. del Catastro). La marca señala el centro de la parcela.", ST["small"])]],
                      colWidths=[82 * mm])
        plano.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
        bloque = Table([[texto, plano]], colWidths=[W - 86 * mm, 86 * mm])
        bloque.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("LEFTPADDING", (0, 0), (-1, -1), 0),
                                    ("RIGHTPADDING", (0, 0), (-1, -1), 4)]))
        h.append(bloque)
    else:
        h += texto

    # ---------- 3. calificación ----------
    fuente = (f"{p.get('plan_nombre')} · Mapa Urbanístic de Catalunya" if muc else
              "PIU del Ajuntament de Barcelona") if p else ""
    h.append(Paragraph("3. Calificación urbanística" + (f" ({_e(fuente)})" if fuente else ""), ST["h2"]))
    if p:
        filas = [[Paragraph("<b>Clave</b>", ST["cellb"]), Paragraph("<b>Descripción</b>", ST["cellb"]),
                  Paragraph("<b>Planeamiento</b>", ST["cellb"]), Paragraph("<b>¿Admite vivienda?</b>", ST["cellb"])]]
        for c in p["calificaciones"]:
            col = {"si": "#047857", "revisar": "#b45309", "no": "#b91c1c"}[c["resultado"]]
            filas.append([Paragraph(f"<b>{_e(c['clave'])}</b>", ST["cellb"]),
                          Paragraph(_e(c["descripcion"]) + (f" · {_e(c['detalle'])}" if c.get("detalle") else "")
                                    + f'<br/><font color="#6b7280">{_e(c["motivo"])}</font>', ST["cell"]),
                          Paragraph(_e(c["plan"]), ST["cell"]),
                          Paragraph(f'<font color="{col}"><b>{RES[c["resultado"]]}</b></font>', ST["cell"])])
        if len(filas) == 1:
            filas.append([Paragraph("—", ST["cell"]), Paragraph("Sin calificación para la parcela.", ST["cell"]), "", ""])
        h.append(_tabla(filas, [22 * mm, 90 * mm, 38 * mm, 30 * mm]))
        notas = []
        if p.get("parcial"):
            notas.append(f"La parcela tiene varias calificaciones ({', '.join(p['claves'])}).")
        if p.get("aproximada"):
            notas.append("Calificación tomada de la zona más cercana al centro de la parcela: compruébese en el plano.")
        if p.get("patrimonio"):
            notas.append(f"Elementos del catálogo de patrimonio que afectan a la parcela: {p['patrimonio']}.")
        if p.get("suspensiones"):
            notas.append(f"Suspensiones de licencias que afectan a la parcela: {p['suspensiones']}. Deben revisarse.")
        for n in notas:
            h.append(Paragraph(_e(n), ST["small"]))
    else:
        h.append(Paragraph(_e(r.get("piu_error") or "Sin datos de calificación urbanística."), ST["p"]))

    # ---------- 4. densidad ----------
    h.append(Paragraph("4. Análisis de densidad de la finca", ST["h2"]))
    if d:
        criterio = ("Se suman los m² construidos sobre rasante de cada inmueble de la finca según el listado del Catastro "
                    "(incluida su parte de elementos comunes), sin sótanos ni semisótanos y sin los comercios, salvo el "
                    "local objeto del cambio de uso. El número máximo de viviendas es la superficie dividida entre el módulo; "
                    "hay capacidad si las viviendas actuales más una no superan ese máximo.")
        if d.get("redondeo") == "medio":
            criterio += " Según el planeamiento municipal, la fracción de 0,50 o más se redondea hacia arriba."
        else:
            criterio += " El máximo se redondea hacia abajo."
        h.append(Paragraph(criterio, ST["p"]))
        h.append(Spacer(1, 5))
        h.append(_ficha([("m² sobre rasante que suman", f"{_n(d['m2_sobre_rasante'])} m²"),
                         ("Viviendas actuales", str(d["viviendas_actuales"])),
                         ("m² bajo rasante (no suman)", f"{_n(d['m2_bajo_rasante'])} m²")], 3, W))
        filas = [[Paragraph(f"<b>{t}</b>", ST["cellb"]) for t in
                  ("Módulo", "Superficie / módulo", "Máximo de viviendas", "Actuales + 1", "Resultado")]]
        for m in d["modulos"]:
            col = "#047857" if m["cabe"] else "#b91c1c"
            filas.append([Paragraph(f"{m['modulo']} m²/vivienda", ST["cell"]), Paragraph(_n(m["exacto"], 2), ST["cell"]),
                          Paragraph(f"<b>{m['maximo']}</b>", ST["cellb"]),
                          Paragraph(str(d["viviendas_actuales"] + 1), ST["cell"]),
                          Paragraph(f'<font color="{col}"><b>{"Cabe una vivienda más" if m["cabe"] else "No cabe"}</b></font>', ST["cell"])])
        h.append(_tabla(filas, [36 * mm, 34 * mm, 36 * mm, 28 * mm, 46 * mm]))
        exc = [f"{_n(val)} m² de {k}" for k, val in (d.get("m2_excluidos") or {}).items() if val]
        if exc:
            h.append(Paragraph("No suman: " + ", ".join(exc) + ".", ST["small"]))
        for a in d.get("avisos") or []:
            h.append(Paragraph("Aviso: " + _e(a), ST["small"]))

        # listado
        inm = r.get("inmuebles") or []
        if inm:
            h.append(Spacer(1, 6))
            h.append(Paragraph(f"<b>Inmuebles de la finca ({len(inm)})</b>", ST["pb"]))
            h.append(Spacer(1, 3))
            filas = [[Paragraph(f"<b>{t}</b>", ST["cellb"]) for t in
                      ("Ref. catastral", "Esc.", "Planta", "Puerta", "Uso", "m²", "Densidad")]]
            for i in inm:
                if i["sobre_rasante"] is False:
                    dens = "No (bajo rasante)"
                elif i.get("excluido"):
                    dens = f"No ({i['excluido']})"
                else:
                    dens = "Suma (local)" if i.get("es_local") else "Suma"
                st = ST["cellb"] if i.get("es_local") else ST["cell"]
                filas.append([Paragraph(_e(i["rc"]), st), Paragraph(_e(i.get("escalera")), st),
                              Paragraph(_e(i.get("planta")), st), Paragraph(_e(i.get("puerta")), st),
                              Paragraph(_e(i["uso"]), st), Paragraph(_n(i["m2"]), st), Paragraph(dens, st)])
            filas.append([Paragraph("<b>Total que suma</b>", ST["cellb"]), "", "", "", "",
                          Paragraph(f"<b>{_n(d['m2_sobre_rasante'])}</b>", ST["cellb"]), ""])
            t = _tabla(filas, [42 * mm, 12 * mm, 14 * mm, 14 * mm, 44 * mm, 18 * mm, 36 * mm])
            t.setStyle(TableStyle([("BACKGROUND", (0, -1), (-1, -1), SURF)]))
            h.append(t)
    else:
        h.append(Paragraph(_e(r.get("catastro_error") or "Sin datos del Catastro."), ST["p"]))

    # ---------- 5. normativa ----------
    h.append(Paragraph("5. Condiciones normativas", ST["h2"]))
    if bcn or not muc:
        plan_txt = ("las <b>Normas Urbanísticas del Plan General Metropolitano (PGM)</b> y del planeamiento derivado "
                    "que afecte a la parcela")
    else:
        plan_txt = f"la normativa urbanística de aplicación (<b>{_e(p.get('plan_nombre'))}</b> y el planeamiento derivado que afecte a la parcela)"
    normas = [
        f"El cambio de uso de local a vivienda debe cumplir {plan_txt}: uso admitido en la zona, densidad máxima de "
        "viviendas, condiciones de la vivienda en planta baja, alturas y edificabilidad.",
        "La vivienda resultante debe cumplir el <b>Decreto 141/2012, de 30 de octubre, sobre condiciones mínimas de "
        "habitabilidad de las viviendas y la cédula de habitabilidad</b> (superficie útil mínima, programa funcional, "
        "altura libre, iluminación y ventilación naturales, fachada a vía pública o espacio abierto, etc.).",
        "También son de aplicación el Código Técnico de la Edificación (CTE) y la normativa de accesibilidad vigente.",
        "Antes de las obras debe obtenerse la licencia o el título habilitante municipal para el cambio de uso, y "
        "después la cédula de habitabilidad.",
        "Compruébese en el Registro de la Propiedad (nota simple) la descripción de la finca y, si existen, los "
        "estatutos de la comunidad de propietarios.",
    ]
    for n in normas:
        h.append(Paragraph("• " + n, ST["p"]))
        h.append(Spacer(1, 2))
    h.append(Spacer(1, 6))
    h.append(Paragraph("Este informe es orientativo y se ha elaborado de forma automática con datos públicos del Catastro y "
                       "del planeamiento urbanístico consultados en la fecha indicada. No sustituye la consulta urbanística "
                       "municipal, el informe técnico de un arquitecto ni la licencia correspondiente.", ST["small"]))

    doc.build(h, onFirstPage=_pie, onLaterPages=_pie)
    return buf.getvalue()
