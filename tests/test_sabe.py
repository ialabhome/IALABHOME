"""Lo que IALABHOME saca de la historia de la casa (home/sabe.py), sin aparatos de verdad."""
from __future__ import annotations

import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
from pathlib import Path

RAIZ = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(RAIZ))
os.environ.setdefault("IALABHOME_DATOS", tempfile.mkdtemp())

import pytest  # noqa: E402

from home import config as C  # noqa: E402
from home import sabe  # noqa: E402
from home.motor import Casa, causa  # noqa: E402


class Falsa:
    """Una integración de mentira: lleva los aparatos que se le digan y apunta lo que le mandan."""
    def __init__(self, casa, eids):
        self.casa, self.eids, self.hechas = casa, set(eids), []

    def tiene(self, eid):
        return eid in self.eids

    def mandar(self, eid, accion, valor=None):
        self.hechas.append((eid, accion))
        estado = {"turn_on": "on", "turn_off": "off", "open_cover": "open", "close_cover": "closed"}.get(accion)
        if estado:
            self.casa.desde_directo(eid, {"state": estado, "attributes": {}}, "falsa")
        return "falsa"


@pytest.fixture
def casa(tmp_path, monkeypatch):
    monkeypatch.setattr(C, "DATOS", tmp_path)
    c = Casa(lambda *_: None)
    c.desde_directo("switch.luz_recibidor", {"state": "off", "attributes": {"friendly_name": "Luz recibidor"}}, "falsa")
    c.desde_directo("binary_sensor.pir_recibidor", {"state": "off", "attributes": {"friendly_name": "PIR recibidor"}}, "falsa")
    c.desde_directo("switch.horno", {"state": "off", "attributes": {"friendly_name": "Horno"}}, "falsa")
    c.desde_directo("switch.luz_salon", {"state": "on", "attributes": {"friendly_name": "Luz salón"}}, "falsa")
    c.prov = Falsa(c, ["switch.luz_recibidor", "switch.horno", "switch.luz_salon"])
    c.proveedores.append(c.prov)
    return c


def _autos(casa):
    from home.autos import Autos

    casa.autos = Autos(casa, calma=0)
    casa.autos.importar()
    return casa.autos


def test_por_que_dice_la_auto_y_su_motivo_y_lo_hecho_a_mano(casa):
    a = _autos(casa)
    rid = a.guardar_texto(None, "alias: Recibidor con movimiento\ntriggers:\n  - trigger: state\n    entity_id: binary_sensor.pir_recibidor\n"
                                "    to: 'on'\nactions:\n  - action: switch.turn_on\n    target:\n      entity_id: switch.luz_recibidor\n")
    casa.desde_directo("binary_sensor.pir_recibidor", {"state": "on", "attributes": {}}, "falsa")
    for _ in range(100):           # la auto corre en su hilo: esperar a que quede apuntado
        r = sabe.porque(casa, "switch.luz_recibidor")
        if r["ok"]:
            break
        time.sleep(0.02)
    assert "la auto «Recibidor con movimiento»" in r["texto"] and "PIR recibidor → encendido" in r["texto"], r["texto"]
    # preguntado en castellano
    assert "Recibidor con movimiento" in sabe.pregunta(casa, "¿por qué se ha encendido la luz del recibidor?")
    # desde la pantalla
    with causa("la pantalla"):
        casa.accion("switch.horno", "turn_on")
    assert "Lo mandó la pantalla" in sabe.porque(casa, "switch.horno")["texto"]
    # a mano: cambia sin que IALABHOME mande nada
    casa.desde_directo("switch.luz_salon", {"state": "off", "attributes": {}}, "falsa")
    assert "a mano" in sabe.porque(casa, "switch.luz_salon")["texto"]
    assert a.reglas[rid]["activa"]


def test_simular_dice_cuando_habria_saltado_y_cuando_lo_para_el_si(casa):
    a = _autos(casa)
    h = casa.historial
    base = (datetime.now() - timedelta(days=2)).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    # tres movimientos: a las 3:00, a las 14:00 y a las 23:00 de anteayer
    for hora in (3, 14, 23):
        t = base + hora * 3600
        h.cambio("binary_sensor.pir_recibidor", {"state": "off"}, {"state": "on"}, t)
        h.cambio("binary_sensor.pir_recibidor", {"state": "on"}, {"state": "off"}, t + 60)
    trad = a.reglas[a.guardar_texto(None, "alias: Noche\ntriggers:\n  - trigger: state\n    entity_id: binary_sensor.pir_recibidor\n"
                                          "    to: 'on'\nconditions:\n  - condition: time\n    after: '20:00:00'\n    before: '07:00:00'\n"
                                          "actions:\n  - action: switch.turn_on\n    target:\n      entity_id: switch.luz_recibidor\n",
                                    activa=False)]["traducida"]
    r = sabe.simular(a, trad, dias=3)
    assert r["veces"] == 2 and r["bloqueadas"] == 1, r
    assert [datetime.fromtimestamp(s["t"]).hour for s in r["saltos"]] == [3, 14, 23]
    # «durante 5 min»: el PIR solo estuvo 1 min encendido → no habría saltado nunca
    trad2 = a.reglas[a.guardar_texto(None, "alias: Largo\ntriggers:\n  - trigger: state\n    entity_id: binary_sensor.pir_recibidor\n"
                                           "    to: 'on'\n    for: '00:05:00'\nactions:\n  - action: switch.turn_on\n    target:\n"
                                           "      entity_id: switch.luz_recibidor\n", activa=False)]["traducida"]
    assert sabe.simular(a, trad2, dias=3)["veces"] == 0
    # a una hora fija: una vez al día
    trad3 = a.reglas[a.guardar_texto(None, "alias: Hora\ntriggers:\n  - trigger: time\n    at: '08:00:00'\nactions:\n"
                                           "  - action: switch.turn_on\n    target:\n      entity_id: switch.luz_recibidor\n",
                                     activa=False)]["traducida"]
    veces = sabe.simular(a, trad3, dias=3)["veces"]
    assert veces in (3, 4)          # 3 días atrás + hoy si ya han pasado las 8


def test_costumbres_propone_lo_que_se_hace_a_mano_cada_dia_y_la_guarda_apagada(casa):
    a = _autos(casa)
    h = casa.historial
    hoy = datetime.now().replace(second=0, microsecond=0)
    for d in range(1, 7):        # seis noches apagando el salón entre las 23:05 y las 23:15
        t = (hoy - timedelta(days=d)).replace(hour=23, minute=5 + d % 3 * 5).timestamp()
        h.cambio("switch.luz_salon", {"state": "on"}, {"state": "off"}, t)
    # y algo que hace una auto (no es costumbre)
    for d in range(1, 7):
        t = (hoy - timedelta(days=d)).replace(hour=7, minute=0).timestamp()
        h.orden("switch.horno", "turn_on", None, "la auto «Horno»", t - 1)
        h.cambio("switch.horno", {"state": "off"}, {"state": "on"}, t)
    cs = sabe.costumbres(a)
    assert len(cs) == 1 and cs[0]["eid"] == "switch.luz_salon" and cs[0]["hora"] == "23:10" and cs[0]["dias"] == 6, cs
    rid = a.guardar_texto(None, cs[0]["yaml"], activa=False)
    assert not a.reglas[rid]["activa"] and a.reglas[rid]["traducida"]["cuando"][0]["trigger"] == "time"
    sabe.descartar_costumbre(cs[0]["clave"])
    assert sabe.costumbres(a) == []


def test_pilas_cuenta_los_dias_que_quedan_y_olvida_lo_de_antes_del_cambio(casa):
    h = casa.historial
    ahora = time.time()
    h._escribir({"t": ahora - 25 * 86400, "k": "bat", "e": "binary_sensor.pir_recibidor", "v": 5})   # pila vieja
    for d in range(20, -1, -1):          # pila nueva: de 50 % baja 1 % al día
        h._escribir({"t": ahora - d * 86400, "k": "bat", "e": "binary_sensor.pir_recibidor", "v": 30 + d})
    casa.desde_directo("binary_sensor.pir_recibidor", {"state": "off", "attributes": {"battery": 30}}, "falsa")
    p = next(x for x in sabe.pilas(casa) if x["eid"] == "binary_sensor.pir_recibidor")
    assert p["baja_dia"] == pytest.approx(1, abs=0.05) and p["quedan_dias"] == 20, p


def test_consumo_reconoce_el_horno_por_sus_saltos(casa):
    h = casa.historial
    casa.desde_directo("sensor.casa_w", {"state": 300, "attributes": {"unit_of_measurement": "W"}}, "falsa")
    h.finos["sensor.casa_w"] = 40
    ahora = time.time() - 6 * 86400
    w = 300
    for d in range(5):
        t0 = ahora + d * 86400 + 13 * 3600
        for k in range(0, 3600 * 3, 60):                  # base con ruido pequeño
            ruido = 300 + (k // 60) % 3 * 10
            on = 3600 <= k < 3600 + 2400               # el horno: 2 kW durante 40 min
            nuevo = ruido + (2000 if on else 0)
            h.cambio("sensor.casa_w", {"state": w}, {"state": nuevo, "attributes": {"unit_of_measurement": "W"}}, t0 + k)
            if k == 3600:
                h.cambio("switch.horno", {"state": "off"}, {"state": "on"}, t0 + k - 2)
            w = nuevo
    r = sabe.consumo(casa, "sensor.casa_w")
    assert r["listo"]
    horno = r["aparatos"][0]
    assert horno["nombre"] == "Horno" and 1900 <= horno["w"] <= 2100 and horno["veces"] == 5 and horno["minutos"] == 40, r
    sabe.nombrar_consumo(horno["clave"], "Horno grande")
    assert sabe.consumo(casa, "sensor.casa_w")["aparatos"][0]["nombre"] == "Horno grande"


def test_consumo_cuenta_lo_que_ya_miden_los_enchufes(casa):
    """Un enchufe con su sensor de potencia no hay que adivinarlo: sale medido y se resta del «resto»."""
    h = casa.historial
    W = {"unit_of_measurement": "W"}
    casa.desde_directo("sensor.casa_w", {"state": 500, "attributes": W}, "falsa")
    casa.desde_directo("sensor.nevera_power", {"state": 100, "attributes": {**W, "friendly_name": "Nevera"}}, "falsa")
    casa.desde_directo("sensor.otro_general_power", {"state": 480, "attributes": {**W, "friendly_name": "Pinza general"}}, "falsa")
    casa.desde_directo("sensor.nevera_temp", {"state": 4, "attributes": {"unit_of_measurement": "°C"}}, "falsa")
    for e in ("sensor.casa_w", "sensor.nevera_power", "sensor.otro_general_power", "sensor.nevera_temp"):
        h.finos[e] = 40
    t0 = time.time() - 2 * 86400
    for k in range(0, 86400, 600):                         # un día entero, cada 10 minutos
        v = k // 600 % 2
        h.cambio("sensor.casa_w", {"state": 0}, {"state": 500 + v, "attributes": W}, t0 + k)
        h.cambio("sensor.nevera_power", {"state": 0}, {"state": 100 + v, "attributes": W}, t0 + k)
        h.cambio("sensor.otro_general_power", {"state": 0}, {"state": 480 + v, "attributes": W}, t0 + k)
        h.cambio("sensor.nevera_temp", {"state": 0}, {"state": 4 + v, "attributes": {"unit_of_measurement": "°C"}}, t0 + k)
    r = sabe.consumo(casa, "sensor.casa_w")
    assert r["listo"], r
    m = {x["eid"]: x for x in r["medidos"]}
    assert set(m) == {"sensor.nevera_power", "sensor.otro_general_power"}, m          # ni el medidor de la casa ni la temperatura
    assert m["sensor.nevera_power"]["nombre"] == "Nevera" and 2.2 <= m["sensor.nevera_power"]["kwh"] <= 2.6 and not m["sensor.nevera_power"]["general"]
    assert m["sensor.otro_general_power"]["general"]                                    # mide casi toda la casa: no se resta
    assert abs(r["resto_kwh"] - (r["total_kwh"] - m["sensor.nevera_power"]["kwh"])) < 0.15, r


def test_presencia_repite_las_luces_de_hace_una_semana(casa):
    p = sabe.Presencia(casa)
    casa.proveedores.append(p)
    ahora = time.time()
    casa.historial.cambio("switch.luz_recibidor", {"state": "off"}, {"state": "on"}, ahora - 7 * 86400 - 20)
    casa.historial.cambio("switch.horno", {"state": "off"}, {"state": "on"}, ahora - 7 * 86400 - 20)   # no es luz
    assert p.que_haria(ahora) == [("switch.luz_recibidor", "on")]
    casa.accion(sabe.PRESENCIA, "turn_on")
    assert p.ajustes["activa"] and casa.estados[sabe.PRESENCIA]["state"] == "on"
    assert sabe.Presencia(casa).ajustes["activa"]       # se acuerda al reiniciar


def test_semaforo_solar_y_telegram_contesta(casa):
    from home.solar import Solar

    casa.desde_directo("sensor.red", {"state": -1.8, "attributes": {"unit_of_measurement": "kW"}}, "falsa")
    avisos = []
    s = Solar(casa, {"produccion": "sensor.pv", "red": "sensor.red", "avisar_sobra_w": 1500}, None, avisos.append)
    casa.solar = s
    sem = s.semaforo()
    assert sem["color"] == "verde" and sem["sobra_w"] == 1800
    t = time.time()
    s._vigilar_sobra(t)
    s._vigilar_sobra(t + 300)
    assert avisos == []                    # aún no lleva 10 minutos
    s._vigilar_sobra(t + 660)
    s._vigilar_sobra(t + 900)
    assert len(avisos) == 1 and "Sobran 1,8 kW" in avisos[0]          # una vez al día
    assert casa.estados["sensor.sol_que_sobra"]["state"] == 1800
    assert "Sobran" in sabe.responder(casa, "¿sobra sol?")
    assert "por qué" in sabe.responder(casa, "ayuda")
    casa.presencia = sabe.Presencia(casa)
    assert "simulo" in sabe.responder(casa, "presencia sí")


def test_semaforo_con_aires(casa):
    """Con aires puestos: cuántos más caben con el sol de ahora, y aviso si se compra a la red."""
    from home.solar import Solar

    def poner(pv, uso, red, bat, pct):
        for eid, v in (("sensor.pv", pv), ("sensor.uso", uso), ("sensor.red", red), ("sensor.bat", bat), ("sensor.soc", pct)):
            casa.desde_directo(eid, {"state": v, "attributes": {"unit_of_measurement": "%" if eid == "sensor.soc" else "W"}}, "falsa")
    cfg = {"produccion": "sensor.pv", "consumo": "sensor.uso", "red": "sensor.red", "bateria_potencia": "sensor.bat",
           "bateria": "sensor.soc", "bateria_signo": "carga", "aires": 3, "aire_w": 1000}
    avisos = []
    s = Solar(casa, cfg, None, avisos.append)          # sin ubicación: no hay techo de cielo despejado
    poner(3000, 800, 0, 2200, 60)                      # 2,2 kW van a la batería: caben dos aires
    sem = s.semaforo()
    assert sem["color"] == "verde" and sem["aires_mas"] == 2 and "2 aires más" in sem["texto"]
    poner(1500, 1300, 0, 200, 60)
    assert s.semaforo()["aires_mas"] == 0 and s.semaforo()["color"] == "amarillo"
    poner(500, 2500, 2000, 0, 40)                      # comprando 2 kW
    sem = s.semaforo()
    assert sem["color"] == "rojo" and "2000 W" in sem["texto"]
    t = time.time()
    s._vigilar_sobra(t)
    s._vigilar_sobra(t + 660)
    s._vigilar_sobra(t + 900)
    assert len(avisos) == 1 and "2000 W" in avisos[0]   # una vez, y no más en 2 horas
    # batería llena: el inversor frena las placas; manda lo que darían con cielo despejado
    s2 = Solar(casa, {**cfg, "kwp": 6}, (40.0, -3.5), lambda _t: None)
    s2.techo_ahora = lambda: 4000
    poner(900, 900, 0, 0, 100)
    sem = s2.semaforo()
    assert sem["aires_mas"] == 3 and "se pierde" in sem["texto"]
    s2.techo_ahora = lambda: 100
    assert "poco sol" in s2.semaforo()["texto"]


def test_techo_con_radiacion(casa):
    """Con sensor de radiación, lo que podrían dar las placas sale de la radiación medida."""
    from home.solar import Solar

    casa.desde_directo("sensor.rad", {"state": 500, "attributes": {"unit_of_measurement": "W/m²"}}, "falsa")
    s = Solar(casa, {"produccion": "sensor.pv", "radiacion": "sensor.rad", "kwp": 3.1}, (40.0, -3.5), lambda _t: None)
    assert round(s.techo_ahora()) == round(500 / 1000 * 3100 * 0.8)


def test_sol_como_su_solarlab(casa):
    """Su regla: radiación > 350 W/m² cinco minutos y placas > 350 W = sol bueno; riesgo por voltios."""
    from datetime import datetime as dt
    from unittest import mock

    from home.solar import Solar

    def poner(rad, pv, v):
        casa.desde_directo("sensor.rad", {"state": rad, "attributes": {"unit_of_measurement": "W/m²"}}, "falsa")
        casa.desde_directo("sensor.pv", {"state": pv, "attributes": {"unit_of_measurement": "W"}}, "falsa")
        casa.desde_directo("sensor.v", {"state": v, "attributes": {"unit_of_measurement": "V"}}, "falsa")
    s = Solar(casa, {"produccion": "sensor.pv", "radiacion": "sensor.rad", "bateria_voltios": "sensor.v"}, None, lambda _t: None)
    mediodia = dt(2026, 12, 12, 13, 0)
    with mock.patch("home.solar.datetime") as fdt, mock.patch("home.solar.time") as ft:
        fdt.now.return_value = mediodia
        ft.time.return_value = 1000.0
        poner(500, 900, 26.2)
        assert s.sol()["estado"] == "variable"          # aún no lleva cinco minutos
        ft.time.return_value = 1301.0
        x = s.sol()
        assert x["estado"] == "bueno" and x["riesgo"] == "bajo"
        poner(100, 200, 24.2)
        x = s.sol()
        assert x["estado"] == "malo" and x["riesgo"] == "alto"
        poner(300, 600, 24.8)
        assert s.sol()["riesgo"] == "medio" and s.sol()["estado"] == "variable"


def test_factor_placas_aprendido(casa):
    """Las placas inclinadas dan más que lo que dice el sensor horizontal: se aprende de lo visto."""
    from home.solar import Solar

    for eid, v, u in (("sensor.rad", 194.3, "W/m²"), ("sensor.pv", 874, "W")):
        casa.desde_directo(eid, {"state": v, "attributes": {"unit_of_measurement": u}}, "falsa")
    s = Solar(casa, {"produccion": "sensor.pv", "radiacion": "sensor.rad", "kwp": 3.1}, None, lambda _t: None)
    assert round(s.techo_ahora()) == round(194.3 * 3.1 * 0.8)     # sin aprender: el 0,8 de siempre
    t = time.time()
    s.muestra(t - 60)
    s.muestra(t)
    assert round(s.techo_ahora()) == 874                          # ya sabe que con esa luz dan 874 W


def test_solar_no_usa_valores_viejos(casa):
    """Tras reiniciar, un valor guardado de antes no es «ahora»: Solar espera al de verdad."""
    from home.solar import Solar

    casa.desde_directo("sensor.red", {"state": -1093, "attributes": {"unit_of_measurement": "W"}}, "falsa")
    casa.fuente["sensor.red"] = "guardado"
    s = Solar(casa, {"produccion": "sensor.pv", "red": "sensor.red"}, None, lambda _t: None)
    assert s.ahora()["red_w"] is None and s.semaforo()["color"] is None


def test_semaforo_solar_red_bateria(casa):
    """Comprando a la red con la batería llena y quieta: el inversor guarda la batería, no es un fallo."""
    from home.solar import Solar

    for eid, v, u in (("sensor.pv", 955, "W"), ("sensor.casa", 1139, "W"), ("sensor.red", -249, "W"),
                      ("sensor.soc", 100, "%"), ("sensor.batw", -47, "W"), ("sensor.rad", 165, "W/m²")):
        casa.desde_directo(eid, {"state": v, "attributes": {"unit_of_measurement": u}}, "falsa")
    cfg = {"produccion": "sensor.pv", "consumo": "sensor.casa", "red": "sensor.red", "red_signo": "venta",
           "bateria": "sensor.soc", "bateria_potencia": "sensor.batw", "bateria_signo": "descarga",
           "radiacion": "sensor.rad", "kwp": 3.1, "aires": 3, "aire_w": 800}
    s = Solar(casa, cfg, None, lambda _t: None).semaforo()
    assert s["color"] == "amarillo" and s.get("modo") == "solar_red_bateria"
    assert "249 W" in s["texto"] and "de red" in s["texto"]


def test_comprando_no_sobra(casa):
    """Si ya compra de la red, no puede decir que sobra sol aunque la radiación diga otra cosa."""
    from home.solar import Solar

    for eid, v, u in (("sensor.pv", 955, "W"), ("sensor.casa", 1139, "W"), ("sensor.red", -249, "W"),
                      ("sensor.rad", 400, "W/m²")):
        casa.desde_directo(eid, {"state": v, "attributes": {"unit_of_measurement": u}}, "falsa")
    cfg = {"produccion": "sensor.pv", "consumo": "sensor.casa", "red": "sensor.red", "red_signo": "venta",
           "radiacion": "sensor.rad", "kwp": 3.1, "aires": 3, "aire_w": 800}
    s = Solar(casa, cfg, None, lambda _t: None).semaforo()
    assert s["sobra_w"] < 0 and s["aires_mas"] == 0


def test_faltan_es_lo_que_pone_la_red(casa):
    """Comprando con la batería llena: «faltan» es lo que pone la red, sin restar lo que entra en la batería."""
    from home.solar import Solar

    for eid, v, u in (("sensor.pv", 832, "W"), ("sensor.casa", 1620, "W"), ("sensor.red", -520, "W"),
                      ("sensor.soc", 100, "%"), ("sensor.batw", -47, "W")):
        casa.desde_directo(eid, {"state": v, "attributes": {"unit_of_measurement": u}}, "falsa")
    cfg = {"produccion": "sensor.pv", "consumo": "sensor.casa", "red": "sensor.red", "red_signo": "venta",
           "bateria": "sensor.soc", "bateria_potencia": "sensor.batw", "bateria_signo": "descarga"}
    assert Solar(casa, cfg, None, lambda _t: None).semaforo()["sobra_w"] == -520


def test_wattseek_arranca(casa):
    """La WattSeek se puede crear y parar (tenía el arranque detrás de un return)."""
    from home.wattseek import Nube, WattSeek

    w = WattSeek(casa, Nube("eu", "u", "c", "", pedir=lambda *a: {"code": "000200", "data": {}}), {})
    assert w.ok is False and not w._parar.is_set()


def test_poca_red_ya_no_sobra(casa):
    """Cogiendo 43 W de la red con la batería llena: no puede decir que sobra sol."""
    from home.solar import Solar

    for eid, v, u in (("sensor.pv", 306, "W"), ("sensor.casa", 351, "W"), ("sensor.red", -43, "W"),
                      ("sensor.soc", 100, "%"), ("sensor.batw", -49, "W"), ("sensor.rad", 160, "W/m²")):
        casa.desde_directo(eid, {"state": v, "attributes": {"unit_of_measurement": u}}, "falsa")
    cfg = {"produccion": "sensor.pv", "consumo": "sensor.casa", "red": "sensor.red", "red_signo": "venta",
           "bateria": "sensor.soc", "bateria_potencia": "sensor.batw", "bateria_signo": "descarga",
           "radiacion": "sensor.rad", "kwp": 3.1, "aires": 3, "aire_w": 800}
    s = Solar(casa, cfg, None, lambda _t: None).semaforo()
    assert s["sobra_w"] < 0 and "43 W" in s["texto"]


def test_cogiendo_red_con_bateria_a_medias_dice_no(casa):
    """Red 102 W con la batería al 86 %: no puede decir «vas justo», ya está cogiendo de la red."""
    from home.solar import Solar

    for eid, v, u in (("sensor.pv", 139, "W"), ("sensor.casa", 269, "W"), ("sensor.red", -102, "W"),
                      ("sensor.soc", 86, "%"), ("sensor.batw", 30, "W"), ("sensor.rad", 35, "W/m²")):
        casa.desde_directo(eid, {"state": v, "attributes": {"unit_of_measurement": u}}, "falsa")
    cfg = {"produccion": "sensor.pv", "consumo": "sensor.casa", "red": "sensor.red", "red_signo": "venta",
           "bateria": "sensor.soc", "bateria_potencia": "sensor.batw", "bateria_signo": "descarga",
           "radiacion": "sensor.rad", "kwp": 3.1, "aires": 3, "aire_w": 800}
    s = Solar(casa, cfg, None, lambda _t: None).semaforo()
    assert "102 W" in s["texto"], s["texto"]


def test_puente_hue_para_alexa(casa, tmp_path):
    """Un Echo descubre el puente, ve los aparatos con su nombre y los enciende, apaga y gradúa."""
    import json as _j
    import socket as _s
    import urllib.request as _u
    from home.hue import PuenteHue

    casa.desde_directo("light.cocina", {"state": "off", "attributes": {"friendly_name": "Luz cocina", "brightness": 0}}, "falsa")
    casa.desde_directo("cover.salon", {"state": "open", "attributes": {"friendly_name": "Persiana salón", "current_position": 100}}, "falsa")
    ordenes = []
    casa.servicio = lambda d, s, datos: ordenes.append((d, s, datos)) or "ok"
    so = _s.socket(); so.bind(("127.0.0.1", 0)); puerto = so.getsockname()[1]; so.close()
    h = PuenteHue(casa, puerto=puerto, fichero=tmp_path / "hue.json", ip="127.0.0.1")
    h.elegir(["light.cocina", "cover.salon"])
    h.arrancar()
    base = f"http://127.0.0.1:{puerto}"
    assert b"Philips hue bridge" in _u.urlopen(base + "/description.xml", timeout=5).read()
    usuario = _j.loads(_u.urlopen(_u.Request(base + "/api", data=b'{"devicetype":"Echo"}', method="POST"), timeout=5).read())[0]["success"]["username"]
    luces = _j.loads(_u.urlopen(f"{base}/api/{usuario}/lights", timeout=5).read())
    nombres = {v["name"]: k for k, v in luces.items()}
    assert set(nombres) == {"Luz cocina", "Persiana salón"}
    assert luces[nombres["Persiana salón"]]["state"]["on"] is True

    def poner(n, cuerpo):
        r = _u.Request(f"{base}/api/{usuario}/lights/{n}/state", data=_j.dumps(cuerpo).encode(), method="PUT")
        return _j.loads(_u.urlopen(r, timeout=5).read())
    assert "success" in poner(nombres["Luz cocina"], {"on": True})[0]
    poner(nombres["Luz cocina"], {"on": True, "bri": 127})
    poner(nombres["Persiana salón"], {"bri": 76})
    poner(nombres["Persiana salón"], {"on": False})
    assert ("light", "turn_on", {"entity_id": "light.cocina"}) in ordenes
    assert ("light", "turn_on", {"entity_id": "light.cocina", "brightness": 127}) in ordenes
    assert ("cover", "set_cover_position", {"entity_id": "cover.salon", "position": 30}) in ordenes
    assert ("cover", "close_cover", {"entity_id": "cover.salon"}) in ordenes
    # los números se guardan: otro puente con el mismo fichero da los mismos
    h2 = PuenteHue(casa, puerto=puerto, fichero=tmp_path / "hue.json", ip="127.0.0.1")
    assert h2.numeros == h.numeros and h2.lista() == ["light.cocina", "cover.salon"]
    h._http.shutdown()


def test_skill_alexa_como_home_assistant(casa, tmp_path):
    """La skill de Alexa: permiso heredado, descubrir con ids de Home Assistant, encender, persiana y aire."""
    from home.alexa_skill import AlexaSkill

    casa.desde_directo("cover.persiana_taller", {"state": "open", "attributes": {"friendly_name": "persiana taller", "current_position": 100}}, "falsa")
    casa.desde_directo("climate.aire_estudio", {"state": "off", "attributes": {"friendly_name": "aire estudio", "hvac_modes": ["off", "cool", "heat"], "temperature": 24}}, "falsa")
    ordenes = []
    casa.servicio = lambda d, s, datos: ordenes.append((d, s, datos)) or "ok"
    sk = AlexaSkill(casa, tmp_path / "skill.json")
    sk.importar_refresco("refresco-del-hass", "https://layla.amazon.com/")
    # Amazon renueva con el permiso que tenía el HA
    codigo, r = sk.token({"grant_type": "refresh_token", "refresh_token": "refresco-del-hass", "client_id": "https://layla.amazon.com/"})
    assert codigo == 200 and r["token_type"] == "Bearer"
    acceso = r["access_token"]
    assert sk.token({"grant_type": "refresh_token", "refresh_token": "otro"})[0] == 400
    # sin permiso no hace nada
    malo = sk.atender({"directive": {"header": {"namespace": "Alexa.Discovery", "name": "Discover"}, "payload": {}}}, "x")
    assert malo["event"]["payload"]["type"] == "INVALID_AUTHORIZATION_CREDENTIAL"
    d = sk.atender({"directive": {"header": {"namespace": "Alexa.Discovery", "name": "Discover"}, "payload": {}}}, acceso)
    ids = {e["endpointId"]: e for e in d["event"]["payload"]["endpoints"]}
    assert "switch#luz_recibidor" in ids and "cover#persiana_taller" in ids and "climate#aire_estudio" in ids
    assert ids["switch#luz_recibidor"]["friendlyName"] == "Luz recibidor"

    def orden(ep, ns, nombre, carga=None):
        return sk.atender({"directive": {"header": {"namespace": ns, "name": nombre, "correlationToken": "c"},
                                         "endpoint": {"endpointId": ep, "scope": {"type": "BearerToken", "token": acceso}},
                                         "payload": carga or {}}}, "")
    r = orden("switch#luz_recibidor", "Alexa.PowerController", "TurnOn")
    assert r["event"]["header"]["name"] == "Response" and r["event"]["header"]["correlationToken"] == "c"
    orden("cover#persiana_taller", "Alexa.RangeController", "SetRangeValue", {"rangeValue": 30})
    orden("cover#persiana_taller", "Alexa.RangeController", "SetRangeValue", {"rangeValue": 0})
    orden("climate#aire_estudio", "Alexa.ThermostatController", "SetTargetTemperature", {"targetSetpoint": {"value": 22, "scale": "CELSIUS"}})
    orden("climate#aire_estudio", "Alexa.ThermostatController", "SetThermostatMode", {"thermostatMode": {"value": "COOL"}})
    assert ("switch", "turn_on", {"entity_id": "switch.luz_recibidor"}) in ordenes
    assert ("cover", "set_cover_position", {"entity_id": "cover.persiana_taller", "position": 30}) in ordenes
    assert ("cover", "close_cover", {"entity_id": "cover.persiana_taller"}) in ordenes
    assert ("climate", "set_temperature", {"entity_id": "climate.aire_estudio", "temperature": 22.0}) in ordenes
    assert ("climate", "set_hvac_mode", {"entity_id": "climate.aire_estudio", "hvac_mode": "cool"}) in ordenes
    est = orden("switch#luz_salon", "Alexa", "ReportState")
    assert est["event"]["header"]["name"] == "StateReport"
    assert any(p["name"] == "powerState" and p["value"] == "ON" for p in est["context"]["properties"])
    assert orden("switch#no_existe", "Alexa.PowerController", "TurnOn")["event"]["payload"]["type"] == "NO_SUCH_ENDPOINT"
    # vincular de nuevo desde cero: solo hacia Amazon
    import urllib.parse as up
    url = sk.dar_codigo("https://layla.amazon.com/", "https://layla.amazon.com/api/skill/link/M1", "est")
    code = up.parse_qs(up.urlparse(url).query)["code"][0]
    c2, r2 = sk.token({"grant_type": "authorization_code", "code": code, "client_id": "https://layla.amazon.com/"})
    assert c2 == 200 and r2["refresh_token"] and sk.acceso_valido(r2["access_token"])
    assert not sk.redireccion_valida("https://layla.amazon.com/", "https://malo.example.com/x")
    # se guarda resumido, nunca el permiso tal cual
    assert "refresco-del-hass" not in (tmp_path / "skill.json").read_text(encoding="utf-8")


def test_itv_de_la_casa(casa, tmp_path):
    """La ITV: Zigbee callado o desconectado, servicio sin datos, pila baja, auto rota, panel con aparato que no existe.
    Lo marcado como «no revisar» no vuelve a salir."""
    import time as _t

    from home import itv

    ahora = _t.time()
    casa.arranco = ahora - 3 * 86400

    class ZigbeeFalso:
        conectado, puente = True, "online"

        def aparatos_zigbee(self):
            return [
                {"tema": "z/puerta", "nombre": "puerta", "pilas": True, "modelo": "", "hablo": ahora - 40 * 3600, "disponible": None,
                 "entidades": ["binary_sensor.puerta_contact", "sensor.puerta_battery", "sensor.puerta_device_temperature"]},
                {"tema": "z/enchufe", "nombre": "enchufe tele", "pilas": False, "modelo": "", "hablo": ahora - 60, "disponible": "offline",
                 "entidades": ["switch.enchufe_tele", "sensor.enchufe_tele_linkquality"]},
                {"tema": "z/pir", "nombre": "pir cocina", "pilas": True, "modelo": "", "hablo": ahora - 30 * 3600, "disponible": "online",
                 "entidades": ["binary_sensor.pir_cocina_occupancy"]},
                {"tema": "z/persiana", "nombre": "persiana taller", "pilas": False, "modelo": "", "hablo": ahora - 9 * 3600,
                 "disponible": "online", "entidades": ["cover.persiana_taller"]},
                {"tema": "z/router", "nombre": "repetidor jardin", "pilas": False, "modelo": "", "hablo": None, "disponible": "offline",
                 "entidades": ["sensor.repetidor_jardin_linkquality"]},
                # el ti.router salía «sin comunicación»: es un repetidor (Router sin luz, enchufe ni persiana)
                {"tema": "z/ti", "nombre": "0x00124b0000000001", "pilas": False, "modelo": "ti.router", "tipo": "Router",
                 "hablo": None, "disponible": "offline", "entidades": ["select.0x00124b0000000001_transmit_power"]},
                {"tema": "z/termo", "nombre": "termometro salon", "pilas": True, "modelo": "", "hablo": ahora - 3 * 3600, "disponible": None,
                 "entidades": ["sensor.termometro_salon_temperature", "sensor.termometro_salon_battery"]},
            ]

    casa.zigbee = ZigbeeFalso()
    casa.desde_directo("sensor.termometro_salon_temperature", {"state": "21", "attributes": {"device_class": "temperature"}}, "zigbee")
    casa.desde_directo("switch.luz_recibidor", {"state": "on", "attributes": {"friendly_name": "luz recibidor"}}, "zigbee")
    casa.estados["switch.luz_recibidor"]["desde"] = ahora - 4 * 3600
    if "binary_sensor.pir_recibidor" in casa.estados:                       # nadie se ha movido en el recibidor en ese rato
        casa.estados["binary_sensor.pir_recibidor"]["desde"] = ahora - 5 * 3600
    casa.desde_directo("switch.luz_recibidor", {"state": "on", "attributes": {}}, "zigbee")    # otro mensaje igual: no reinicia
    casa.desde_directo("switch.luz_mesa", {"state": "on", "attributes": {"friendly_name": "luz mesa"}}, "zigbee")
    casa.desde_directo("sensor.inversor_pv", {"state": "500", "attributes": {"unit_of_measurement": "W", "state_class": "measurement",
                                                                           "friendly_name": "Placas"}}, "inversor")
    casa.estados["sensor.inversor_pv"]["ts"] = ahora - 5 * 3600
    casa.desde_directo("sensor.termo_bateria", {"state": "8", "attributes": {"battery": 8, "friendly_name": "Termo pila"}}, "falsa")
    a = _autos(casa)
    a.guardar_texto(None, "alias: Rota\ntriggers:\n  - trigger: state\n    entity_id: binary_sensor.pir_recibidor\n    to: 'on'\n"
                          "actions:\n  - action: switch.turn_on\n    target:\n      entity_id: switch.no_existe\n", activa=True)
    panel = {"views": [{"cards": [{"type": "entities", "entities": ["switch.luz_recibidor", "light.fantasma"]}]}]}

    r = itv.revisar(casa, panel, {}, ahora)
    textos = [p["texto"] for p in r["puntos"]]
    # persianas, luces, movimiento, contactos… solo si se quedan sin comunicación (Zigbee2MQTT
    # «offline»: 30 min sin contestar los enchufados, 25 h callados los de pilas); repetidores nunca;
    # temperatura si no manda datos; luz encendida más de X minutos
    assert any("«enchufe tele» sin comunicación más de 30 min" in t for t in textos), textos
    # el consejo, el que toca: enchufado → corriente (no «si es de pilas…»)
    assert "enchufado" in next(p["como"] for p in r["puntos"] if "enchufe tele" in p["texto"])
    assert any("«termometro salon» no manda la temperatura desde hace 3 h" in t for t in textos), textos
    assert any("«luz recibidor» lleva 4 h encendida" in t for t in textos), textos
    assert not any(x in t for t in textos for x in ("«puerta»", "pir cocina", "persiana taller", "repetidor jardin", "luz mesa", "0x00124b")), textos
    assert any("«inversor» no manda datos desde hace 5 h" in t for t in textos)
    assert any("pila al 8 %" in t for t in textos)
    assert any(t.startswith("Auto «Rota»") for t in textos)
    assert any("light.fantasma" in t for t in textos)
    assert all(p["como"] or p.get("arreglo") for p in r["puntos"] if p["nivel"] != "info")
    assert r["cuenta"]["mal"] >= 3
    aviso = itv.texto_aviso(r, "Casa")
    assert aviso.startswith("🔧 ITV de Casa:") and "🔴" in aviso

    clave = next(p["clave"] for p in r["puntos"] if "termometro" in p["texto"])
    itv.ignorar(clave)
    r2 = itv.revisar(casa, panel, {}, ahora)
    assert not any("termometro" in p["texto"] for p in r2["puntos"]) and r2["ignorados"] == 1
    # con los umbrales cambiados en Ajustes: termómetro (3 h) y luz (4 h) ya no cuentan
    itv.ignorar(clave, False)
    r3 = itv.revisar(casa, panel, {"horas_temperatura": 5, "minutos_luz": 300}, ahora)
    assert not any("termometro" in p["texto"] or "luz recibidor" in p["texto"] for p in r3["puntos"])
    # dato CONGELADO: el termómetro habla (hace 5 min) pero la temperatura no cambia desde hace 8 h
    ZigbeeFalso.aparatos_zigbee = lambda self: [{"tema": "z/termo", "nombre": "termometro salon", "pilas": True, "modelo": "",
        "hablo": ahora - 300, "disponible": None, "entidades": ["sensor.termometro_salon_temperature"]}]
    casa.estados["sensor.termometro_salon_temperature"]["desde"] = ahora - 8 * 3600
    r4 = itv.revisar(casa, panel, {}, ahora)
    c = [p for p in r4["puntos"] if p["clave"] == "congelada:sensor.termometro_salon_temperature"]
    assert c and "sigue conectado" in c[0]["texto"] and "no cambia desde hace 8 h" in c[0]["texto"], [p["texto"] for p in r4["puntos"]]
    # «Visto»: no sale más mientras siga igual; el aviso al momento no manda un «ya está bien» falso
    avisados = {}
    assert itv.avisos_al_momento(r4, avisados) and c[0]["clave"] in avisados
    itv.visto(c[0]["clave"])
    r5 = itv.revisar(casa, panel, {}, ahora)
    assert not any(p["clave"] == c[0]["clave"] for p in r5["puntos"]) and r5["apartados"][0]["apartado"] == "visto"
    assert itv.avisos_al_momento(r5, avisados) == []
    # se arregla (llega otra temperatura): lo visto se olvida y, si vuelve a pasar, sale otra vez
    casa.estados["sensor.termometro_salon_temperature"]["desde"] = ahora
    itv.revisar(casa, panel, {}, ahora)
    casa.estados["sensor.termometro_salon_temperature"]["desde"] = ahora - 8 * 3600
    assert any(p["clave"] == c[0]["clave"] for p in itv.revisar(casa, panel, {}, ahora)["puntos"])
    # «Recuérdamelo mañana»: no sale en 24 h; pasado el plazo, si sigue, vuelve a avisar
    itv.posponer(c[0]["clave"], 24)
    r6 = itv.revisar(casa, panel, {}, ahora)
    assert r6["apartados"][0]["apartado"] == "pospuesto" and itv.avisos_al_momento(r6, avisados) == []
    luego = ahora + 25 * 3600                    # el termómetro sigue hablando, con la temperatura igual
    ZigbeeFalso.aparatos_zigbee = lambda self: [{"tema": "z/termo", "nombre": "termometro salon", "pilas": True, "modelo": "",
        "hablo": luego - 300, "disponible": None, "entidades": ["sensor.termometro_salon_temperature"]}]
    r7 = itv.revisar(casa, panel, {}, luego)
    assert any("no cambia" in m for m in itv.avisos_al_momento(r7, avisados))
    casa.zigbee = None


def test_me_voy_de_casa(casa):
    """Lista lo abierto o encendido del panel, arregla lo que se puede y respeta lo que no se revisa."""
    from home import salir

    casa.desde_directo("binary_sensor.ventana", {"state": "on", "attributes": {"device_class": "window", "friendly_name": "Ventana cocina"}}, "falsa")
    casa.desde_directo("binary_sensor.fuga", {"state": "off", "attributes": {"device_class": "moisture", "friendly_name": "Fuga baño"}}, "falsa")
    casa.desde_directo("switch.sai", {"state": "on", "attributes": {"friendly_name": "SAI"}}, "falsa")
    casa.desde_directo("switch.sai_casa_switch_1", {"state": "on", "attributes": {"friendly_name": "Sai grande"}}, "falsa")
    casa.desde_directo("switch.enchufe_tele", {"state": "on", "attributes": {"friendly_name": "Enchufe tele"}}, "falsa")
    # la persiana salía dos veces, por su contacto («hay que hacerlo a mano») y por ella misma («Bajar»)
    casa.desde_directo("cover.persiana_taller", {"state": "open", "attributes": {"friendly_name": "persiana taller"}}, "falsa")
    casa.desde_directo("binary_sensor.persiana_taller_contacto", {"state": "on", "attributes": {
        "device_class": "door", "friendly_name": "persiana taller contacto"}}, "falsa")
    panel = {"views": [{"cards": [{"type": "entities", "entities": [
        "switch.luz_salon", "switch.luz_recibidor", "binary_sensor.ventana", "binary_sensor.fuga", "switch.sai", "light.no_existe",
        "switch.sai_casa_switch_1", "switch.enchufe_tele", "cover.persiana_taller", "binary_sensor.persiana_taller_contacto"]}]}]}
    r = salir.revisar(casa, panel)
    textos = {p["id"]: p for p in r["puntos"]}
    # el SAI ni sale (siempre encendido); la persiana, una vez y con «Bajar»
    assert set(textos) == {"switch.luz_salon", "binary_sensor.ventana", "switch.enchufe_tele", "cover.persiana_taller"}
    assert textos["cover.persiana_taller"]["boton"] == "Bajar"
    assert textos["binary_sensor.ventana"]["a_mano"] and textos["switch.luz_salon"]["boton"] == "Apagar"
    assert r["puntos"][0]["id"] == "binary_sensor.ventana"            # lo de hacer a mano, primero
    # «Arreglarlo todo» NUNCA apaga enchufes (apagó el SAI de la casa): solo luces, persianas, aires…
    assert not textos["switch.enchufe_tele"]["todo"]
    p2 = {"views": [{"cards": [{"type": "entities", "entities": ["switch.sai", "switch.enchufe_tele"]}]}]}
    assert salir.arreglar(casa, p2) == [] and casa.estados["switch.sai"]["state"] == "on"
    # un relé que se llama «luz …» es una luz: entra en «Arreglarlo todo»
    assert textos["switch.luz_salon"]["todo"] and salir._es_luz("Luz mesa") and not salir._es_luz("sai pequeño")
    salir.ignorar("switch.enchufe_tele")
    r = salir.revisar(casa, panel)
    assert "switch.enchufe_tele" not in {p["id"] for p in r["puntos"]} and r["ignorados"] == ["switch.enchufe_tele"]
    hecho = salir.arreglar(casa, panel, ["switch.luz_salon"])     # un enchufe, solo con SU botón
    assert hecho == [{"id": "switch.luz_salon", "ok": True}]
    assert ("switch.luz_salon", "turn_off") in casa.prov.hechas and casa.estados["switch.luz_salon"]["state"] == "off"


def test_modo_apagon(casa):
    """Tensión baja 30 s = apagón: avisa y apaga lo prescindible (si se pide); al volver la luz y pasados 5 min,
    vuelve a encender lo que apagó. «Sin datos» no es apagón. No calcula la batería (de ácido: % no fiable)."""
    from home.apagon import Apagon, horas_texto

    casa.desde_directo("sensor.inv_grid_voltage", {"state": "230", "attributes": {"unit_of_measurement": "V",
                                                                                  "friendly_name": "Inversor Grid voltage"}}, "falsa")
    avisos = []
    a = Apagon(casa, {"apagar": "sí", "prescindibles": "switch.luz_salon, switch.horno"}, avisar=avisos.append)
    assert a.sensor == "sensor.inv_grid_voltage"          # lo encuentra solo
    t = 1000.0
    a.paso(t)
    assert not a.hay_apagon and casa.estados["binary_sensor.apagon"]["state"] == "off"
    assert "sensor.autonomia_bateria" not in casa.estados
    casa.desde_directo("sensor.inv_grid_voltage", {"state": "unavailable", "attributes": {}}, "falsa")
    a.paso(t + 10); a.paso(t + 60)
    assert not a.hay_apagon                                # sin datos no es apagón
    casa.desde_directo("sensor.inv_grid_voltage", {"state": "0", "attributes": {}}, "falsa")
    a.paso(t + 100); a.paso(t + 120)
    assert not a.hay_apagon                                # aún no lleva 30 s
    a.paso(t + 131)
    assert a.hay_apagon and casa.estados["binary_sensor.apagon"]["state"] == "on"
    assert casa.estados["switch.luz_salon"]["state"] == "off"            # estaba encendida: apagada
    assert ("switch.horno", "turn_off") not in casa.prov.hechas          # estaba apagado: no se toca
    assert avisos[-1].startswith("⚡ Se ha ido la luz") and "Luz salón" in avisos[-1] and "aguanta" not in avisos[-1]
    casa.desde_directo("sensor.inv_grid_voltage", {"state": "231", "attributes": {}}, "falsa")
    a.paso(t + 300); a.paso(t + 331)
    assert a.hay_apagon                                    # la luz tiene que llevar 5 min de vuelta
    a.paso(t + 601)
    assert not a.hay_apagon and casa.estados["switch.luz_salon"]["state"] == "on"
    assert avisos[-1].startswith("🔌 Vuelve la luz") and "Luz salón" in avisos[-1]
    assert horas_texto(0.5) == "30 min" and horas_texto(50) == "2 días"


def test_el_sol_de_manana():
    """Previsión de mañana corregida con lo medido en la casa y con el rendimiento real de las placas."""
    from datetime import date, timedelta

    from home import sol_manana

    hoy = date(2026, 12, 12)
    tiempos, rad, nub = [], [], []
    for d in range(-5, 3):                        # 5 días pasados, hoy, mañana y pasado
        dia = (hoy + timedelta(days=d)).isoformat()
        for h in range(24):
            tiempos.append(f"{dia}T{h:02d}:00")
            sol = max(0, 500 - abs(h - 13) * 100)  # 0 de noche, pico de 500 W/m² a la 13 h
            rad.append(sol)
            nub.append(10)
    api = {"hourly": {"time": tiempos, "shortwave_radiation": rad, "cloud_cover": nub}}
    diario = sol_manana.por_dia(api)
    assert diario[hoy.isoformat()]["rad_wh_m2"] == 2500 and diario[hoy.isoformat()]["nubes"] == 10
    # la casa midió el 80 % de lo previsto los días pasados, y produjo 6 kWh cada día
    entero = {str(h): [0, 0, 0] for h in range(24)}
    dias_casa = {(hoy - timedelta(days=d)).isoformat(): {"rad_wh_m2": 2000, "prod_wh": 6000, "horas": entero} for d in range(1, 6)}
    # un día que empezó a contar a mediodía no entra en la media («han dado de media 1,4» con medio día)
    dias_casa[(hoy - timedelta(days=6)).isoformat()] = {"prod_wh": 1000, "horas": {str(h): [0, 0, 0] for h in range(12, 24)}}
    r = sol_manana.calcular(api, dias_casa, kwp=3.0, rend_sistema=0.8, rendimiento_real=0.9, hoy=hoy, hora=18)
    assert r["ok"] and r["dia"] == "2026-12-13" and r["correccion"] == 0.8 and r["dias_correccion"] == 5
    # 2,5 kWh/m² × 0,8 × 3 kWp × 0,8 × 0,9 = 4,32 kWh
    assert r["kwh"] == 4.3 and r["mejores"] == [12, 15] and r["media_7_kwh"] == 6.0
    assert r["texto"].startswith("Mañana las placas pueden dar hasta unos 4,3 kWh (día despejado). Lo mejor, de 12 a 15 h")
    # de madrugada (a las 5:46 decía «mañana» por el día siguiente): el día de sol que viene es HOY
    r3 = sol_manana.calcular(api, dias_casa, kwp=3.0, rend_sistema=0.8, rendimiento_real=0.9, hoy=hoy, hora=5, sol=(8.2, 17.5))
    # 14-12 a las 6:41 aún decía «Mañana…» hablando del mismo día: antes del amanecer es «Hoy las placas…»
    assert r3["dia"] == "2026-12-12" and not r3["es_hoy"] and r3["texto"].startswith("Hoy las placas pueden dar hasta unos 4,3")
    # 13-12 a las 10:30 decía «Mañana…»: de día habla de HOY y cuenta solo lo que queda (de 10 a 17 h)
    r4 = sol_manana.calcular(api, dias_casa, kwp=3.0, rend_sistema=0.8, rendimiento_real=0.9, hoy=hoy, hora=10.5, sol=(8.2, 17.5))
    assert r4["dia"] == "2026-12-12" and r4["es_hoy"] and r4["kwh"] == 4.1
    assert r4["texto"].startswith("Hoy quedan hasta unos 4,1 kWh de las placas")
    r5 = sol_manana.calcular(api, dias_casa, kwp=3.0, rend_sistema=0.8, rendimiento_real=0.9, hoy=hoy, hora=17.6, sol=(8.2, 17.5))
    assert not r5["es_hoy"] and r5["dia"] == "2026-12-13"      # ya ha anochecido: mañana
    # sin días medidos: la previsión tal cual, y lo dice
    r2 = sol_manana.calcular(api, {}, kwp=3.0, rend_sistema=0.8, rendimiento_real=None, hoy=hoy, hora=18)
    assert r2["correccion"] == 1.0 and r2["kwh"] == 6.0 and "previsión tal cual" in r2["texto"]
    # un solo día entero medido («Estos días han dado de media 1,9» con solo el 13): «Ayer dieron…»
    uno = {(hoy - timedelta(days=1)).isoformat(): {"prod_wh": 1900, "horas": entero}}
    r6 = sol_manana.calcular(api, uno, kwp=3.0, rend_sistema=0.8, rendimiento_real=None, hoy=hoy, hora=6.7, sol=(8.2, 17.5))
    assert "Ayer dieron 1,9 kWh." in r6["texto"] and "Estos días" not in r6["texto"]
    viejo = {(hoy - timedelta(days=3)).isoformat(): {"prod_wh": 1900, "horas": entero}}
    r7 = sol_manana.calcular(api, viejo, kwp=3.0, rend_sistema=0.8, rendimiento_real=None, hoy=hoy, hora=6.7, sol=(8.2, 17.5))
    assert "El día 9 dieron 1,9 kWh." in r7["texto"]


def test_costumbre_al_anochecer(casa, monkeypatch):
    """Encender el recibidor cada día unos minutos después de la puesta: se propone «al anochecer», con su frase."""
    from home.autos import hora_del_sol

    lugar = (40.0, -3.5)
    monkeypatch.setattr(sabe, "_lugar", lambda: lugar)
    a = _autos(casa)
    hoy = datetime.now().replace(second=0, microsecond=0)
    for d in range(1, 8):
        dia = hoy - timedelta(days=d * 6)              # repartido en 6 semanas: la puesta se mueve
        puesta = hora_del_sol(dia, "sunset", *lugar)
        t = (puesta + timedelta(minutes=5 + d % 3)).timestamp()
        casa.historial.cambio("switch.luz_recibidor", {"state": "off"}, {"state": "on"}, t)
    cs = sabe.costumbres(a, dias=45)
    c = next(x for x in cs if x["eid"] == "switch.luz_recibidor")
    assert c["sol"]["evento"] == "sunset" and c["hora"] == "al anochecer", c
    assert c["frase"].startswith("Durante los últimos 45 días has encendido «") and c["frase"].endswith("¿Quieres automatizarlo?")
    rid = a.guardar_texto(None, c["yaml"], activa=False)
    t0 = a.reglas[rid]["traducida"]["cuando"][0]
    assert not a.reglas[rid]["activa"] and t0["trigger"] == "sol" and t0["evento"] == "sunset"
    a.reglas[rid]["activa"] = True                    # con la auto encendida ya no se propone
    assert not any(x["eid"] == "switch.luz_recibidor" for x in sabe.costumbres(a, dias=45))
    a.reglas[rid]["activa"] = False
    sabe.descartar_costumbre(c["clave"])
    assert not any(x["eid"] == "switch.luz_recibidor" for x in sabe.costumbres(a, dias=45))


def test_aviso_de_costumbres_una_sola_vez(casa):
    a = _autos(casa)
    hoy = datetime.now().replace(second=0, microsecond=0)
    for d in range(1, 7):
        t = (hoy - timedelta(days=d)).replace(hour=23, minute=10).timestamp()
        casa.historial.cambio("switch.luz_salon", {"state": "on"}, {"state": "off"}, t)
    txt = sabe.aviso_costumbres(a)
    assert txt.startswith("🧠") and "has apagado «" in txt and "23:10" in txt
    assert sabe.aviso_costumbres(a) == ""          # ya avisada


def test_grabadora_de_rutinas(casa):
    """Grabar, tocar cosas y guardar: sale un script con cómo quedó cada aparato, en orden; lo que vuelve a como
    estaba no sale; el script se guarda sin ejecutarse."""
    import yaml as _yaml

    from home.grabadora import Grabadora

    a = _autos(casa)
    casa.desde_directo("climate.aire", {"state": "off", "attributes": {"temperature": 22, "friendly_name": "Aire"}}, "falsa")
    casa.desde_directo("cover.persiana", {"state": "open", "attributes": {"current_position": 100, "friendly_name": "Persiana"}}, "falsa")
    g = Grabadora(casa)
    with pytest.raises(ValueError):
        g.empezar(); g.yaml("x")
    g.empezar()
    casa.desde_directo("switch.luz_salon", {"state": "off", "attributes": {}}, "falsa")     # luego vuelve: no sale
    casa.desde_directo("cover.persiana", {"state": "open", "attributes": {"current_position": 40, "friendly_name": "Persiana"}}, "falsa")
    casa.desde_directo("climate.aire", {"state": "cool", "attributes": {"temperature": 24, "fan_mode": "high", "friendly_name": "Aire"}}, "falsa")
    casa.desde_directo("switch.luz_salon", {"state": "on", "attributes": {}}, "falsa")
    est = g.estado()
    assert est["grabando"] and [p["texto"] for p in est["pasos"]] == ["Persiana: al 40 %", "Aire: frío, 24 °"], est
    hechas = list(casa.prov.hechas)
    sid = g.guardar(a, "Tarde de verano")
    assert not g.grabando and casa.prov.hechas == hechas        # guardar no ejecuta nada
    cfg = _yaml.safe_load(a.texto_script(sid))
    assert cfg["alias"] == "Tarde de verano"
    assert [x["action"] for x in cfg["sequence"]] == ["cover.set_cover_position", "climate.set_hvac_mode",
                                                      "climate.set_temperature", "climate.set_fan_mode"]
    assert a.scripts[sid]["traducida"], a.scripts[sid]          # el motor lo entiende entero


def test_apagon_todos_aires_y_luces(casa):
    """«todos los aires y luces»: apaga aires y luces (también relés que se llaman «luz…»), nunca enchufes,
    y avisa por Telegram y por Alexa."""
    from home.apagon import Apagon

    casa.desde_directo("sensor.diferencial_voltage", {"state": "230", "attributes": {"unit_of_measurement": "V"}}, "falsa")
    casa.desde_directo("climate.aire_x", {"state": "cool", "attributes": {"friendly_name": "aire x"}}, "falsa")
    casa.desde_directo("light.lampara_x", {"state": "on", "attributes": {"friendly_name": "lámpara x"}}, "falsa")
    casa.desde_directo("switch.rele_x", {"state": "on", "attributes": {"friendly_name": "luz recibidor x"}}, "falsa")
    casa.desde_directo("switch.sai_x", {"state": "on", "attributes": {"friendly_name": "sai pequeño x"}}, "falsa")
    casa.prov.eids.update({"climate.aire_x", "light.lampara_x", "switch.rele_x", "switch.sai_x"})
    dichos, avisos = [], []
    casa.servicios_propios["notify.alexa_media"] = dichos.append
    a = Apagon(casa, {"sensor_red": "sensor.diferencial_voltage", "apagar": "todos los aires y luces",
                      "alexa": "media_player.en_todas_partes"}, avisar=avisos.append)
    a.paso(0)
    casa.desde_directo("sensor.diferencial_voltage", {"state": "0", "attributes": {}}, "falsa")
    a.paso(10); a.paso(41)
    assert a.hay_apagon
    hechas = [x for x in casa.prov.hechas if x[1] == "turn_off"]
    for eid in ("climate.aire_x", "light.lampara_x", "switch.rele_x"):
        assert (eid, "turn_off") in hechas
    assert ("switch.sai_x", "turn_off") not in hechas
    from home.apagon import candidatos
    ids = {c["id"] for c in candidatos(casa)}
    assert {"climate.aire_x", "light.lampara_x", "switch.rele_x"} <= ids and "switch.sai_x" not in ids
    b = Apagon(casa, {"apagar": "todos los aires y luces", "no_apagar": "light.lampara_x"})
    assert "light.lampara_x" not in b._aires_y_luces() and "climate.aire_x" in b._aires_y_luces()
    assert avisos and dichos and dichos[-1]["data"]["type"] == "announce" and dichos[-1]["target"] == ["media_player.en_todas_partes"]
    casa.servicios_propios.pop("notify.alexa_media", None)


def test_tuya_cuenta_con_gateway(casa, tmp_path):
    """Lo que trae la cuenta Tuya: el diferencial Zigbee va por su gateway y su fase da V, A y W."""
    import base64
    from home import tuya_cuenta, tuya_lan

    lista = [
        {"id": "gw1", "nombre": "Gateway", "clave": "k", "categoria": "wg2", "padre": "", "cid": "", "esquema": {}, "dps": {}},
        {"id": "dif1", "nombre": "Diferencial", "clave": "", "categoria": "dlq", "padre": "gw1", "cid": "a1b2",
         "esquema": {"1": {"code": "switch", "type": "bool", "mode": "rw"},
                     "6": {"code": "phase_a", "type": "raw", "mode": "ro"},
                     "9": {"code": "total_forward_energy", "type": "value", "mode": "ro", "scale": 2, "unit": "kWh"}},
         "dps": {}},
    ]
    aps = tuya_cuenta.aparatos(lista, {"gw1": {"ip": "192.168.1.50", "version": "3.4"}})
    dif = next(a for a in aps if a["id"] == "dif1")
    assert dif["padre"] == "gw1" and dif["cid"] == "a1b2" and dif["clave"] == "k"

    hechas = []

    class Con:
        def __init__(self, dev, ip, clave, version, al, log, buscar):
            self.dev, self.ip, self.hijos = dev, ip, {}
        def arrancar(self):
            hechas.append(("arranca", self.dev, dict(self.hijos)))
        def mandar(self, dps, cid=""):
            hechas.append(("manda", self.dev, dps, cid))

    t = tuya_lan.TuyaLan(casa, conectar=Con)
    t.cargar_aparatos(aps)
    t.arrancar()
    assert hechas == [("arranca", "gw1", {"a1b2": "dif1"})]      # solo el gateway, con su colgado
    v = base64.b64encode(bytes([0x09, 0x1A, 0x00, 0x03, 0xE8, 0x00, 0x00, 0xE6])).decode()   # 233,0 V 1 A 230 W
    t.al_dps("dif1", {"6": v, "1": True, "9": 1234})
    e = casa.estados
    assert e["sensor.diferencial_voltage"]["state"] == "233.0"
    assert e["sensor.diferencial_current"]["state"] == "1.0"
    assert e["sensor.diferencial_power"]["state"] == "230"
    assert e["switch.diferencial"]["state"] == "on"
    t.mandar("switch.diferencial", "turn_off")
    assert hechas[-1] == ("manda", "gw1", {"1": False}, "a1b2")


def test_ficha_como_hass(casa):
    """Pulsar una entidad: su ficha trae el aparato y sus otras entidades, con nombres cortos."""
    from home.ficha import ficha
    from home.tuya_lan import TuyaLan

    class Falsa:
        def __init__(self, *a, **k):
            import threading
            self.conectado, self.hijos, self.ip = threading.Event(), {}, "1.2.3.4"

        def arrancar(self):
            self.conectado.set()

    t = TuyaLan(casa, conectar=Falsa)
    t.cargar_aparatos([{"id": "d1", "nombre": "Diferencial", "ip": "1.2.3.4", "clave": "k", "categoria": "dlq",
                        "entities": [{"id": 1, "platform": "switch", "friendly_name": "Diferencial"},
                                     {"id": 6, "platform": "sensor", "friendly_name": "Diferencial cur voltage",
                                      "unit_of_measurement": "V"},
                                     {"id": 9, "platform": "switch", "friendly_name": "Diferencial child lock"}]}])
    t.arrancar()
    casa.proveedores.append(t)
    t.al_dps("d1", {"1": True, "6": 2305, "9": False})
    eid = next(e for e in t.entidades if e.startswith("sensor."))
    f = ficha(casa, eid)
    assert f["integracion"] == "Tuya" and f["aparato"]["nombre"] == "Diferencial"
    assert f["aparato"]["tipo"] == "Diferencial / magnetotérmico" and f["aparato"]["conectado"] is True
    nombres = {e["nombre"]: e["grupo"] for e in f["entidades"]}
    assert nombres == {"Encendido": "control", "Tensión": "sensor", "Bloqueo infantil": "config"}


def test_tuya_sin_red_va_por_la_nube(casa):
    """Lo que no contesta por la red de casa se lee y se manda por la cuenta Tuya (como HASS)."""
    from home.tuya_cuenta import dps_de
    from home.tuya_lan import TuyaLan

    assert dps_de({"dataPointInfo": {"dps": {"1": True}}}) == {"1": True}
    t = TuyaLan(casa)
    t.cargar_aparatos([{"id": "w1", "nombre": "Termostato", "ip": "", "clave": "k",
                        "entities": [{"id": 1, "platform": "switch", "friendly_name": "Termostato"}]}])
    t.arrancar()
    assert t.sin_red() == {"w1"}
    mandado = []
    t.nube = lambda dev, dps: mandado.append((dev, dps))
    eid = next(iter(t.entidades))
    assert "nube" in t.mandar(eid, "turn_on")
    assert mandado == [("w1", {"1": True})]


def test_tuya_sin_red_va_por_la_nube(casa):
    """Lo que no contesta por la red de casa se lee y se manda por la cuenta Tuya (como HASS)."""
    from home.tuya_cuenta import dps_de
    from home.tuya_lan import TuyaLan

    assert dps_de({"dataPointInfo": {"dps": {"1": True}}}) == {"1": True}
    t = TuyaLan(casa)
    t.cargar_aparatos([{"id": "w1", "nombre": "Termostato", "ip": "", "clave": "k",
                        "entities": [{"id": 1, "platform": "switch", "friendly_name": "Termostato"}]}])
    t.arrancar()
    assert t.sin_red() == {"w1"}
    mandado = []
    t.nube = lambda dev, dps: mandado.append((dev, dps))
    eid = next(iter(t.entidades))
    assert "nube" in t.mandar(eid, "turn_on")
    assert mandado == [("w1", {"1": True})]


def test_dispositivos_como_hass(casa):
    """Cada entidad cae en un dispositivo de su integración; las de la misma marca se agrupan."""
    from home import dispositivos

    for eid, f in [("sensor.planta_solar_grid_power", "wattseek"), ("sensor.planta_solar_pv1_power", "wattseek"),
                   ("sensor.outdoor_temperature", "estacion"), ("sensor.wind_speed", "estacion")]:
        casa.desde_directo(eid, {"state": "1", "attributes": {}}, f)
    d = dispositivos.todo(casa)
    por = {a["nombre"]: a for a in d["aparatos"]}
    assert por["planta solar"]["entidades"] == 2 and por["planta solar"]["integracion"] == "wattseek"
    assert por["Estación meteorológica"]["entidades"] == 2
    assert {i["id"] for i in d["integraciones"]} >= {"wattseek", "estacion"}
    assert dispositivos.categoria("sensor.x_battery", "Batería", {"device_class": "battery"}) == "diagnostico"


def test_icono_y_nombres_de_hass(casa, tmp_path, monkeypatch):
    """Icono propio por entidad; nombres, dispositivo y categoría tal como los tenía HASS."""
    import json
    from home import config, dispositivos
    from home.ficha import ficha

    casa.desde_directo("sensor.enchufe_potencia", {"state": "5", "attributes": {"friendly_name": "enchufe potencia"}}, "zigbee")
    casa.desde_directo("sensor.enchufe_rssi", {"state": "-60", "attributes": {}}, "zigbee")
    casa.ajustar("sensor.enchufe_potencia", icono="flash")
    assert casa.vista("sensor.enchufe_potencia")["attrs"]["icon"] == "mdi:flash"
    casa.ajustar("sensor.enchufe_potencia", icono="")
    assert "icon" not in casa.vista("sensor.enchufe_potencia")["attrs"]
    (config.DATOS / "hass_registro.json").write_text(json.dumps({
        "aparatos": {"d1": {"nombre": "Enchufe cuarto", "fabricante": "Tuya", "modelo": "BW-SHP7"}},
        "entidades": {"sensor.enchufe_potencia": {"aparato": "d1", "nombre": "", "original": "Potencia", "cat": ""},
                      "sensor.enchufe_rssi": {"aparato": "d1", "original": "RSSI", "cat": "diagnostic"}}}), encoding="utf-8")
    a = next(x for x in dispositivos.todo(casa)["aparatos"] if x["id"] == "ap:d1")
    assert a["nombre"] == "Enchufe cuarto" and a["modelo"] == "BW-SHP7" and a["entidades"] == 2
    f = {e["nombre"]: e["grupo"] for e in ficha(casa, "sensor.enchufe_potencia")["entidades"]}
    assert f == {"Potencia": "sensor", "RSSI": "diagnostico"}
    dispositivos.renombrar_aparato("ap:d1", "Enchufe doble")
    assert next(x for x in dispositivos.todo(casa)["aparatos"] if x["id"] == "ap:d1")["nombre"] == "Enchufe doble"


def test_itv_arregla_el_panel(casa):
    """«Arreglar» en la ITV: cambia el aparato viejo por el vivo del mismo nombre, o lo quita si no hay."""
    from home import itv

    casa.estados["switch.sai_casa"] = {"state": "unavailable", "attributes": {"friendly_name": "Sai grande"}, "ts": 0}
    casa.fuente["switch.sai_casa"] = "guardado"
    casa.estados["switch.sai_casa"] = {"state": "unavailable", "attributes": {"friendly_name": "Sai grande"}, "ts": 0}
    casa.desde_directo("switch.sai_casa_child_lock", {"state": "off", "attributes": {"friendly_name": "Sai grande Child Lock"}}, "tuya")
    casa.desde_directo("switch.sai_casa_switch_1", {"state": "on", "attributes": {"friendly_name": "Sai grande Switch 1"}}, "tuya")
    panel = {"views": [{"title": "Casa", "cards": [
        {"type": "entities", "entities": ["switch.sai_casa", "sensor.server_sent", {"entity": "light.x"}]},
        {"type": "gauge", "entity": "sensor.server_sent"}]}]}
    r = itv.revisar(casa, panel)
    p = {x["clave"]: x for x in r["puntos"]}
    assert "switch.sai_casa_switch_1" in p["panel:switch.sai_casa"]["arreglo"]
    assert p["panel:sensor.server_sent"]["arreglo"] == "Quitarlo del panel"
    hecho, nuevo = itv.arreglar(casa, "panel:switch.sai_casa", panel)
    assert nuevo["views"][0]["cards"][0]["entities"][0] == "switch.sai_casa_switch_1"
    hecho, nuevo = itv.arreglar(casa, "panel:sensor.server_sent", nuevo)
    assert nuevo["views"][0]["cards"] == [{"type": "entities", "entities": ["switch.sai_casa_switch_1", {"entity": "light.x"}]}]


def _copia_hass(tmp_path, cifrada="", shelly="", dominio="shelly", retoque=None, complemento=False):
    """Una copia de Home Assistant de juguete, con la forma de las de verdad."""
    import io
    import json
    import tarfile as tf

    def fichero(t, nombre, datos):
        b = datos if isinstance(datos, bytes) else (datos if isinstance(datos, str) else json.dumps(datos)).encode()
        i = tf.TarInfo(nombre)
        i.size = len(b)
        t.addfile(i, io.BytesIO(b))

    ha = tmp_path / "homeassistant.tar.gz"
    alm = lambda d: {"version": 1, "data": d}  # noqa: E731
    contenido = {
        "data/.storage/core.entity_registry": alm({"entities": [
            {"entity_id": "switch.luz_mesa", "platform": "mqtt", "unique_id": "0xbc_l1_zigbee2mqtt", "name": "luz mesa"},
            {"entity_id": "automation.luz_noche", "platform": "automation", "unique_id": "111"},
            {"entity_id": "light.tira", "platform": "led_ble", "unique_id": "aa", "config_entry_id": "e_led"},
            {"entity_id": "automation.tira_noche", "platform": "automation", "unique_id": "222"}]}),
        "data/.storage/core.device_registry": alm({"devices": [{"id": "d1", "name": "luz mesa"},
                                                              {"id": "d2", "name": "tira", "config_entries": ["e_led"]}]}),
        "data/.storage/core.config_entries": alm({"entries": [
            {"domain": "mqtt", "data": {}}, {"domain": "led_ble", "entry_id": "e_led", "title": "Tira LED", "data": {}},
            {"domain": "telegram_bot", "data": {"api_key": "x"}, "subentries": []}]}),
        "data/.storage/core.config": alm({"latitude": 41.4, "longitude": 2.1, "location_name": "Casa prueba"}),
        "data/.storage/core.restore_state": alm([{"state": {"entity_id": "automation.luz_noche", "state": "off"}}]),
        "data/.storage/lovelace.lovelace": alm({"config": {"views": [{"title": "Home", "cards": []}]}}),
        "data/automations.yaml": ("- id: '111'\n  alias: luz noche\n  triggers: []\n  actions: []\n"
                                  "- id: '222'\n  alias: tira noche\n  triggers: []\n  actions:\n"
                                  "  - action: light.turn_on\n    target:\n      entity_id: light.tira\n"),
        "data/scripts.yaml": "todo_apagado:\n  sequence: []\n",
        "data/secrets.yaml": "x: y\n",
        "data/configuration.yaml": "homeassistant:\n  name: Casa\n",
        "data/home-assistant_v2.db": b"historia que no hace falta",
        "data/zigbee2mqtt/configuration.yaml": "serial:\n  port: tcp://1.2.3.4:6638\ndevices:\n  '0xbc':\n    friendly_name: luz mesa\n",
        "data/zigbee2mqtt/database.db": "{}",
        "data/zigbee2mqtt/log/x/log.log": "no",
    }
    if shelly:                                    # un Shelly (lo lleva el almacén) con una auto que lo usa
        alm_ = lambda k: contenido[k]["data"]  # noqa: E731
        alm_("data/.storage/core.entity_registry")["entities"] += [
            {"entity_id": "switch.enchufe_lavadora", "platform": "shelly", "unique_id": "aabbcc-switch:0", "config_entry_id": "e_sh"},
            {"entity_id": "sensor.enchufe_lavadora_power", "platform": "shelly", "unique_id": "aabbcc-switch:0-power", "config_entry_id": "e_sh"},
            {"entity_id": "automation.lavadora", "platform": "automation", "unique_id": "333"}]
        alm_("data/.storage/core.device_registry")["devices"].append({"id": "d3", "name": "lavadora", "primary_config_entry": "e_sh"})
        alm_("data/.storage/core.config_entries")["entries"].append(
            {"domain": dominio, "entry_id": "e_sh", "title": "Enchufe lavadora", "data": {"host": shelly, "gen": 2}})
        contenido["data/automations.yaml"] += ("- id: '333'\n  alias: lavadora\n  triggers: []\n  actions:\n"
                                               "  - action: switch.turn_off\n    target:\n      entity_id: switch.enchufe_lavadora\n")
        alm_("data/.storage/core.restore_state").append({"state": {"entity_id": "automation.lavadora", "state": "on"}})
    if retoque:
        retoque(contenido)
    if complemento:                               # en HASS no hay carpeta zigbee2mqtt: va en el complemento
        for k in [k for k in contenido if k.startswith("data/zigbee2mqtt/")]:
            del contenido[k]
    salida = tmp_path / "copia.tar"
    info = {"name": "prueba", "protected": bool(cifrada), "homeassistant": {"version": "2026.12"}}
    if cifrada:                                   # como las hace HASS: tar normal con el interior cifrado
        from securetar import SecureTarArchive

        with SecureTarArchive(salida, "w", password=cifrada, create_version=2) as arc:
            fichero(arc.tar, "./backup.json", info)
            with arc.create_tar("homeassistant.tar.gz") as t:
                for n, d in contenido.items():
                    fichero(t, n, d)
        return salida
    with tf.open(ha, "w:gz") as t:
        for n, d in contenido.items():
            fichero(t, n, d)
    with tf.open(salida, "w") as t:
        fichero(t, "./backup.json", info)
        t.add(ha, "homeassistant.tar.gz")
        if complemento:                           # Zigbee2MQTT como complemento: su copia aparte, con el coordinador en sus opciones
            buf = io.BytesIO()
            with tf.open(fileobj=buf, mode="w:gz") as z:
                fichero(z, "./addon.json", {"slug": "45df7312_zigbee2mqtt",       # el schema va antes y tiene la misma forma
                                             "system": {"schema": {"serial": {"port": "str?", "adapter": "list(zstack|ember)?"}}},
                                             "user": {"serial": {"port": "tcp://9.9.9.9:6638", "adapter": "ember"}}})
                fichero(z, "./data/configuration.yaml", "devices:\n  '0xcc':\n    friendly_name: sensor puerta\n  '0xdd':\n    friendly_name: pir\n")
                fichero(z, "./data/database.db", "{}")
                fichero(z, "./data/log/x/log.log", "no")
            fichero(t, "./45df7312_zigbee2mqtt.tar.gz", buf.getvalue())
    return salida


def test_traer_casa_de_hass(casa, tmp_path, monkeypatch):
    import json

    from home import config, importar_hass

    # sin red en las pruebas: Telegram «contesta», el coordinador Zigbee no
    monkeypatch.setattr(importar_hass, "contesta",
                        lambda n, v: (False, "el coordinador de red no contesta") if n == "zigbee" else (True, ""))
    copia = _copia_hass(tmp_path)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    r = importar_hass.abrir("")
    assert r["aparatos"] == 2 and r["autos"] == 2 and r["scripts"] == 1 and r["pestanas"] == 1 and r["zigbee"] == 1
    assert "Telegram" in r["trae"]
    led = next(x for x in r["no_trae"] if x["dominio"] == "led_ble")
    assert led["aparatos"] == 1 and led["entidades"] == 1 and led["autos"] == ["tira noche"]
    assert not (importar_hass.extraido() / "home-assistant_v2.db").exists()          # la historia no se saca
    assert not (importar_hass.extraido() / "zigbee2mqtt" / "log").exists()
    hecho = importar_hass.importar()
    assert any("2 autos y 1 scripts" in h and "1 apagadas porque usan" in h for h in hecho)
    assert any(h.startswith("Sin activar, no contesta en la red — Zigbee") for h in hecho)
    assert json.loads((config.DATOS / "integraciones.json").read_text(encoding="utf-8"))["zigbee"]["activa"] is False
    an = config.DATOS / "anterior"
    au = json.loads((an / "autos_scripts.json").read_text(encoding="utf-8"))
    por = {a["entity_id"]: a for a in au["autos"]}
    assert por["automation.luz_noche"]["estado"] == "off"                          # apagada en HASS: sigue apagada
    assert por["automation.tira_noche"]["estado"] == "off" and "led_ble" in por["automation.tira_noche"]["cfg"]["description"]
    est = {e["entity_id"]: e for e in json.loads((an / "estados.json").read_text(encoding="utf-8"))}
    assert est["light.tira"]["state"] == "unavailable"                             # sin integración: no parece viva
    assert json.loads((config.DATOS / "registro.json").read_text(encoding="utf-8"))["zigbee"]["0xbc_l1_zigbee2mqtt"] == "switch.luz_mesa"
    assert json.loads((config.DATOS / "panel.json").read_text(encoding="utf-8"))["views"][0]["title"] == "Home"
    assert not importar_hass.carpeta().exists()                                    # la copia (con claves) se borra
    assert (importar_hass.zigbee_pendiente() / "configuration.yaml").is_file()


def test_traer_casa_de_hass_cifrada(casa, tmp_path):
    import pytest

    pytest.importorskip("securetar")
    from home import importar_hass

    copia = _copia_hass(tmp_path, cifrada="AAAA-BBBB-CCCC")
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    with pytest.raises(ValueError, match="cifrada"):
        importar_hass.abrir("")
    with pytest.raises(ValueError, match="clave no es correcta"):
        importar_hass.abrir("mala")
    assert importar_hass.abrir("AAAA-BBBB-CCCC")["autos"] == 2


def io_lector(p):
    return open(p, "rb").read


def test_copia_de_hass_en_un_usb(casa, tmp_path, monkeypatch):
    from home import importar_hass

    usb = tmp_path / "media" / "usb1" / "copias"
    usb.mkdir(parents=True)
    copia = _copia_hass(tmp_path)
    (usb / "casa.tar").write_bytes(copia.read_bytes())
    (usb / "otro.tar").write_bytes(b"x" * 2048)                                    # un .tar que no es de HASS
    hay = importar_hass.buscar_usb([str(tmp_path / "media")])
    assert [x["nombre"] for x in hay] == ["prueba"]
    import pytest

    with pytest.raises(ValueError):
        importar_hass.usar_usb(str(tmp_path / "fuera.tar"))                         # solo las que ha encontrado
    monkeypatch.setattr(importar_hass, "buscar_usb", lambda raices=None: hay)
    importar_hass.usar_usb(hay[0]["ruta"])
    assert importar_hass.preparada()["nombre"] == "prueba"
    assert importar_hass.abrir("")["autos"] == 2



def test_almacen_solo_libres(casa, tmp_path, monkeypatch):
    import json

    import pytest

    from home import almacen, integraciones

    inc = tmp_path / "almacen"
    for pid, lic in (("buena", "MIT"), ("mala", "Propietaria, todos los derechos reservados")):
        (inc / pid).mkdir(parents=True)
        (inc / pid / "paquete.json").write_text(json.dumps({"id": pid, "nombre": pid.title(), "version": "1.0", "licencia": lic,
                                                            "hass": [pid + "_ha"], "campos": [{"clave": "ip", "nombre": "IP", "tipo": "texto"}]}))
        (inc / pid / "integracion.py").write_text("def arrancar(casa, datos, log):\n    log('BUENA · ' + datos.get('ip', ''))\n", encoding="utf-8")
    monkeypatch.setattr(almacen, "INCLUIDO", inc)
    cat = {p["id"]: p for p in almacen.catalogo()}
    assert cat["buena"]["libre"] and not cat["mala"]["libre"]
    assert set(almacen.para_hass()) == {"buena_ha"}                   # lo que no es libre ni se ofrece
    with pytest.raises(ValueError, match="licencia libre"):
        almacen.instalar("mala")
    almacen.instalar("buena")
    assert not (almacen.instalados_dir() / "mala").exists()
    assert "buena" in {x["id"] for x in integraciones.para_pantalla()}  # sale en Ajustes como las demás
    integraciones.guardar("buena", True, {"ip": "1.2.3.4"})
    mensajes = []
    monkeypatch.setattr(casa, "log", mensajes.append)
    assert almacen.arrancar(casa, None) == ["buena"], mensajes
    assert "BUENA · 1.2.3.4" in mensajes
    # las librerías también: una sin licencia libre para la instalación
    assert almacen._libreria_libre({"license_expression": "Apache-2.0"})
    assert almacen._libreria_libre({"classifier": ["License :: OSI Approved :: MIT License"]})
    assert not almacen._libreria_libre({"license": "Proprietary"})
    monkeypatch.setattr(almacen, "revisar_requisitos", lambda r: ["cerrada (Proprietary)"])
    (inc / "buena" / "paquete.json").write_text(json.dumps({"id": "buena", "nombre": "Buena", "version": "2.0",
                                                            "licencia": "MIT", "requisitos": ["cerrada"]}))
    with pytest.raises(ValueError, match="sin licencia libre: cerrada"):
        almacen.instalar("buena")
    assert almacen.instalados()["buena"]["version"] == "1.0"            # la que había sigue
    almacen.quitar("buena")
    assert "buena" not in almacen.instalados()


def test_traer_casa_de_hass_con_el_almacen(casa, tmp_path, monkeypatch):
    """Lo que IALABHOME no trae pero el almacén sí (un Shelly): se instala solo, coge el entity_id de HASS
    y su auto sigue encendida. Lo suyo que el paquete no lleva (el consumo de HASS) entra sin integración."""
    import json

    from home import almacen, config, importar_hass

    inc = tmp_path / "almacen"                      # un paquete de juguete que sabe llevar los «shelly» de HASS
    (inc / "enchufes").mkdir(parents=True)
    (inc / "enchufes" / "paquete.json").write_text(json.dumps({
        "id": "enchufes", "nombre": "Enchufes de prueba", "version": "1.0", "licencia": "MIT", "hass": ["enchufe_raro"],
        "campos": [{"clave": "aparatos", "nombre": "Aparatos", "tipo": "lista_json"}]}), encoding="utf-8")
    (inc / "enchufes" / "integracion.py").write_text(
        "def arrancar(casa, datos, log):\n    return []\n\n"
        "def desde_hass(entradas, entidades):\n"
        "    return {'aparatos': [{'host': e['data']['host'], 'nombre': e['title'],\n"
        "             'hass': {'rele0': x['entity_id'] for x in entidades if x['entity_id'].startswith('switch.')}}\n"
        "             for e in entradas]}\n", encoding="utf-8")
    monkeypatch.setattr(almacen, "INCLUIDO", inc)
    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (True, "") if n != "zigbee" else (False, "no"))
    copia = _copia_hass(tmp_path, shelly="192.168.1.40", dominio="enchufe_raro")
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    r = importar_hass.abrir("")
    assert "Enchufes de prueba (del almacén)" in r["trae"]
    assert "enchufe_raro" not in {x["dominio"] for x in r["no_trae"]}
    hecho = importar_hass.importar()
    assert any(h.startswith("Instalada del almacén: Enchufes de prueba") for h in hecho)
    assert "enchufes" in almacen.instalados()
    integ = json.loads((config.DATOS / "integraciones.json").read_text(encoding="utf-8"))
    assert integ["enchufes"]["activa"] is True
    assert integ["enchufes"]["aparatos"] == [{"host": "192.168.1.40", "nombre": "Enchufe lavadora",
                                            "hass": {"rele0": "switch.enchufe_lavadora"}}]
    an = config.DATOS / "anterior"
    por = {a["entity_id"]: a for a in json.loads((an / "autos_scripts.json").read_text(encoding="utf-8"))["autos"]}
    assert por["automation.lavadora"]["estado"] == "on"
    est = {e["entity_id"]: e for e in json.loads((an / "estados.json").read_text(encoding="utf-8"))}
    assert est["sensor.enchufe_lavadora_power"]["state"] == "unavailable"
    assert est.get("switch.enchufe_lavadora", {}).get("state") != "unavailable"


def test_traer_casa_de_hass_de_prueba(casa, tmp_path, monkeypatch):
    """Con Home Assistant aún en marcha en la red: nada que solo admita una conexión (Zigbee), ni autos; las cuentas sí."""
    import json

    from home import config, importar_hass

    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (True, ""))
    copia = _copia_hass(tmp_path)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    importar_hass.abrir("")
    hecho = importar_hass.importar(True, prueba=True)
    assert any(h.startswith("Modo prueba") for h in hecho)
    integ = json.loads((config.DATOS / "integraciones.json").read_text(encoding="utf-8"))
    assert integ["zigbee"]["activa"] is False and integ["telegram"]["activa"] is True
    from home.autos import GUARDADO
    assert json.loads((config.DATOS / GUARDADO).read_text(encoding="utf-8"))["activas"] == {}



def _retoque_equivalentes(c):
    """Midea, ONVIF, un Shelly, Tuya por la nube, SMLIGHT y una integración vacía."""
    d = lambda k: c[k]["data"]  # noqa: E731
    d("data/.storage/core.config_entries")["entries"] += [
        {"domain": "midea_ac", "entry_id": "e_mi", "title": "Aire salón",
         "data": {"host": "192.168.1.7", "id": 15393, "port": 6444, "token": "tok", "k1": "kk", "device_type": 172}},
        {"domain": "onvif", "entry_id": "e_on", "title": "Cámara patio",
         "data": {"host": "192.168.1.60", "port": 8000, "name": "Cámara patio", "username": "admin", "password": "pw"}},
        {"domain": "shelly", "entry_id": "e_sh", "title": "Termo", "data": {"host": "192.168.1.40"}},
        {"domain": "tuya", "entry_id": "e_tu", "title": "Smart Life", "data": {"token_info": {}}},
        {"domain": "smlight", "entry_id": "e_sm", "title": "SLZB", "data": {"host": "192.168.1.203"}},
        {"domain": "zha", "entry_id": "e_zh", "title": "ZHA", "data": {}}]
    d("data/.storage/core.device_registry")["devices"] += [
        {"id": "d_sh", "name": "Termo", "config_entries": ["e_sh"], "configuration_url": "http://192.168.1.40"},
        {"id": "d_tu", "name": "Enchufe tele", "config_entries": ["e_tu"]},
        {"id": "d_sm", "name": "SLZB", "config_entries": ["e_sm"]}]
    d("data/.storage/core.entity_registry")["entities"] += [
        {"entity_id": "climate.aire_salon", "platform": "midea_ac", "unique_id": "15393", "config_entry_id": "e_mi"},
        {"entity_id": "sensor.aire_salon_temperatura", "platform": "midea_ac", "unique_id": "15393_t", "config_entry_id": "e_mi"},
        {"entity_id": "camera.patio_main", "platform": "onvif", "unique_id": "aa_Profile_1", "config_entry_id": "e_on"},
        {"entity_id": "camera.patio_sub", "platform": "onvif", "unique_id": "aa_Profile_2", "config_entry_id": "e_on"},
        {"entity_id": "switch.termo", "platform": "shelly", "unique_id": "aabbcc-switch:0", "config_entry_id": "e_sh", "device_id": "d_sh"},
        {"entity_id": "switch.enchufe_tele", "platform": "tuya", "unique_id": "tuya.bf123switch_1", "config_entry_id": "e_tu", "device_id": "d_tu"},
        {"entity_id": "sensor.slzb_temp", "platform": "smlight", "unique_id": "sm1", "config_entry_id": "e_sm"},
        {"entity_id": "automation.tele", "platform": "automation", "unique_id": "444"}]
    c["data/automations.yaml"] += ("- id: '444'\n  alias: tele\n  triggers: []\n  actions:\n"
                                   "  - action: switch.turn_off\n    target:\n      entity_id: switch.enchufe_tele\n")
    d("data/.storage/core.restore_state").append({"state": {"entity_id": "automation.tele", "state": "on"}})


def test_traer_casa_de_hass_lo_que_ya_lleva_ialabhome(casa, tmp_path, monkeypatch):
    """Midea, ONVIF, Shelly y Tuya (con la cuenta) entran por las integraciones de IALABHOME y con los mismos
    entity_id; SMLIGHT no hace falta; lo vacío solo se nombra."""
    import json

    from home import config, importar_hass, integraciones

    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (False, "no") if n == "zigbee" else (True, ""))
    copia = _copia_hass(tmp_path, retoque=_retoque_equivalentes)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    r = importar_hass.abrir("")
    for x in ("Aires Midea", "Cámaras ONVIF", "Shelly (red de casa)"):
        assert x in r["trae"]
    assert r["tuya_nube"]["aparatos"] == 1 and r["tuya_nube"]["autos"] == ["tele"]
    assert r["sobran"] == [] and r["vacias"] == ["ZHA"]   # nada se descarta a mano
    assert {x["dominio"] for x in r["no_trae"]} == {"led_ble", "smlight"}   # sin lista a mano: lo que IALABHOME no lleva va al motor
    hecho = importar_hass.importar(True, tuya={"correo": "a@b.c", "contrasena": "x", "pais": "34"})
    integ = json.loads((config.DATOS / "integraciones.json").read_text(encoding="utf-8"))
    assert integ["midea"]["activa"] and integ["midea"]["aparatos"] == [
        {"nombre": "Aire salón", "ip": "192.168.1.7", "id": 15393, "puerto": 6444, "token": "tok", "clave": "kk",
         "entidad": "climate.aire_salon"}]
    assert integ["camaras"]["activa"] and integ["red"]["activa"] and integ["tuya"]["activa"]
    assert integraciones.datos("tuya")["correo"] == "a@b.c"
    cams = json.loads((config.DATOS / "camaras_pendiente.json").read_text(encoding="utf-8"))
    assert cams == [{"onvif": "http://192.168.1.60:8000/onvif/device_service", "nombre": "Cámara patio",
                     "usuario": "admin", "clave": "pw", "hass": "camera.patio_main", "alias": ["camera.patio_sub"]}]
    red = json.loads((config.DATOS / "red_pendiente.json").read_text(encoding="utf-8"))
    assert red[0]["ip"] == "192.168.1.40" and red[0]["hass"][0]["entity_id"] == "switch.termo"
    an = config.DATOS / "anterior"
    est = {e["entity_id"]: e for e in json.loads((an / "estados.json").read_text(encoding="utf-8"))}
    assert est.get("switch.enchufe_tele", {}).get("state") != "unavailable"           # con la cuenta, Tuya sigue
    assert est["sensor.aire_salon_temperatura"]["state"] == "unavailable"               # lo que Midea aquí no da
    assert est.get("camera.patio_sub", {}).get("state") != "unavailable"              # la segunda imagen también
    por = {a["entity_id"]: a for a in json.loads((an / "autos_scripts.json").read_text(encoding="utf-8"))["autos"]}
    assert por["automation.tele"]["estado"] == "on"
    assert any("cámaras ONVIF" in h for h in hecho) and any("Shelly/WLED/Tasmota" in h for h in hecho)


def test_traer_casa_de_hass_sin_cuenta_tuya(casa, tmp_path, monkeypatch):
    import json

    from home import config, importar_hass

    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (True, ""))
    copia = _copia_hass(tmp_path, retoque=_retoque_equivalentes)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    importar_hass.abrir("")
    importar_hass.importar(True)
    an = config.DATOS / "anterior"
    est = {e["entity_id"]: e for e in json.loads((an / "estados.json").read_text(encoding="utf-8"))}
    assert est["switch.enchufe_tele"]["state"] == "unavailable"
    por = {a["entity_id"]: a for a in json.loads((an / "autos_scripts.json").read_text(encoding="utf-8"))["autos"]}
    assert por["automation.tele"]["estado"] == "off"


def test_red_y_camaras_de_hass_al_arrancar(casa, tmp_path, monkeypatch):
    """Al arrancar: el Shelly se añade con su entity_id de HASS; la cámara ONVIF, con su vídeo y su entity_id."""
    import json

    from home import camaras, config, onvif, red_local

    canales = [{"clave": "switch0", "dominio": "switch", "nombre": ""},
               {"clave": "potencia0", "dominio": "sensor", "nombre": "potencia", "unidad": "W", "clase": "power"}]
    hass = [{"entity_id": "switch.termo", "dominio": "switch", "unico": "aabbcc-switch:0", "clase": ""},
            {"entity_id": "sensor.termo_power", "dominio": "sensor", "unico": "aabbcc-switch:0-power", "clase": "power"}]
    assert red_local.emparejar(canales, hass) == [(canales[0], "switch.termo"), (canales[1], "sensor.termo_power")]
    monkeypatch.setattr(red_local, "identificar", lambda ip, cfg=None, espera=2.5: {
        "familia": "shelly2", "mac": "aabbcc", "canales": canales, "modelo": "Plus1PM", "nombre": "x"})
    for clase in red_local.CLASES.values():
        monkeypatch.setattr(clase, "leer", staticmethod(lambda ip, cfg: {}), raising=False)
    (config.DATOS / "red_pendiente.json").write_text(json.dumps([{"ip": "192.168.1.40", "nombre": "Termo", "hass": hass}]))
    r = red_local.RedLocal(casa, None)
    assert r.traer_pendientes() == 1
    assert "switch.termo" in r.entidad and "sensor.termo_power" in r.entidad
    assert not (config.DATOS / "red_pendiente.json").exists()

    monkeypatch.setattr(onvif, "ficha", lambda url, u="", c="": {"url": "rtsp://192.168.1.60/sub"})
    (config.DATOS / "camaras_pendiente.json").write_text(json.dumps([{"onvif": "http://x/onvif/device_service",
                                                                      "nombre": "Cámara patio", "hass": "camera.patio_main"}]))
    k = camaras.Camaras(casa, fichero=config.DATOS / "camaras.json")
    assert k.traer_pendientes() == 1
    assert k.lista[0]["id"] == "camera.patio_main" and k.lista[0]["url"] == "rtsp://192.168.1.60/sub"
    assert not (config.DATOS / "camaras_pendiente.json").exists()


def test_tuya_conserva_el_entity_id_de_hass(casa, monkeypatch):
    from home import anterior, tuya_lan

    monkeypatch.setattr(anterior, "entidades", lambda: [
        {"entity_id": "switch.enchufe_tele", "platform": "tuya", "unique_id": "tuya.bf123switch_1"}])
    monkeypatch.setattr(tuya_lan, "_HASS", None)
    t = tuya_lan.TuyaLan(casa)
    t.cargar_aparatos([{"id": "bf123", "nombre": "Enchufe", "entities": [
        {"id": 1, "platform": "switch", "friendly_name": "Enchufe", "code": "switch_1"},
        {"id": 9, "platform": "number", "friendly_name": "Enchufe cuenta atrás", "code": "countdown_1"}]}])
    assert "switch.enchufe_tele" in t.entidades and "number.enchufe_cuenta_atras" in t.entidades



def test_traer_casa_de_hass_zigbee_en_complemento(casa, tmp_path, monkeypatch):
    """Zigbee2MQTT instalado como complemento de HASS: la red y el coordinador salen de su copia aparte."""
    import json

    from home import config, importar_hass

    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (True, ""))
    copia = _copia_hass(tmp_path, complemento=True)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    r = importar_hass.abrir("")
    assert r["zigbee_red"] and r["zigbee"] == 2
    assert not (importar_hass.extraido() / "zigbee2mqtt" / "log.log").exists()
    importar_hass.importar(True)
    integ = json.loads((config.DATOS / "integraciones.json").read_text(encoding="utf-8"))
    assert integ["zigbee"]["activa"] and integ["zigbee"]["coordinador"] == "tcp://9.9.9.9:6638"
    assert integ["zigbee"]["adaptador"] == "ember"
    assert (importar_hass.zigbee_pendiente() / "database.db").is_file()


def _retoque_ayudantes(c):
    """Ayudantes de HASS: de su pantalla (input_boolean, counter) y calculados (suma, contador, plantilla, grupo, umbral)."""
    d = lambda k: c[k]["data"]  # noqa: E731
    d("data/.storage/core.config_entries")["entries"] += [
        {"domain": "integration", "entry_id": "e_in", "title": "Energía horno",
         "options": {"source": "sensor.potencia", "method": "left", "round": 3, "unit_prefix": "k", "unit_time": "h"}},
        {"domain": "utility_meter", "entry_id": "e_um", "title": "Energía hoy",
         "options": {"source": "sensor.energia_horno", "cycle": "daily", "tariffs": [], "periodically_resetting": True}},
        {"domain": "template", "entry_id": "e_te", "title": "Doble",
         "options": {"template_type": "sensor", "state": "{{ states('sensor.potencia') | float(0) * 2 }}",
                     "unit_of_measurement": "W"}},
        {"domain": "group", "entry_id": "e_gr", "title": "Todas las luces",
         "options": {"group_type": "switch", "entities": ["switch.luz_recibidor", "switch.luz_salon"]}},
        {"domain": "threshold", "entry_id": "e_th", "title": "Mucho consumo",
         "options": {"entity_id": "sensor.potencia", "upper": 1000, "hysteresis": 0}}]
    d("data/.storage/core.entity_registry")["entities"] += [
        {"entity_id": "sensor.energia_horno", "platform": "integration", "unique_id": "e_in", "config_entry_id": "e_in"},
        {"entity_id": "sensor.energia_hoy", "platform": "utility_meter", "unique_id": "e_um", "config_entry_id": "e_um"},
        {"entity_id": "sensor.doble", "platform": "template", "unique_id": "e_te", "config_entry_id": "e_te"},
        {"entity_id": "switch.todas_las_luces", "platform": "group", "unique_id": "e_gr", "config_entry_id": "e_gr"},
        {"entity_id": "binary_sensor.mucho_consumo", "platform": "threshold", "unique_id": "e_th", "config_entry_id": "e_th"},
        {"entity_id": "input_boolean.vacaciones", "platform": "input_boolean", "unique_id": "vacaciones"},
        {"entity_id": "counter.invitados", "platform": "counter", "unique_id": "invitados_1"}]
    c["data/.storage/input_boolean"] = {"version": 1, "data": {"items": [{"id": "vacaciones", "name": "Vacaciones"}]}}
    c["data/.storage/counter"] = {"version": 1, "data": {"items": [{"id": "invitados_1", "name": "Invitados", "initial": 0,
                                                                    "step": 1, "maximum": 2}]}}


def test_traer_casa_de_hass_con_sus_ayudantes(casa, tmp_path, monkeypatch):
    """Los ayudantes de HASS entran solos: ninguno sale como perdido y IALABHOME los calcula."""
    from home import importar_hass
    from home.calculados import Calculados
    from home.propios import Propios

    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (True, ""))
    copia = _copia_hass(tmp_path, retoque=_retoque_ayudantes)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    r = importar_hass.abrir("")
    perdidos = {x["dominio"] for x in r["no_trae"]}
    assert not perdidos & {"integration", "utility_meter", "template", "group", "threshold"}
    importar_hass.importar(True)

    from home import anterior
    p = Propios(casa)
    assert p.cargar_pantalla(anterior._json("ayudantes_pantalla.json", {}), anterior.entidades()) == 2
    p.sembrar()
    casa.proveedores.append(p)
    assert casa.estados["input_boolean.vacaciones"]["state"] == "off"
    casa.accion("input_boolean.vacaciones", "turn_on")
    assert casa.estados["input_boolean.vacaciones"]["state"] == "on"
    for _ in range(4):
        casa.accion("counter.invitados", "increment")
    assert casa.estados["counter.invitados"]["state"] == "2"          # no pasa del máximo

    c = Calculados(casa)
    assert c.cargar() == 5
    casa.proveedores.append(c)
    casa.desde_directo("sensor.potencia", {"state": "500", "attributes": {"unit_of_measurement": "W"}}, "falsa")
    c.arrancar()
    assert casa.estados["sensor.doble"]["state"] == "1000.0"
    assert casa.estados["binary_sensor.mucho_consumo"]["state"] == "off"
    # una hora a 2000 W (método «left»: cuenta el valor de antes) = 2 kWh
    c._cambio("sensor.potencia", {"state": "2000", "ts": 1000.0}, {"state": "0", "ts": 1000.0 + 3600})
    assert casa.estados["sensor.energia_horno"]["state"] == "2.0"
    assert casa.estados["sensor.energia_horno"]["attributes"]["unit_of_measurement"] == "kWh"
    assert casa.estados["sensor.energia_hoy"]["state"] == "2.0"   # el contador del día sigue a la suma
    casa.desde_directo("sensor.potencia", {"state": "1500", "attributes": {}}, "falsa")
    assert casa.estados["binary_sensor.mucho_consumo"]["state"] == "on"
    assert casa.estados["sensor.doble"]["state"] == "3000.0"
    assert casa.estados["switch.todas_las_luces"]["state"] == "on"  # el salón está encendido
    casa.accion("switch.todas_las_luces", "turn_off")



def _retoque_tesla_y_placas(c):
    """Un Tesla (que IALABHOME no lleva de serie), un usuario de HASS y un panel de Energía con placas y batería."""
    d = lambda k: c[k]["data"]  # noqa: E731
    d("data/.storage/core.config_entries")["entries"] += [
        {"domain": "tesla_fleet", "entry_id": "e_te", "title": "Mi coche", "data": {"token": {"access_token": "x"}}},
        {"domain": "solax", "entry_id": "e_sx", "title": "Inversor", "data": {"ip_address": "192.168.1.9"}}]
    d("data/.storage/core.device_registry")["devices"] += [
        {"id": "d_te", "name": "Coche", "config_entries": ["e_te"]},
        {"id": "d_sx", "name": "Inversor", "config_entries": ["e_sx"]}]
    d("data/.storage/core.entity_registry")["entities"] += [
        {"entity_id": "sensor.coche_bateria", "platform": "tesla_fleet", "unique_id": "t1", "config_entry_id": "e_te", "device_id": "d_te"},
        {"entity_id": "sensor.inversor_pv_power", "platform": "solax", "unique_id": "s1", "config_entry_id": "e_sx", "device_id": "d_sx",
         "original_device_class": "power"},
        {"entity_id": "sensor.inversor_grid_power", "platform": "solax", "unique_id": "s2", "config_entry_id": "e_sx", "device_id": "d_sx",
         "original_device_class": "power"},
        {"entity_id": "sensor.inversor_house_load", "platform": "solax", "unique_id": "s3", "config_entry_id": "e_sx", "device_id": "d_sx",
         "original_device_class": "power"},
        {"entity_id": "sensor.inversor_battery_soc", "platform": "solax", "unique_id": "s4", "config_entry_id": "e_sx", "device_id": "d_sx",
         "original_device_class": "battery"},
        {"entity_id": "sensor.inversor_pv_energy", "platform": "solax", "unique_id": "s5", "config_entry_id": "e_sx", "device_id": "d_sx",
         "original_device_class": "energy"},
        {"entity_id": "sensor.inversor_grid_import", "platform": "solax", "unique_id": "s6", "config_entry_id": "e_sx", "device_id": "d_sx",
         "original_device_class": "energy"}]
    c["data/.storage/energy"] = {"version": 1, "data": {"energy_sources": [
        {"type": "solar", "stat_energy_from": "sensor.inversor_pv_energy"},
        {"type": "grid", "flow_from": [{"stat_energy_from": "sensor.inversor_grid_import"}], "flow_to": []}]}}
    c["data/.storage/auth"] = {"version": 1, "data": {"users": [{"id": "u1", "name": "dueño"}]}}


def test_traer_casa_de_hass_con_el_motor(casa, tmp_path, monkeypatch):
    """Con el motor instalado, lo que IALABHOME no lleva de serie (un Tesla, un inversor…) entra tal cual."""
    import json

    from home import config, importar_hass, integraciones, motor_hass

    motor = tmp_path / "motor_raiz"
    for d, dueños in (("tesla_fleet", ["@Bre77"]), ("solax", ["@squishykid"])):
        m = motor / "venv" / "lib" / "python3.14" / "site-packages" / "homeassistant" / "components" / d
        m.mkdir(parents=True)
        (m / "manifest.json").write_text(json.dumps({"domain": d, "name": d.title(), "codeowners": dueños,
                                                     "requirements": []}), encoding="utf-8")
    (motor / "venv" / "bin").mkdir(parents=True)
    (motor / "venv" / "bin" / "hass").write_text("")
    monkeypatch.setattr(motor_hass, "raiz", lambda: motor)
    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (True, ""))
    copia = _copia_hass(tmp_path, retoque=_retoque_tesla_y_placas)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    r = importar_hass.abrir("")
    assert not {x["dominio"] for x in r["no_trae"]} & {"tesla_fleet", "solax"}
    hecho = importar_hass.importar(True)
    assert any("Tesla_Fleet" in h for h in hecho)
    c = motor_hass.cfg()
    entradas = json.loads((c / ".storage" / "core.config_entries").read_text(encoding="utf-8"))["data"]["entries"]
    assert {e["domain"] for e in entradas} == {"tesla_fleet", "solax"}        # lo de serie (Zigbee…) no va al motor
    assert (c / ".storage" / "core.entity_registry").is_file() and (c / ".storage" / "energy").is_file()
    assert not (c / ".storage" / "auth").exists()                             # los usuarios de HASS no se traen
    texto = (c / "configuration.yaml").read_text(encoding="utf-8")
    assert "server_host: 127.0.0.1" in texto and "ialabhome_puente:" in texto and "input_boolean:" in texto
    assert (c / "custom_components" / "ialabhome_puente" / "__init__.py").is_file()
    assert integraciones.activa("motor")
    estados = {s["entity_id"]: s for s in json.loads((config.DATOS / "anterior" / "estados.json").read_text(encoding="utf-8"))}
    assert (estados.get("sensor.coche_bateria") or {}).get("state") != "unavailable"
    assert motor_hass.autores("tesla_fleet")["autores"] == ["@Bre77"]
    sol = integraciones.datos("solar")
    assert sol["activa"] and sol["produccion"] == "sensor.inversor_pv_power" and sol["red"] == "sensor.inversor_grid_power"
    assert sol["consumo"] == "sensor.inversor_house_load" and sol["bateria"] == "sensor.inversor_battery_soc"



def test_licencia_dominio_publico_es_libre():
    from home import almacen

    assert almacen._libreria_libre({"license": "Public domain"})
    assert not almacen._libreria_libre({"license": "Proprietary"})


def test_zha_no_va_al_motor_en_prueba(casa, tmp_path, monkeypatch):
    """El Zigbee de HASS (ZHA) usa el coordinador, que solo admite una conexión: en prueba no va al motor."""
    from home import importar_hass, motor_hass

    vistos = {}
    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (True, ""))
    monkeypatch.setattr(motor_hass, "instalado", lambda: True)
    monkeypatch.setattr(motor_hass, "preparar", lambda o, e, dom, *a: vistos.setdefault("dom", set(dom)) and
                        {"puestas": [], "no_libres": {}} or {"puestas": [], "no_libres": {}})

    def retoque(c):
        c["data/.storage/core.config_entries"]["data"]["entries"].append(
            {"domain": "zha", "entry_id": "e_zha", "title": "Zigbee", "data": {"device": {"path": "socket://1.2.3.4:6638"}}})
    copia = _copia_hass(tmp_path, retoque=retoque)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    importar_hass.abrir("")
    hecho = importar_hass.importar(True, prueba=True)
    assert "zha" not in vistos["dom"]
    assert any("ZHA" in h for h in hecho)


def test_midea_rechazado_por_el_motor_va_al_propio(casa, tmp_path, monkeypatch):
    """Con el motor: lo que él no puede llevar y IALABHOME tiene por otra integración (aires Midea) va por la suya."""
    import json

    from home import config, importar_hass, motor_hass

    monkeypatch.setattr(importar_hass, "contesta", lambda n, v: (True, ""))
    monkeypatch.setattr(motor_hass, "instalado", lambda: True)
    monkeypatch.setattr(motor_hass, "preparar", lambda o, e, dom, *a: {
        "puestas": sorted(dom - {"midea_ac"}), "no_libres": {"midea_ac": ["la integración no dice que sea libre"]}})
    monkeypatch.setattr(motor_hass, "autores", lambda d: {"nombre": d})
    copia = _copia_hass(tmp_path, retoque=_retoque_equivalentes)
    importar_hass.guardar_subida(io_lector(copia), copia.stat().st_size)
    importar_hass.abrir("")
    hecho = importar_hass.importar(True, prueba=True)
    integ = json.loads((config.DATOS / "integraciones.json").read_text(encoding="utf-8"))
    assert integ["midea"]["activa"] is True and integ["motor"]["activa"] is True
    assert not any("midea_ac" in h and "no se trae" in h for h in hecho)


def test_motor_red_entera_y_solo_dentro(tmp_path, monkeypatch):
    """La configuración de red del motor se escribe entera (la de la copia, a medias, lo tumbaba) y solo dentro."""
    import json

    from home import motor_hass

    monkeypatch.setattr(motor_hass, "cfg", lambda: tmp_path)
    (tmp_path / ".storage").mkdir()
    f = tmp_path / ".storage" / "http"
    f.write_text(json.dumps({"version": 3, "minor_version": 2, "key": "http", "data": {
        "stable": {"server_host": ["0.0.0.0"], "server_port": 8123}, "pending": None, "yaml_migration_done": True}}))
    monkeypatch.setattr(motor_hass, "_red_del_motor", lambda: {"_v": [3, 2], "server_host": ["127.0.0.1"],
                        "server_port": motor_hass.PUERTO, "ssl_profile": "modern_v5", "cors_allowed_origins": []})
    motor_hass.forzar_solo_dentro()
    d = json.loads(f.read_text())["data"]
    assert d["stable"]["ssl_profile"] == "modern_v5" and d["stable"]["server_host"] == ["127.0.0.1"]
    assert d["pending"] is None and d["yaml_migration_done"] is True and "_v" not in d["stable"]



def test_zigbee_sin_puerto_lo_busca_zigbee2mqtt(casa, tmp_path, monkeypatch):
    """La copia no dice dónde está el coordinador: sin puerto, Zigbee2MQTT lo busca él (USB o en la red)."""
    import yaml

    from home import config, locales

    monkeypatch.setattr(config, "RAIZ", tmp_path)

    datos = locales.preparar_zigbee("u", "c", coordinador="auto", adaptador="auto")
    cfg = yaml.safe_load((datos / "configuration.yaml").read_text(encoding="utf-8"))
    assert "port" not in (cfg.get("serial") or {})


def test_itv_luz_con_gente_no_avisa(casa):
    """«luz taller lleva 3 h» con el PIR del taller detectando todo el rato: hay alguien, no se avisa.
    Sin movimiento en esa alcoba, sí; y una luz de una alcoba sin sensor, como siempre."""
    import time

    from home import itv

    ahora = time.time()
    for eid, nom in (("switch.luz_taller", "luz taller"), ("switch.luz_cocina", "luz cocina"),
                     ("switch.luz_cuarto", "luz cuarto")):
        casa.desde_directo(eid, {"state": "on", "attributes": {"friendly_name": nom}}, "zigbee")
        casa.estados[eid]["desde"] = ahora - 4 * 3600
    casa.desde_directo("binary_sensor.pir_taller_occupancy", {"state": "off", "attributes": {
        "friendly_name": "pir taller Ocupación", "device_class": "occupancy"}}, "zigbee")
    casa.estados["binary_sensor.pir_taller_occupancy"]["desde"] = ahora - 600       # se movió hace 10 min
    casa.desde_directo("binary_sensor.pir_cocina_occupancy", {"state": "off", "attributes": {
        "friendly_name": "pir cocina", "device_class": "occupancy"}}, "zigbee")
    casa.estados["binary_sensor.pir_cocina_occupancy"]["desde"] = ahora - 5 * 3600    # nadie en 5 h
    textos = [p["texto"] for p in itv.revisar(casa, {"views": []}, {}, ahora)["puntos"]]
    assert not any("luz taller" in t and "encendida" in t for t in textos), textos
    assert any("luz cocina" in t and "encendida" in t for t in textos), textos
    assert any("luz cuarto" in t and "encendida" in t for t in textos), textos


def test_tuya_siempre_el_mismo_terminal(casa):
    """Un terminal nuevo en cada arranque hacía que Smart Life avisara «se ha conectado…» cada vez."""
    from home import tuya_cuenta

    a = tuya_cuenta.id_terminal()
    assert len(a) == 44 and tuya_cuenta.id_terminal() == a


def test_luz_apagada_no_manda_ya_esta_bien():
    from home import itv

    avisados = {"encendida:light.x": "«X» lleva 3 h encendida"}
    assert itv.avisos_al_momento({"puntos": [], "apartados": []}, avisados) == [] and avisados == {}


def test_orden_red_del_motor_es_python_valido():
    """La orden que se le manda al motor tenía una llave de más y fallaba siempre: se compila de verdad,
    y con un motor de mentira da lo que hace falta."""
    import json
    import sys
    import types

    from home import motor_hass

    codigo = motor_hass.ORDEN_RED.replace("PUERTO", str(motor_hass.PUERTO))
    compile(codigo, "orden", "exec")
    falso = types.ModuleType("homeassistant.components.http.config")
    falso.HTTP_STORAGE_SCHEMA = lambda d: {**d, "ssl_profile": "intermediate_v6"}
    falso.STORAGE_VERSION, falso.STORAGE_MINOR_VERSION = 3, 2
    for n in ("homeassistant", "homeassistant.components", "homeassistant.components.http"):
        sys.modules.setdefault(n, types.ModuleType(n))
    sys.modules["homeassistant.components.http.config"] = falso
    import contextlib
    import io
    salida = io.StringIO()
    try:
        with contextlib.redirect_stdout(salida):
            exec(codigo, {})
    finally:
        for n in ("homeassistant.components.http.config", "homeassistant.components.http", "homeassistant.components",
                  "homeassistant"):
            sys.modules.pop(n, None)
    d = json.loads(salida.getvalue())
    assert d["server_host"] == ["127.0.0.1"] and d["server_port"] == motor_hass.PUERTO and d["_v"] == [3, 2]


def test_formulario_del_motor_legible(tmp_path, monkeypatch):
    """Volver a entrar en Tuya sin la pantalla de HASS: el paso del motor sale con sus textos y su QR."""
    import json

    from home import motor_hass

    monkeypatch.setattr(motor_hass, "cfg", lambda: tmp_path)
    t = tmp_path / "custom_components" / "tuya" / "translations"
    t.mkdir(parents=True)
    t.joinpath("es.json").write_text(json.dumps({"config": {"step": {"scan": {
        "title": "Escanea", "description": "Usa la app {app}"}}, "error": {"login_error": "No entra"}}}), encoding="utf-8")
    p = motor_hass._paso_legible({"type": "form", "flow_id": "f1", "handler": "tuya", "step_id": "scan",
                                  "description_placeholders": {"app": "Smart Life"}, "errors": {"base": "login_error"},
                                  "data_schema": [{"name": "QR", "selector": {"qr_code": {"data": "tuyaSmart--qrLogin?token=x"}}}]})
    assert p["titulo"] == "Escanea" and p["texto"] == "Usa la app Smart Life" and p["errores"] == ["No entra"]
    assert p["campos"][0]["tipo"] == "qr" and p["campos"][0]["qr"].startswith("data:image/svg+xml")
    assert motor_hass._paso_legible({"type": "abort", "handler": "tuya", "reason": "reauth_successful"})["tipo"] == "hecho"


def test_motor_nuevo_que_no_arranca_vuelve_al_de_antes(tmp_path, monkeypatch):
    """Actualizar el motor: si la versión nueva no conecta, se vuelve a la de antes, sola."""
    from home import config, motor_hass

    monkeypatch.setattr(config, "RAIZ", tmp_path)
    (tmp_path / "motor_version.txt").write_text("2026.12.2")
    monkeypatch.setattr(motor_hass, "ultima_version", lambda: "2027.1.0")
    puestas = []
    monkeypatch.setattr(motor_hass, "_instalar", lambda v: (puestas.append(v), (True, ""))[1])
    monkeypatch.setattr(motor_hass.time, "sleep", lambda s: None)

    class Falso:
        conectado = False
        _parar = __import__("threading").Event()
        def parar(self): pass
        def arrancar(self): pass

    r = motor_hass.actualizar(Falso(), lambda t: None)
    assert not r["ok"] and puestas == ["2027.1.0", "2026.12.2"] and motor_hass.version() == "2026.12.2"




def test_orden_escrita_hace_pregunta_y_no_adivina(casa):
    """«enciende la luz del recibidor» se hace; «apaga la luz» con dos luces pregunta cuál;
    con la elegida se hace; una frase con «cuando» no se hace (es una auto)."""
    from home import orden_escrita
    from home.escritas import Escritas

    if not Escritas.disponible():
        import pytest
        pytest.skip("sin el motor de frases")
    r = orden_escrita.hacer(casa, "enciende la luz del recibidor")
    assert r["ok"] and r["hecho"] == ["Encender «Luz recibidor»"], r
    assert ("switch.luz_recibidor", "turn_on") in casa.prov.hechas
    assert r["aparatos"][0]["estado"] == "on"
    r = orden_escrita.hacer(casa, "apaga la luz")
    assert r.get("pregunta") and {o["id"] for o in r["opciones"]} == {"switch.luz_recibidor", "switch.luz_salon"}, r
    r = orden_escrita.hacer(casa, "apaga la luz", elegido="switch.luz_salon")
    assert r["ok"] and r["hecho"] == ["Apagar «Luz salón»"], r
    assert ("switch.luz_salon", "turn_off") in casa.prov.hechas
    # como en una casa de verdad: una sola «light» y las demás luces son relés → «apaga la luz» pregunta igual
    casa.desde_directo("light.canal_1", {"state": "on", "attributes": {"friendly_name": "Luz alcoba"}}, "falsa")
    antes = len(casa.prov.hechas)
    r = orden_escrita.hacer(casa, "apaga la luz")
    assert r.get("pregunta") and {"light.canal_1", "switch.luz_salon", "switch.luz_recibidor"} <= {o["id"] for o in r["opciones"]}, r
    assert len(casa.prov.hechas) == antes, "preguntar no debe tocar nada"
    r = orden_escrita.hacer(casa, "cuando se mueva el pir del recibidor enciende la luz del recibidor")
    assert not r["ok"] and "auto" in r["error"]


def test_ventilador_con_forma_de_luz_no_es_luz(casa):
    """Un canal «light» que se llama «Ventilador …» no sale en la lista del apagón."""
    from home import apagon
    from home.salir import es_luz_de_verdad

    casa.desde_directo("light.canal_1", {"state": "on", "attributes": {"friendly_name": "Ventilador alcoba"}}, "falsa")
    casa.desde_directo("light.lampara_mesa", {"state": "on", "attributes": {"friendly_name": "Lámpara mesa"}}, "falsa")
    ids = {c["id"] for c in apagon.candidatos(casa)}
    assert "light.canal_1" not in ids and "light.lampara_mesa" in ids and "switch.luz_salon" in ids
    assert not es_luz_de_verdad("light.x", "Extractor baño") and es_luz_de_verdad("switch.x", "luz cocina")
    assert not es_luz_de_verdad("switch.horno", "Horno")


def test_me_voy_de_casa_no_afirma_lo_que_va_por_mando(casa):
    """Lo que va por mando a distancia no contesta: no se dice «está encendido», se dice que no se sabe."""
    from home import salir

    casa.desde_directo("switch.ventilador_ir", {"state": "on", "attributes": {"friendly_name": "ventilador techo", "assumed_state": True}}, "falsa")
    casa.desde_directo("switch.enchufe_real", {"state": "on", "attributes": {"friendly_name": "Enchufe tele"}}, "falsa")
    panel = {"views": [{"cards": [{"type": "entities", "entities": ["switch.ventilador_ir", "switch.enchufe_real"]}]}]}
    t = {p["id"]: p for p in salir.revisar(casa, panel)["puntos"]}
    assert "está encendid" not in t["switch.ventilador_ir"]["texto"] and "mando" in t["switch.ventilador_ir"]["texto"]
    assert t["switch.ventilador_ir"]["boton"] == "Apagar" and not t["switch.ventilador_ir"]["todo"]
    assert t["switch.enchufe_real"]["texto"] == "Enchufe tele está encendido"


def test_leer_historial_por_tipo_y_por_aparato(tmp_path, monkeypatch):
    import time as _t

    from home import config as C
    from home.historial import Historial

    monkeypatch.setattr(C, "DATOS", tmp_path)
    h, ahora = Historial(), _t.time()
    h.cambio("sensor.a", {"state": "1"}, {"state": "2"}, ahora - 50)
    h.cambio("sensor.ab", {"state": "1"}, {"state": "3"}, ahora - 40)
    h.orden("switch.x", "turn_on", None, "panel", ahora - 30)
    assert [e["e"] for e in h.leer(ahora - 100, tipos={"c"})] == ["sensor.a", "sensor.ab"]
    assert [e["e"] for e in h.leer(ahora - 100, eids={"sensor.a"})] == ["sensor.a"]
    assert [e["k"] for e in h.leer(ahora - 100, tipos={"o"})] == ["o"] and len(list(h.leer(ahora - 100))) == 3


def test_apagon_por_interruptor_de_la_red(casa):
    """El diferencial abierto es un apagón aunque siga midiendo tensión del lado de la calle."""
    from home.apagon import Apagon

    casa.estados["sensor.red_v"] = {"state": "233", "attributes": {"unit_of_measurement": "V"}}
    casa.estados["switch.diferencial"] = {"state": "on", "attributes": {"friendly_name": "Diferencial"}}
    casa.estados["climate.aire"] = {"state": "heat", "attributes": {"friendly_name": "Aire"}}
    hechas = []
    casa.accion = lambda eid, que, **k: hechas.append((eid, que))
    a = Apagon(casa, {"sensor_red": "sensor.red_v", "interruptor_red": "switch.diferencial", "segundos": 2,
                      "apagar": "todos los aires y luces", "minutos_vuelta": 0})
    a.paso(1000.0)
    assert not a.hay_apagon
    casa.estados["switch.diferencial"]["state"] = "off"
    a.paso(1010.0); a.paso(1013.0)
    assert a.hay_apagon and ("climate.aire", "turn_off") in hechas
    casa.estados["switch.diferencial"]["state"] = "on"
    a.paso(1020.0); a.paso(1030.0)
    assert not a.hay_apagon


def test_apagon_al_volver_solo_las_luces(casa):
    from home.apagon import Apagon

    casa.estados["switch.diferencial"] = {"state": "off", "attributes": {"friendly_name": "Diferencial"}}
    casa.estados["climate.aire"] = {"state": "heat", "attributes": {"friendly_name": "Aire"}}
    casa.estados["light.salon"] = {"state": "on", "attributes": {"friendly_name": "Luz salón"}}
    hechas = []
    casa.accion = lambda eid, que, **k: hechas.append((eid, que))
    a = Apagon(casa, {"interruptor_red": "switch.diferencial", "segundos": 2, "apagar": "todos los aires y luces",
                      "reencender": "solo las luces", "minutos_vuelta": 0})
    a.paso(1000.0); a.paso(1003.0)
    assert ("climate.aire", "turn_off") in hechas and ("light.salon", "turn_off") in hechas
    casa.estados["switch.diferencial"]["state"] = "on"
    a.paso(1010.0); a.paso(1020.0)
    assert not a.hay_apagon and ("light.salon", "turn_on") in hechas and ("climate.aire", "turn_on") not in hechas


def test_pulso_reciente_saca_el_movimiento_de_la_historia(tmp_path):
    """«Neuronas»: al pulsar un canal sale lo último que pasó, no «Esperando actividad…»."""
    import time as _t
    from home import pulso

    class H:
        def leer_atras(self, hasta=None, desde=0.0):
            ahora = _t.time()
            yield {"t": ahora - 5, "k": "c", "e": "sensor.temperatura", "v": "21", "a": "20"}
            yield {"t": ahora - 10, "k": "c", "e": "binary_sensor.pir", "v": "on", "a": "off"}
            yield {"t": ahora - 20, "k": "auto", "r": "automation.x", "n": "luz al pasar", "m": "pir → on", "si": True}
            yield {"t": ahora - 30, "k": "auto", "r": "automation.y", "n": "no salta", "m": "", "si": False}
            yield {"t": ahora - 40, "k": "c", "e": "binary_sensor.puerta", "v": "off", "a": "on"}
            yield {"t": ahora - 50, "k": "c", "e": "switch.luz", "v": "on", "a": "off"}

    class C:
        historial = H()
        _a = {"binary_sensor.pir": ("Pir recibidor", {"device_class": "occupancy"}),
              "binary_sensor.puerta": ("Puerta", {"device_class": "door"}),
              "switch.luz": ("Luz", {}), "sensor.temperatura": ("Temperatura", {"unit_of_measurement": "°C"})}

        def vista(self, eid):
            n, a = self._a[eid]
            return {"nombre": n, "attrs": a}

    r = pulso.reciente(C())
    assert [(x["canal"], x["nombre"], x["detalle"]) for x in r] == [
        ("movimiento", "Pir recibidor", "Actividad detectada"), ("autos", "luz al pasar", "pir → on"),
        ("movimiento", "Puerta", "Cierre detectado"), ("dispositivos", "Luz", "Activado")]


def test_pulso_reciente_con_historia_que_solo_lee_hacia_delante():
    import time as _t
    from home import pulso

    class H:
        def leer(self, desde, hasta=None, eids=None, tipos=None):
            ahora = _t.time()
            for hace in (5000, 300, 20):
                t = ahora - hace
                if desde <= t <= (hasta or ahora + 1):
                    yield {"t": t, "k": "c", "e": "binary_sensor.pir", "v": "on" if hace != 300 else "off", "a": ""}

    class C:
        historial = H()

        def vista(self, eid):
            return {"nombre": "Pir", "attrs": {"device_class": "motion"}}

    r = pulso.reciente(C())
    assert [x["detalle"] for x in r] == ["Actividad detectada", "Sensor en reposo", "Actividad detectada"]
    assert r[0]["t"] > r[1]["t"] > r[2]["t"]
