"""Pruebas de IALABHOME sin tocar aparatos de verdad (MQTT y nubes falsas)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
import threading
import urllib.request
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
_TMP = tempfile.mkdtemp()
os.environ["IALABHOME_DATOS"] = _TMP

from home.motor import Casa  # noqa: E402
from home.plantilla import clave_de, rellenar  # noqa: E402
from home.z2m import Entidad, Zigbee  # noqa: E402

# descripciones tal cual las publica su Zigbee2MQTT (copiadas del Mosquitto de casa)
PIR = {"device_class": "occupancy", "payload_off": False, "payload_on": True, "state_topic": "zigbee2mqtt/pir taller",
       "unique_id": "0x0ceff6fffe8fec0d_occupancy_zigbee2mqtt",
       "value_template": '{% if "occupancy" in value_json %}{{ value_json["occupancy"] }}{% endif %}'}
L1 = {"command_topic": "zigbee2mqtt/estudio/l1/set", "payload_off": "OFF", "payload_on": "ON", "state_topic": "zigbee2mqtt/estudio",
      "unique_id": "0xbc026efffef85508_switch_l1_zigbee2mqtt",
      "value_template": '{% if "state_l1" in value_json %}{{ value_json["state_l1"] }}{% endif %}'}
TEMP = {"device_class": "temperature", "state_topic": "zigbee2mqtt/temperatura cocina", "unit_of_measurement": "°C",
        "unique_id": "0xa4c1382b28ffa17c_temperature_zigbee2mqtt",
        "value_template": '{% if "temperature" in value_json %}{{ value_json["temperature"] }}{% endif %}'}


def test_plantillas_simples_y_las_raras_no():
    assert clave_de(PIR["value_template"]) == "occupancy"
    assert clave_de("{{ value_json.position }}") == "position"
    assert clave_de("{{ value_json['x'] }}") == "x"
    assert clave_de('{% if "a" in value_json %}{{ value_json["b"] }}{% endif %}') is None
    assert clave_de("{{ (value_json.x / 10) | round(1) }}") is None
    assert rellenar('{"position": {{ value }}}', 40) == '{"position": 40}'


def test_pir_y_temperatura():
    pir = Entidad("binary_sensor.pir_taller_occupancy", "binary_sensor", PIR)
    assert pir.estado_de({"occupancy": True, "battery": 90}, None)["state"] == "on"
    assert pir.estado_de({"occupancy": False}, None)["state"] == "off"
    assert pir.estado_de({"battery": 80}, None) is None  # mensaje sin la clave: no se inventa nada
    t = Entidad("sensor.t", "sensor", TEMP)
    assert t.estado_de({"temperature": 24.3}, None)["state"] == "24.3"


def test_interruptor_de_dos_vias_manda_a_su_tema():
    l1 = Entidad("switch.estudio_l1", "switch", L1)
    assert l1.estado_de({"state_l1": "ON", "state_l2": "OFF"}, None)["state"] == "on"
    assert l1.orden("turn_on") == [("zigbee2mqtt/estudio/l1/set", "ON")]
    assert l1.orden("turn_off") == [("zigbee2mqtt/estudio/l1/set", "OFF")]


def _zigbee(casa):
    z = Zigbee("x", 1883, "", None, {L1["unique_id"]: "switch.estudio_l1", PIR["unique_id"]: "binary_sensor.pir_taller_occupancy"},
               casa.desde_zigbee, lambda *_: None)
    z._descripcion("homeassistant/switch/0xbc/switch_l1/config", json.dumps(L1).encode())
    z._descripcion("homeassistant/binary_sensor/0x0c/occupancy/config", json.dumps(PIR).encode())
    return z


def test_motor_zigbee_toggle_mira_el_estado():
    casa = Casa()
    casa.zigbee = _zigbee(casa)
    enviados = []
    casa.zigbee.cliente.publish = lambda t, c, qos=0: enviados.append((t, c))
    casa.nombres["switch.estudio_l1"] = "luz mesa"
    casa.zigbee._estado("zigbee2mqtt/estudio", json.dumps({"state_l1": "ON"}).encode())
    assert casa.estados["switch.estudio_l1"]["state"] == "on" and casa.fuente["switch.estudio_l1"] == "zigbee"
    assert casa.vista("switch.estudio_l1")["nombre"] == "luz mesa"
    casa.accion("switch.estudio_l1", "toggle")
    assert enviados == [("zigbee2mqtt/estudio/l1/set", "OFF")]


def test_lo_que_no_lleva_nadie_da_un_error_claro():
    import pytest

    casa = Casa()
    casa.desde_directo("climate.aire_recibidor", {"state": "off", "attributes": {}}, "guardado")
    with pytest.raises(RuntimeError, match="ninguna integración"):
        casa.accion("climate.aire_recibidor", "set_temperature", 23)


def test_web_estados_y_ordenes():
    from home.web import servidor

    casa = Casa()
    casa.zigbee = _zigbee(casa)
    enviados = []
    casa.zigbee.cliente.publish = lambda t, c, qos=0: enviados.append((t, c))
    casa.desde_zigbee("switch.estudio_l1", {"state": "on", "attributes": {}})
    srv = servidor(casa, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    try:
        estados = json.load(urllib.request.urlopen(base + "/api/estados"))
        assert estados["switch.estudio_l1"]["estado"] == "on"
        req = urllib.request.Request(base + "/api/accion", data=json.dumps({"id": "switch.estudio_l1", "accion": "turn_off"}).encode(),
                                     headers={"Content-Type": "application/json"})
        assert json.load(urllib.request.urlopen(req)) == {"ok": True, "via": "zigbee"}
        assert enviados == [("zigbee2mqtt/estudio/l1/set", "OFF")]
        html = urllib.request.urlopen(base + "/").read().decode()
        assert "IALAB" in html
        try:
            urllib.request.urlopen(base + "/../datos/secretos.dpapi")
            raise AssertionError("no debe servir ficheros fuera de web/")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        srv.shutdown()


def test_ecowitt_paquete_real_de_su_estacion():
    from home.directos import condicion_metno, ecowitt_decodificar

    v = ecowitt_decodificar(bytes.fromhex(
        "ffff2700400100e506410827cd0927cd02002d07510a00ac0b00000c000015000001cc160004170019007b0e00001000001100001200000000"
        "13000020940d00009d"))
    assert v["tempc"] == 4.5 and v["humidity"] == 81 and v["yearlyrainmm"] == 834.0 and v["maxdailygustkmh"] == 44.3
    assert condicion_metno("clearsky_night") == "clear-night" and condicion_metno("lightrainshowersandthunder_day") == "lightning-rainy"


def test_broadlink_cortina_aire_e_interruptor_sin_mandar_de_verdad():
    from home.broadlink_ir import Broadlink, codigo_smartir

    yaml_ha = """
template:
  - cover:
      - name: "Cortina Taller"
        open_cover:
          - service: switch.turn_on
            target:
              entity_id: switch.cortina_taller_sube
        close_cover:
          - service: switch.turn_on
            target:
              entity_id: switch.cortina_taller_baja
        stop_cover:
          - service: switch.turn_on
            target:
              entity_id: switch.cortina_taller_para
switch:
  - platform: broadlink
    mac: AA:BB:CC:00:00:01
    switches:
      - name: cortina taller sube
        command_on: 'QUJD
          REVG'
      - name: cortina taller baja
        command_on: 'R0hJ'
      - name: cortina taller para
        command_on: 'SktM'
climate:
  - platform: smartir
    name: Aire Estudio
    device_code: 1281
    controller_data: remote.estudio
    temperature_sensor: sensor.t
secretos: !secret algo
"""
    codigos = {"minTemperature": 16, "maxTemperature": 29, "precision": 1, "operationModes": ["cool", "heat"],
               "fanModes": ["auto", "low"], "commands": {"off": "T0ZG", "cool": {"auto": {"24": "QzI0", "25": "QzI1"}, "low": {"24": "TDI0"}},
                                                      "heat": {"auto": {"24": "SDI0"}}}}
    d = Path(_TMP) / "smartir_prueba"
    d.mkdir(exist_ok=True)
    (d / "climate_1281.json").write_text(json.dumps(codigos), encoding="utf-8")
    casa = Casa()
    enviados = []
    b = Broadlink(casa, mandos=object(), enviar=lambda mac, cod: enviados.append((mac, cod)))
    assert b.cargar(yaml_ha, {"remote.estudio": "aa:bb:cc:00:00:02"}, d) == {"interruptores": 3, "cortinas": 1, "aires": 1}
    b.sembrar()
    casa.proveedores.append(b)
    casa.accion("cover.cortina_taller", "close_cover")
    assert enviados == [("aa:bb:cc:00:00:01", "R0hJ")] and casa.estados["cover.cortina_taller"]["state"] == "closed"
    enviados.clear()
    casa.accion("climate.aire_estudio", "set_temperature", 24)   # apagado: recuerda, no manda
    assert enviados == []
    casa.accion("climate.aire_estudio", "set_hvac_mode", "cool")
    assert enviados == [("aa:bb:cc:00:00:02", "QzI0")]
    casa.accion("climate.aire_estudio", "set_fan_mode", "low")
    casa.accion("climate.aire_estudio", "turn_off")
    assert enviados[-2:] == [("aa:bb:cc:00:00:02", "TDI0"), ("aa:bb:cc:00:00:02", "T0ZG")]
    # el código multilínea del YAML se junta sin espacios
    assert b.interruptores["switch.cortina_taller_sube"]["on"] == "QUJDREVG"


def test_mqtt_de_texto_suelto_y_del_yaml():
    casa = Casa()
    z = Zigbee("x", 1883, "", None, {"solar_x_pv": "sensor.solar_pv"}, casa.desde_zigbee, lambda *_: None)
    z._descripcion("homeassistant/sensor/solar_x/pv/config",
                   json.dumps({"uniq_id": "solar_x_pv", "stat_t": "solar_assistant/pv/state"}).encode())
    n = z.cargar_yaml({"sensor": [
        {"name": "Nevera cocina", "state_topic": "arriba/nevera"},
        {"name": "Potencia FV", "state_topic": "arriba/pv", "value_template": "{{ value | float(0) }}"},
        {"name": "Raro", "state_topic": "arriba/raro", "value_template": "{{ value_json.a * 2 }}"},
    ]}, lambda dom, nombre: f"{dom}.{nombre.lower().replace(' ', '_')}")
    assert n == 2
    z._estado("solar_assistant/pv/state", b"266")
    z._estado("arriba/nevera", b"7.71")
    z._estado("arriba/pv", b"basura")   # float(0): un valor que no es número cuenta como 0
    assert casa.estados["sensor.solar_pv"]["state"] == "266"
    assert casa.estados["sensor.nevera_cocina"]["state"] == "7.71"
    assert casa.estados["sensor.potencia_fv"]["state"] == "0.0"
    assert "sensor.raro" not in z.entidades


def test_tuya_local_estados_y_ordenes_sin_red():
    from home.tuya_lan import TuyaLan

    casa = Casa()
    mandados = []

    class ConexionFalsa:
        def __init__(self, dev_id, ip, clave, version, al_dps, log, buscar_ip=None):
            self.ip = ip

        def arrancar(self):
            pass

        def mandar(self, dps):
            mandados.append(dps)

    entradas = {"data": {"entries": [{"domain": "localtuya", "data": {"devices": {"dev1": {
        "host": "192.168.1.90", "local_key": "k", "protocol_version": "3.3", "entities": [
            {"id": "1", "platform": "switch"},
            {"id": "19", "platform": "sensor", "scaling": 0.1, "unit_of_measurement": "W"},
            {"id": "9", "platform": "number", "scaling": 1.0, "min_value": 0, "max_value": 86400},
            {"id": "38", "platform": "select", "select_options": {"memory": "Last State", "off": "OFF"}},
            {"id": "26", "platform": "binary_sensor", "state_on": "1"},
        ]}}}}]}}
    ids = {"local_dev1_1": "switch.sai", "local_dev1_19": "sensor.sai_w", "local_dev1_9": "number.sai_t",
           "local_dev1_38": "select.sai_arranque", "local_dev1_26": "binary_sensor.sai_fallo"}
    t = TuyaLan(casa, conectar=ConexionFalsa)
    assert t.cargar(entradas, ids) == 5
    t.arrancar()
    casa.proveedores.append(t)
    t.al_dps("dev1", {"1": True, "19": 689, "38": "memory", "26": 0})
    assert casa.estados["switch.sai"]["state"] == "on"
    assert casa.estados["sensor.sai_w"]["state"] == "68.9"
    assert casa.estados["select.sai_arranque"]["state"] == "Last State"
    assert casa.estados["binary_sensor.sai_fallo"]["state"] == "off"
    casa.accion("switch.sai", "toggle")
    casa.accion("select.sai_arranque", "select_option", "OFF")
    casa.accion("number.sai_t", "set_value", 60)
    assert mandados == [{"1": False}, {"38": "off"}, {"9": 60}]


def test_wattseek_lee_y_manda_con_nube_falsa():
    from home.wattseek import Nube, WattSeek, slug

    llamadas = []
    proto = {"cmdGroupList": [{"groupId": 7, "groupName": "Output set", "cmdList": [
        {"cmdId": 70, "cmdName": "Output priority", "interactiveMode": "SELECT",
         "cmdValueList": [{"cmdValueType": "OPTIONS", "text": "PBG", "value": "2"},
                          {"cmdValueType": "OPTIONS", "text": "GPB", "value": "0"}]}]}]}

    def pedir(metodo, url, cuerpo, cab):
        llamadas.append((metodo, url.split("/api", 1)[1], cuerpo))
        if "device/page" in url:
            return {"code": "000200", "data": {"data": [{"deviceId": "D1", "deviceType": "INVERTER", "plantId": "P1"}]}}
        if "cmd/protocol" in url:
            return {"code": "000200", "data": proto}
        if "detailInfo" in url:
            return {"code": "000200", "data": {"attrModuleList": [{"moduleName": "PV information",
                    "attrList": [{"attrName": "PV1 power", "attrValue": "266", "attrUnit": "W"}]}]}}
        if "flow" in url:
            return {"code": "000200", "data": {"realTimeSOC": 100}}
        if "cmd/value" in url:                       # lo que el inversor tiene puesto ahora
            return {"code": "000200", "data": [{"attrList": [{"cmdId": 70, "cmdValue": puesto["v"]}]}]}
        if "execute/record" in url:
            return {"code": "000200", "data": {"executeStatus": "SUCCESS"}}
        if cuerpo and cuerpo.get("functionType") == "WRITE" and obedece["si"]:
            puesto["v"] = cuerpo["cmdList"][0]["cmdValue"]
        return {"code": "000200", "data": {"executeId": "E1"}}

    puesto, obedece = {"v": "0"}, {"si": True}
    casa = Casa()
    ids = {f"D1_{slug('PV information::PV1 power')}": "sensor.pv1", "D1_flow_realtimesoc": "sensor.soc",
           f"D1_{slug('Output set_Output priority')}": "select.prioridad"}
    w = WattSeek(casa, Nube("eu", "u", "c", "t", pedir=pedir), ids)
    casa.proveedores.append(w)
    w.preparar()
    assert w.leer() == 2
    assert casa.estados["sensor.pv1"]["state"] == "266.0" and casa.estados["sensor.soc"]["state"] == "100.0"
    casa.accion("select.prioridad", "select_option", "PBG")
    # como la app del inversor: el grupo entero en WRITE, luego en READ, y se comprueba lo que quedó puesto
    envios = [c for m, u, c in llamadas if u == "/app/device/command/send"]
    assert [(c["operationType"], c["functionType"]) for c in envios] == [("GROUP", "WRITE"), ("GROUP", "READ")]
    assert envios[0] == {"cmdGroupId": "7", "operationType": "GROUP", "functionType": "WRITE", "deviceId": "D1",
                         "cmdList": [{"cmdId": "70", "cmdValue": "2"}]}
    assert casa.estados["select.prioridad"]["state"] == "PBG"
    assert casa.estados["select.prioridad"]["attributes"].get("assumed_state") is False
    orden = next(e for k, e in casa.estados.items() if k.endswith("ultima_orden"))
    assert orden["state"] == "Output priority = PBG [OK]"
    # si el inversor no hace caso, se dice: nada de «OK» con el modo sin cambiar
    obedece["si"] = False
    try:
        casa.accion("select.prioridad", "select_option", "GPB")
    except Exception:
        pass
    assert casa.estados["select.prioridad"]["state"] == "PBG"
    assert "FALLO: el inversor sigue en PBG" in next(e for k, e in casa.estados.items() if k.endswith("ultima_orden"))["state"]


def test_telegram_como_servicio_propio_sin_red():
    from home.avisos import Telegram

    enviados = []

    def enviar(url, campos):
        enviados.append((url.rsplit("/", 1)[1], campos))
        return {"ok": True}

    casa = Casa()
    casa.servicios_propios.update(Telegram("T", [677], enviar=enviar).servicios(["telegram_bot_1_677"]))
    casa.servicio("telegram_bot", "send_message", {"message": "puerta abierta"})
    casa.servicio("notify", "telegram_bot_1_677", {"message": "hola", "title": "Casa"})
    assert enviados == [("sendMessage", {"chat_id": 677, "text": "puerta abierta", "parse_mode": "Markdown"}),
                        ("sendMessage", {"chat_id": 677, "text": "Casa\nhola", "parse_mode": "Markdown"})]


def test_propios_sol_ayudantes_y_scripts(tmp_path, monkeypatch):
    from datetime import datetime
    from home import config as cfg
    from home.propios import Propios

    monkeypatch.setattr(cfg, "DATOS", tmp_path)
    casa = Casa()
    p = Propios(casa, 40.0, -3.5)
    p._fichero = tmp_path / "propios.json"
    assert p.cargar_yaml({"input_select": {"menu": {"name": "Menu", "options": ["menu", "frio"]}},
                          "input_boolean": {"vacaciones": {}}}) == 2
    p.sembrar()
    casa.proveedores.append(p)
    assert casa.estados["input_select.menu"]["state"] == "menu"
    casa.accion("input_select.menu", "select_option", "frio")
    casa.accion("input_boolean.vacaciones", "toggle")
    assert casa.estados["input_select.menu"]["state"] == "frio"
    assert casa.estados["input_boolean.vacaciones"]["state"] == "on"
    assert p.estado_sol(datetime(2026, 6, 21, 13, 0))["state"] == "above_horizon"
    assert p.estado_sol(datetime(2026, 12, 21, 23, 0))["state"] == "below_horizon"


def test_sonoff_ifan_sin_red():
    from home.sonoff import Sonoff

    class ClienteFalso:
        mandados = []

        def controlar(self, did, params):
            self.mandados.append(params)

    casa = Casa()
    cli = ClienteFalso()
    s = Sonoff(casa, cli)
    casa.proveedores.append(s)
    n = s.cargar([{"deviceid": "F1", "extra": {"uiid": 34}, "params": {"switches": [
        {"outlet": 0, "switch": "on"}, {"outlet": 1, "switch": "off"}, {"outlet": 2, "switch": "off"}, {"outlet": 3, "switch": "on"}]}}],
        {"fan.sonoff_F1", "light.sonoff_F1_1"})
    assert n == 2
    assert casa.estados["light.sonoff_F1_1"]["state"] == "on" and casa.estados["fan.sonoff_F1"]["state"] == "off"
    casa.accion("fan.sonoff_F1", "turn_on")          # recuerda la velocidad 3
    assert cli.mandados[-1]["switches"][0] == {"outlet": 1, "switch": "on"} and cli.mandados[-1]["switches"][2]["switch"] == "on"
    assert casa.estados["fan.sonoff_F1"]["state"] == "on"
    casa.accion("light.sonoff_F1_1", "toggle")
    assert cli.mandados[-1] == {"switches": [{"outlet": 0, "switch": "off"}]}


def test_alexa_destinos():
    from home.alexa import objetivos, slug

    assert slug("echo estudio") == "echo_estudio"
    assert objetivos({"target": "media_player.echo_estudio media_player.echo_alcoba"}, []) == \
        ["media_player.echo_estudio", "media_player.echo_alcoba"]
    assert objetivos({"message": "x"}, ["media_player.echo_estudio"]) == ["media_player.echo_estudio"]


def test_acceso_desde_fuera_pide_contrasena(tmp_path, monkeypatch):
    import urllib.error
    import urllib.request

    from home import acceso, config as cfg
    from home.web import servidor

    monkeypatch.setattr(cfg, "DATOS", tmp_path)
    monkeypatch.setattr(cfg, "CONFIG", tmp_path / "config.json")
    casa = Casa()
    srv = servidor(casa, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"

    def pedir(ruta, datos=None, cab=None):
        req = urllib.request.Request(base + ruta, data=json.dumps(datos).encode() if datos is not None else None,
                                     headers={"Content-Type": "application/json", **(cab or {})})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            return e.code, e.headers, e.read()

    fuera = {"Cf-Connecting-Ip": "8.8.8.8"}
    try:
        assert pedir("/api/estados")[0] == 200                       # desde casa, como siempre
        assert pedir("/api/estados", cab=fuera)[0] == 401              # por el túnel, no
        assert pedir("/api/clave", {"usuario": "ana", "clave": "corta"})[0] == 400
        assert pedir("/api/clave", {"usuario": "ana", "clave": "una-clave-larga"}, fuera)[0] == 401
        assert pedir("/api/clave", {"usuario": "ana", "clave": "una-clave-larga"})[0] == 200
        assert pedir("/api/entrar", {"usuario": "ana", "clave": "mala-mala-mala"}, fuera)[0] == 401
        codigo, cab, _ = pedir("/api/entrar", {"usuario": "ana", "clave": "una-clave-larga"}, fuera)
        assert codigo == 200 and "HttpOnly" in cab["Set-Cookie"] and "Secure" in cab["Set-Cookie"]
        cookie = cab["Set-Cookie"].split(";")[0]
        assert pedir("/api/estados", cab={**fuera, "Cookie": cookie})[0] == 200
        for _ in range(5):
            pedir("/api/entrar", {"usuario": "x", "clave": "y"}, {"Cf-Connecting-Ip": "9.9.9.9"})
        assert pedir("/api/entrar", {"usuario": "ana", "clave": "una-clave-larga"}, {"Cf-Connecting-Ip": "9.9.9.9"})[0] == 429
    finally:
        srv.shutdown()


def test_mqtt_publish_con_estado_de_entidad():
    from home.autos import Autos, Traductor, traducir

    cfg = {"alias": "lux", "triggers": [{"entity_id": "sensor.solar_lux", "trigger": "state"}],
           "actions": [{"action": "mqtt.publish", "data": {"topic": "ecowitt/solar_lux",
                        "payload": "{{ states('sensor.solar_lux') }}", "retain": True}}]}
    t, faltas = traducir(cfg, Traductor([]))
    assert t and not faltas
    casa = Casa()
    casa.estados["sensor.solar_lux"] = {"state": "812.4", "attributes": {}}
    enviado = []
    casa.servicios_propios["mqtt.publish"] = enviado.append
    Autos(casa)._servicio(t["entonces"][0], threading.Event(), "x")
    assert enviado == [{"topic": "ecowitt/solar_lux", "payload": "812.4", "retain": True}]
    # cualquier otra plantilla sigue sin entenderse
    cfg["actions"][0]["data"]["payload"] = "{{ states('sensor.solar_lux') | float * 2 }}"
    assert traducir(cfg, Traductor([]))[0] is None


def test_zigbee_estado_antes_del_anuncio():
    from home.z2m import Zigbee

    vistos = {}
    z = Zigbee("127.0.0.1", 1883, "", None, {}, lambda e, s: vistos.__setitem__(e, s), lambda *_: None)
    z._estado("zigbee2mqtt/pir cocina", b'{"occupancy": true, "battery": 100}')
    z._registrar("binary_sensor", {"unique_id": "x_occupancy", "default_entity_id": "binary_sensor.pir_cocina_occupancy",
                                   "state_topic": "zigbee2mqtt/pir cocina", "value_template": "{{ value_json.occupancy }}",
                                   "payload_on": True, "payload_off": False})
    assert vistos["binary_sensor.pir_cocina_occupancy"]["state"] == "on"


def test_zigbee_varias_entidades_mismo_tema_antes_del_anuncio():
    from home.z2m import Zigbee

    vistos = {}
    z = Zigbee("127.0.0.1", 1883, "", None, {}, lambda e, s: vistos.__setitem__(e, s), lambda *_: None)
    z._estado("zigbee2mqtt/ventana", b'{"contact": true, "battery": 97}')
    base = {"state_topic": "zigbee2mqtt/ventana"}
    z._registrar("sensor", {**base, "default_entity_id": "sensor.ventana_bateria", "value_template": "{{ value_json.battery }}"})
    z._registrar("binary_sensor", {**base, "default_entity_id": "binary_sensor.ventana_contacto",
                                   "value_template": "{{ value_json.contact }}", "payload_on": False, "payload_off": True})
    assert vistos["sensor.ventana_bateria"]["state"] == "97"
    assert vistos["binary_sensor.ventana_contacto"]["state"] == "off"  # contacto cerrado


def test_editar_autos_guarda_comprueba_y_borra(tmp_path, monkeypatch):
    from home import autos as A
    from home import config as C
    monkeypatch.setattr(C, "DATOS", tmp_path)
    casa = type("C", (), {"log": lambda self, t: None, "estados": {}, "nombres": {}})()
    au = A.Autos(casa)
    au.tr = A.Traductor([], [])
    au.reglas = {}
    rid = au.guardar_texto(None, "alias: Prueba\ntriggers:\n  - trigger: state\n    entity_id: binary_sensor.pir\n    to: 'on'\nactions:\n  - action: light.turn_on\n    target:\n      entity_id: light.x\n")
    assert rid == "automation.prueba" and au.reglas[rid]["activa"] and au.reglas[rid]["traducida"]
    import pytest
    with pytest.raises(ValueError):
        au.guardar_texto(rid, "alias: Mal\ntriggers:\n  - trigger: raro\nactions:\n  - action: light.turn_on\n")
    assert au.reglas[rid]["nombre"] == "Prueba"          # lo malo no se guarda
    assert "Prueba" in au.texto(rid)
    au.borrar(rid)
    assert rid not in au.reglas
    import json
    assert json.loads((tmp_path / A.EDITADAS).read_text(encoding="utf-8"))["nuevas"] == {}


def test_renombrar_gana_y_vacio_vuelve(tmp_path, monkeypatch):
    from home import config as C
    monkeypatch.setattr(C, "DATOS", tmp_path)
    from home.motor import Casa
    casa = Casa(lambda t: None)
    casa.desde_directo("light.x", {"state": "on", "attributes": {"friendly_name": "0x1234"}}, "zigbee")
    casa.renombrar("light.x", "  Luz   cocina ")
    assert casa.vista("light.x")["nombre"] == "Luz cocina" and casa.vista("light.x")["renombrado"]
    assert Casa(lambda t: None).renombres == {"light.x": "Luz cocina"}     # queda guardado
    casa.renombrar("light.x", "")
    assert casa.vista("light.x")["nombre"] == "0x1234"


def test_diagnostico_ve_fallos_y_propone_arreglo_seguro():
    from home.diagnostico import revisar, cambiar_en
    from home.motor import Casa
    casa = Casa(lambda t: None)
    casa.desde_directo("light.cocina_nueva", {"state": "off", "attributes": {"friendly_name": "luz cocina"}}, "zigbee")
    casa.desde_directo("binary_sensor.pir", {"state": "off", "attributes": {}}, "zigbee")
    casa.nombres["light.cocina"] = "luz cocina"            # la vieja, que ya no existe
    au = type("A", (), {})()
    t = {"cuando": [{"trigger": "state", "entity_id": ["binary_sensor.pir"], "to": "on"}], "si": [],
         "entonces": [{"servicio": "light.turn_on", "entity_id": ["light.cocina"], "datos": {}}]}
    t2 = {"cuando": [{"trigger": "state", "entity_id": ["binary_sensor.pir"], "to": "on"}], "si": [],
          "entonces": [{"servicio": "light.turn_off", "entity_id": ["light.cocina_nueva"], "datos": {}}]}
    t3 = {**t, "entonces": [{"servicio": "light.turn_on", "entity_id": ["light.cocina_nueva"], "datos": {}}]}
    au.reglas = {"automation.a": {"nombre": "A", "traducida": t, "activa": True, "original": {}},
                 "automation.b": {"nombre": "B", "traducida": t2, "activa": True, "original": {}},
                 "automation.c": {"nombre": "C", "traducida": t3, "activa": True, "original": {}},
                 "automation.x": {"nombre": "X", "traducida": None, "faltas": ["acción con plantilla"], "activa": False, "original": {}}}
    au.historial = {"automation.c": {"error": "sin respuesta", "error_ts": 0}}
    d = {x["id"]: x for x in revisar(au, casa)}
    a = d["automation.a"]["problemas"][0]
    assert a["nivel"] == "error" and a["arreglo"] == {"cambiar": "light.cocina", "por": "light.cocina_nueva"}
    assert any("choca con «C»" in p["texto"] for p in d["automation.b"]["problemas"])
    assert any("falló" in p["texto"] for p in d["automation.c"]["problemas"])
    assert "no la entiende" in d["automation.x"]["problemas"][0]["texto"]
    assert cambiar_en({"target": {"entity_id": "light.cocina"}, "x": "light.cocina_2"}, "light.cocina", "light.nueva") == \
        {"target": {"entity_id": "light.nueva"}, "x": "light.cocina_2"}


def test_editor_guarda_con_copia_y_deshace():
    import json as _json

    from home import config as _config, web as _web

    fichero = _config.DATOS / "panel.json"
    fichero.write_text(_json.dumps({"views": [{"title": "A", "cards": [{"type": "entities", "entities": []}]}]}), encoding="utf-8")
    nuevo = {"views": [{"title": "B", "cards": [{"type": "markdown", "content": "hola"}]}]}
    assert _web.guardar_panel(nuevo) >= 1
    assert _json.loads(fichero.read_text(encoding="utf-8"))["views"][0]["title"] == "B"
    _web.deshacer_panel()
    assert _json.loads(fichero.read_text(encoding="utf-8"))["views"][0]["title"] == "A"
    for malo in ({}, {"views": []}, {"views": [{"cards": [{"sin": "tipo"}]}]}, None):
        try:
            _web.guardar_panel(malo)
            raise AssertionError("tenía que rechazarlo")
        except ValueError:
            pass
    assert _json.loads(fichero.read_text(encoding="utf-8"))["views"][0]["title"] == "A"   # lo malo no se guarda


def test_registro_da_siempre_el_mismo_id_y_no_choca(tmp_path, monkeypatch):
    from home import config as C, registro
    monkeypatch.setattr(C, "DATOS", tmp_path)
    a = registro.asignar("zigbee", "0x01_state", "light.Luz Cocina")
    b = registro.asignar("zigbee", "0x02_state", "light.luz_cocina")
    assert (a, b) == ("light.luz_cocina", "light.luz_cocina_2")
    assert registro.asignar("zigbee", "0x01_state", "light.otra_cosa") == "light.luz_cocina"


def test_zigbee_nuevo_sin_hass_pone_id_nombre_y_unidad(tmp_path, monkeypatch):
    from home import config as C
    monkeypatch.setattr(C, "DATOS", tmp_path)
    casa = Casa(lambda *_: None)
    z = Zigbee("x", 1883, "", None, {}, casa.desde_zigbee, lambda *_: None, asignar=casa.asignar_id)
    z.al_nombre = lambda eid, nom: casa.nombres.setdefault(eid, nom)
    desc = {**TEMP, "object_id": "temperatura_cocina_temperature", "name": "Temperature",
            "device": {"name": "temperatura cocina"}}
    z._descripcion("ialabhome/sensor/0xa4c1382b28ffa17c/temperature/config", json.dumps(desc).encode())
    z._estado("zigbee2mqtt/temperatura cocina", json.dumps({"temperature": 21.5}).encode())
    eid = "sensor.temperatura_cocina_temperature"
    assert casa.estados[eid]["state"] == "21.5"
    assert casa.estados[eid]["attributes"]["unit_of_measurement"] == "°C"
    assert casa.nombres[eid] == "temperatura cocina Temperature"


def test_integraciones_guardan_sin_ensenar_claves(tmp_path, monkeypatch):
    from home import config as C, integraciones
    from home.secreto import SecureSecretStore
    monkeypatch.setattr(C, "DATOS", tmp_path)
    sec = SecureSecretStore(tmp_path / "secretos.bin")
    integraciones.guardar("telegram", True, {"token": "123:ABCsecreto", "chats": "42"}, sec)
    assert "ABCsecreto" not in (tmp_path / "integraciones.json").read_text(encoding="utf-8")
    pantalla = {x["id"]: x for x in integraciones.para_pantalla(sec)}
    assert pantalla["telegram"]["valores"]["token"] == {"puesto": True} and pantalla["telegram"]["activa"]
    integraciones.guardar("telegram", True, {"token": "", "chats": "42,43"}, sec)   # vacío no borra
    assert integraciones.datos("telegram", sec)["token"] == "123:ABCsecreto"
    import pytest
    with pytest.raises(ValueError):
        integraciones.guardar("alexa", True, {"dominio": "amazon.xx"}, sec)


def test_panel_automatico_agrupa_por_tipo():
    from home.panel_auto import panel_automatico
    casa = Casa(lambda *_: None)
    casa.desde_directo("light.cocina", {"state": "on", "attributes": {}}, "zigbee")
    casa.desde_directo("binary_sensor.puerta", {"state": "off", "attributes": {"device_class": "door"}}, "zigbee")
    casa.desde_directo("sensor.t", {"state": "20", "attributes": {"device_class": "temperature"}}, "zigbee")
    casa.desde_directo("sensor.x_linkquality", {"state": "90", "attributes": {}}, "zigbee")
    p = panel_automatico(casa)
    titulos = {c["title"]: c["entities"] for c in p["views"][0]["cards"]}
    assert titulos == {"Luces": ["light.cocina"], "Puertas y ventanas": ["binary_sensor.puerta"],
                       "Temperatura y humedad": ["sensor.t"]}


def test_auto_escrita_de_punta_a_punta(tmp_path, monkeypatch):
    """Frase → motor de frases → auto que IALABHOME entiende y guarda (solo si hay Dart o el motor compilado)."""
    import pytest
    from home import config as C
    from home.escritas import Escritas
    if not Escritas.disponible():
        pytest.skip("sin motor de frases (Dart) en este PC")
    monkeypatch.setattr(C, "DATOS", tmp_path)
    from home.autos import Autos
    casa = Casa(lambda *_: None)
    casa.nombres.update({"light.luz_salon": "Luz salón", "binary_sensor.puerta_entrada_contact": "Puerta entrada"})
    casa.desde_directo("light.luz_salon", {"state": "off", "attributes": {}}, "zigbee")
    casa.desde_directo("binary_sensor.puerta_entrada_contact", {"state": "off", "attributes": {"device_class": "door"}}, "zigbee")
    casa.autos = Autos(casa, calma=0)
    casa.autos.importar()
    e = Escritas(casa)
    try:
        r = e.traducir("cuando se abra la puerta de la entrada enciende la luz del salon")
    finally:
        e.parar()
    assert r["completa"] and "«Luz salón»" in r["explicacion"] and "HASS" not in r["yaml"]
    rid = casa.autos.guardar_texto(None, r["yaml"], activa=False)
    regla = casa.autos.reglas[rid]
    assert regla["activa"] is False and regla["traducida"]


def test_solar_suma_kwh_no_inventa_huecos_y_avisa_una_vez(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from home import config as C
    from home.solar import Solar
    monkeypatch.setattr(C, "DATOS", tmp_path)
    casa = Casa(lambda *_: None)
    casa.desde_directo("sensor.pv", {"state": "2", "attributes": {"unit_of_measurement": "kW"}}, "x")
    casa.desde_directo("sensor.red", {"state": "-500", "attributes": {"unit_of_measurement": "W"}}, "x")
    avisos = []
    s = Solar(casa, {"produccion": "sensor.pv", "red": "sensor.red", "kwp": 4, "precio_kwh": 0.2}, (41.4, 2.2), avisos.append)
    t0 = 1_800_000_000
    for k in range(61):                       # una hora, una lectura por minuto, 2 kW
        s.muestra(t0 + 60 * k)
    s.muestra(t0 + 60 * 60 + 3600)            # una hora sin datos: no se suma nada
    hoy = s.resumen()
    dia = max(s.datos["dias"])
    assert abs(s.datos["dias"][dia]["prod_wh"] - 2000) < 1
    assert abs(s.datos["dias"][dia]["venta_wh"] - 500) < 1   # -500 W una hora = 500 Wh vendidos
    assert hoy["configurado"] and hoy["kwp"] == 4
    # tres días con sol que dan la mitad de lo esperado: un aviso, y no se repite
    for i in (3, 2, 1):
        d = (date.today() - timedelta(days=i)).isoformat()
        s.datos["dias"][d] = {"prod_wh": 5000, "esperado_wh": 10000, "rad_wh_m2": 3000}
    assert "50%" in s.revisar() and len(avisos) == 1
    assert s.revisar() == "" and len(avisos) == 1
    s.guardar()
    assert Solar(casa, {"produccion": "sensor.pv"}, None).datos["avisado"] == d


def test_solar_compara_bateria_y_paneles_con_datos_hora_a_hora(tmp_path, monkeypatch):
    from datetime import date, timedelta
    from home import config as C
    from home.solar import Solar
    monkeypatch.setattr(C, "DATOS", tmp_path)
    casa = Casa(lambda *_: None)
    s = Solar(casa, {"produccion": "sensor.pv", "red": "sensor.red", "kwp": 4, "precio_kwh": 0.2}, None)
    assert s.comparar()["listo"] is False and s.comparar()["faltan"] == 7
    for i in range(1, 11):     # 10 días iguales: vende 3 kWh a mediodía y compra 2 kWh por la noche
        horas = {str(h): [0, 0, 0] for h in range(24)}
        horas["13"] = [4000, 0, 3000]
        horas["22"] = [0, 2000, 0]
        s.datos["dias"][(date.today() - timedelta(days=i)).isoformat()] = {"horas": horas}
    c = s.comparar()
    assert c["listo"] and c["dias"] == 10
    b5 = next(b for b in c["baterias"] if b["kwh"] == 5)
    assert b5["kwh_anio"] == 730            # cubre los 2 kWh de cada noche: 2 × 365
    b25 = next(b for b in c["baterias"] if b["kwh"] == 2.5)
    assert b25["kwh_anio"] == 694           # 2 kWh útiles × 0,95 = 1,9 kWh/noche
    p1 = next(p for p in c["paneles"] if p["kwp"] == 1)
    assert p1["kwh_anio"] == 0 and p1["vendido_kwh_anio"] == 365   # el sol extra cae cuando ya sobra
    assert b5["coste"] == 1400 and b5["euros_anio"] == 146 and b5["anios"] == 9.6   # 1400 € / 146 €/año
    assert p1["anios"] is None                                                     # sin precio de venta no se paga


def test_solar_autoconsumo_solo_con_dias_medidos_de_red(tmp_path, monkeypatch):
    from datetime import date
    from home import config as C
    from home.solar import Solar
    monkeypatch.setattr(C, "DATOS", tmp_path)
    s = Solar(Casa(lambda *_: None), {"produccion": "sensor.pv", "red": "sensor.red", "kwp": 4, "precio_kwh": 0.2}, None)
    hoy = date.today()
    s.datos["dias"] = {hoy.replace(day=1).isoformat(): {"prod_wh": 9000},           # antes del sensor de red
                       hoy.isoformat(): {"prod_wh": 10000, "venta_wh": 4000, "compra_wh": 1000}}
    m = s.resumen()["mes"]
    if hoy.day == 1:
        return   # el día 1 los dos son el mismo día
    assert m["autoconsumo"] == 0.6 and m["ahorro"] == 1.2 and m["dias_con_red"] == 1


def test_scripts_se_crean_lanzan_y_no_se_borran_si_una_auto_los_usa(tmp_path, monkeypatch):
    import time
    import pytest
    from home import config as C
    from home.autos import Autos
    from home.propios import Propios
    monkeypatch.setattr(C, "DATOS", tmp_path)
    casa = Casa(lambda *_: None)
    casa.desde_directo("light.salon", {"state": "on", "attributes": {"friendly_name": "Luz salón"}}, "x")
    hechas = []

    class LuzFalsa:            # una integración de mentira que lleva la luz del salón
        def tiene(self, eid):
            return eid == "light.salon"

        def mandar(self, eid, accion, valor=None):
            hechas.append((eid, accion))
            return "falsa"

    casa.proveedores.append(LuzFalsa())
    casa.autos = Autos(casa, calma=0)
    casa.autos.importar()
    p = Propios(casa)
    p.autos = casa.autos
    casa.proveedores.append(p)
    with pytest.raises(ValueError):            # con «cuándo» es una auto, no un script
        casa.autos.guardar_script(None, "alias: X\ntriggers:\n  - trigger: state\n    entity_id: light.salon\nsequence:\n  - action: light.turn_off\n")
    sid = casa.autos.guardar_script(None, "alias: Buenas noches\nsequence:\n  - action: light.turn_off\n    target:\n      entity_id: light.salon\n")
    assert sid == "script.buenas_noches"
    assert casa.estados[sid]["state"] == "off" and casa.vista(sid)["nombre"] == "Buenas noches"
    casa.servicio("script", "turn_on", {"entity_id": sid})
    for _ in range(50):
        if hechas:
            break
        time.sleep(0.02)
    assert hechas == [("light.salon", "turn_off")], "el script no apagó la luz"
    casa.autos.guardar_texto(None, f"alias: Noche\ntriggers:\n  - trigger: time\n    at: '23:00:00'\nactions:\n  - action: script.turn_on\n    target:\n      entity_id: {sid}\n")
    with pytest.raises(ValueError):            # lo usa una auto: no se borra
        casa.autos.borrar_script(sid)
    # sigue ahí al volver a arrancar
    otra = Autos(Casa(lambda *_: None), calma=0)
    otra.importar()
    assert "Buenas noches" in otra.texto_script(sid)


def test_broadlink_aprende_guarda_y_manda_sin_mando_de_verdad(tmp_path, monkeypatch):
    import base64
    import threading
    import time
    import pytest
    from home import config as C
    from home.broadlink_ir import Broadlink, Mandos
    monkeypatch.setattr(C, "DATOS", tmp_path)
    casa = Casa(lambda *_: None)

    class RMFalso:            # un Broadlink de mentira: aprende al tercer intento
        host = ("192.168.1.50", 80)
        model = "RM4 mini"

        def __init__(self):
            self.intentos, self.mandado = 0, []

        def auth(self):
            pass

        def enter_learning(self):
            self.intentos = 0

        def check_data(self):
            self.intentos += 1
            if self.intentos < 3:
                raise Exception("aún no")
            return b"\x26\x00codigo"

        def send_data(self, datos):
            self.mandado.append(datos)

    rm = RMFalso()
    mandos = Mandos(lambda *_: None)
    mandos.por_mac["aa:bb:cc:dd:ee:ff"] = rm
    b = Broadlink(casa, mandos)
    casa.proveedores.append(b)
    codigo = mandos.aprender("aa:bb:cc:dd:ee:ff", False, lambda f: None, threading.Event(), espera=5)
    assert base64.b64decode(codigo) == b"\x26\x00codigo"
    with pytest.raises(ValueError):           # sin el código de encender no se guarda
        b.guardar_aparato({"tipo": "interruptor", "nombre": "Tele", "mac": "aa:bb:cc:dd:ee:ff", "codigos": {}})
    eid = b.guardar_aparato({"tipo": "interruptor", "nombre": "Tele salón", "mac": "AA:BB:CC:DD:EE:FF", "codigos": {"on": codigo}})
    assert eid == "switch.tele_salon" and casa.vista(eid)["nombre"] == "Tele salón"
    casa.accion(eid, "turn_on")
    casa.accion(eid, "turn_off")              # mismo botón para apagar: se manda el de encender
    assert rm.mandado == [b"\x26\x00codigo", b"\x26\x00codigo"] and casa.estados[eid]["state"] == "off"
    cv = b.guardar_aparato({"tipo": "cortina", "nombre": "Persiana invitados", "mac": "aa:bb:cc:dd:ee:ff",
                            "codigos": {"open": codigo, "close": codigo}})
    casa.accion(cv, "close_cover")
    assert casa.estados[cv]["state"] == "closed"
    with pytest.raises(Exception):            # sin código de parar, no se inventa
        casa.accion(cv, "stop_cover")
    # en segundo plano, como lo hace la pantalla
    tid = b.empezar_aprender("aa:bb:cc:dd:ee:ff", False)
    for _ in range(50):
        if b.aprendiendo[tid]["fase"] in ("hecho", "fallo"):
            break
        time.sleep(0.1)
    assert b.aprendiendo[tid]["fase"] == "hecho" and b.aprendiendo[tid]["codigo"] == codigo
    # sigue ahí al volver a arrancar
    otra = Broadlink(Casa(lambda *_: None), Mandos(lambda *_: None))
    assert otra.cargar_propios() == 2 and otra.propios[eid]["mac"] == "aa:bb:cc:dd:ee:ff"


def test_solar_assistant_se_reconoce_y_propone_las_placas():
    """SolarAssistant publica con el anuncio de Home Assistant: aparece solo y propone sus sensores."""
    from home import solar_assistant

    casa = Casa()
    z = Zigbee("x", 1883, "", None, {}, casa.desde_zigbee, lambda *_: None)
    for grupo, dato, nombre, unidad in [("inverter_1", "pv_power", "PV power", "W"),
                                        ("inverter_1", "load_power", "Load power", "W"),
                                        ("inverter_1", "grid_power", "Grid power", "W"),
                                        ("total", "battery_state_of_charge", "Battery state of charge", "%"),
                                        ("total", "pv_energy", "PV energy", "kWh")]:
        z._descripcion(f"homeassistant/sensor/solar_arriba/{grupo}_{dato}/config", json.dumps({
            "name": nombre, "uniq_id": f"solar_arriba_{grupo}_{dato}", "unit_of_meas": unidad,
            "stat_t": f"solar_assistant/{grupo}/{dato}/state",
            "device": {"name": "Axpert", "identifiers": ["solar_arriba"]}}).encode())
    # y algo que no es SolarAssistant no cuenta
    z._descripcion("homeassistant/sensor/otro/pv/config",
                   json.dumps({"name": "PV", "uniq_id": "otro_pv", "stat_t": "otro/pv"}).encode())
    z._estado("solar_assistant/inverter_1/pv_power/state", b"1830")
    z._estado("solar_assistant/total/battery_state_of_charge/state", b"87")

    r = solar_assistant.encontrar(z.entidades)
    assert r["hay"] and r["aparato"] == "Axpert" and r["datos"] == 5
    p = r["propuesta"]
    assert set(p) == {"produccion", "consumo", "red", "bateria"}
    assert casa.estados[p["produccion"]]["state"] == "1830"
    assert casa.estados[p["bateria"]]["state"] == "87"
    assert solar_assistant.encontrar({})["hay"] is False


def test_frase_sin_cuando_con_tiempo_delante():
    """«pir recibidor on por 1 minuto, enciende luz recibidor»: el tiempo va con lo que se hace, no con el sensor."""
    from home.escritas import variantes

    v = variantes("pir recibidor on por 1 minuto, enciende luz recibidor")
    assert v[0] == "pir recibidor on, enciende luz recibidor 1 minuto"
    assert variantes("cuando se abra la puerta, enciende la luz") == []


def test_camaras_guardar_foto_y_clave_oculta(tmp_path):
    from home.camaras import Camaras, ErrorCamara

    casa = Casa(lambda *_: None)
    pedidas = []

    def sacar(url, usuario, clave):
        pedidas.append((url, usuario, clave))
        if "mala" in url:
            raise ErrorCamara("no contesta en esa dirección")
        return b"\xff\xd8foto\xff\xd9"

    k = Camaras(casa, tmp_path / "camaras.json", sacar)
    cid = k.guardar({"nombre": "Fuera", "url": "rtsp://192.168.1.77:554/x", "usuario": "admin", "clave": "secreta"})
    assert cid == "camera.fuera" and casa.estados[cid]["state"] == "idle"
    assert k.foto_de(cid).startswith(b"\xff\xd8")
    assert "secreta" not in str(k.publica()) and k.publica()[0]["tiene_clave"]
    k.guardar({"id": cid, "nombre": "Fuera", "url": "__igual__", "usuario": "admin", "clave": ""})   # cambiar sin reescribir la clave
    assert k.lista[0]["clave"] == "secreta" and k.lista[0]["url"].startswith("rtsp://")
    k2 = k.guardar({"nombre": "Patio", "url": "http://mala/snap.jpg"})
    assert casa.estados[k2]["state"] == "unavailable"
    n = Camaras(Casa(lambda *_: None), tmp_path / "otra.json", sacar).importar(
        [{"platform": "ffmpeg", "name": "fuera", "input": "-rtsp_transport tcp -i rtsp://1.2.3.4:554/a?b=1"}])
    assert n == 1
    assert k.borrar(k2) and len(k.lista) == 1


AUTO_EDITOR_PLANTILLA = """alias: Pir taller encendida · encender aire estudio
mode: single
trigger:
  - platform: template
    value_template: >-
      {{
        is_state('binary_sensor.pir_taller_occupancy', 'on')
        and is_state('binary_sensor.puerta_contact', 'on')
      }}
  - platform: state
    entity_id: binary_sensor.puerta_contact
    to: "on"
    for: "00:00:01"
condition:
  - condition: template
    value_template: >-
      {{
        is_state('binary_sensor.pir_taller_occupancy', 'on')
        and is_state('binary_sensor.puerta_contact', 'on')
      }}
  - condition: state
    entity_id: binary_sensor.puerta_contact
    state: "on"
    for: "00:00:01"
action:
  - service: climate.turn_on
    target:
      entity_id: climate.aire_estudio
"""


def test_auto_de_editor_con_plantilla_se_guarda_y_salta(tmp_path, monkeypatch):
    """La auto que escribe un editor de autos al juntar dos cosas («pir on, puerta abierta 10s, enciende…») lleva
    plantillas is_state(...) and is_state(...): IALABHOME la entiende tal cual y salta cuando toca."""
    import time as _t
    from home import config as C
    from home.autos import Autos
    monkeypatch.setattr(C, "DATOS", tmp_path)
    casa = Casa(lambda *_: None)
    for e in ("binary_sensor.pir_taller_occupancy", "binary_sensor.puerta_contact", "climate.aire_estudio"):
        casa.desde_directo(e, {"state": "off", "attributes": {}}, "zigbee")
    a = Autos(casa, calma=0)
    a.importar()
    rid = a.guardar_texto(None, AUTO_EDITOR_PLANTILLA, activa=True)
    saltos = []
    monkeypatch.setattr(a, "_lanzar", lambda r, motivo: saltos.append(motivo) if a.cumple({"condition": "and", "conditions": a.reglas[r]["traducida"]["si"]}) else None)
    def poner(e, v):
        previo = dict(casa.estados[e]); casa.desde_directo(e, {"state": v, "attributes": {}}, "zigbee")
        a.al_cambio(e, previo, casa.estados[e]) if hasattr(a, "al_cambio") else None
    casa.desde_directo("binary_sensor.pir_taller_occupancy", {"state": "on", "attributes": {}}, "zigbee")
    for n, t in enumerate(a.reglas[rid]["traducida"]["cuando"]):
        a._mirar(rid, n, t, "binary_sensor.puerta_contact", {"state": "off"}, {"state": "on", "attributes": {}})
    casa.desde_directo("binary_sensor.puerta_contact", {"state": "on", "attributes": {}}, "zigbee")
    assert saltos == []                       # en el momento aún no lleva 1 s abierta
    _t.sleep(1.4)
    assert len(saltos) == 1                   # al segundo, con el pir aún en on: salta



def test_supervisor_bucles_meses_y_aparato_que_no_responde():
    """Lo que faltaba: bucles (en el texto y en marcha), autos que llevan meses sin saltar y aparatos que no hacen caso."""
    import time as _t
    from home.diagnostico import revisar, bucles
    from home.motor import Casa
    casa = Casa(lambda t: None)
    for e in ("light.a", "light.b", "switch.x"):
        casa.desde_directo(e, {"state": "off", "attributes": {"friendly_name": e}}, "zigbee")
    au = type("A", (), {})()
    # A: si se enciende a → enciende b; B: si se enciende b → enciende a → cadena sin fin
    ta = {"cuando": [{"trigger": "state", "entity_id": ["light.a"], "to": "on"}], "si": [],
          "entonces": [{"servicio": "light.turn_on", "entity_id": ["light.b"], "datos": {}}]}
    tb = {"cuando": [{"trigger": "state", "entity_id": ["light.b"], "to": "on"}], "si": [],
          "entonces": [{"servicio": "light.turn_on", "entity_id": ["light.a"], "datos": {}}]}
    # C: con cualquier cambio de x, conmuta x → se dispara a sí misma
    tc = {"cuando": [{"trigger": "state", "entity_id": ["switch.x"]}], "si": [],
          "entonces": [{"servicio": "switch.toggle", "entity_id": ["switch.x"], "datos": {}}]}
    # D: normal (se apaga sola cuando se enciende): no es bucle
    td = {"cuando": [{"trigger": "state", "entity_id": ["light.a"], "to": "on"}], "si": [],
          "entonces": [{"servicio": "light.turn_off", "entity_id": ["light.a"], "datos": {}}]}
    au.reglas = {"automation.a": {"nombre": "A", "traducida": ta, "activa": True, "original": {}},
                 "automation.b": {"nombre": "B", "traducida": tb, "activa": True, "original": {}},
                 "automation.c": {"nombre": "C", "traducida": tc, "activa": True, "original": {}},
                 "automation.d": {"nombre": "D", "traducida": td, "activa": True, "original": {}}}
    ahora = _t.time()
    au.historial = {"automation.d": {"veces": 3, "ultima": ahora - 90 * 86400, "bucle_ts": ahora - 60, "bucle_veces": 22}}
    ciclos = {tuple(sorted(c)) for c, _ in bucles(au)}
    assert ("automation.a", "automation.b") in ciclos and ("automation.c",) in ciclos
    assert ("automation.d",) not in ciclos
    # el aparato no hace caso: se le manda encender y sigue apagado
    casa.zigbee = type("Z", (), {"tiene": lambda s, e: e == "light.b", "mandar": lambda s, e, a, v=None: [("t", "m")]})()
    casa.ESPERA_RESPUESTA = 0
    casa.accion("light.b", "turn_on")
    casa.comprobar_respuestas(ahora + 1)
    assert casa.sin_respuesta["light.b"][0]["quedo"] == "off"
    # y si responde, no cuenta
    casa.accion("light.b", "turn_on")
    casa.desde_directo("light.b", {"state": "on", "attributes": {}}, "zigbee")
    casa.comprobar_respuestas(ahora + 2)
    assert len(casa.sin_respuesta["light.b"]) == 1
    d = {x["id"]: x for x in revisar(au, casa)}
    textos = lambda rid: " | ".join(p["texto"] for p in d[rid]["problemas"])
    assert "cadena sin fin" in textos("automation.a") and "cadena sin fin" in textos("automation.b")
    assert "se dispara a sí misma" in textos("automation.c")
    assert "sin saltar desde la última vez" in textos("automation.d") and "posible bucle" in textos("automation.d")
    # «no respondió» se apunta, pero no se avisa: luces y persianas son de corriente (regla de la casa)
    assert "no respondió" not in textos("automation.a") and "_aparatos" not in d


def test_zigbee_apunta_cuando_habla_cada_aparato():
    """Para la ITV: lo que reenvía el servidor al conectar (retain) no cuenta como hablar; «last_seen» sí;
    «availability» dice si está desconectado; bridge/devices dice si es de pilas."""
    import time as _t
    from types import SimpleNamespace as M

    casa = Casa()
    z = _zigbee(casa)
    z._estado("zigbee2mqtt/bridge/devices", json.dumps([
        {"friendly_name": "pir taller", "ieee_address": "0x0c", "power_source": "Battery", "type": "EndDevice",
         "definition": {"model": "RTCGQ11LM"}},
        {"friendly_name": "estudio", "ieee_address": "0xbc", "power_source": "Mains (single phase)", "type": "Router"},
        {"friendly_name": "Coordinator", "ieee_address": "0x00", "type": "Coordinator"}]).encode())
    z._al_mensaje(None, None, M(topic="zigbee2mqtt/estudio", payload=json.dumps({"state_l1": "ON"}).encode(), retain=True))
    assert "zigbee2mqtt/estudio" not in z.hablo
    z._al_mensaje(None, None, M(topic="zigbee2mqtt/estudio", payload=json.dumps({"state_l1": "OFF"}).encode(), retain=False))
    assert _t.time() - z.hablo["zigbee2mqtt/estudio"] < 5
    hace = _t.time() - 7200
    z._al_mensaje(None, None, M(topic="zigbee2mqtt/pir taller", retain=True,
                                payload=json.dumps({"occupancy": False, "last_seen": int(hace * 1000)}).encode()))
    z._al_mensaje(None, None, M(topic="zigbee2mqtt/pir taller/availability", payload=b'{"state":"offline"}', retain=True))
    ap = {a["nombre"]: a for a in z.aparatos_zigbee()}
    assert set(ap) == {"pir taller", "estudio"}
    assert ap["pir taller"]["pilas"] is True and abs(ap["pir taller"]["hablo"] - hace) < 2 and ap["pir taller"]["disponible"] == "offline"
    assert ap["estudio"]["pilas"] is False and "switch.estudio_l1" in ap["estudio"]["entidades"]


def test_itv_propone_y_arregla_la_auto():
    """La ITV enseña el arreglo de una auto que manda a un aparato borrado y, con el OK, lo hace."""
    from home import itv
    from home.motor import Casa
    casa = Casa(lambda t: None)
    casa.desde_directo("light.cocina_nueva", {"state": "off", "attributes": {"friendly_name": "luz cocina"}}, "zigbee")
    casa.desde_directo("binary_sensor.pir", {"state": "off", "attributes": {}}, "zigbee")
    casa.nombres["light.cocina"] = "luz cocina"
    t = {"cuando": [{"trigger": "state", "entity_id": ["binary_sensor.pir"], "to": "on"}], "si": [],
         "entonces": [{"servicio": "light.turn_on", "entity_id": ["light.cocina"], "datos": {}}]}
    hechos = []
    au = type("A", (), {})()
    au.reglas = {"automation.a": {"nombre": "A", "traducida": t, "activa": True, "original": {}}}
    au.historial = {}
    au.arreglar = lambda rid, cambiar, por: hechos.append((rid, cambiar, por))
    casa.autos = au
    r = itv.revisar(casa)
    p = next(x for x in r["puntos"] if x["clave"] == "auto:automation.a:error")
    assert "light.cocina_nueva" in p["arreglo"]
    hecho, panel = itv.arreglar(casa, p["clave"], {})
    assert hechos == [("automation.a", "light.cocina", "light.cocina_nueva")] and panel is None


def test_alexa_entiende_el_echo_sin_media_player():
    """«target: echo_estudio» (como lo escribía HASS) o «echo estudio» llegan al mismo Echo."""
    from home.alexa import Alexa
    from home.motor import Casa
    casa = Casa(lambda t: None)
    casa.desde_directo("media_player.echo_estudio", {"state": "idle", "attributes": {"friendly_name": "echo estudio"}}, "alexa")
    a = Alexa(casa, "amazon.es", "", "", None, "")
    a.ecos = {"media_player.echo_estudio": {"serialNumber": "S1"}}
    for x in ("media_player.echo_estudio", "echo_estudio", "echo estudio", "Echo Estudio"):
        assert a._echo(x) == "media_player.echo_estudio", x
    assert a._echo("echo_cocina") is None


def test_menus_pasan_aparato_por_numero_a_nombre(monkeypatch):
    """Al abrir con menús un script de HASS con «device_id», sale con sus aparatos de verdad."""
    import json as _json, threading, urllib.request
    from home import web as _web
    from home.autos import Traductor
    from home.motor import Casa
    casa = Casa(lambda t: None)
    au = type("A", (), {})(); au.tr = Traductor([{"entity_id": "cover.persiana_x", "device_id": "d1"}]); casa.autos = au
    srv = _web.servidor(casa, "127.0.0.1", 0)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    texto = "alias: x\nsequence:\n- action: cover.open_cover\n  target:\n    device_id: d1\n- action: cover.open_cover\n  target:\n    device_id: nose\n"
    r = urllib.request.urlopen(urllib.request.Request(f"http://127.0.0.1:{srv.server_address[1]}/api/autos/a_cfg",
        data=_json.dumps({"texto": texto}).encode(), headers={"Content-Type": "application/json"}))
    seq = _json.load(r)["cfg"]["sequence"]
    srv.shutdown()
    assert seq[0]["target"] == {"entity_id": ["cover.persiana_x"]} and seq[1]["target"] == {"device_id": "nose"}


def test_pir_de_pilas_colgado_se_quita_solo():
    """Zigbee2MQTT reiniciado con «hay movimiento» guardado: si el PIR de pilas no vuelve a hablar, se pone en «sin movimiento»."""
    import json as _json, time as _time
    from home.z2m import Zigbee
    vistos = {}
    z = Zigbee("x", 1883, "", None, {PIR["unique_id"]: "binary_sensor.pir_taller_occupancy"}, lambda e, s: vistos.__setitem__(e, s), lambda *_: None)
    z.MOVIMIENTO_MAX = 0.3
    z._descripcion("homeassistant/binary_sensor/0x0c/occupancy/config", _json.dumps(PIR).encode())
    z._estado("zigbee2mqtt/bridge/devices", _json.dumps([{"friendly_name": "pir taller", "ieee_address": "0x0c", "power_source": "Battery"}]).encode())
    z._estado("zigbee2mqtt/pir taller", _json.dumps({"occupancy": True, "battery": 90}).encode(), True)
    assert vistos["binary_sensor.pir_taller_occupancy"]["state"] == "on"
    _time.sleep(0.6)
    assert vistos["binary_sensor.pir_taller_occupancy"]["state"] == "off"


def test_pir_que_ve_a_alguien_no_se_quita_a_la_fuerza():
    """el pir cocina vio a alguien y se quedó en «hay movimiento» (la persona seguía allí). El vigilante
    lo quitó a los 5 min y la luz se apagó con gente. Lo que manda el PIR de verdad no se toca."""
    import json as _json, time as _time
    from home.z2m import Zigbee
    vistos = {}
    z = Zigbee("x", 1883, "", None, {PIR["unique_id"]: "binary_sensor.pir_taller_occupancy"}, lambda e, s: vistos.__setitem__(e, s), lambda *_: None)
    z.MOVIMIENTO_MAX = 0.3
    z._descripcion("homeassistant/binary_sensor/0x0c/occupancy/config", _json.dumps(PIR).encode())
    z._estado("zigbee2mqtt/bridge/devices", _json.dumps([{"friendly_name": "pir taller", "ieee_address": "0x0c", "power_source": "Battery"}]).encode())
    z._recien = _time.time() - 1000                  # conectado hace rato: el mensaje es del PIR, no de lo guardado
    z._estado("zigbee2mqtt/pir taller", _json.dumps({"occupancy": True, "battery": 90}).encode())
    _time.sleep(0.6)
    assert vistos["binary_sensor.pir_taller_occupancy"]["state"] == "on"
    # justo al arrancar Zigbee2MQTT sí: lo que repite puede ser viejo
    z._estado("zigbee2mqtt/bridge/state", b'{"state":"offline"}')
    z._estado("zigbee2mqtt/bridge/state", b'{"state":"online"}')
    z._estado("zigbee2mqtt/pir taller", _json.dumps({"occupancy": True, "battery": 90}).encode())
    _time.sleep(0.6)
    assert vistos["binary_sensor.pir_taller_occupancy"]["state"] == "off"


def test_copia_de_seguridad_y_volver_a_ella(tmp_path, monkeypatch):
    """La copia guarda datos y Zigbee (sin .log ni caché); volver a ella guarda antes cómo estaba."""
    from home import config, copias

    datos, raiz = tmp_path / "datos", tmp_path / "raiz"
    (raiz / "zigbee" / "data" / "log").mkdir(parents=True)
    (datos / "cache_imagenes").mkdir(parents=True)
    monkeypatch.setattr(config, "DATOS", datos)
    monkeypatch.setattr(config, "RAIZ", raiz)
    (datos / "autos_ialabhome.json").write_text("bueno", encoding="utf-8")
    (datos / "ialabhome.log").write_text("x", encoding="utf-8")
    (datos / "cache_imagenes" / "a.jpg").write_text("x", encoding="utf-8")
    (raiz / "zigbee" / "data" / "database.db").write_text("red buena", encoding="utf-8")
    (raiz / "zigbee" / "data" / "log" / "z.txt").write_text("x", encoding="utf-8")

    c = copias.hacer("a_mano")
    import tarfile
    with tarfile.open(copias.ruta(c["nombre"])) as t:
        nombres = set(t.getnames())
    assert nombres == {"datos/autos_ialabhome.json", "zigbee/database.db"}
    assert [x["motivo"] for x in copias.lista()] == ["Hecha a mano"]

    (datos / "autos_ialabhome.json").write_text("estropeado", encoding="utf-8")
    (raiz / "zigbee" / "data" / "database.db").write_text("red rota", encoding="utf-8")
    copias.pedir_restaurar(c["nombre"])
    assert copias.aplicar_pendiente().startswith("COPIAS · casa vuelta")
    assert (datos / "autos_ialabhome.json").read_text(encoding="utf-8") == "bueno"
    assert (raiz / "zigbee" / "data" / "database.db").read_text(encoding="utf-8") == "red buena"
    antes = [x for x in copias.lista() if x["motivo"] == "Antes de restaurar"]
    assert len(antes) == 1 and copias.aplicar_pendiente() == ""      # solo una vez

    import pytest
    with pytest.raises(ValueError):
        copias.ruta("../secretos.json")
    with pytest.raises(ValueError):
        copias.pedir_restaurar("copia_20260101_000000_diaria.tar.gz")


def test_aviso_al_momento_una_vez_y_cuando_vuelve():
    from home import itv

    def r(*claves):
        base = {"a": ("Aparatos", "aviso", "«pir recibidor» lleva sin comunicación más de 25 h", "Cambia las pilas."),
                "s": ("Comunicación", "mal", "«IAMMETER» no manda datos desde hace 3 h", ""),
                "p": ("Pilas", "aviso", "«x»: pila al 10 %", ""),
                "zigbee:puente": ("Comunicación", "mal", "Zigbee2MQTT está «offline»", "")}
        return {"puntos": [{"clave": c, "grupo": base[c][0], "nivel": base[c][1], "texto": base[c][2], "como": base[c][3]}
                           for c in claves]}

    avisados = {}
    m = itv.avisos_al_momento(r("a", "p", "zigbee:puente"), avisados, "Mi casa")
    assert m == ["⚠️ Mi casa: «pir recibidor» lleva sin comunicación más de 25 h\nQué hacer: Cambia las pilas."]
    assert itv.avisos_al_momento(r("a", "s"), avisados, "Mi casa") == ["⚠️ Mi casa: «IAMMETER» no manda datos desde hace 3 h"]
    assert itv.avisos_al_momento(r("a", "s"), avisados) == []                     # no repite
    assert itv.avisos_al_momento(r("s"), avisados, "Mi casa") == ["✅ Mi casa: ya está bien — «pir recibidor» lleva sin comunicación más de 25 h"]
    assert list(avisados) == ["s"]
    # los avisos viejos de «lleva 3 h sin decir nada» ya no existen: se olvidan sin un «ya está bien» falso
    avisados = {"zigbee:luz cocina": "«luz cocina» lleva 3 h sin decir nada"}
    assert itv.avisos_al_momento({"puntos": []}, avisados) == [] and avisados == {}



def test_telegram_reintenta_en_texto_plano_si_da_400():
    """«no respondió … turn_off …» no llegaba (HTTP 400: el «_» rompe el Markdown) y no se reintentaba."""
    import io, urllib.error
    from home import avisos
    t = avisos.Telegram("T", [677])
    mandados = []

    def falso(req, timeout=20):
        campos = req.data.decode()
        mandados.append(campos)
        if "parse_mode" in campos:
            raise urllib.error.HTTPError(req.full_url, 400, "Bad Request", {}, io.BytesIO(
                b'{"ok":false,"description":"Bad Request: can\'t parse entities"}'))
        return io.BytesIO(b'{"ok":true}')

    import unittest.mock as um
    with um.patch.object(avisos.urllib.request, "urlopen", falso):
        assert t.mandar({"message": "«luz recibidor» no respondió (turn_off)", "parse_mode": "markdown"}) == 1
    assert len(mandados) == 2 and "parse_mode" not in mandados[1]


def test_cambiar_aparato_ocupa_su_sitio(tmp_path, monkeypatch):
    """Un PIR averiado por otro: se emparejan sus entidades, se enseña dónde se usan y el nuevo ocupa su sitio."""
    import json as _json
    import yaml
    from home import cambiar, config, copias, dispositivos
    from home.motor import Casa
    monkeypatch.setattr(config, "DATOS", tmp_path / "datos")
    monkeypatch.setattr(config, "RAIZ", tmp_path)
    (tmp_path / "datos").mkdir()
    casa = Casa(lambda t: None)
    for eid, a in [("binary_sensor.pir_viejo_occupancy", {"device_class": "motion"}),
                   ("sensor.pir_viejo_battery", {"device_class": "battery", "unit_of_measurement": "%"}),
                   ("sensor.pir_viejo_illuminance", {"device_class": "illuminance", "unit_of_measurement": "lx"}),
                   ("sensor.pir_viejo_linkquality", {}),
                   ("binary_sensor.pir_nuevo_occupancy", {"device_class": "motion"}),
                   ("sensor.pir_nuevo_power_outage_count", {}),
                   ("sensor.pir_nuevo_linkquality", {}),
                   ("sensor.pir_nuevo_battery", {"device_class": "battery", "unit_of_measurement": "%"}),
                   ("light.recibidor", {})]:
        casa.desde_directo(eid, {"state": "off", "attributes": a}, "zigbee")
    casa.renombrar("binary_sensor.pir_viejo_occupancy", "pir recibidor")
    aps = {"v": {"id": "ap:v", "ids": ["binary_sensor.pir_viejo_occupancy", "sensor.pir_viejo_battery", "sensor.pir_viejo_illuminance", "sensor.pir_viejo_linkquality"]},
           "n": {"id": "ap:n", "ids": ["binary_sensor.pir_nuevo_occupancy", "sensor.pir_nuevo_power_outage_count", "sensor.pir_nuevo_battery", "sensor.pir_nuevo_linkquality"]}}
    monkeypatch.setattr(dispositivos, "aparato_de", lambda c, e: next((a for a in aps.values() if e in a["ids"]), None))

    auto = {"alias": "Luz recibidor", "triggers": [{"trigger": "state", "entity_id": "binary_sensor.pir_viejo_occupancy", "to": "on"}],
            "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.recibidor"}}]}
    guardadas = {}
    au = type("A", (), {})()
    au.reglas = {"automation.luz": {"nombre": "Luz recibidor", "original": auto}, "automation.otra": {"nombre": "Otra", "original": {"alias": "x"}}}
    au.scripts = {"script.pilas": {"nombre": "Pilas", "original": {"sequence": [{"action": "notify.x", "data": {"message": "{{ states('sensor.pir_viejo_battery') }}"}}]}}}
    au.guardar_texto = lambda rid, t: guardadas.__setitem__(rid, yaml.safe_load(t))
    au.guardar_script = lambda sid, t: guardadas.__setitem__(sid, yaml.safe_load(t))
    casa.autos = au
    (tmp_path / "datos" / "integraciones.json").write_text(_json.dumps({"apagon": {"activa": True, "sensor": "sensor.otro"},
        "salir": {"vigilar": "binary_sensor.pir_viejo_occupancy, light.recibidor"}}), encoding="utf-8")
    panel = {"views": [{"cards": [{"type": "entities", "entities": ["binary_sensor.pir_viejo_occupancy", {"entity": "sensor.pir_viejo_battery"}]}]}]}

    pares, sin = cambiar.emparejar(casa, "binary_sensor.pir_viejo_occupancy", "binary_sensor.pir_nuevo_occupancy")
    assert pares == [("binary_sensor.pir_viejo_occupancy", "binary_sensor.pir_nuevo_occupancy"),
                     ("sensor.pir_viejo_battery", "sensor.pir_nuevo_battery"),
                     ("sensor.pir_viejo_linkquality", "sensor.pir_nuevo_linkquality")]
    assert sin == ["sensor.pir_viejo_illuminance"]
    u = cambiar.usos(casa, panel, pares)["pares"]
    assert u[0]["panel"] == 1 and u[0]["autos"] == ["Luz recibidor"] and u[0]["ajustes"] == ["salir"]
    assert u[1]["scripts"] == ["Pilas"] and u[1]["autos"] == []

    hecho, p2 = cambiar.hacer(casa, panel, "binary_sensor.pir_viejo_occupancy", "binary_sensor.pir_nuevo_occupancy")
    assert p2 == {"views": [{"cards": [{"type": "entities", "entities": ["binary_sensor.pir_nuevo_occupancy", {"entity": "sensor.pir_nuevo_battery"}]}]}]}
    assert guardadas["automation.luz"]["triggers"][0]["entity_id"] == "binary_sensor.pir_nuevo_occupancy"
    assert "sensor.pir_nuevo_battery" in guardadas["script.pilas"]["sequence"][0]["data"]["message"]
    assert "automation.otra" not in guardadas
    integ = _json.loads((tmp_path / "datos" / "integraciones.json").read_text(encoding="utf-8"))
    assert integ["salir"]["vigilar"] == "binary_sensor.pir_nuevo_occupancy, light.recibidor" and integ["apagon"]["sensor"] == "sensor.otro"
    assert casa.vista("binary_sensor.pir_nuevo_occupancy")["nombre"] == "pir recibidor"
    assert casa.vista("binary_sensor.pir_viejo_occupancy")["nombre"] == "pir recibidor (viejo)"
    assert [c["motivo"] for c in copias.lista()] == ["Antes de cambiar un aparato"]
    # de distinto tipo también se deja: la casa manda (la pantalla avisa antes)
    assert cambiar.emparejar(casa, "binary_sensor.pir_viejo_occupancy", "light.recibidor")[0][0] == ("binary_sensor.pir_viejo_occupancy", "light.recibidor")
    import pytest
    with pytest.raises(ValueError):
        cambiar.emparejar(casa, "light.recibidor", "light.recibidor")


def test_zigbee2mqtt_vigila_la_conexion_con_sus_tiempos(tmp_path, monkeypatch):
    """«desaparecer de Zigbee» = sin comunicación X tiempo: 30 min los enchufados, 25 h los de pilas (Ajustes → ITV)."""
    import yaml
    from home import config, integraciones, locales
    monkeypatch.setattr(config, "RAIZ", tmp_path)
    monkeypatch.setattr(integraciones, "datos", lambda n, s=None: {"minutos_enchufados": 30, "horas_pilas": 25})
    d = locales.preparar_zigbee("u", "c")
    cfg = yaml.safe_load((d / "configuration.yaml").read_text(encoding="utf-8"))
    assert cfg["availability"] == {"enabled": True, "active": {"timeout": 30}, "passive": {"timeout": 1500}}


def test_ultima_orden_y_por_donde_va(tmp_path, monkeypatch):
    """en la ficha, por dónde llega IALABHOME al aparato (Zigbee / red de casa / nube) y su última orden."""
    from home import config
    from home.motor import Casa
    monkeypatch.setattr(config, "DATOS", tmp_path)

    class Prov:
        def __init__(self, via): self.via = via
        def tiene(self, eid): return eid == "switch.x"
        def mandar(self, eid, accion, valor=None): return self.via
        def conexion(self, eid): return {"camino": "Nube", "detalle": "Tuya por la nube"}

    casa = Casa(lambda t: None)
    casa.desde_directo("switch.x", {"state": "off", "attributes": {"friendly_name": "X"}}, "tuya")
    casa.proveedores.append(Prov("nube Tuya dp {}"))
    casa.accion("switch.x", "turn_on")
    o = casa.ultima_orden["switch.x"]
    assert o["camino"] == "Nube" and o["resultado"] == "esperando" and casa.conexion("switch.x")["camino"] == "Nube"
    casa.desde_directo("switch.x", {"state": "on"}, "tuya")
    casa.comprobar_respuestas()
    assert casa.ultima_orden["switch.x"]["resultado"] == "cumplida"
    casa.accion("switch.x", "turn_off")
    casa.comprobar_respuestas(ahora=10 ** 11)
    assert casa.ultima_orden["switch.x"]["resultado"].startswith("no respondió")


def test_solar_dice_de_donde_sale_cada_cifra(tmp_path, monkeypatch):
    from home import config
    from home.motor import Casa
    from home.solar import Solar
    monkeypatch.setattr(config, "DATOS", tmp_path)
    casa = Casa(lambda t: None)
    casa.desde_directo("sensor.pv", {"state": "500", "attributes": {"unit_of_measurement": "W", "friendly_name": "Placas"}}, "inversor")
    casa.desde_directo("sensor.red", {"state": "-200", "attributes": {"unit_of_measurement": "W"}}, "inversor")
    s = Solar(casa, {"produccion": "sensor.pv", "red": "sensor.red", "red_signo": "venta"}, None)
    o = s.origen()
    assert o["placas"]["sensor"] == "sensor.pv" and o["placas"]["crudo"] == "500" and o["placas"]["tipo"] == "medida"
    assert "al revés" in o["red"]["signo"] and o["kwh"]["tipo"] == "calculada"
    assert o["casa"]["tipo"] == "calculada" and "placas + red" in o["casa"]["como"]


def test_ultimo_visto_de_zigbee2mqtt(tmp_path, monkeypatch):
    """«sin comunicación desde hace 44 días»: la hora de verdad sale de la base de datos de Zigbee2MQTT."""
    import json as _json, time as _time
    from home import config, itv
    monkeypatch.setattr(config, "RAIZ", tmp_path)
    (tmp_path / "zigbee" / "data").mkdir(parents=True)
    hace = _time.time() - 44 * 86400
    (tmp_path / "zigbee" / "data" / "database.db").write_text(
        _json.dumps({"id": 1, "type": "Coordinator", "ieeeAddr": "0x00"}) + "\n" +
        _json.dumps({"id": 2, "ieeeAddr": "0xabc", "lastSeen": hace * 1000}) + "\nbasura\n", encoding="utf-8")
    v = itv._ultimo_visto_zigbee()
    assert round(v["0xabc"]) == round(hace) and "0x00" not in v and itv._hace(_time.time() - v["0xabc"]) == "44 días"


def test_caja_negra(tmp_path, monkeypatch):
    """Orden sin respuesta, aparato que se cae y vuelve, varios que caen a la vez y el apagón: cada uno en su ficha."""
    from home import config
    from home.caja_negra import CajaNegra
    monkeypatch.setattr(config, "DATOS", tmp_path)

    class C:
        autos = None

        def vista(self, eid):
            return {"nombre": eid.split(".", 1)[-1].replace("_", " ")}

    caja = CajaNegra(C())
    t = 1_000_000.0
    # una orden que no se cumple, otra vez, y luego sí
    caja.orden_fallida("light.luz_cocina", "turn_on", "Zigbee", "la auto «noche»", "off", t)
    caja.orden_fallida("light.luz_cocina", "turn_on", "Zigbee", "", "off", t + 60)
    i = [x for x in caja.lista() if x["tipo"] == "orden"][0]
    assert not i["fin"] and len(i["pasos"]) == 3 and "no hizo caso" in i["titulo"]
    caja.orden_cumplida("light.luz_cocina", "turn_on")
    assert [x for x in caja.lista() if x["tipo"] == "orden"][0]["fin"]

    # la primera revisión solo apunta lo que ya estaba mal (sin juntarlo como si cayera ahora)
    viejo = {"clave": "zb:z/nevera", "grupo": "Aparatos", "nivel": "mal", "texto": "«nevera» sin comunicación desde hace 44 días"}
    caja.itv({"puntos": [viejo]}, t)
    assert any(x["clave"] == "itv:zb:z/nevera" for x in caja.lista())

    # tres caen a la vez → un solo incidente «a la vez», con los tres dentro
    caidos = [{"clave": f"zb:z/{n}", "grupo": "Aparatos", "nivel": "mal", "texto": f"«{n}» sin comunicación desde hace 5 min",
               "desde_ts": t + 1000} for n in ("pir", "persiana", "luz")]
    caja.itv({"puntos": [viejo] + caidos}, t + 1300)
    g = [x for x in caja.lista() if x["tipo"] == "grupo"]
    assert len(g) == 1 and "3 aparatos" in g[0]["titulo"] and not any(x["clave"] == "itv:zb:z/pir" for x in caja.lista())
    # vuelven dos, luego el tercero: se cierra
    caja.itv({"puntos": [viejo, caidos[2]]}, t + 1600)
    assert not [x for x in caja.lista() if x["tipo"] == "grupo"][0]["fin"]
    caja.itv({"puntos": [viejo]}, t + 1900)
    g = [x for x in caja.lista() if x["tipo"] == "grupo"][0]
    assert g["fin"] and sum(p["texto"].startswith("Vuelve") for p in g["pasos"]) == 3
    # la nevera vuelve: se cierra la suya
    caja.itv({"puntos": []}, t + 2000)
    assert [x for x in caja.lista() if x["clave"] == "itv:zb:z/nevera"][0]["fin"]

    # se guarda: otra caja lee lo mismo
    assert len(CajaNegra(C()).lista()) == len(caja.lista())


def test_caja_negra_afecta():
    from home.caja_negra import afecta

    class Autos:
        reglas = {"a": {"nombre": "Luz al entrar", "original": {"accion": {"entity_id": "light.luz_cocina"}}}}
        scripts = {}

    class C:
        autos = Autos()

    assert afecta(C(), ["light.luz_cocina"], {"cards": [{"entity": "light.luz_cocina"}]}) == ["Auto «Luz al entrar»", "El panel"]
    assert afecta(C(), ["light.otra"], None) == []


def test_caja_negra_gravedad_retirado_y_fechas(tmp_path, monkeypatch):
    from home import config
    from home.caja_negra import CajaNegra, gravedad
    monkeypatch.setattr(config, "DATOS", tmp_path)

    class C:
        autos = None
        estados = {"binary_sensor.fuga_agua_bano_water_leak": {"attributes": {"device_class": "moisture"}},
                   "sensor.nevera_temperature": {"attributes": {"device_class": "temperature"}}}

        def vista(self, eid):
            return {"nombre": eid.split(".", 1)[-1].replace("_", " ")}

    c = C()
    assert gravedad(c, ["binary_sensor.fuga_agua_bano_water_leak"]) == "alta"
    assert gravedad(c, ["light.luz_cocina"]) == "media"
    assert gravedad(c, ["sensor.nevera_temperature"]) == "baja"
    caja = CajaNegra(c)
    t = 2_000_000.0
    fuga = {"clave": "zb:z/fuga", "grupo": "Aparatos", "nivel": "mal", "texto": "«fuga agua baño» sin comunicación",
            "eids": ["binary_sensor.fuga_agua_bano_water_leak"], "desde_ts": t - 207 * 86400}
    nev = {"clave": "zb:z/nevera", "grupo": "Aparatos", "nivel": "mal", "texto": "«nevera» sin comunicación",
           "eids": ["sensor.nevera_temperature"], "desde_ts": t - 44 * 86400}
    caja.itv({"puntos": [nev, fuga]}, t)
    l = caja.lista()
    assert l[0]["gravedad"] == "alta" and l[0]["perdido"] == t - 207 * 86400 and l[0]["inicio"] == t   # la grave, arriba
    # «No revisar» en la nevera: se cierra como retirada, no como recuperada
    (tmp_path / "itv_ignorar.json").write_text('["zb:z/nevera"]', encoding="utf-8")
    caja.itv({"puntos": [fuga]}, t + 300)
    n = [x for x in caja.lista() if x["clave"] == "itv:zb:z/nevera"][0]
    assert n["fin"] and n.get("retirado") and "Retirado" in n["pasos"][-1]["texto"]


def test_diagnostico_tras_arrancar(monkeypatch):
    from home.caja_negra import diagnostico

    class Z:
        conectado = True
        hablo = {"z/luz": 1000.0, "z/persiana": 10.0}
        confirmado = {}

        def aparatos_zigbee(self):
            return [{"tema": "z/luz", "nombre": "luz cocina", "ieee": "a", "disponible": "online", "entidades": ["light.luz_cocina"]},
                    {"tema": "z/persiana", "nombre": "persiana", "ieee": "b", "disponible": "online", "entidades": ["cover.persiana"]},
                    {"tema": "z/fuga", "nombre": "fuga agua baño", "ieee": "c", "disponible": "offline",
                     "entidades": ["binary_sensor.fuga_agua_bano_water_leak"]}]

    class Autos:
        reglas = {"r": {"nombre": "Aviso fuga de agua", "original": {"trigger": {"entity_id": "binary_sensor.fuga_agua_bano_water_leak"}}}}
        scripts = {}

    class C:
        zigbee = Z()
        autos = Autos()
        fuente = {"switch.enchufe_tuya": "tuya", "switch.resto_viejo": "guardado"}
        estados = {"switch.enchufe_tuya": {"state": "on"}, "binary_sensor.fuga_agua_bano_water_leak": {"attributes": {"device_class": "moisture"}}}

        def vista(self, eid):
            return {"nombre": eid.split(".", 1)[-1].replace("_", " ")}

    import home.itv as itv
    monkeypatch.setattr(itv, "_ultimo_visto_zigbee", lambda: {"c": 900.0})
    d = diagnostico(C(), 990.0, 1600.0)
    # 3 aparatos que se mandan (luz, persiana, enchufe Tuya): la persiana no ha dado señal desde que arrancó
    assert (d["bien"], d["total"], d["pct"]) == (2, 3, 67), d
    assert "fuga agua baño (alta)" in d["texto"] and "persiana (media)" in d["texto"]
    assert d["autos"] == ["Auto «Aviso fuga de agua»"] and d["grave"]
    assert "La casa ha recuperado el 67 % (2 de 3" in d["texto"]
    assert diagnostico(C(), 990.0, 1600.0, estricto=False)["pct"] == 100       # tras un apagón: basta con no estar caído


def test_borrar_aparato_zigbee():
    """Borrar quita el aparato de Zigbee2MQTT (con force) y sus entidades de IALABHOME."""
    casa = Casa()
    z = _zigbee(casa)
    z._estado("zigbee2mqtt/estudio", json.dumps({"state_l1": "ON"}).encode())
    enviados = []
    ids = z.borrar_aparato("estudio", publicar=lambda t, c: enviados.append((t, json.loads(c))))
    assert ids == ["switch.estudio_l1"]
    assert "switch.estudio_l1" not in z.entidades
    assert enviados == [("zigbee2mqtt/bridge/request/device/remove", {"id": "estudio", "force": True})]


def test_aspecto_solo_guarda_lo_que_vale():
    """Los colores de la web: solo «#rrggbb» de claves conocidas y números dentro de su rango; lo demás se tira."""
    from home import aspecto

    a = aspecto.limpiar({"tema": "  Bosque  ", "colores": {"bg": "#AABBCC", "acento": "rojo", "otra": "#000000", "on": 5},
                         "radio": 99, "tamano": "120", "cosa": 1})
    assert a == {"tema": "Bosque", "colores": {"bg": "#aabbcc"}, "radio": 28, "tamano": 120}
    assert aspecto.limpiar(None) == {"tema": "", "colores": {}}
    assert aspecto.limpiar({"colores": "x", "radio": "mucho"}) == {"tema": "", "colores": {}}


def test_aspecto_color_propio_por_pagina():
    """Cada página puede llevar su tema y sus colores; una página sin nada propio no se guarda."""
    from home import aspecto

    a = aspecto.limpiar({"tema": "Noche", "paginas": {"panel:home": {"tema": "Bosque", "colores": {"acento": "#112233", "x": "1"}},
                                                      "autos": {"tema": "", "colores": {}}, "mala/clave": {"tema": "Claro"}, 7: {"tema": "Claro"}}})
    assert a == {"tema": "Noche", "colores": {}, "paginas": {"panel:home": {"tema": "Bosque", "colores": {"acento": "#112233"}}}}


class _CasaFoto:
    def __init__(self, estados):
        self.estados = estados

    def todo(self):
        return self.estados


def test_autochequeo_tras_actualizar_dice_lo_que_falta(tmp_path, monkeypatch):
    """IALABHOME se revisa sola: con el programa igual no compara; cuando cambia (actualización) compara con la
    última foto buena y dice qué integración ha dejado de dar sus cosas. Un fichero suyo roto también lo dice."""
    from home import autochequeo, config

    monkeypatch.setattr(config, "DATOS", tmp_path)
    antes = {f"sensor.a{i}": {"fuente": "zigbee", "estado": "1"} for i in range(6)} | {"light.x": {"fuente": "tuya", "estado": "on"}}
    panel = {"views": [{"cards": [{}, {}]}]}
    monkeypatch.setattr(autochequeo, "huella", lambda: "aaaa")
    r = autochequeo.revisar(_CasaFoto(antes), panel, 3, ahora=1000.0)
    assert r["ok"] and r["puntos"] == [] and r["actualizada"] is None and r["huella"] == "aaaa"

    monkeypatch.setattr(autochequeo, "huella", lambda: "bbbb")           # llega una actualización y Zigbee ya no da nada
    despues = {"light.x": {"fuente": "tuya", "estado": "on"}}
    r = autochequeo.revisar(_CasaFoto(despues), panel, 2, ahora=2000.0)
    titulos = [p["titulo"] for p in r["puntos"]]
    assert r["actualizada"] == {"de": "aaaa", "cuando": 2000.0} and not r["ok"]
    assert any("zigbee" in t and "6" in t for t in titulos) and any("3 autos" in t for t in titulos)
    assert "programa actualizado" in autochequeo.texto(r) and "zigbee" in autochequeo.texto(r)

    r = autochequeo.revisar(_CasaFoto(antes), panel, 3, ahora=3000.0)   # vuelve todo: ya no falta nada
    assert r["ok"] and r["puntos"] == [] and r["actualizada"]

    (tmp_path / "panel.json").write_text("{roto", encoding="utf-8")
    r = autochequeo.revisar(_CasaFoto(antes), panel, 3, guardar=False, ahora=3100.0)
    assert not r["ok"] and any("panel.json" in p["titulo"] for p in r["puntos"])


def test_autochequeo_del_programa_instalado_esta_entero():
    """El programa y las páginas tal como están en el disco pasan su propio repaso (ninguna pieza rota ni fichero que falte)."""
    from home import autochequeo

    assert autochequeo._programa() == [] and autochequeo._web() == []
    assert len(autochequeo.huella()) == 12


def test_zigbee_emparejar_cuenta_el_aparato_que_entra():
    """«＋ Añadir aparato»: abrir la red, ver entrar el aparato paso a paso, ponerle nombre y cerrar."""
    import json as _json

    import pytest

    from home.z2m import Zigbee

    z = Zigbee("x", 1883, "", None, {}, lambda *_: None, lambda *_: None)
    mandado = []
    z.emparejar(240, publicar=lambda t, c: mandado.append((t, _json.loads(c))))
    assert mandado == [("zigbee2mqtt/bridge/request/permit_join", {"value": True, "time": 240})]
    assert z.emparejando_hasta > 0 and z.unidos == {}
    ev = lambda tipo, **d: z._estado("zigbee2mqtt/bridge/event", _json.dumps({"type": tipo, "data": {"ieee_address": "0xabc", "friendly_name": "0xabc", **d}}).encode())
    z._estado("zigbee2mqtt/bridge/event", _json.dumps({"type": "device_announce", "data": {"ieee_address": "0xviejo", "friendly_name": "Puerta"}}).encode())
    assert z.unidos == {}                                        # uno de siempre que despierta no es uno nuevo
    ev("device_joined")
    assert z.unidos["0xabc"]["paso"] == "llegando"
    ev("device_interview", status="started")
    assert z.unidos["0xabc"]["paso"] == "conociendo"
    ev("device_interview", status="successful", supported=True, definition={"vendor": "Marca", "model": "M1", "description": "Sensor de puerta"})
    u = z.unidos["0xabc"]
    assert (u["paso"], u["marca"], u["modelo"], u["que_es"], u["conocido"]) == ("listo", "Marca", "M1", "Sensor de puerta", True)
    z._estado("zigbee2mqtt/bridge/event", b'{"type":"device_joined","data":{"ieee_address":"0xzzz"}}', guardado=True)
    assert "0xzzz" not in z.unidos                               # lo repetido del servidor al conectar no cuenta
    z.aparatos_z["zigbee2mqtt/Salon"] = {"nombre": "Salon", "ieee": "0x111"}
    with pytest.raises(ValueError):
        z.renombrar("0xabc", "salon", publicar=lambda *_: None)   # ese nombre ya lo tiene otro
    with pytest.raises(ValueError):
        z.renombrar("0xabc", "  ", publicar=lambda *_: None)
    mandado.clear()
    assert z.renombrar("0xabc", "Puerta/calle", publicar=lambda t, c: mandado.append((t, _json.loads(c)))) == "Puerta calle"
    assert mandado == [("zigbee2mqtt/bridge/request/device/rename", {"from": "0xabc", "to": "Puerta calle", "homeassistant_rename": True})]
    mandado.clear()
    z.emparejar(0, publicar=lambda t, c: mandado.append(_json.loads(c)))
    assert mandado == [{"value": False, "time": 0}] and z.emparejando_hasta == 0 and "0xabc" in z.unidos


def test_anadir_busca_por_todo_y_un_buscador_roto_no_tumba_a_los_demas(tmp_path, monkeypatch):
    from home import anadir
    from home import config as C

    monkeypatch.setattr(C, "DATOS", tmp_path)
    dicho = []

    class Motor:
        conectado = True

        def pendientes(self):
            return [{"id": "f1", "dominio": "x", "nombre": "Altavoz", "motivo": "encontrado"},
                    {"id": "f2", "dominio": "y", "nombre": "Cuenta", "motivo": "volver a entrar"}]

    class Z:
        puente = "online"
        emparejando_hasta = 0.0
        unidos = {}

    casa = type("Casa", (), {"motor": Motor(), "zigbee": Z(), "red": None, "camaras": None, "log": lambda self, t: dicho.append(t)})()
    monkeypatch.setattr(anadir, "_por_la_red", lambda c: [{"tipo": "red", "id": "red:1.2.3.4", "ip": "1.2.3.4", "nombre": "Enchufe"}])
    monkeypatch.setattr(anadir, "_camaras", lambda c: (_ for _ in ()).throw(OSError("sin red")))
    r = anadir.buscar(casa)
    assert [x["nombre"] for x in r["encontrados"]] == ["Enchufe", "Altavoz"]      # lo que pide volver a entrar no es un aparato nuevo
    assert r["fallos"] == ["camaras"] and r["zigbee"] and r["motor"] and any("camaras" in t for t in dicho)
    assert anadir.zigbee_estado(casa)["puesto"] is False            # Zigbee sin activar en Ajustes: se dice, no se inventa


def test_anadir_enciende_sola_la_integracion_que_hace_falta(tmp_path, monkeypatch):
    from home import anadir, integraciones
    from home import config as C

    monkeypatch.setattr(C, "DATOS", tmp_path)
    assert not integraciones.activa("red")
    casa = type("Casa", (), {"red": None, "camaras": None, "log": lambda self, t: None})()
    assert anadir.encender(casa, "red") is False                    # sin forma de arrancarla, no promete nada
    casa.encendedores = {"red": lambda: setattr(casa, "red", "en marcha")}
    assert anadir.encender(casa, "red") is True and casa.red == "en marcha" and integraciones.activa("red")
    assert anadir.encender(casa, "zigbee") is False                 # lo que pide un aparato enchufado al PC no se enciende solo


def test_la_casa_ve_sola_un_aparato_nuevo_y_avisa_una_vez(tmp_path, monkeypatch):
    """Lo que ya estaba la primera vez no es novedad; lo que aparece después sí, una sola vez, y «no es mío» lo calla."""
    from home import anadir
    from home import config as C

    monkeypatch.setattr(C, "DATOS", tmp_path)
    casa = type("Casa", (), {"motor": None, "zigbee": None, "red": None, "camaras": None, "log": lambda self, t: None})()
    hay = [{"tipo": "camara", "id": "camara:1.1.1.1", "nombre": "Vieja"}]
    monkeypatch.setattr(anadir, "_por_la_red", lambda c: [])
    monkeypatch.setattr(anadir, "_camaras", lambda c: [dict(x) for x in hay])
    assert anadir.vigilar(casa, ahora=1000) == [] and casa.novedades == []
    hay.append({"tipo": "camara", "id": "camara:2.2.2.2", "nombre": "Recién comprada"})
    assert [x["nombre"] for x in anadir.vigilar(casa, ahora=2000)] == ["Recién comprada"]
    assert [x["nombre"] for x in casa.novedades] == ["Recién comprada"]
    assert anadir.vigilar(casa, ahora=3000) == [] and len(casa.novedades) == 1          # avisa una vez; sigue marcada
    r = anadir.buscar(casa)
    assert [(x["nombre"], x["nuevo"]) for x in r["encontrados"]] == [("Recién comprada", True), ("Vieja", False)]
    anadir.ignorar(casa, "camara:2.2.2.2")
    assert casa.novedades == [] and anadir.vigilar(casa, ahora=4000) == []
    r = anadir.buscar(casa)
    assert [x["nombre"] for x in r["encontrados"]] == ["Vieja"] and r["ocultos"] == 1
    assert len(anadir.buscar(casa, todos=True)["encontrados"]) == 2
    hay.append({"tipo": "camara", "id": "camara:3.3.3.3", "nombre": "Otra"})
    anadir.vigilar(casa, ahora=5000)
    assert anadir.vigilar(casa, ahora=5000 + 8 * 86400) == [] and casa.novedades == []   # a la semana deja de ser novedad


def test_panel_de_energia_con_lo_que_la_casa_mide(tmp_path, monkeypatch):
    """Lo que gasta ahora, cuánto sale de su sol, la curva y los aparatos: sin sensor no se inventa nada."""
    from home import config as C
    from home import energia

    monkeypatch.setattr(C, "DATOS", tmp_path)
    monkeypatch.setattr(C, "CONFIG", tmp_path / "config.json")
    assert energia.cubre({"casa_w": 1000, "red_w": 370}) == 63
    assert energia.cubre({"casa_w": 1000, "red_w": -200}) == 100            # vendiendo: todo sale de su sol
    assert energia.cubre({"casa_w": 1000, "red_w": 1500}) == 0
    assert energia.cubre({"casa_w": 1000, "red_w": None}) is None and energia.cubre({"casa_w": 0, "red_w": 0}) is None

    def e(estado, nombre, unidad="W", **mas):
        return {"estado": estado, "nombre": nombre, "attrs": {"unit_of_measurement": unidad, "device_class": "power"}, **mas}

    todo = {"sensor.casa": e("1000", "Consumo"), "sensor.red": e("370", "Red"), "sensor.contador": e("980", "Contador general"),
            "sensor.horno": e("0.6", "Horno", "kW"), "sensor.tele": e("80", "Tele"), "sensor.cargador": e("3", "Cargador"),
            "sensor.escondido": e("400", "Escondido", oculta=True), "sensor.temp": {"estado": "21", "nombre": "T", "attrs": {"unit_of_measurement": "°C"}},
            "switch.horno": e("on", "Horno enchufe")}
    solar = type("S", (), {"cfg": {"consumo": "sensor.casa", "red": "sensor.red"}, "curva": [(n * 60, 500 + n, None) for n in range(1000)],
                           "ahora": lambda self: {"casa_w": 1000.0, "red_w": 370.0, "placas_w": None}})()
    casa = type("Casa", (), {"solar": solar, "todo": lambda self: todo})()
    p = energia.panel(casa)
    assert p["cubre_pct"] == 63 and not p["elegidos"]
    assert [(a["nombre"], a["w"]) for a in p["aparatos"]] == [("Horno", 600.0), ("Tele", 80.0)]   # ni el contador general, ni lo que casi no gasta, ni lo oculto
    assert len(p["curva"]) == 240 and p["curva"][-1][0] == 999 * 60 and p["curva"][0][2] is None
    assert {m["id"] for m in p["medidores"]} == {"sensor.contador", "sensor.horno", "sensor.tele", "sensor.cargador"}
    assert energia.elegir(["sensor.cargador", "switch.horno", 7, "sensor.cargador"]) == ["sensor.cargador"]
    p = energia.panel(casa)
    assert p["elegidos"] and [(a["nombre"], a["w"]) for a in p["aparatos"]] == [("Cargador", 3.0)]
    assert energia.elegir([]) == [] and not energia.panel(casa)["elegidos"]
    vacia = energia.panel(type("Casa", (), {"todo": lambda self: {}})())
    assert vacia["ahora"] == {} and vacia["cubre_pct"] is None and vacia["curva"] == [] and vacia["aparatos"] == []


def test_la_grafica_de_un_sensor_aguanta_el_reinicio(tmp_path, monkeypatch):
    """La ficha de cualquier sensor enseña su gráfica aunque la casa acabe de arrancar: sale de lo apuntado en disco."""
    import time as _t

    from home import config as C
    from home.historial import Historial

    monkeypatch.setattr(C, "DATOS", tmp_path)
    h, ahora = Historial(), _t.time()
    for k, v in enumerate(("20.5", "21", "no disponible", "22.5")):
        h.cambio("sensor.salon_temp", {"state": "x"}, {"state": v}, ahora - 3000 + k * 600)
    h.cambio("sensor.salon_temp_2", {"state": "1"}, {"state": "99"}, ahora - 100)       # otro que se llama parecido
    h.cambio("sensor.salon_temp", {"state": "1"}, {"state": "5"}, ahora - 30 * 3600)    # de ayer
    otro = Historial()                                                                    # como tras reiniciar
    assert [v for _, v in otro.numeros("sensor.salon_temp", ahora - 3600)] == [20.5, 21.0, 22.5]
    assert [v for _, v in otro.numeros("sensor.salon_temp", ahora - 48 * 3600)] == [5.0, 20.5, 21.0, 22.5]
    assert otro.numeros("sensor.no_existe", 0) == []


def test_lista_de_medidores_sin_repetidos_y_primero_los_que_miden():
    from home import energia
    ms = [{"id": "sensor.a1", "nombre": "Inversor", "w": None}, {"id": "sensor.a2", "nombre": "Inversor", "w": 80.0},
          {"id": "sensor.b", "nombre": "Bomba", "w": None}, {"id": "sensor.c", "nombre": "Zeta", "w": 5.0}]
    assert [m["id"] for m in energia._para_elegir(ms, set())] == ["sensor.a2", "sensor.c"]
    assert [m["id"] for m in energia._para_elegir(ms, {"sensor.a1"})] == ["sensor.c", "sensor.a1"]


def test_la_grafica_resumida_no_pierde_el_pico():
    import time
    from types import SimpleNamespace

    from home.motor import Casa
    casa = SimpleNamespace(historia={}, estados={}, historial=SimpleNamespace(numeros=lambda eid, desde: []))
    casa.serie = lambda eid, horas: Casa.serie(casa, eid, horas)
    casa._serie = lambda eid, horas: Casa._serie(casa, eid, horas)
    ahora = time.time()
    pts = [(ahora - 5000 + i, 10.0) for i in range(4000)]
    pts[1234] = (pts[1234][0], 99.0)
    pts[2345] = (pts[2345][0], -7.0)
    casa.historia["sensor.picos"] = pts
    s = casa.serie("sensor.picos", 24)
    assert len(s) <= 902 and max(v for _, v in s) == 99.0 and min(v for _, v in s) == -7.0
    assert [t for t, _ in s] == sorted(t for t, _ in s) and s[-1] == pts[-1]


def test_la_misma_grafica_no_se_lee_dos_veces_seguidas():
    from types import SimpleNamespace

    from home.motor import Casa
    veces = []
    casa = SimpleNamespace(historia={}, estados={"sensor.x": {"state": "5"}},
                           historial=SimpleNamespace(numeros=lambda eid, desde: veces.append(eid) or []))
    casa._serie = lambda eid, horas: Casa._serie(casa, eid, horas)
    a, b = Casa.serie(casa, "sensor.x", 24), Casa.serie(casa, "sensor.x", 24)
    Casa.serie(casa, "sensor.x", 6)
    assert a is b and [v for _, v in a] == [5.0, 5.0] and veces == ["sensor.x", "sensor.x"]


def test_prevision_del_tiempo_por_horas_y_por_dias():
    from datetime import datetime, timezone

    from home.directos import prevision_metno
    base = datetime(2026, 12, 19, 6, 0, tzinfo=timezone.utc).timestamp()
    serie = []
    for h in range(60):
        t = datetime.fromtimestamp(base + h * 3600, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        serie.append({"time": t, "data": {"instant": {"details": {"air_temperature": 10 + (h % 24) / 2, "wind_speed": 2}},
                      "next_1_hours": {"summary": {"symbol_code": "rain" if h == 3 else "clearsky_day"},
                                       "details": {"precipitation_amount": 1.5 if h == 3 else 0}}}})
    p = prevision_metno(serie, ahora=base)
    assert len(p["horas"]) == 24 and p["horas"][3]["cielo"] == "rainy" and p["horas"][3]["lluvia"] == 1.5
    assert len(p["dias"]) >= 2 and p["dias"][0]["lluvia"] == 1.5 and p["dias"][0]["max"] >= p["dias"][0]["min"]
    assert all(set(d) == {"dia", "max", "min", "lluvia", "cielo"} for d in p["dias"])
    assert prevision_metno([{"time": "malo"}, {}], ahora=base) == {"horas": [], "dias": []}


def test_zigbee_que_no_contesta_se_le_repite_la_orden_una_vez():
    """el PIR de invitados saltó, se mandó encender y el interruptor no contestó. Se repite una vez sola."""
    import time as _t
    from home.motor import Casa
    casa = Casa(lambda t: None)
    mandadas = []
    casa.zigbee = type("Z", (), {"tiene": lambda s, e: e.startswith("switch.r"),
                                 "mandar": lambda s, e, a, v=None: (mandadas.append((e, a)), [("t", "m")])[1]})()
    for eid in ("switch.r1", "switch.r2", "switch.r3"):
        casa.desde_directo(eid, {"state": "off", "attributes": {}}, "zigbee")
    t = _t.time()
    casa.accion("switch.r1", "turn_on")
    casa.comprobar_respuestas(t + 3)
    assert mandadas == [("switch.r1", "turn_on")]                  # todavía es pronto
    casa.comprobar_respuestas(t + casa.ESPERA_REINTENTO + 1)
    assert mandadas == [("switch.r1", "turn_on")] * 2               # se la repite
    casa.comprobar_respuestas(t + casa.ESPERA_REINTENTO + 5)
    assert len(mandadas) == 2 and "switch.r1" not in casa.sin_respuesta  # solo una vez, y aún espera
    casa.desde_directo("switch.r1", {"state": "on", "attributes": {}}, "zigbee")
    casa.comprobar_respuestas(t + casa.ESPERA_REINTENTO + 6)
    assert "switch.r1" not in casa.sin_respuesta                    # a la segunda contestó: no es fallo
    # el que no contesta ni a la segunda queda apuntado como que no respondió
    casa.accion("switch.r2", "turn_on")
    casa.comprobar_respuestas(t + casa.ESPERA_REINTENTO + 1)
    casa.comprobar_respuestas(t + 200)
    assert mandadas.count(("switch.r2", "turn_on")) == 2 and casa.sin_respuesta["switch.r2"][0]["quedo"] == "off"
    # «conmuta» no se repite: dos veces lo dejaría como estaba
    casa.accion("switch.r3", "toggle")
    casa.comprobar_respuestas(t + casa.ESPERA_REINTENTO + 1)
    assert mandadas.count(("switch.r3", "toggle")) == 1


def test_wattseek_modo_segun_el_flujo():
    from home.wattseek import modo_de
    assert modo_de({"generationPower": 0, "batteryPower": -39, "gridPower": -1003}) == "Red"
    assert modo_de({"generationPower": 900, "batteryPower": 300, "gridPower": 0}) == "Solar"
    assert modo_de({"generationPower": 400, "batteryPower": -600, "gridPower": 0}) == "Solar + Batería"
    assert modo_de({"generationPower": 0, "batteryPower": -800, "gridPower": 10}) == "Batería"
    assert modo_de({"generationPower": 0, "batteryPower": 0, "gridPower": 0}) == "En espera"
    assert modo_de({}) is None


def test_wattseek_lee_en_que_valor_esta_cada_ajuste():
    """La baldosa del modo decía «sin dato»: el valor de cada ajuste sí está en la nube."""
    from home.wattseek import Nube, WattSeek, slug

    proto = {"cmdGroupList": [{"groupId": 7, "groupName": "Output set", "cmdList": [
        {"cmdId": 70, "cmdName": "Output priority", "interactiveMode": "SELECT",
         "cmdValueList": [{"cmdValueType": "OPTIONS", "text": "GPB", "value": "0"},
                          {"cmdValueType": "OPTIONS", "text": "PGB", "value": "1"},
                          {"cmdValueType": "OPTIONS", "text": "PBG", "value": "2"}]},
        {"cmdId": 71, "cmdName": "Mute", "interactiveMode": "SELECT",
         "cmdValueList": [{"cmdValueType": "OPTIONS", "text": "ON", "value": "1"},
                          {"cmdValueType": "OPTIONS", "text": "OFF", "value": "0"}]},
        {"cmdId": 72, "cmdName": "Float voltage", "interactiveMode": "INPUT", "scalingFactor": 10.0, "unit": "V"}]}]}
    valores = [{"groupId": "7", "attrList": [{"cmdId": "70", "cmdValue": "2"}, {"cmdId": "71", "cmdValue": "1"},
                                              {"cmdId": "72", "cmdValue": "272"}]}]

    def pedir(metodo, url, cuerpo, cab):
        if "device/page" in url:
            return {"code": "000200", "data": {"data": [{"deviceId": "D1", "deviceType": "INVERTER"}]}}
        if "cmd/protocol" in url:
            return {"code": "000200", "data": proto}
        if "cmd/value" in url:
            return {"code": "000200", "data": valores}
        return {"code": "000200", "data": {}}

    casa = Casa()
    ids = {f"D1_{slug('Output set_Output priority')}": "select.prioridad", f"D1_{slug('Output set_Mute')}": "switch.mudo",
           f"D1_{slug('Output set_Float voltage')}": "number.flotacion"}
    w = WattSeek(casa, Nube("eu", "u", "c", "t", pedir=pedir), ids)
    w.preparar()
    assert casa.estados["select.prioridad"]["state"] == "unknown"
    assert w.leer_ajustes() == 3
    assert casa.estados["select.prioridad"]["state"] == "PBG"
    assert casa.estados["switch.mudo"]["state"] == "on"
    assert casa.estados["number.flotacion"]["state"] == "27.2"
    valores[0]["attrList"][0]["cmdValue"] = "0"          # lo cambian desde la app del inversor
    w.leer_ajustes()
    assert casa.estados["select.prioridad"]["state"] == "GPB"


def test_personalizar_un_aparato_unidad_y_tipo(tmp_path, monkeypatch):
    """Como «personalizar» en HASS: la unidad y el tipo que él pone mandan sobre los del aparato, y se quitan dejándolos vacíos."""
    from home import config
    monkeypatch.setattr(config, "DATOS", tmp_path)
    casa = Casa()
    casa.desde_directo("sensor.caldera", {"state": "21.5", "attributes": {"unit_of_measurement": "C"}}, "prueba")
    casa.ajustar("sensor.caldera", unidad=" °C ", clase="temperature")
    v = casa.vista("sensor.caldera")
    assert v["attrs"]["unit_of_measurement"] == "°C" and v["attrs"]["device_class"] == "temperature"
    assert v["unidad_propia"] == "°C" and v["clase_propia"] == "temperature"
    assert casa.estados["sensor.caldera"]["attributes"]["unit_of_measurement"] == "C"     # el aparato no se toca
    casa.ajustar("sensor.caldera", icono="thermometer")                                   # cambiar otra cosa no borra lo puesto
    assert casa.vista("sensor.caldera")["attrs"]["unit_of_measurement"] == "°C"
    casa.ajustar("sensor.caldera", unidad="", clase="")
    v = casa.vista("sensor.caldera")
    assert v["attrs"]["unit_of_measurement"] == "C" and "device_class" not in v["attrs"] and v["unidad_propia"] == ""


def test_de_noche_nada_sale_del_sol():
    """De noche ponía «sale de tu sol 5 %»: sin placas y con la batería quieta o cargando es 0."""
    from home import energia
    assert energia.cubre({"placas_w": 0.0, "casa_w": 1210.0, "red_w": 1113.0, "bateria_w": 46.0}) == 0
    assert energia.cubre({"placas_w": 0.0, "casa_w": 1000.0, "red_w": 400.0, "bateria_w": -600.0}) == 60    # tira de batería
    assert energia.cubre({"placas_w": 800.0, "casa_w": 1000.0, "red_w": 300.0, "bateria_w": 0.0}) == 70     # de día, la resta
    assert energia.cubre({"placas_w": None, "casa_w": 1000.0, "red_w": 370.0}) == 63                        # sin dato de placas, como antes


def test_autos_de_solar_son_las_que_usan_algo_del_sol():
    from home import energia

    solar = type("S", (), {"cfg": {"produccion": "sensor.placas", "consumo": "sensor.casa", "kwp": "3"}})()
    inversor = type("I", (), {"para_solar": lambda self: {}, "ids": {"u1": "sensor.inv_pv"}, "ajustes": {"select.inv_prioridad": {}}})()
    reglas = {
        "automation.modo": {"original": {"triggers": [{"trigger": "numeric_state", "entity_id": ["sensor.radiacion"], "above": 350}],
                                         "actions": [{"action": "select.select_option", "target": {"entity_id": "select.inv_prioridad"}}]}},
        "automation.recibidor": {"original": {"triggers": [{"trigger": "state", "entity_id": "binary_sensor.pir"}],
                                            "actions": [{"action": "light.turn_on", "target": {"entity_id": "light.recibidor"}}]}},
        "automation.aire": {"original": {"triggers": [{"trigger": "numeric_state", "entity_id": "sensor.placas", "above": 900}],
                                         "actions": [{"action": "switch.turn_on", "target": {"entity_id": "switch.aire"}}]}}}
    autos = type("A", (), {"reglas": reglas, "lista": lambda self: [
        {"id": k, "nombre": k.split(".")[1], "activa": k != "automation.modo", "entiende": True, "faltas": [], "resumen": ""} for k in reglas]})()
    casa = type("Casa", (), {"solar": solar, "proveedores": [inversor, object()], "autos": autos,
                             "estados": {"sensor.radiacion": {"attributes": {"device_class": "irradiance"}}, "sensor.temp": {"attributes": {}}},
                             "vista": lambda self, e: {"nombre": e.split(".")[1]}})()
    assert energia.entidades_solares(casa) == {"sensor.placas", "sensor.casa", "sensor.inv_pv", "select.inv_prioridad", "sensor.radiacion"}
    d = energia.autos_de_solar(casa)
    assert [(a["nombre"], a["usa"]) for a in d] == [("aire", ["placas"]), ("modo", ["radiacion", "inv_prioridad"])]   # encendidas primero
    # hecha «por aparato»: la entidad solo sale en la traducida
    reglas["automation.aparato"] = {"original": {"triggers": [{"trigger": "device", "device_id": "abc"}], "actions": []},
                                    "traducida": {"cuando": [{"trigger": "numeric_state", "entity_id": ["sensor.radiacion"]}], "entonces": []}}
    assert "aparato" in [a["nombre"] for a in energia.autos_de_solar(casa)]


def test_zona_moneda_esperas_y_puertos_son_de_cada_casa(tmp_path, monkeypatch):
    from home import config as cfg
    monkeypatch.setattr(cfg, "DATOS", tmp_path)
    monkeypatch.setattr(cfg, "CONFIG", tmp_path / "config.json")
    # de fábrica
    assert cfg.moneda() == "€" and cfg.avanzado("espera_persiana") == 60.0 and cfg.avanzado("puertos_inversor") == [502, 8899]
    # cada casa pone lo suyo
    cfg.guardar({"ubicacion": {"zona": "America/Bogota"}, "moneda": "$",
                 "avanzado": {"espera_respuesta": 35, "puertos_camara": [8554], "espera_persiana": "mal", "puertos_inversor": [0]}})
    assert cfg.zona() == "America/Bogota" and cfg.moneda() == "$"
    assert cfg.avanzado("espera_respuesta") == 35.0 and cfg.avanzado("puertos_camara") == [8554]
    # un valor que no vale no rompe nada: se queda el de fábrica
    assert cfg.avanzado("espera_persiana") == 60.0 and cfg.avanzado("puertos_inversor") == [502, 8899]
    from home.motor import Casa
    casa = Casa()
    assert casa._espera("respuesta") == 35.0 and casa._espera("persiana") == 60.0
    from home.ha_api import ApiHA
    assert ApiHA(casa, "t").config()["time_zone"] == "America/Bogota"


def test_rellenar_posicion_de_persiana():
    # set_position_template de zigbee2mqtt usa {{ position }}, no {{ value }}
    assert rellenar('{ "position": {{ position }} }', 50) == '{ "position": 50 }'
    assert rellenar('{"state": "{{ value }}"}', "ON") == '{"state": "ON"}'
