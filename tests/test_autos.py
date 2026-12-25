"""Motor de autos de IALABHOME: formato HA, sin tocar aparatos reales."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("IALABHOME_DATOS", tempfile.mkdtemp())

from home.autos import Autos, Traductor, hora_del_sol, traducir  # noqa: E402
from home.motor import Casa  # noqa: E402

ENTIDADES = [
    {"id": "uuid-pir", "entity_id": "binary_sensor.pir", "device_id": "dev-pir"},
    {"id": "uuid-persiana", "entity_id": "cover.persiana", "device_id": "dev-persiana"},
    {"id": "uuid-bat", "entity_id": "sensor.persiana_bateria", "device_id": "dev-persiana"},
    {"id": "uuid-luz", "entity_id": "switch.luz", "device_id": "dev-luz"},
]
APARATOS = [{"id": "dev-boton", "identifiers": [["mqtt", "zigbee2mqtt_0xabc"]]}]


class CasaFalsa(Casa):
    def __init__(self):
        super().__init__()
        self.hechas = []

    def accion(self, eid, accion, valor=None):
        self.hechas.append((eid, accion, valor))
        return "falso"

    def servicio(self, dom, srv, datos):
        self.hechas.append((f"{dom}.{srv}", datos))
        return "falso"


def _montar(cfg):
    casa = CasaFalsa()
    a = Autos(casa)
    trad, faltas = traducir(cfg, Traductor(ENTIDADES, APARATOS))
    assert not faltas, faltas
    a.reglas["automation.x"] = {"id": "automation.x", "nombre": "x", "descripcion": "", "traducida": trad,
                                "faltas": [], "activa": True, "en_hass": "on", "original": cfg}
    casa.autos = a
    return casa, a


def _poner(casa, eid, estado):
    casa._poner(eid, {"state": estado, "attributes": {}}, "zigbee")


def test_disparador_de_aparato_y_accion_a_aparato_entero():
    casa, _ = _montar({
        "triggers": [{"trigger": "device", "domain": "binary_sensor", "type": "occupied", "device_id": "dev-pir", "entity_id": "uuid-pir"}],
        "actions": [{"action": "cover.close_cover", "target": {"device_id": "dev-persiana"}},
                    {"type": "turn_on", "device_id": "dev-luz", "entity_id": "uuid-luz", "domain": "switch"}],
    })
    _poner(casa, "binary_sensor.pir", "off")   # primera vez: sin estado previo, no salta
    _poner(casa, "binary_sensor.pir", "on")
    time.sleep(0.3)
    # del aparato persiana solo la entidad cover (no su sensor de batería)
    assert casa.hechas == [("cover.persiana", "close_cover", None), ("switch.luz", "turn_on", None)]


def test_durante_se_cancela_si_vuelve_atras():
    casa, _ = _montar({"triggers": [{"trigger": "state", "entity_id": "binary_sensor.pir", "to": "on", "for": {"seconds": 0.4}}],
                       "actions": [{"action": "switch.turn_off", "target": {"entity_id": "switch.luz"}}]})
    _poner(casa, "binary_sensor.pir", "off")
    _poner(casa, "binary_sensor.pir", "on")
    time.sleep(0.1)
    _poner(casa, "binary_sensor.pir", "off")
    time.sleep(0.6)
    assert casa.hechas == []
    _poner(casa, "binary_sensor.pir", "on")
    time.sleep(0.7)
    assert casa.hechas == [("switch.luz", "turn_off", None)]


def test_condicion_que_no_se_cumple_no_hace_nada():
    casa, _ = _montar({"triggers": [{"trigger": "state", "entity_id": "binary_sensor.pir", "to": "on"}],
                       "conditions": [{"condition": "state", "entity_id": "switch.luz", "state": "on"}],
                       "actions": [{"action": "switch.turn_off", "target": {"entity_id": "switch.luz"}}]})
    _poner(casa, "switch.luz", "off")
    _poner(casa, "binary_sensor.pir", "off")
    _poner(casa, "binary_sensor.pir", "on")
    time.sleep(0.2)
    assert casa.hechas == []


def test_boton_zigbee_y_avisos_van_por_servicio():
    casa, a = _montar({"triggers": [{"trigger": "device", "domain": "mqtt", "device_id": "dev-boton", "type": "action", "subtype": "double"}],
                       "actions": [{"action": "telegram_bot.send_message", "data": {"message": "hola"}}]})
    a.al_accion_zigbee("0xabc", "single")
    time.sleep(0.1)
    assert casa.hechas == []
    a.al_accion_zigbee("0xabc", "double")
    time.sleep(0.2)
    assert casa.hechas == [("telegram_bot.send_message", {"message": "hola"})]


def test_plantillas_se_quedan_en_hass():
    trad, faltas = traducir({"triggers": [{"trigger": "time", "at": "08:00:00"}],
                             "actions": [{"service_template": "script.{{ 'a' if is_state('input_select.x', 'b') else 'c' }}"}]}, Traductor(ENTIDADES))
    assert trad is None and faltas == ["acción con plantilla"]


def test_espera_y_modo_single():
    casa, a = _montar({"triggers": [{"trigger": "state", "entity_id": "binary_sensor.pir", "to": "on"}], "mode": "single",
                       "actions": [{"delay": "00:00:01"}, {"action": "switch.turn_off", "target": {"entity_id": "switch.luz"}}]})
    _poner(casa, "binary_sensor.pir", "off")
    _poner(casa, "binary_sensor.pir", "on")
    _poner(casa, "binary_sensor.pir", "off")
    _poner(casa, "binary_sensor.pir", "on")  # sigue la primera: single no la duplica
    time.sleep(1.4)
    assert casa.hechas == [("switch.luz", "turn_off", None)]


def test_puesta_de_sol():
    h = hora_del_sol(datetime(2026, 12, 10), "sunset", 40.0, -3.5)
    assert h.strftime("%H:%M") in ("17:48", "17:49", "17:50")


def test_menu_que_llama_al_script_elegido_y_telegram_por_aparato():
    import threading as _th

    tr = Traductor(ENTIDADES, [{"id": "dev-tg", "identifiers": [["telegram_bot", "1"]]}])
    trad, faltas = traducir({"triggers": [{"trigger": "state", "entity_id": "input_select.menu"}],
                             "actions": [{"service_template": "script.{{ states('input_select.menu') }}"},
                                         {"action": "notify.send_message", "target": {"device_id": "dev-tg"},
                                          "data": {"message": "hola"}}]}, tr)
    assert not faltas, faltas
    casa = CasaFalsa()
    a = Autos(casa)
    a.scripts["script.frio"] = {"nombre": "frio", "faltas": [], "traducida": {"entonces": [
        {"orden": "turn_on", "entity_id": ["switch.luz"]}]}}
    casa._poner("input_select.menu", {"state": "frio", "attributes": {}}, "propio")
    a.ejecutar(trad["entonces"], _th.Event(), "x")
    assert casa.hechas == [("switch.luz", "turn_on", None), ("telegram_bot.send_message", {"message": "hola"})]
    casa.hechas.clear()
    casa._poner("input_select.menu", {"state": "menu", "attributes": {}}, "propio")   # no es un script: nada
    a.ejecutar(trad["entonces"][:1], _th.Event(), "x")
    assert casa.hechas == []


def test_cambiar_aparato_perdido_por_entidad():
    from home.diagnostico import cambiar_aparato

    cfg = {"actions": [{"device_id": "viejo", "domain": "cover", "entity_id": "zzz", "type": "stop"},
                       {"action": "cover.open_cover", "target": {"device_id": "viejo"}}]}
    nuevo = cambiar_aparato(cfg, "viejo", "cover.persiana")
    assert nuevo["actions"][0] == {"action": "cover.stop_cover", "target": {"entity_id": "cover.persiana"}}
    assert nuevo["actions"][1] == {"action": "cover.open_cover", "target": {"entity_id": ["cover.persiana"]}}
