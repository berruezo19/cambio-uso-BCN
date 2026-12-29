import json
import pathlib

import httpx
import pytest
from fastapi.testclient import TestClient

from app import analisis, catastro
from app.main import app
from conftest import cliente

FIXTURE = json.loads((pathlib.Path(__file__).parent / "catastro_parcela.json").read_text())


def finca(units):
    """Respuesta del Catastro con varios inmuebles: (planta, uso, m2)."""
    items = []
    for n, (pt, uso, m2) in enumerate(units, 1):
        items.append({
            "rc": {"pc1": "7410908", "pc2": "DF2871A", "car": f"{n:04d}", "cc1": "X", "cc2": "Y"},
            "dt": {"nm": "BARCELONA", "locs": {"lous": {"lourb": {
                "dir": {"tv": "CL", "nv": "SANTS", "pnp": "200"}, "loint": {"es": "1", "pt": pt, "pu": "01"}, "dp": "08028"}}}},
            "debi": {"luso": uso, "sfc": str(m2), "ant": "1960"},
        })
    return {"consulta_dnprcResult": {"control": {"cudnp": len(items)}, "lrcdnp": {"rcdnp": items}}}


def piu_json(claves):
    return {
        "pa": {"identificacio_parcela": {"adreca": "C de Sants, 200", "ref_cadastral": "7410908DF2871A", "sup_pa": 300.0},
               "cp": {"total_elements": 0}, "su": {"total_elements": 0}},
        "qu": {"total_elements": len(claves), "elements": [{"c_codi": c, "c_descripcio": "Zona", "c_codi_pla": "PGM"} for c in claves]},
    }


@pytest.fixture
def mock(monkeypatch):
    state = {"cat": None, "piu": None}

    def handler(req: httpx.Request):
        if "catastro" in req.url.host:
            if state["cat"] is None:
                return httpx.Response(503)
            return httpx.Response(200, json=state["cat"])
        d = state["piu"]
        if "/ElementsPa/" in req.url.path:
            return httpx.Response(200, json={"qu": d["qu"]})
        return httpx.Response(200, json={"pa": d["pa"]})

    real = httpx.Client
    monkeypatch.setattr(analisis.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler), **k))
    monkeypatch.setattr(catastro.time, "sleep", lambda s: None)
    catastro._cache.clear()
    return state


def test_plantas():
    assert catastro.sobre_rasante("BJ") and catastro.sobre_rasante("00") and catastro.sobre_rasante("03")
    assert catastro.sobre_rasante("EN") and catastro.sobre_rasante("AT")
    assert catastro.sobre_rasante("-1") is False and catastro.sobre_rasante("SS") is False and catastro.sobre_rasante("ST") is False
    assert catastro.sobre_rasante("") is None


def test_fixture_real_del_catastro():
    units = [catastro._inmueble(i) for i in FIXTURE["consulta_dnprcResult"]["lrcdnp"]["rcdnp"]]
    assert units[0]["rc"] == "7510410DF2871B0001TJ"
    assert units[0]["calle"] == "Tenor Masini" and units[0]["tipo_via"] == "Calle" and units[0]["numero"] == "20"
    assert units[0]["planta"] == "EN" and units[0]["m2"] == 150 and units[0]["uso"] == "Residencial"


def test_cabe_con_los_tres(mock):
    # local consultado 100 + 3 x 135 = 505 m2; el sótano no cuenta. 3 viviendas -> 505/100 = 5 -> cabe
    mock["cat"] = finca([("BJ", "Comercial", 100), ("01", "Residencial", 135), ("02", "Residencial", 135),
                         ("03", "Residencial", 135), ("-1", "Almacen-Estacionamiento", 200)])
    mock["piu"] = piu_json(["13b"])
    r = analisis.analizar("7410908DF2871A0001XY")
    assert r["piso"]["uso"] == "Comercial" and r["piso"]["planta"] == "BJ"
    d = r["densidad"]
    assert d["m2_sobre_rasante"] == 505 and d["viviendas_actuales"] == 3 and d["m2_excluidos"]["comercios"] == 0
    assert [m["maximo"] for m in d["modulos"]] == [6, 5, 5]
    assert r["veredicto"]["estado"] == "si"


def test_depende_del_modulo(mock):
    # 345 m2 (sin el local), 3 viviendas: /80 = 4 (cabe), /85 = 4 (cabe), /100 = 3 (no)
    mock["cat"] = finca([("BJ", "Comercial", 70), ("01", "Residencial", 115), ("02", "Residencial", 115), ("03", "Residencial", 115)])
    mock["piu"] = piu_json(["13a"])
    r = analisis.analizar("7410908DF2871A")
    assert [m["cabe"] for m in r["densidad"]["modulos"]] == [True, True, False]
    assert r["veredicto"]["estado"] == "depende"


def test_no_por_calificacion(mock):
    mock["cat"] = finca([("BJ", "Comercial", 500), ("01", "Residencial", 100)])
    mock["piu"] = piu_json(["7a"])
    r = analisis.analizar("7410908DF2871A0001XY")
    assert r["veredicto"]["estado"] == "no"
    assert "7a" in r["veredicto"]["motivos"][0]


def test_no_por_densidad(mock):
    mock["cat"] = finca([("BJ", "Comercial", 70), ("01", "Residencial", 80), ("02", "Residencial", 80)])
    mock["piu"] = piu_json(["13b"])
    r = analisis.analizar("7410908DF2871A")
    assert r["veredicto"]["estado"] == "no"


def test_catastro_caido(mock):
    mock["piu"] = piu_json(["13b"])
    r = analisis.analizar("7410908DF2871A")
    assert r["catastro_error"] and r["densidad"] is None and r["veredicto"]["estado"] == "incompleto"
    assert r["piu"]["cumple"]


def test_api(mock):
    mock["cat"] = finca([("BJ", "Comercial", 100), ("01", "Residencial", 210)])
    mock["piu"] = piu_json(["13b"])
    c = cliente()
    assert c.get("/salud").json() == {"ok": True}
    assert "Cambio de uso" in c.get("/").text
    assert c.get("/api/analisis", params={"rc": "123"}).status_code == 400
    r = c.get("/api/analisis", params={"rc": "7410908 DF2871A 0001 XY"}).json()
    assert r["veredicto"]["estado"] == "si" and r["piso"]["rc"] == "7410908DF2871A0001XY"


def test_edificio_sin_division_horizontal(mock, monkeypatch):
    mock["piu"] = piu_json(["13a"])
    one = finca([("OD", "Residencial", 900)])
    detail = {"consulta_dnprcResult": {"bico": {"bi": {}, "lcons": [
        {"lcd": "COMERCIO", "dt": {"lourb": {"loint": {"pt": "00", "pu": "01"}}}, "dfcons": {"stl": "150"}},
        {"lcd": "VIVIENDA", "dt": {"lourb": {"loint": {"pt": "01", "pu": "01"}}}, "dfcons": {"stl": "90"}},
        {"lcd": "VIVIENDA", "dt": {"lourb": {"loint": {"pt": "01", "pu": "01"}}}, "dfcons": {"stl": "10"}},
        {"lcd": "VIVIENDA", "dt": {"lourb": {"loint": {"pt": "02", "pu": "01"}}}, "dfcons": {"stl": "100"}},
        {"lcd": "ALMACEN", "dt": {"lourb": {"loint": {"pt": "-1", "pu": "01"}}}, "dfcons": {"stl": "200"}},
        {"lcd": "ELEMENTOS COMUNES", "dfcons": {"stl": "50"}},
    ]}}}

    def handler(req):
        if "catastro" in req.url.host:
            return httpx.Response(200, json=detail if len(req.url.params["RefCat"]) == 20 else one)
        d = mock["piu"]
        return httpx.Response(200, json={"qu": d["qu"]} if "/ElementsPa/" in req.url.path else {"pa": d["pa"]})

    monkeypatch.setattr(analisis.httpx, "Client", lambda **k: _C(handler, **k))
    r = analisis.analizar("7410908DF2871A")
    d = r["densidad"]
    # sin el comercio (150), con las zonas comunes (50): 90 + 10 + 100 + 50 = 250
    assert d["m2_sobre_rasante"] == 250 and d["m2_bajo_rasante"] == 200
    assert d["m2_excluidos"] == {"comercios": 150}
    assert d["viviendas_actuales"] == 2 and d["avisos"] == []
    assert [m["maximo"] for m in d["modulos"]] == [3, 2, 2]


_Real = httpx.Client


def _C(handler, **k):
    return _Real(transport=httpx.MockTransport(handler), **k)


def test_reintenta_si_el_catastro_corta(mock, monkeypatch):
    mock["piu"] = piu_json(["13b"])
    data = finca([("BJ", "Comercial", 100), ("01", "Residencial", 210)])
    calls = {"n": 0}

    def handler(req):
        if "catastro" in req.url.host:
            calls["n"] += 1
            assert req.headers.get("connection") == "close"
            if calls["n"] < 4:
                raise httpx.ReadError("cortado")
            return httpx.Response(200, json=data)
        d = mock["piu"]
        return httpx.Response(200, json={"qu": d["qu"]} if "/ElementsPa/" in req.url.path else {"pa": d["pa"]})

    monkeypatch.setattr(analisis.httpx, "Client", lambda **k: _C(handler, **k))
    r = analisis.analizar("7410908DF2871A")
    # 3 cortes + la finca (los inmuebles con planta conocida no piden detalle)
    assert r["catastro_error"] == "" and r["veredicto"]["estado"] == "si" and calls["n"] == 4
    analisis.analizar("7410908DF2871A")
    assert calls["n"] == 4  # segunda consulta: desde la caché


def test_criterio_calificaciones():
    from app.calificaciones import evaluar, tabla
    si = ["13a", "13b", "13E", "12", "12c", "12g", "15", "13a(p)", "18a", "18a(1)", "18e"]
    revisar = ["(12c)", "13hs", "12n-hs", "18", "18h", "14b", "17", "22@T", "20a", "A1", "13@", "12/7", "15s(p) Sentencia"]
    no = ["7a", "7b", "6a", "6b", "5b", "22a", "4", "3", "8a", "HD/7-j", "18el", "12ht", "1a"]
    for k in si:
        assert evaluar(k)["resultado"] == "si", k
    for k in revisar:
        assert evaluar(k)["resultado"] == "revisar", k
    for k in no:
        assert evaluar(k)["resultado"] == "no", k
    t = tabla()
    assert len(t) == 796 and {r["resultado"] for r in t} == {"si", "revisar", "no"}


def test_calificacion_a_revisar(mock):
    mock["cat"] = finca([("BJ", "Comercial", 100), ("01", "Residencial", 150), ("02", "Residencial", 150)])
    mock["piu"] = piu_json(["18"])
    r = analisis.analizar("7410908DF2871A")
    assert r["piu"]["resultado"] == "revisar" and r["veredicto"]["estado"] == "revisar"


def test_casco_antiguo_si(mock):
    mock["cat"] = finca([("BJ", "Comercial", 100), ("01", "Residencial", 150), ("02", "Residencial", 150)])
    mock["piu"] = piu_json(["12c"])
    r = analisis.analizar("7410908DF2871A")
    assert r["veredicto"]["estado"] == "si"


def test_pagina_calificaciones():
    c = cliente()
    assert "Calificaciones urbanísticas" in c.get("/calificaciones").text
    assert len(c.get("/api/calificaciones").json()) == 796


def test_aviso_registro_si_ya_es_residencial(mock):
    mock["cat"] = finca([("BJ", "Residencial", 100), ("01", "Residencial", 110), ("02", "Residencial", 110)])
    mock["piu"] = piu_json(["13b"])
    r = analisis.analizar("7410908DF2871A0001XY")
    assert r["aviso_registro"] is True
    assert not any("Registro" in a for a in r["veredicto"]["avisos"])
    mock["cat"] = finca([("BJ", "Comercial", 100), ("01", "Residencial", 110)])
    catastro._cache.clear()
    r = analisis.analizar("7410908DF2871A0001XY")
    assert r["aviso_registro"] is False


# ---------- Granollers ----------

@pytest.fixture
def mock_gra(monkeypatch):
    state = {"cat": None, "muc": [], "muc_cerca": [], "piu_llamado": False}

    def handler(req: httpx.Request):
        if "catastro" in req.url.host:
            if "Consulta_CPMRC" in req.url.path:
                return httpx.Response(200, json={"Consulta_CPMRCResult": {"coordenadas": {"coord": [{
                    "geo": {"xcen": "441079.96", "ycen": "4606998.12", "srs": "EPSG:25831"},
                    "ldt": "CL TETUAN 115 GRANOLLERS (BARCELONA)"}]}}})
            return httpx.Response(200, json=state["cat"]) if state["cat"] else httpx.Response(503)
        if "diba.cat" in req.url.host:
            assert req.url.params["geometry"] == "441079.96,4606998.12"
            feats = state["muc_cerca"] if "distance" in req.url.params else state["muc"]
            return httpx.Response(200, json={"features": [{"attributes": {"C_QUAL_MUC": c, "D_QUAL_AJT": d, "CODI_INE": "08096"}}
                                                          for c, d in feats]})
        state["piu_llamado"] = True
        return httpx.Response(200, json={"pa": {}, "qu": {"elements": []}})

    real = httpx.Client
    monkeypatch.setattr(analisis.httpx, "Client", lambda **k: real(transport=httpx.MockTransport(handler), **k))
    monkeypatch.setattr(catastro.time, "sleep", lambda s: None)
    catastro._cache.clear()
    return state


def finca_gra(units):
    d = finca(units)
    for it in d["consulta_dnprcResult"]["lrcdnp"]["rcdnp"]:
        it["dt"]["nm"] = "GRANOLLERS"
    return d


def test_granollers_1b_cabe_con_redondeo_del_poum(mock_gra):
    # local 60 + 2 x 150 = 360 m2 -> 360/85 = 4,24 -> 4 viviendas. 2 actuales + 1 = 3 -> cabe
    mock_gra["cat"] = finca_gra([("BJ", "Comercial", 60), ("01", "Residencial", 150), ("02", "Residencial", 150)])
    mock_gra["muc"] = [("R2", "Zona residencial en illa tancada façana ampla")]
    r = analisis.analizar("7410908DF2871A0001XY")
    assert r["municipio"] == "Granollers"
    assert r["piu"]["claves"] == ["1B"] and r["piu"]["resultado"] == "si"
    d = r["densidad"]
    assert [m["modulo"] for m in d["modulos"]] == [85] and d["modulos"][0]["maximo"] == 4 and d["redondeo"] == "medio"
    assert r["veredicto"]["estado"] == "si"
    assert any("módulo de 85" in m for m in r["veredicto"]["motivos"])


def test_granollers_redondeo_hacia_abajo_y_no_cabe(mock_gra):
    # 290/85 = 3,41 -> 3 viviendas; ya hay 3 -> no cabe
    mock_gra["cat"] = finca_gra([("BJ", "Comercial", 50), ("01", "Residencial", 80), ("02", "Residencial", 80), ("03", "Residencial", 80)])
    mock_gra["muc"] = [("R2", "Zona residencial en illa tancada, façana estreta")]
    r = analisis.analizar("7410908DF2871A0001XY")
    assert r["piu"]["claves"] == ["1A"] and r["densidad"]["modulos"][0]["maximo"] == 3
    assert r["veredicto"]["estado"] == "no"


def test_granollers_industrial_no(mock_gra):
    mock_gra["cat"] = finca_gra([("BJ", "Industrial", 300)])
    mock_gra["muc"] = [("A1", "Zona industrial")]
    r = analisis.analizar("7410908DF2871A")
    assert r["piu"]["resultado"] == "no" and r["veredicto"]["estado"] == "no"


def test_granollers_punto_sin_zona_usa_la_mas_cercana(mock_gra):
    mock_gra["cat"] = finca_gra([("BJ", "Comercial", 100)])
    mock_gra["muc"] = []
    mock_gra["muc_cerca"] = [("SX2", "Sistema viari. Altre viari sòl urbà"), ("R3", "Zona residencial plurifamiliar alineada a vial: antic PE-14a")]
    r = analisis.analizar("7410908DF2871A")
    assert r["piu"]["aproximada"] and r["piu"]["claves"] == ["1C"]
    assert any("más cercana" in a for a in r["veredicto"]["avisos"])


def test_granollers_sin_catastro_detecta_municipio_por_coordenadas(mock_gra):
    mock_gra["muc"] = [("R2", "Zona residencial en illa tancada façana ampla")]
    r = analisis.analizar("1172313DG4017E")
    assert r["municipio"] == "Granollers" and r["piu"]["claves"] == ["1B"]
    assert r["veredicto"]["estado"] == "incompleto"


def test_otro_municipio_no_soportado(mock):
    d = finca([("BJ", "Comercial", 100)])
    d["consulta_dnprcResult"]["lrcdnp"]["rcdnp"][0]["dt"]["nm"] = "SABADELL"
    mock["cat"] = d
    mock["piu"] = piu_json([])
    r = analisis.analizar("7410908DF2871A")
    assert r["piu"] is None and "Sabadell" in r["piu_error"] and r["veredicto"]["estado"] == "incompleto"


def test_criterio_granollers():
    from app import granollers as g
    assert g.evaluar("R2", "Zona residencial en illa tancada façana ampla amb habitatge protegit")["resultado"] == "revisar"
    assert g.evaluar("R6", "Zona residencial unifamiliar aïllada: terra alta subzona A")["resultado"] == "no"
    assert g.evaluar("ST", "Sistema de serveis tècnics")["resultado"] == "no"
    assert g.evaluar("M3", "Ordenació específica, antic sector Z-1: hoteler")["resultado"] == "no"
    rows = cliente().get("/api/calificaciones?municipio=granollers").json()
    assert len(rows) == 113 and sum(r["resultado"] == "si" for r in rows) == 13


# ---------- Les Franqueses del Vallès ----------

def finca_fra(units):
    d = finca(units)
    for it in d["consulta_dnprcResult"]["lrcdnp"]["rcdnp"]:
        it["dt"]["nm"] = "LES FRANQUESES DEL VALLES"
    return d


def test_franqueses_zona_i_modulo_80(mock_gra):
    # local 40 + 2 x 120 = 280 m2 -> 280/80 = 3,5 -> 4 viviendas (entero más próximo). 2 + 1 = 3 -> cabe
    mock_gra["cat"] = finca_fra([("BJ", "Comercial", 40), ("01", "Residencial", 120), ("02", "Residencial", 120)])
    mock_gra["muc"] = [("R2", "Zona residencial en illa tancada")]
    r = analisis.analizar("7410908DF2871A0001XY")
    assert r["municipio"] == "Les Franqueses del Vallès" and r["municipio_slug"] == "franqueses"
    assert r["piu"]["claves"] == ["I"] and r["piu"]["plan_nombre"] == "PGO de les Franqueses"
    d = r["densidad"]
    assert [m["modulo"] for m in d["modulos"]] == [80] and d["modulos"][0]["maximo"] == 4
    assert r["veredicto"]["estado"] == "si"
    assert any("protección oficial" in a for a in r["veredicto"]["avisos"])


def test_franqueses_comercial_y_unifamiliar_no():
    from app import franqueses as f
    assert f.evaluar("A2", "Zona comercial en illa tancada")["resultado"] == "no"
    assert f.evaluar("R6", "Zona residencial unifamiliar")["resultado"] == "no"
    assert f.evaluar("D1", "Zona residencial C")["resultado"] == "revisar"
    assert f.evaluar("R4", "Zona residencial amb perímetres reguladors predeterminats")["clave_poum"] == "II"
    rows = cliente().get("/api/calificaciones?municipio=franqueses").json()
    assert len(rows) == 26 and sum(r["resultado"] == "si" for r in rows) == 2


def test_solar_sin_superficie_no_es_un_no(mock_gra):
    mock_gra["cat"] = finca_fra([("", "Suelo sin edificar", None)])
    mock_gra["muc"] = [("R2", "Zona residencial en illa tancada")]
    r = analisis.analizar("7410908DF2871A")
    assert r["veredicto"]["estado"] == "incompleto"


def test_suma_los_m2_del_listado_con_elementos_comunes(mock, monkeypatch):
    """Cada inmueble suma los m² del listado del Catastro (con su parte de elementos comunes y terrazas);
    no se pide el detalle de los inmuebles con planta conocida."""
    mock["piu"] = piu_json(["13b"])
    fin = finca([("BJ", "Comercial", 226), ("01", "Residencial", 130), ("02", "Residencial", 130)])
    detalles = {
        "0001": [("COMERCIO", "0", "193"), ("ELEMENTOS COMUNES", None, "33")],
        "0002": [("VIVIENDA", "01", "100"), ("TERRAZA", "01", "12"), ("ELEMENTOS COMUNES", None, "18")],
        "0003": [("VIVIENDA", "02", "100"), ("ELEMENTOS COMUNES", None, "30")],
    }

    def handler(req):
        if "catastro" in req.url.host:
            rc = req.url.params["RefCat"]
            if len(rc) == 14:
                return httpx.Response(200, json=fin)
            lcons = [{"lcd": l, "dfcons": {"stl": m}, **({"dt": {"lourb": {"loint": {"pt": pt}}}} if pt else {})}
                     for l, pt, m in detalles[rc[14:18]]]
            return httpx.Response(200, json={"consulta_dnprcResult": {"bico": {"bi": {}, "lcons": lcons}}})
        d = mock["piu"]
        return httpx.Response(200, json={"qu": d["qu"]} if "/ElementsPa/" in req.url.path else {"pa": d["pa"]})

    monkeypatch.setattr(analisis.httpx, "Client", lambda **k: _C(handler, **k))
    # con la referencia de la finca (14): ningún comercio suma
    d = analisis.analizar("7410908DF2871A")["densidad"]
    assert d["m2_sobre_rasante"] == 260
    assert d["m2_excluidos"] == {"comercios": 226}
    # con la del local (20): suma también el local, con sus elementos comunes (226)
    r = analisis.analizar("7410908DF2871A0001XY")
    d = r["densidad"]
    assert d["m2_sobre_rasante"] == 486
    assert d["m2_excluidos"] == {"comercios": 0}
    assert d["viviendas_actuales"] == 2 and d["avisos"] == []
    assert r["piso"]["uso"] == "Comercial" and r["piso"]["m2"] == 226


def test_solo_suma_el_local_consultado(mock):
    # dos locales comerciales; se consulta el primero: suma 100, el otro (80) no
    mock["cat"] = finca([("BJ", "Comercial", 100), ("BJ", "Comercial", 80), ("01", "Residencial", 150)])
    mock["piu"] = piu_json(["13b"])
    d = analisis.analizar("7410908DF2871A0001XY")["densidad"]
    assert d["m2_sobre_rasante"] == 250 and d["m2_excluidos"]["comercios"] == 80


def test_informe_pdf(mock, monkeypatch):
    from app import informe
    mock["cat"] = finca([("BJ", "Comercial", 100), ("01", "Residencial", 150), ("02", "Residencial", 150)])
    mock["piu"] = piu_json(["13b"])
    monkeypatch.setattr(informe, "localizacion", lambda rc14, timeout=30: {
        "x": 432783.9, "y": 4585257.32, "lat": 41.416, "lon": 2.1957, "plano": None})
    c = cliente()
    r = c.get("/api/informe?rc=7410908DF2871A0001XY")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert r.content[:5] == b"%PDF-" and len(r.content) > 3000
    assert "informe-cambio-uso-7410908DF2871A0001XY.pdf" in r.headers["content-disposition"]
    assert cliente(entrar=False).get("/api/informe?rc=7410908DF2871A0001XY").status_code == 401
