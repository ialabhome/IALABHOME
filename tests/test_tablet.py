"""La tablet de pared: emparejar, sus aparatos y sus órdenes."""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("IALABHOME_DATOS", tempfile.mkdtemp())

import pytest  # noqa: E402

from home import config as C  # noqa: E402
from home import tablet  # noqa: E402
from home.z2m import Zigbee  # noqa: E402


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "DATOS", tmp_path)
    monkeypatch.setattr(C, "CONFIG", tmp_path / "config.json")
    monkeypatch.setattr(tablet, "_MQTT", {})
    estados = {}
    z = Zigbee("127.0.0.1", 1883, "u", "c", {}, lambda eid, e: estados.__setitem__(eid, e), lambda *_: None)
    publicado = []
    z.cliente = SimpleNamespace(publish=lambda tema, carga, qos=0, retain=False: publicado.append((tema, carga)))
    return SimpleNamespace(zigbee=z, estados=estados, publicado=publicado)


def _llega(casa, tema, carga):
    casa.zigbee._al_mensaje(None, None, SimpleNamespace(topic=tema, payload=carga.encode(), retain=False))


def test_emparejar_da_pagina_y_mqtt_y_crea_los_aparatos(casa):
    tablet.preparar(casa, "ialabhome", "secreta", 1883)
    tablet.poner_panel(" http://casa:5050 ")
    r = tablet.emparejar(casa, "Tablet salón")
    assert r["id"] == "tablet_salon" and r["base"] == "ialabtablet/tablet_salon"
    assert r["panel"] == "http://casa:5050"
    assert r["mqtt"] == {"host": "", "puerto": 1883, "usuario": "ialabhome", "clave": "secreta"}
    _llega(casa, "ialabtablet/tablet_salon/estado", '{"movimiento":"ON","pantalla":"OFF"}')
    _llega(casa, "ialabtablet/tablet_salon/conexion", '{"conectada":"ON"}')
    assert casa.estados["binary_sensor.tablet_salon_movimiento"]["state"] == "on"
    assert casa.estados["binary_sensor.tablet_salon_pantalla"]["state"] == "off"
    assert casa.estados["binary_sensor.tablet_salon_conectada"]["state"] == "on"
    _llega(casa, "ialabtablet/tablet_salon/estado", '{"movimiento":"OFF","pantalla":"ON"}')
    assert casa.estados["binary_sensor.tablet_salon_movimiento"]["state"] == "off"


def test_la_misma_tablet_no_se_duplica_y_dos_con_el_mismo_nombre_si(casa):
    a = tablet.emparejar(casa, "Tablet")
    assert tablet.emparejar(casa, "Tablet", a["id"])["id"] == a["id"]
    assert len(tablet.tablets()) == 1
    assert tablet.emparejar(casa, "Tablet")["id"] == "tablet_2"
    assert tablet.quitar("tablet_2") and not tablet.quitar("tablet_2")
    assert [t["id"] for t in tablet.tablets()] == ["tablet"]


def test_sin_mqtt_preparado_no_se_inventa_la_clave(casa):
    assert tablet.emparejar(casa, "T")["mqtt"] is None


def test_ordenes_solo_las_conocidas_y_a_tablets_emparejadas(casa):
    t = tablet.emparejar(casa, "Pared")
    tablet.mandar(casa, t["id"], "despertar")
    tablet.mandar(casa, t["id"], "url http://casa/otra")
    assert casa.publicado == [("ialabtablet/pared/orden", "despertar"), ("ialabtablet/pared/orden", "url http://casa/otra")]
    with pytest.raises(ValueError):
        tablet.mandar(casa, t["id"], "borrar todo")
    with pytest.raises(ValueError):
        tablet.mandar(casa, "otra", "despertar")


def test_al_arrancar_la_casa_vuelven_los_aparatos(casa):
    tablet.emparejar(casa, "Pared")
    casa.zigbee.entidades.clear()
    tablet.preparar(casa, "u", "c", 1883, "otro.servidor:1884")
    assert "binary_sensor.pared_movimiento" in casa.zigbee.entidades
    assert tablet._MQTT["host"] == "otro.servidor" and tablet._MQTT["puerto"] == 1884
