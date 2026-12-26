"""El id de un aparato no cambia aunque cambie su nombre (registro de aparatos, datos/aparatos.json)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace as M

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("IALABHOME_DATOS", tempfile.mkdtemp(prefix="ialabhome_test_"))

import pytest  # noqa: E402

from home import aparatos_fijos, config, dispositivos  # noqa: E402
from home.motor import Casa  # noqa: E402
from home.z2m import Zigbee  # noqa: E402


@pytest.fixture()
def datos(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DATOS", tmp_path)
    aparatos_fijos._cache["mtime"] = None
    return tmp_path


def _luz(nombre: str, ieee: str) -> dict:
    return {"name": None, "unique_id": f"{ieee}_light_zigbee2mqtt", "object_id": nombre.replace(" ", "_"),
            "state_topic": f"zigbee2mqtt/{nombre}", "command_topic": f"zigbee2mqtt/{nombre}/set",
            "schema": "json", "device": {"name": nombre, "identifiers": [f"zigbee2mqtt_{ieee}"]}}


def _casa_con_zigbee(nombre: str):
    casa = Casa()
    z = Zigbee("x", 1883, "", None, {}, casa.desde_zigbee, lambda *_: None)
    casa.zigbee = z
    _anuncia(z, nombre)
    return casa, z


def _anuncia(z, nombre: str, ieee: str = "0xaa01") -> None:
    z._estado("zigbee2mqtt/bridge/devices", json.dumps([
        {"friendly_name": nombre, "ieee_address": ieee, "type": "Router", "definition": {"model": "LED1"}}]).encode())
    z._descripcion(f"homeassistant/light/{ieee}/light/config", json.dumps(_luz(nombre, ieee)).encode())
    z._al_mensaje(None, None, M(topic=f"zigbee2mqtt/{nombre}", payload=b'{"state":"ON"}', retain=False))


def _zig(casa) -> dict:
    return next(a for a in dispositivos.todo(casa)["aparatos"] if a["integracion"] == "zigbee")


def test_renombrar_en_zigbee2mqtt_no_cambia_el_id_ni_el_nombre_puesto(datos):
    casa, z = _casa_con_zigbee("luz cocina")
    a = _zig(casa)
    fijo, eid = a["id"], a["ids"][0]
    dispositivos.renombrar_aparato(fijo, "Lámpara de la cocina")
    _anuncia(z, "lampara nueva")                       # el mismo aparato (misma IEEE) con otro nombre
    b = _zig(casa)
    assert b["id"] == fijo
    assert b["nombre"] == "Lámpara de la cocina"
    assert b["ids"] == [eid]                           # la entidad tampoco cambia (va por la IEEE)
    assert [x["nombre"] for x in z.aparatos_zigbee()] == ["lampara nueva"]   # sin fantasma del nombre viejo


def test_otro_aparato_con_el_nombre_que_quedo_libre_no_hereda_el_id(datos):
    casa, z = _casa_con_zigbee("luz pasillo")
    viejo = _zig(casa)["id"]
    _anuncia(z, "luz recibidor")                       # el primero se renombra
    _zig(casa)
    casa2, z2 = _casa_con_zigbee("otra")
    _anuncia(z2, "luz pasillo", ieee="0xbb02")         # uno nuevo con el nombre que quedó libre
    nuevo = _zig(casa2)
    assert nuevo["id"] != viejo


def test_el_registro_se_guarda_con_sus_senas(datos):
    casa, _ = _casa_con_zigbee("enchufe tele")
    a = _zig(casa)
    reg = json.loads((datos / "aparatos.json").read_text(encoding="utf-8"))
    assert "ieee:0xaa01" in reg[a["id"]]["senas"]
    assert reg[a["id"]]["entidades"] == a["ids"]


def test_aparatos_sin_senas_conservan_su_id_por_sus_entidades(datos):
    aps = [{"id": "sonoff:sonoff_1000", "nombre": "x", "integracion": "sonoff", "ids": ["fan.sonoff_1000"]}]
    aparatos_fijos.fijar(aps)
    fijo = aps[0]["id"]
    otra = [{"id": "sonoff:otro_nombre", "nombre": "y", "integracion": "sonoff", "ids": ["fan.sonoff_1000"]}]
    aparatos_fijos.fijar(otra)
    assert otra[0]["id"] == fijo


def test_echo_de_alexa_va_por_su_numero_de_serie(datos):
    from home.alexa import Alexa

    casa = Casa()
    casa.estados["media_player.echo_salon"] = {"state": "idle", "attributes": {}, "ts": 0}
    al = Alexa.__new__(Alexa)
    al.casa = casa
    assert al._eid_echo({"serialNumber": "G0911", "accountName": "Echo salón"}) == "media_player.echo_salon"
    # le cambian el nombre en la app de Alexa: sigue siendo el mismo
    assert al._eid_echo({"serialNumber": "G0911", "accountName": "Altavoz grande"}) == "media_player.echo_salon"


def test_la_tablet_por_mqtt_no_sale_como_zigbee(datos):
    from home import tablet
    casa, z = _casa_con_zigbee("luz cocina")
    tablet.registrar(casa, {"id": "iplay_20", "nombre": "iPlay 20"})
    z._al_mensaje(None, None, M(topic="ialabtablet/iplay_20/estado", payload=b'{"movimiento":"OFF","pantalla":"ON"}', retain=False))
    aps = dispositivos.todo(casa)["aparatos"]
    zig = [a for a in aps if a["integracion"] == "zigbee"]
    tab = [a for a in aps if a["integracion"] == "tablet"]
    assert [a["nombre"] for a in zig] == ["luz cocina"]
    assert tab and all(i.startswith("binary_sensor.ipla") for i in tab[0]["ids"])
