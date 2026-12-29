"""Informe de viabilidad de cambio de uso en PDF, con el mismo aspecto que la web (HTML + CSS con WeasyPrint)."""
from __future__ import annotations

import base64
import io
from datetime import datetime
from html import escape
from pathlib import Path
from zoneinfo import ZoneInfo

import httpx

from . import catastro

STATIC = Path(__file__).parent / "static"
RES = {"si": ("green", "Admite vivienda"), "revisar": ("amber", "Revisar plan"), "no": ("red", "No admite vivienda")}
ICONO = {"si": "✓", "depende": "≈", "revisar": "?", "incompleto": "?", "no": "✕"}


def _e(v) -> str:
    return escape("" if v is None else str(v))


def _n(v, dec: int = 0) -> str:
    if v is None:
        return "—"
    s = f"{v:,.{dec}f}"
    return s.replace(",", "X").replace(".", ",").replace("X", ".")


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


def _plano_marcado(png: bytes) -> str:
    """Plano catastral con una diana en el centro de la parcela, como data URI."""
    from PIL import Image as PImage, ImageDraw
    im = PImage.open(io.BytesIO(png)).convert("RGB")
    w, h = im.size
    cx, cy = w // 2, h // 2
    dr = ImageDraw.Draw(im)
    col = (232, 51, 109)
    dr.ellipse([cx - 22, cy - 22, cx + 22, cy + 22], outline=col, width=5)
    for a, b in (((-36, 0), (-12, 0)), ((12, 0), (36, 0)), ((0, -36), (0, -12)), ((0, 12), (0, 36))):
        dr.line([cx + a[0], cy + a[1], cx + b[0], cy + b[1]], fill=col, width=4)
    dr.ellipse([cx - 4, cy - 4, cx + 4, cy + 4], fill=col)
    out = io.BytesIO()
    im.save(out, "PNG")
    return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()


def _campo(etq: str, val, ancho: int = 1) -> str:
    return (f'<td colspan="{ancho}"><div class="lab">{_e(etq)}</div>'
            f'<div class="campo">{_e(val) if val not in (None, "") else "&nbsp;"}</div></td>')


CSS = """
@font-face{font-family:Jakarta;src:url(fonts/PlusJakartaSans-400.ttf);font-weight:400}
@font-face{font-family:Jakarta;src:url(fonts/PlusJakartaSans-600.ttf);font-weight:600}
@font-face{font-family:Jakarta;src:url(fonts/PlusJakartaSans-700.ttf);font-weight:700}
@font-face{font-family:Jakarta;src:url(fonts/PlusJakartaSans-800.ttf);font-weight:800}
@page{size:A4;margin:14mm 13mm 16mm;
  @bottom-left{content:"Propia Real Estate · propiarealestate.es · Informe orientativo";font:400 7.5pt Jakarta;color:#9ca3af}
  @bottom-right{content:"__RC__ · Página " counter(page) " de " counter(pages);font:400 7.5pt Jakarta;color:#9ca3af}}
*{box-sizing:border-box}
body{font-family:Jakarta,sans-serif;font-size:9pt;color:#111827;margin:0;line-height:1.4}
.barra{height:5px;border-radius:3px;background:linear-gradient(90deg,#e8336d,#a64bf4);margin-bottom:12px}
.top{display:flex;align-items:center;justify-content:space-between;margin-bottom:12px}
.brand{display:flex;align-items:center;gap:7px}
.brand img{width:24px;height:24px}
.brand-name{font-size:17pt;font-weight:800;letter-spacing:-.04em}
.chip{white-space:nowrap;font-size:8pt;font-weight:700;color:#b0124a;background:#fdeef3;border:1px solid #f8cfdc;padding:1px 8px;border-radius:999px}
.fecha{text-align:right;font-size:7.5pt;color:#6b7280}
.hero{background:linear-gradient(110deg,#fdf2f7,#f6effd);border:1px solid #f3e3ee;border-radius:12px;padding:14px 16px;margin-bottom:12px}
h1{font-size:17pt;font-weight:800;letter-spacing:-.03em;margin:0 0 3px}
.hero .sub{color:#374151;font-size:9pt}
.rcbig{display:inline-block;margin-top:8px;font-weight:800;font-size:11pt;letter-spacing:.04em;background:#fff;border:1px solid #e5e7eb;border-radius:8px;padding:4px 10px}
.panel{border:1px solid #e5e7eb;border-radius:10px;background:#fff;padding:12px 14px;margin-bottom:11px;page-break-inside:avoid}
h2{font-size:11pt;font-weight:700;margin:0 0 9px;display:flex;align-items:center;gap:7px}
h2 .num{display:inline-block;width:18px;height:18px;line-height:18px;text-align:center;border-radius:50%;
  background:linear-gradient(135deg,#e8336d,#a64bf4);color:#fff;font-size:8pt;font-weight:800}
.verdict{border-width:2px;padding:13px 16px}
.verdict.si{background:#ecfdf5;border-color:#a7f3d0}.verdict.si .vt{color:#047857}
.verdict.no{background:#fef2f2;border-color:#fecaca}.verdict.no .vt{color:#b91c1c}
.verdict.depende,.verdict.revisar,.verdict.incompleto{background:#fffbeb;border-color:#fde68a}
.verdict.depende .vt,.verdict.revisar .vt,.verdict.incompleto .vt{color:#b45309}
.vt{font-size:14pt;font-weight:800;letter-spacing:-.02em;margin-bottom:5px}
.vt .ic{display:inline-block;width:22px;height:22px;line-height:22px;text-align:center;border-radius:50%;background:currentColor;margin-right:6px}
.vt .ic span{color:#fff;font-size:11pt}
ul{margin:4px 0 0;padding-left:16px}li{margin:2px 0}
.avisos li{color:#78350f}
table.f{width:100%;border-collapse:separate;border-spacing:6px 0;margin:0 -6px}
table.f td{vertical-align:top;padding-bottom:7px}
.lab{font-size:7.5pt;color:#6b7280;margin-bottom:2px}
.campo{background:#faf8fb;border:1px solid #e5e7eb;border-radius:7px;padding:5px 8px;font-weight:600;font-size:9pt;min-height:22px}
.cols{display:flex;gap:11px}.cols>.panel{flex:1}
.kpis{display:flex;gap:22px;margin-bottom:9px}
.stat .k{font-size:7.5pt;color:#6b7280}.stat .v{font-size:18pt;font-weight:800;letter-spacing:-.03em;line-height:1.15}
.b{display:inline-block;font-size:7.5pt;font-weight:600;padding:1px 7px;border-radius:999px;border:1px solid #e5e7eb;background:#faf8fb;color:#374151;white-space:nowrap}
.b.green{background:#ecfdf5;border-color:#a7f3d0;color:#047857}
.b.amber{background:#fffbeb;border-color:#fde68a;color:#b45309}
.b.red{background:#fef2f2;border-color:#fecaca;color:#b91c1c}
.calif{margin:6px 0 4px}.muted{color:#6b7280}.small{font-size:7.5pt}
.tw{border:1px solid #e5e7eb;border-radius:8px;overflow:hidden}
table.t{width:100%;border-collapse:collapse;font-size:8pt}
table.t th{background:#faf8fb;font-weight:600;color:#374151;text-align:left;padding:5px 7px;border-bottom:1px solid #e5e7eb;white-space:nowrap}
table.t td{padding:4px 7px;border-bottom:1px solid #f1f1f4}
table.t tr:last-child td{border-bottom:0}
table.t .num{text-align:right}
table.t tr.sel td{background:#fdeef3;font-weight:700}
table.t tr.bajo td{color:#9ca3af}
table.t tr.tot td{background:#faf8fb;font-weight:700;border-top:1px solid #e5e7eb}
.rc{font-family:monospace;font-size:7.5pt}
.loc{display:flex;gap:12px}
.loc .datos{flex:1}
.plano{width:78mm;flex:none}
.plano img{width:78mm;height:78mm;border:1px solid #e5e7eb;border-radius:8px;display:block}
.mini{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:8px}
.tile{background:#faf8fb;border:1px solid #e5e7eb;border-radius:8px;padding:6px 9px;width:100%}
.tile .k{font-size:7pt;color:#6b7280}.tile .v{font-weight:700;font-size:9pt}
a{color:#b5246f;text-decoration:none}
.btn{display:inline-block;border:1px solid #e5e7eb;border-radius:999px;padding:3px 10px;font-weight:600;font-size:7.5pt;color:#111827;margin:4px 4px 0 0}
.normas{display:flex;flex-wrap:wrap;gap:6px}
.norma{display:flex;gap:8px;align-items:flex-start;background:#faf8fb;border:1px solid #e5e7eb;border-radius:8px;padding:7px 10px;width:49%}
.norma.ancha{width:100%}
.norma .ico{flex:none;width:24px;height:20px;line-height:20px;text-align:center;border-radius:6px;background:#fdeef3;color:#b0124a;font-weight:800;font-size:7.5pt}
.norma b{display:block;font-size:8.5pt}.norma .d{color:#374151;font-size:8pt}
.legal{font-size:7pt;color:#9ca3af;margin-top:7px}
"""


def generar(r: dict, loc: dict, usuario: str = "") -> bytes:
    from weasyprint import HTML

    piso, p, d, v = r.get("piso"), r.get("piu"), r.get("densidad"), r["veredicto"]
    muc = bool(p and p.get("fuente") == "MUC")
    ahora = datetime.now(ZoneInfo("Europe/Madrid"))
    mun = r.get("municipio") or (piso or {}).get("municipio", "")

    if piso:
        sub = f"{piso['tipo_via']} {piso['calle']} {piso['numero']}".strip()
        extra = " · ".join(x for x in (f"Esc. {piso['escalera']}" if piso["escalera"] else "",
                                       f"Planta {piso['planta']}" if piso["planta"] else "",
                                       f"Puerta {piso['puerta']}" if piso["puerta"] else "") if x)
        sub += (" · " + extra if extra else "") + f" · {piso['cp']} {mun}"
    else:
        sub = f"{(p or {}).get('direccion', '')} · {mun}"

    # ---- veredicto ----
    avisos = "".join(f"<li>{_e(a)}</li>" for a in v["avisos"])
    veredicto = f"""<div class="panel verdict {v['estado']}">
      <div class="vt"><span class="ic"><span>{ICONO.get(v['estado'], '?')}</span></span>{_e(v['titulo'])}</div>
      <ul>{''.join(f'<li>{_e(m)}</li>' for m in v['motivos'])}</ul>
      {f'<ul class="avisos">{avisos}</ul>' if avisos else ''}</div>"""

    # ---- 1. inmueble ----
    if piso:
        filas = [[("Calle", f"{piso['tipo_via']} {piso['calle']}".strip(), 2), ("Número", piso["numero"], 1),
                  ("Escalera", piso["escalera"], 1), ("Planta", piso["planta"], 1), ("Puerta", piso["puerta"], 1)],
                 [("Código postal", piso["cp"], 1), ("Municipio", mun, 1), ("Uso actual", piso["uso"], 1),
                  ("Superficie construida", f"{_n(piso['m2'])} m²" if piso["m2"] is not None else "", 1),
                  ("Año construcción", piso["anio"], 1), ("", "", 1)],
                 [("Ref. catastral del inmueble", piso["rc"], 3), ("Ref. catastral de la finca", r["rc14"], 3)]]
    else:
        filas = [[("Dirección", (p or {}).get("direccion", ""), 4), ("Municipio", mun, 2)],
                 [("Ref. catastral de la finca", r["rc14"], 6)]]
    cuerpo = "".join("<tr>" + "".join(_campo(a, b, c) if a else "<td></td>" for a, b, c in f) + "</tr>" for f in filas)
    registro = ('<div class="small" style="margin-top:2px;padding:6px 9px;border-radius:7px;background:#fffbeb;'
                'border:1px solid #fde68a;color:#78350f"><b>Uso residencial en el Catastro.</b> Comprueba en el Registro de '
                'la Propiedad (nota simple) que también conste como vivienda.</div>') if r.get("aviso_registro") else ""
    inmueble = f"""<div class="panel"><h2><span class="num">1</span>Inmueble</h2>
      <table class="f"><colgroup>{'<col style="width:16.66%">' * 6}</colgroup>{cuerpo}</table>{registro}
      <a class="btn" href="{_e(r['catastro_url'])}">Ver la finca en el Catastro</a></div>"""

    # ---- 2. localización ----
    tiles = []
    if loc.get("x") is not None:
        tiles += [("Coordenadas UTM (ETRS89, huso 31N)", f"X {_n(loc['x'], 1)} · Y {_n(loc['y'], 1)}"),
                  ("Latitud, longitud", f"{loc['lat']:.6f}, {loc['lon']:.6f}")]
    if p:
        tiles.append(("Parcela", p.get("direccion") or "—"))
        if p.get("codigo_parcela"):
            tiles.append(("Código de parcela", p["codigo_parcela"]))
        if p.get("superficie_parcela"):
            tiles.append(("Superficie de solar", f"{_n(p['superficie_parcela'], 2)} m²"))
    tiles_html = "".join(f'<div class="tile"><div class="k">{_e(k)}</div><div class="v">{_e(val)}</div></div>' for k, val in tiles)
    botones = ""
    if p:
        botones += f'<a class="btn" href="{_e(p["url"])}">{"Ver la parcela en el PIU" if not muc else _e(p.get("normas_label") or "Normativa")}</a>'
    if loc.get("lat") is not None:
        botones += f'<a class="btn" href="https://www.google.com/maps/search/?api=1&amp;query={loc["lat"]:.6f},{loc["lon"]:.6f}">Ver en el mapa</a>'
    plano = (f'<div class="plano"><img src="{_plano_marcado(loc["plano"])}"><div class="muted small" style="margin-top:3px">'
             'Plano catastral © D. G. del Catastro. La diana marca la parcela.</div></div>') if loc.get("plano") else ""
    localiz = f"""<div class="panel"><h2><span class="num">2</span>Localización y geolocalización</h2>
      <div class="loc"><div class="datos"><div class="mini">{tiles_html or '<div class="muted">Sin coordenadas del Catastro.</div>'}</div>{botones}</div>{plano}</div></div>"""

    # ---- 3. calificación ----
    if p:
        col, txt = RES[p["resultado"]]
        califs = "".join(
            f"""<div class="calif"><b>{_e(c['clave'])}</b> <span class="b {RES[c['resultado']][0]}">{RES[c['resultado']][1]}</span>
            · {_e(c['descripcion'])}{(' · ' + _e(c['detalle'])) if c.get('detalle') else ''}
            <div class="muted small">{_e(c['motivo'])}</div><div class="muted small">{_e(c['plan'])}</div></div>"""
            for c in p["calificaciones"])
        notas = []
        if p.get("patrimonio"):
            notas.append(f'<span class="b amber">Patrimonio: {p["patrimonio"]}</span>')
        if p.get("suspensiones"):
            notas.append(f'<span class="b amber">Suspensiones de licencias: {p["suspensiones"]}</span>')
        if p.get("aproximada"):
            notas.append('<span class="b amber">Calificación aproximada</span>')
        tit = f"Calificación urbanística ({_e(p['plan_nombre'])})" if muc else "Calificación urbanística (PIU)"
        enlace = _e(p.get("normas_label") or "Normativa") if muc else "Ver la ficha en el PIU"
        calif = f"""<div class="panel"><h2><span class="num">3</span>{tit}</h2>
          <div class="kpis"><div class="stat"><div class="k">Clave</div><div class="v">{_e(', '.join(p['claves']) or '—')}</div></div>
          <div class="stat"><div class="k">¿Admite vivienda?</div><div style="margin-top:7px"><span class="b {col}">{txt}</span></div></div></div>
          {califs}
          <div class="muted small" style="margin-top:4px">Parcela: {_e(p.get('direccion'))}{(' · ' + _n(p['superficie_parcela'], 2) + ' m² de solar') if p.get('superficie_parcela') else ''}</div>
          {('<div style="margin-top:6px">' + ' '.join(notas) + '</div>') if notas else ''}
          <a class="btn" href="{_e(p['url'])}">{enlace}</a></div>"""
    else:
        calif = f"""<div class="panel"><h2><span class="num">3</span>Calificación urbanística</h2>
          <div class="muted">{_e(r.get('piu_error') or 'Sin datos de calificación urbanística.')}</div></div>"""

    # ---- 4. densidad ----
    if d:
        mods = "".join(
            f"""<tr><td>{m['modulo']} m²</td><td class="num">{_n(m['exacto'], 2)}</td><td class="num"><b>{m['maximo']}</b></td>
            <td class="num">{d['viviendas_actuales'] + 1}</td>
            <td><span class="b {'green' if m['cabe'] else 'red'}">{'Cabe' if m['cabe'] else 'No cabe'}</span></td></tr>"""
            for m in d["modulos"])
        exc = [f"{_n(val)} m² de {k}" for k, val in (d.get("m2_excluidos") or {}).items() if val]
        extra = ""
        if exc:
            extra += f'<div class="muted small" style="margin-top:6px">No suman: {_e(", ".join(exc))}.</div>'
        if d.get("m2_bajo_rasante"):
            extra += f'<div class="muted small" style="margin-top:4px">No suman {_n(d["m2_bajo_rasante"])} m² bajo rasante (sótanos y semisótanos).</div>'
        if d.get("redondeo") == "medio":
            extra += '<div class="muted small" style="margin-top:4px">La fracción de 0,50 o más se redondea hacia arriba.</div>'
        extra += "".join(f'<div class="muted small" style="margin-top:4px">{_e(a)}</div>' for a in d.get("avisos") or [])
        dens = f"""<div class="panel"><h2><span class="num">4</span>Densidad de la finca (Catastro)</h2>
          <div class="kpis"><div class="stat"><div class="k">m² que suman</div><div class="v">{_n(d['m2_sobre_rasante'])}</div></div>
          <div class="stat"><div class="k">Viviendas actuales</div><div class="v">{d['viviendas_actuales']}</div></div></div>
          <div class="tw"><table class="t"><tr><th>Módulo</th><th class="num">m²/mód.</th><th class="num">Máx.</th>
          <th class="num">Act.+1</th><th>Resultado</th></tr>{mods}</table></div>{extra}</div>"""
    else:
        dens = f"""<div class="panel"><h2><span class="num">4</span>Densidad de la finca (Catastro)</h2>
          <div class="muted">{_e(r.get('catastro_error') or 'Sin datos del Catastro.')}</div></div>"""

    # ---- 5. inmuebles ----
    inm = r.get("inmuebles") or []
    lista = ""
    if inm and d:
        filas_i = []
        for i in inm:
            if i["sobre_rasante"] is False:
                dn = "—"
            elif i.get("excluido"):
                dn = f'<span class="muted">No ({_e(i["excluido"])})</span>'
            else:
                dn = "Suma (tu local)" if i.get("es_local") else "Suma"
            cls = "sel" if i.get("es_local") else ("bajo" if i["sobre_rasante"] is False else "")
            sr = "No" if i["sobre_rasante"] is False else ("Sí" if i["sobre_rasante"] else "¿?")
            filas_i.append(f"""<tr class="{cls}"><td>{_e(i.get('escalera'))}</td><td>{_e(i.get('planta'))}</td><td>{_e(i.get('puerta'))}</td>
              <td>{_e(i['uso'])}</td><td class="num">{_n(i['m2'])}</td><td>{sr}</td><td>{dn}</td><td class="rc">{_e(i['rc'])}</td></tr>""")
        filas_i.append(f'<tr class="tot"><td colspan="4">Total que suma para la densidad</td><td class="num">{_n(d["m2_sobre_rasante"])} m²</td><td colspan="3"></td></tr>')
        lista = f"""<div class="panel" style="page-break-inside:auto"><h2><span class="num">6</span>Inmuebles de la finca ({len(inm)})</h2>
          <div class="tw"><table class="t"><thead><tr><th>Esc.</th><th>Planta</th><th>Puerta</th><th>Uso</th><th class="num">m²</th>
          <th>Sobre rasante</th><th>Densidad</th><th>Ref. catastral</th></tr></thead>{''.join(filas_i)}</table></div>
          <div class="muted small" style="margin-top:6px">m² construidos de cada inmueble según el listado del Catastro (con sus elementos
          comunes). Suman los que están sobre rasante, salvo los demás comercios de la finca.</div></div>"""

    # ---- 6. normativa ----
    plan = ("Normas Urbanísticas del PGM", "Plan General Metropolitano y planeamiento derivado: uso admitido, densidad, "
            "condiciones de la vivienda en planta baja, alturas y edificabilidad.")
    if muc:
        plan = (f"Normativa urbanística · {p.get('plan_nombre')}", "Y el planeamiento derivado: uso admitido, densidad, "
                "condiciones de la vivienda en planta baja, alturas y edificabilidad.")
    normas = [
        ("PGM" if not muc else "PLAN", *plan),
        ("D141", "Decreto 141/2012, de 30 de octubre",
         "Condiciones mínimas de habitabilidad de las viviendas y cédula de habitabilidad: superficie útil, programa, "
         "altura libre, iluminación y ventilación naturales."),
        ("CTE", "Código Técnico de la Edificación y accesibilidad", "Seguridad, salubridad, eficiencia energética y accesibilidad."),
        ("LIC", "Licencia y cédula", "Licencia o comunicación municipal del cambio de uso y, al terminar, cédula de habitabilidad."),
        ("REG", "Registro de la Propiedad", "Nota simple y estatutos de la comunidad de propietarios."),
    ]
    normativa = f"""<div class="panel"><h2><span class="num">5</span>Condiciones normativas</h2>
      <div class="muted small" style="margin-bottom:7px">El cambio de uso de local a vivienda debe cumplir:</div>
      <div class="normas">{''.join(f'<div class="norma{" ancha" if k < 2 else ""}"><div class="ico">{_e(i)}</div><div><b>{_e(t)}</b><div class="d">{_e(dd)}</div></div></div>' for k, (i, t, dd) in enumerate(normas))}</div>
      <div class="legal">Informe orientativo elaborado automáticamente con datos públicos del Catastro y del planeamiento urbanístico
      en la fecha indicada. No sustituye la consulta urbanística municipal, el informe técnico de un arquitecto ni la licencia.</div></div>"""

    logo = "data:image/png;base64," + base64.b64encode((STATIC / "icon-192.png").read_bytes()).decode()
    html = f"""<!doctype html><html lang="es"><head><meta charset="utf-8"><title>Informe de viabilidad · {_e(r['rc'])}</title>
<style>{CSS.replace('__RC__', _e(r['rc']))}</style></head><body>
<div class="barra"></div>
<div class="top"><div class="brand"><img src="{logo}"><span class="brand-name">Propia</span><span class="chip">Cambio de uso</span></div>
<div class="fecha">Informe generado el {ahora:%d/%m/%Y} a las {ahora:%H:%M}{('<br>por ' + _e(usuario)) if usuario else ''}</div></div>
<div class="hero"><h1>Informe de viabilidad de cambio de uso</h1>
<div class="sub">De local a vivienda · {_e(sub)}</div><div class="rcbig">{_e(r['rc'])}</div></div>
{veredicto}
{inmueble}
{localiz}
<div class="cols">{calif}{dens}</div>
{normativa}
{lista}
</body></html>"""
    return HTML(string=html, base_url=str(STATIC) + "/").write_pdf()
