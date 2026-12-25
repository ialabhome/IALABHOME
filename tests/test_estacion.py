"""Estación meteorológica: leer cada tipo y preparar los envíos a los servicios, sin red de verdad."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import urllib.parse

os.environ.setdefault("IALABHOME_DATOS", tempfile.mkdtemp())

import pytest

from home import estacion as E

ECOWITT_FORM = {"PASSKEY": "X", "stationtype": "GW1000B_V1.7.3", "dateutc": "2026-12-12 10:00:00", "tempinf": "73.4",
                "humidityin": "69", "baromrelin": "30.006", "baromabsin": "29.889", "tempf": "45.1", "humidity": "81",
                "winddir": "102", "windspeedmph": "3.1", "windgustmph": "4.9", "maxdailygust": "10.1", "solarradiation": "82.3",
                "uv": "0", "rainratein": "0.000", "eventrainin": "0.000", "dailyrainin": "0.040", "weeklyrainin": "0.1",
                "monthlyrainin": "0.5", "yearlyrainin": "32.83", "model": "GW1000_Pro"}


def test_lo_que_manda_una_estacion_ecowitt_pasa_a_metrico():
    v = E.de_imperial(ECOWITT_FORM)
    assert v["tempc"] == 7.3 and v["tempinc"] == 23.0 and v["humidity"] == 81
    assert v["baromrelhpa"] == 1016.1 and v["windspeedkmh"] == 5.0 and v["windgustkmh"] == 7.9
    assert v["dailyrainmm"] == 1.0 and v["yearlyrainmm"] == 833.9 and v["solarradiation"] == 82.3
    assert v["dewpointc"] == pytest.approx(4.2, abs=0.2)          # calculado: la Ecowitt no lo manda


def test_protocolo_wunderground_tambien():
    v = E.de_imperial({"ID": "x", "PASSWORD": "y", "tempf": "50", "humidity": "60", "baromin": "29.92", "dewptf": "36.6",
                       "rainin": "0.1", "dailyrainin": "0.2", "UV": "3", "indoortempf": "68"})
    assert v["tempc"] == 10.0 and v["baromrelhpa"] == 1013.2 and v["dewpointc"] == 2.6
    assert v["rainratemm"] == 2.5 and v["uv"] == 3 and v["tempinc"] == 20.0


def test_weatherlink_live():
    j = {"data": {"conditions": [
        {"data_structure_type": 1, "temp": 62.7, "hum": 1.1, "dew_point": -0.3, "wind_speed_last": 2, "wind_dir_last": 0,
         "wind_speed_hi_last_10_min": 6, "rain_size": 2, "rain_rate_last": 0, "rainfall_daily": 63, "rainfall_monthly": 63,
         "rainfall_year": 63, "solar_rad": 747, "uv_index": 5.5},
        {"data_structure_type": 4, "temp_in": 78.0, "hum_in": 41.1},
        {"data_structure_type": 3, "bar_sea_level": 30.008, "bar_absolute": 29.988}]}}
    v = E.de_weatherlink_live(j)
    assert v["tempc"] == 17.1 and v["dailyrainmm"] == 12.6 and v["windgustkmh"] == 9.7
    assert v["baromrelhpa"] == 1016.2 and v["tempinc"] == 25.6 and v["uv"] == 5.5
    with pytest.raises(ValueError):
        E.de_weatherlink_live({"data": {"conditions": []}})


def _loop() -> bytes:
    p = bytearray(97)
    p[0:3] = b"LOO"
    p[7:9] = (30006).to_bytes(2, "little")          # 30,006 inHg
    p[9:11] = (734).to_bytes(2, "little")           # 73,4 °F dentro
    p[11] = 45
    p[12:14] = (451).to_bytes(2, "little")          # 45,1 °F fuera
    p[14] = 3
    p[16:18] = (102).to_bytes(2, "little")
    p[33] = 81
    p[41:43] = (0).to_bytes(2, "little")
    p[43] = 255                                     # sin sensor UV
    p[44:46] = (32767).to_bytes(2, "little")        # sin sensor solar
    p[50:52] = (4).to_bytes(2, "little")            # 4 golpes de 0,01"
    p[54:56] = (3283).to_bytes(2, "little")
    p[95], p[96] = 0x0A, 0x0D
    crc = E.crc_davis(bytes(p))
    return bytes(p) + crc.to_bytes(2, "big")


def test_davis_loop_con_su_crc():
    pk = _loop()
    assert E.crc_davis(pk) == 0
    v = E.de_loop(pk)
    assert v["tempc"] == 7.3 and v["humidity"] == 81 and v["baromrelhpa"] == 1016.1 and v["dailyrainmm"] == 1.0
    assert "uv" not in v and "solarradiation" not in v
    assert E.de_loop(pk, 0.2)["dailyrainmm"] == 0.8
    roto = pk[:20] + bytes([pk[20] ^ 1]) + pk[21:]
    with pytest.raises(ValueError, match="CRC"):
        E.de_loop(roto)


def test_clientraw_de_weather_display():
    campos = "12345 18.0 18.0 239 13.2 98 1018.6 0.0 156.9 835.2 0.000 0.000 16.6 41 17.8 2".split()
    campos += ["0"] * (128 - len(campos))
    campos[71], campos[72], campos[79], campos[127] = "25.0", "12.9", "1.5", "410"
    v = E.de_clientraw(" ".join(campos))
    assert v["windspeedkmh"] == 33.3 and v["tempc"] == 13.2 and v["yearlyrainmm"] == 835.2
    assert v["dewpointc"] == 12.9 and v["uv"] == 1.5 and v["solarradiation"] == 410 and v["maxdailygustkmh"] == 46.3
    with pytest.raises(ValueError):
        E.de_clientraw("hola")


def _estacion(cfg=None):
    puestos, log = {}, []
    e = E.Estacion({"tipo": "recibir", **(cfg or {})}, lambda eid, est, f: puestos.__setitem__(eid, est), log.append,
                   lugar=(40.0, -3.5))
    return e, puestos, log


def test_tempest_cuenta_la_lluvia_del_dia_y_saca_la_presion_al_mar():
    e, puestos, _ = _estacion({"tipo": "tempest", "altitud": 100})
    obs = {"type": "obs_st", "obs": [[1700000000, 0.2, 1.5, 2.8, 102, 6, 1004.0, 7.3, 81, 10431, 0.1, 82, 0.4, 1, 12, 2, 2.6, 1]]}
    e.tempest(obs)
    e.tempest(obs)
    assert e.ultimo["dailyrainmm"] == 0.8 and e.ultimo["windspeedkmh"] == 5.4 and e.ultimo["lightning_num"] == 2
    assert e.ultimo["baromrelhpa"] == pytest.approx(1016.0, abs=0.5)
    assert puestos["sensor.estacion_tempc"]["state"] == "7.3"
    assert puestos["sensor.estacion_tempc"]["attributes"]["unit_of_measurement"] == "°C"
    e.tempest({"type": "rapid_wind", "ob": [1700000003, 3.0, 200]})
    assert e.ultimo["windspeedkmh"] == 10.8 and e.ultimo["winddir"] == 200


def test_direcciones_de_los_servicios():
    v = E.de_imperial(ECOWITT_FORM)
    c = {"wu_id": "IEJEMPLO1", "wu_clave": "k", "awekas_usuario": "usuario", "awekas_clave": "secreta",
         "meteotemplate_url": "https://ejemplo.test/template/api.php", "meteotemplate_clave": "p",
         "weathercloud_id": "w", "weathercloud_clave": "k2", "windy_clave": "AB C"}
    wu = urllib.parse.urlsplit(E.url_envio("wu", c, v))
    q = dict(urllib.parse.parse_qsl(wu.query))
    assert wu.netloc == "weatherstation.wunderground.com" and q["ID"] == "IEJEMPLO1" and q["action"] == "updateraw"
    assert q["tempf"] == "45.1" and q["baromin"] == "30.005" and q["dailyrainin"] == "0.039" and q["humidity"] == "81"
    aw = E.url_envio("awekas", c, v)
    partes = urllib.parse.unquote(aw.split("val=", 1)[1]).split(";")
    assert partes[0] == "usuario" and partes[1] == hashlib.md5(b"secreta").hexdigest() and "secreta" not in aw
    assert partes[4] == "7.3" and partes[6] == "1016.1" and partes[13] == "es"
    mt = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(E.url_envio("meteotemplate", c, v)).query))
    assert mt["T"] == "7.3" and mt["P"] == "1016.1" and mt["W"] == "5.0" and mt["PASS"] == "p"
    wc = dict(urllib.parse.parse_qsl(urllib.parse.urlsplit(E.url_envio("weathercloud", c, v)).query))
    assert wc["temp"] == "73" and wc["bar"] == "10161" and wc["wspd"] == "14"
    assert "/pws/update/AB%20C?" in E.url_envio("windy", c, v)


def test_cwop():
    v = {"tempc": -20.0, "humidity": 100, "baromrelhpa": 1016.1, "winddir": 102, "windspeedkmh": 5, "windgustkmh": 7.9,
         "dailyrainmm": 1.0, "rainratemm": 0, "solarradiation": 1082}
    linea = E.paquete_cwop("gw0000", v, (40.0, -3.5), ahora=1765533600)
    assert linea.startswith("GW0000>APRS,TCPIP*:@") and "4000.00N/00330.00W_102/003g005t-04r000P004h00b10161l082" in linea
    sin = E.paquete_cwop("GW0000", {"tempc": 7.3}, (0.5, 0.5))
    assert "_.../...g...t045r...P...h..b....." in sin


def test_envios_respetan_el_tiempo_y_no_mandan_datos_viejos(monkeypatch):
    mandados = []
    monkeypatch.setattr(E, "_get", lambda url, espera=15.0: mandados.append(url) or "success")
    e, _, log = _estacion({"wu_id": "I", "wu_clave": "k", "awekas_usuario": "", "awekas_clave": ""})
    assert e.puestos() == ["wu"]
    assert e.enviar_todo() == {}                     # sin datos todavía
    e.nuevos(E.de_imperial(ECOWITT_FORM))
    assert e.enviar_todo()["wu"]["ok"] and len(mandados) == 1
    assert e.enviar_todo() == {} and len(mandados) == 1          # hasta dentro de 5 minutos, nada
    monkeypatch.setattr(E, "_get", lambda url, espera=15.0: "ERROR: password incorrect")
    r = e.enviar_todo(forzar=True)["wu"]
    assert r["ok"] is False and "password" in r["texto"]
    assert any("no acepta" in x for x in log)
    e.ts -= 3600
    assert e.enviar_todo(forzar=True) == {}          # datos de hace una hora: no se mandan


def test_flujo_solar_ahora_con_el_signo_de_la_bateria():
    from home.solar import Solar

    class Casa:
        estados = {"sensor.pv": {"state": "2.4", "attributes": {"unit_of_measurement": "kW"}},
                   "sensor.bat": {"state": "-800", "attributes": {"unit_of_measurement": "W"}},
                   "sensor.soc": {"state": "76", "attributes": {}}, "sensor.red": {"state": "-300", "attributes": {}}}

    s = Solar.__new__(Solar)
    s.casa, s.cfg = Casa(), {"produccion": "sensor.pv", "bateria_potencia": "sensor.bat", "bateria": "sensor.soc",
                             "red": "sensor.red", "bateria_signo": "descarga"}
    a = s.ahora()
    assert a == {"placas_w": 2400.0, "casa_w": None, "red_w": -300.0, "bateria_w": 800.0, "bateria_pct": 76.0}
    s.cfg["bateria_signo"] = "carga"
    assert s.ahora()["bateria_w"] == -800.0
