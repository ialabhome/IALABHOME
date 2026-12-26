"""Habitaciones propias de IALABHOME (home/areas.py)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("IALABHOME_DATOS", tempfile.mkdtemp(prefix="ialabhome_test_"))

import pytest  # noqa: E402

from home import aparatos_fijos, areas, config, dispositivos, orden_escrita  # noqa: E402
from home.autos import Traductor  # noqa: E402
from home.motor import Casa  # noqa: E402

from test_aparatos_fijos import _anuncia, _casa_con_zigbee, _zig  # noqa: E402


@pytest.fixture()
def datos(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATOS", tmp_path)
    aparatos_fijos._cache["mtime"] = None
    return tmp_path


def test_crear_renombrar_y_borrar(datos):
    sid = areas.crear("Salón")
    assert [a["nombre"] for a in areas.lista()] == ["Salón"]
    with pytest.raises(ValueError):
        areas.crear("salón")                           # no dos con el mismo nombre
    areas.renombrar(sid, "Sala de estar")
    assert areas.nombre(sid) == "Sala de estar"        # el id no cambia
    areas.poner("tuya:abc", sid)
    areas.borrar(sid)
    assert areas.lista() == [] and areas.leer()["de"] == {}


def test_las_de_la_casa_de_antes_se_copian(datos):
    (datos / "zonas.json").write_text(json.dumps([{"id": "cocina", "name": "Cocina"}]), encoding="utf-8")
    assert areas.lista() == [{"id": "cocina", "nombre": "Cocina"}]
    assert areas.de_aparato({"id": "ap:1", "area": "COCINA"}) == "cocina"


def test_renombrar_el_aparato_no_lo_saca_de_su_habitacion(datos):
    casa, z = _casa_con_zigbee("luz techo")
    a = _zig(casa)
    cocina = areas.crear("Cocina")
    areas.poner(a["id"], cocina)
    _anuncia(z, "otra luz")                            # cambia el nombre en Zigbee2MQTT
    b = _zig(casa)
    assert b["area_id"] == cocina and b["area"] == "Cocina"
    areas.renombrar(cocina, "Office")                  # y cambiar el nombre de la habitación tampoco rompe nada
    assert _zig(casa)["area"] == "Office"


def test_la_habitacion_dice_cual_de_dos_luces_iguales(datos):
    casa = Casa()
    for e in ("light.techo_1", "light.techo_2"):
        casa.estados[e] = {"state": "off", "attributes": {"friendly_name": "Luz techo"}, "ts": 1}
    hab = {"light.techo_1": "Cocina", "light.techo_2": "Salón"}
    # el motor de frases eligió la de la cocina, pero la frase dice «salón»: esa
    assert orden_escrita._dudosa(casa, "apaga la luz del salón", "light.techo_1", hab) == ["light.techo_2"]
    # sin decir la habitación: pregunta
    assert sorted(orden_escrita._dudosa(casa, "apaga la luz del techo", "light.techo_1", hab)) == ["light.techo_1", "light.techo_2"]


def test_auto_de_antes_a_toda_una_habitacion(datos):
    tr = Traductor([{"entity_id": "light.a", "device_id": "d1"}, {"entity_id": "light.b", "area_id": "salon"},
                    {"entity_id": "switch.c", "device_id": "d1"}], [{"id": "d1", "area_id": "salon"}])
    r = tr.accion({"action": "light.turn_off", "target": {"area_id": "salon"}})
    assert sorted(r["entity_id"]) == ["light.a", "light.b"]


def _casa_con_salon(datos):
    casa = Casa()
    estados = {"light.techo": "on", "switch.luz_lampara": "on", "switch.nevera": "on", "fan.ventilador": "on",
               "cover.persiana": "open", "light.cocina": "on"}
    nombres = {"light.techo": "Techo", "switch.luz_lampara": "Luz lámpara", "switch.nevera": "Nevera",
               "fan.ventilador": "Ventilador", "cover.persiana": "Persiana", "light.cocina": "Luz cocina"}
    for e, s in estados.items():
        casa.estados[e] = {"state": s, "attributes": {"friendly_name": nombres[e]}, "ts": 1}
    hechas = []
    casa.servicio = lambda dom, srv, d: hechas.append((srv, d["entity_id"][0]))
    salon = areas.crear("Salón")
    for e in estados:
        if e != "light.cocina":
            areas.poner(e, salon)
    import home.dispositivos as disp
    real = disp.todo
    disp_todo = lambda c: {"aparatos": [{"id": e, "ids": [e], "area_id": areas.leer()["de"].get(e, ""),
                                         "area": "Salón" if e in areas.leer()["de"] else ""} for e in estados], "integraciones": []}
    return casa, hechas, disp, real, disp_todo


def test_apaga_todo_el_salon(datos, monkeypatch):
    casa, hechas, disp, _, falso = _casa_con_salon(datos)
    monkeypatch.setattr(disp, "todo", falso)
    r = orden_escrita.hacer(casa, "apaga todo el salón")
    assert r["ok"]
    # luces (también el relé que se llama luz) y ventilador; nunca el enchufe de la nevera ni la luz de otra habitación
    assert sorted(e for _, e in hechas) == ["fan.ventilador", "light.techo", "switch.luz_lampara"]
    hechas.clear()
    orden_escrita.hacer(casa, "baja las persianas del salón")
    assert hechas == [("close_cover", "cover.persiana")]
    hechas.clear()
    orden_escrita.hacer(casa, "apaga el salón")
    assert ("turn_off", "switch.nevera") not in hechas and ("turn_off", "light.techo") in hechas


def test_panel_por_habitaciones(datos, monkeypatch):
    casa, _, disp, _, falso = _casa_con_salon(datos)
    monkeypatch.setattr(disp, "todo", falso)
    p = areas.panel(casa)
    assert [h["nombre"] for h in p] == ["Salón"] and "light.cocina" not in p[0]["entidades"]
