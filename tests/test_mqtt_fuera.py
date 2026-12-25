"""«Otro servidor MQTT»: los sensores que anuncia SolarAssistant (como para Home Assistant) aparecen solos."""
import json
from types import SimpleNamespace

from home.z2m import MqttFuera


def _msg(tema, carga, retain=False):
    return SimpleNamespace(topic=tema, payload=carga if isinstance(carga, bytes) else carga.encode(), retain=retain)


def test_sensores_de_solarassistant_aparecen_solos():
    recibidos, dados = {}, []

    def asignar(plataforma, unico, propuesto):
        dados.append(plataforma)
        return propuesto

    m = MqttFuera("192.0.2.1", 1883, "", None, {}, lambda eid, est: recibidos.__setitem__(eid, est), lambda t: None,
                  "-", asignar=asignar, descubrir=("homeassistant",))
    anuncio = {"name": "PV power", "unique_id": "sa_inverter_1_pv_power",
               "state_topic": "solar_assistant/inverter_1/pv_power/state", "unit_of_measurement": "W",
               "device_class": "power", "device": {"name": "Solar Assistant", "identifiers": ["sa"]}}
    m._al_mensaje(None, None, _msg("homeassistant/sensor/solar_assistant/pv_power/config", json.dumps(anuncio)))
    assert len(m.entidades) == 1 and dados == ["mqtt_fuera"]
    eid = next(iter(m.entidades))
    m._al_mensaje(None, None, _msg("solar_assistant/inverter_1/pv_power/state", "1234"))
    assert recibidos[eid]["state"] in ("1234", 1234, 1234.0)
    assert m.tiene(eid)


def test_un_interruptor_de_fuera_recibe_la_orden_en_su_tema():
    m = MqttFuera("192.0.2.1", 1883, "", None, {}, lambda eid, est: None, lambda t: None, "-",
                  asignar=lambda p, u, pr: pr, descubrir=("homeassistant",))
    anuncio = {"name": "Prioridad", "unique_id": "sa_prio", "state_topic": "sa/prio/state", "command_topic": "sa/prio/set",
               "payload_on": "ON", "payload_off": "OFF"}
    m._al_mensaje(None, None, _msg("homeassistant/switch/sa/prio/config", json.dumps(anuncio)))
    eid = next(iter(m.entidades))
    enviados = []
    m.mandar(eid, "turn_on", publicar=lambda t, c: enviados.append((t, c)))
    assert enviados and enviados[0][0] == "sa/prio/set"
