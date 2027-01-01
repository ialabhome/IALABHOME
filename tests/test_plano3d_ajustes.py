"""Ajustes del Floorplan en 3D: obra, guardar y volver atrás."""
import json

import pytest
from shapely.geometry import Polygon

from home import plano3d_ajustes as a


def casa():
    """Dos cuartos de 200x200 con una pared en medio."""
    muros = [[[[0, 0], [410, 0], [410, 210], [0, 210]], [[10, 10], [200, 10], [200, 200], [10, 200]], [[210, 10], [400, 10], [400, 200], [210, 200]]]]
    sala = lambda i, n, x: dict(grupo="estancias", tipo="salon", nombre=n, id=f"estancia_{i}", contorno=[[x, 10], [x + 190, 10], [x + 190, 200], [x, 200]], huecos=[])
    return dict(ancho=430, alto=230, perimetro=[[0, 0], [410, 0], [410, 210], [0, 210]], base=[[[0, 0], [410, 0], [410, 210], [0, 210]]], altas=[], walls3d=muros, avisos=[], elementos=[sala(0, "Salón", 10), sala(1, "Cocina", 210)],
                luces_propuestas=[dict(id="light.a", entidad="light.a", estancia=0, estanciaId="estancia_0", x=40, y=100, on=False), dict(id="light.b", entidad="light.b", estancia=1, estanciaId="estancia_1", x=300, y=100, on=False)],
                etiquetas=[dict(id="sensor.t", clase="temp", x=170, y=100, sala=0)], muebles_propuestos=[dict(tipo="mesa", x=300, y=60, lado=60, angle=0, estancia=1)])


def cuartos(p):
    return [e["nombre"] for e in p["elementos"] if e["grupo"] == "estancias"]


def muro(p):
    return sum(Polygon(w[0], w[1:]).area for w in p["walls3d"])


def test_una_pared_parte_el_cuarto_y_cada_cosa_queda_en_el_suyo():
    p = a.obra(casa(), {"que": "pared", "a": [100, 5], "b": [100, 205]})["plano"]
    assert cuartos(p) == ["Salón", "Cocina", "Cuarto 1"] and {p["luces_propuestas"][0]["estancia"], p["etiquetas"][0]["sala"]} == {0, 2} and p["luces_propuestas"][1]["estancia"] == 1


def test_puerta_y_ventana_se_ponen_se_cambian_y_se_quitan():
    c = casa(); p = a.obra(c, {"que": "hueco", "tipo": "puerta", "x": 206, "y": 100})["plano"]; h = p["elementos"][-1]
    assert h["tipo"] == "puerta" and abs(h["rect"][0] - 205) < 1 and h["apertura"] == 45 and muro(p) < muro(c) - 400
    p = a.obra(p, {"que": "cambia_hueco", "n": 0, "y": 60, "ancho": 60})["plano"]; assert abs(p["elementos"][-1]["rect"][1] - 60) < 1 and p["elementos"][-1]["rect"][2] == 60
    p = a.obra(p, {"que": "hueco", "tipo": "ventana", "x": 100, "y": 3})["plano"]; assert p["elementos"][-1]["tipo"] == "ventana" and p["altas"]
    for _ in range(2):
        p = a.obra(p, {"que": "quita_hueco", "n": 0})["plano"]
    assert abs(muro(p) - muro(c)) < 60 and not [e for e in p["elementos"] if e["grupo"] == "aberturas"]


def test_unir_quitar_y_agrandar_la_casa():
    p = a.obra(casa(), {"que": "borra_pared", "a": [205, 20], "b": [205, 190]})["plano"]; p = a.obra(p, {"que": "une_cuartos", "a": 0, "b": 1})["plano"]
    assert cuartos(p) == ["Salón"] and {l["estancia"] for l in p["luces_propuestas"]} == {0}
    q = a.obra(casa(), {"que": "quita_cuarto", "n": 1})["plano"]; assert cuartos(q) == ["Salón"] and max(x for x, _ in q["perimetro"]) < 230 and not q["muebles_propuestos"]
    q = casa()
    for r in ([[405, 5], [600, 5]], [[600, 5], [600, 205]], [[600, 205], [405, 205]]):
        q = a.obra(q, {"que": "pared", "a": r[0], "b": r[1], "grosor": 10})["plano"]
    assert cuartos(q) == ["Salón", "Cocina", "Cuarto 1"] and max(x for x, _ in q["perimetro"]) > 600


def test_lo_que_no_se_puede_lo_dice_y_no_toca_nada():
    c = casa(); antes = json.dumps(c)
    for op in ({"que": "hueco", "tipo": "puerta", "x": 100, "y": 100}, {"que": "borra_pared", "a": [50, 60], "b": [80, 60]}, {"que": "hueco", "tipo": "ventana", "x": 206, "y": 100, "ancho": 300}, {"que": "vuela"}, {"que": "pared"}):
        with pytest.raises(a.NoSePuede):
            a.obra(c, op)
    assert json.dumps(c) == antes


def test_guardar_y_volver_a_como_salio(tmp_path, monkeypatch):
    monkeypatch.setattr(a.config, "DATOS", tmp_path); d = tmp_path / "local" / "plano3d"; d.mkdir(parents=True); c = casa(); (d / "abcdef12.json").write_text(json.dumps(c), encoding="utf-8")
    c["elementos"][0]["nombre"] = "Comedor"; a.guardar("abcdef12", c); c["elementos"][0]["nombre"] = "Sala"; a.guardar("abcdef12", c)
    assert cuartos(json.loads((d / "abcdef12.json").read_text(encoding="utf-8")))[0] == "Sala" and cuartos(a.volver("abcdef12", "anterior")["plano"])[0] == "Comedor" and cuartos(a.volver("abcdef12", "original")["plano"])[0] == "Salón"
    with pytest.raises(a.NoSePuede):
        a.guardar("../../panel", c)
    c["elementos"] = []
    with pytest.raises(a.NoSePuede):
        a.guardar("abcdef12", c)


def test_el_techo_de_un_cuarto_sube_su_pared_y_no_la_del_otro():
    c = casa(); p = a.obra(c, {"que": "techo", "n": 0, "metros": 4})["plano"]
    assert p["alturas_estancias"] == {"estancia_0": 4} and p["walls3d"] and abs(muro(p) - muro(c)) < 5
    de = lambda x, y: next(q for q in p["muros_cuartos"] if Polygon(q["rings"][0], q["rings"][1:]).buffer(.1).contains(Polygon([(x, y), (x + 1, y), (x, y + 1)])))
    assert de(4, 100)["cuartos"] == ["estancia_0"] and not de(4, 100)["general"]                    # la suya de fuera
    assert de(205, 100)["cuartos"] == ["estancia_0"] and de(205, 100)["general"]                    # la que comparten
    assert de(405, 100)["cuartos"] == [] and de(405, 100)["general"]                                # la del otro
    assert abs(sum(Polygon(q["rings"][0], q["rings"][1:]).area for q in p["muros_cuartos"]) - muro(c)) < 10
    p = a.obra(p, {"que": "pared", "a": [300, 5], "b": [300, 205]})["plano"]; assert p["muros_cuartos"] and p["alturas_estancias"] == {"estancia_0": 4}
    p = a.obra(p, {"que": "quita_cuarto", "n": 0})["plano"]; assert p["alturas_estancias"] == {} and "muros_cuartos" not in p and "altas_cuartos" not in p
    with pytest.raises(a.NoSePuede):
        a.obra(casa(), {"que": "techo", "n": 0, "metros": 9})
    assert "muros_cuartos" not in a.obra(a.obra(casa(), {"que": "techo", "n": 0, "metros": 3})["plano"], {"que": "techo", "n": 0})["plano"]
