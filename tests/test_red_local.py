"""Aparatos con página propia: Shelly, Shelly Plus con contraseña, Tasmota, WLED y «enséñale el botón»,
todo contra aparatos de mentira en este PC."""
from __future__ import annotations

import http.client
import json
import os
import tempfile
import time

os.environ.setdefault("IALABHOME_DATOS", tempfile.mkdtemp())

import pytest

from home import red_local
from tests.simulador_red import EnchufeSinMarca, Shelly1Falso, ShellyPlusFalso, TasmotaFalso, WledFalso


class CasaFalsa:
    def __init__(self):
        self.estados, self.registro = {}, []

    def desde_directo(self, eid, estado, fuente):
        previo = self.estados.get(eid) or {"attributes": {}}
        self.estados[eid] = {"state": estado["state"], "attributes": {**previo["attributes"], **(estado.get("attributes") or {})}}

    def asignar_id(self, plataforma, unico, propuesto):
        return propuesto

    def log(self, t):
        self.registro.append(t)


class Secretos(dict):
    def set(self, k, v):
        self[k] = v

    def delete(self, k):
        return self.pop(k, None) is not None


@pytest.fixture
def red(tmp_path):
    casa = CasaFalsa()
    return red_local.RedLocal(casa, Secretos(), fichero=tmp_path / "red.json")


def test_reconoce_cada_familia_por_su_pagina():
    aparatos = [Shelly1Falso(), ShellyPlusFalso(), TasmotaFalso(), WledFalso(), EnchufeSinMarca()]
    try:
        s1, sp, ta, wl, otro = (red_local.identificar(a.ip) for a in aparatos)
    finally:
        for a in aparatos:
            a.cerrar()
    assert s1["familia"] == "shelly1" and s1["nombre"] == "Enchufe lavadora" and s1["mac"] == "a4cf12aabbcc"
    assert [c["clave"] for c in s1["canales"]] == ["rele0", "potencia0", "temperatura"]
    assert sp["familia"] == "shelly2" and sp.get("pide_clave")          # sin contraseña no entra
    assert ta["familia"] == "tasmota" and ta["nombre"] == "Enchufe nevera"
    claves_ta = {c["clave"] for c in ta["canales"]}
    assert {"power", "sns_energy_power", "sns_energy_total", "sns_ds18b20_temperature"} <= claves_ta
    assert "sns_energy_factor" not in claves_ta
    assert wl["familia"] == "wled" and wl["canales"][0]["dominio"] == "light" and wl["mac"] == "c4:5b:be:01:02:03"
    assert otro["familia"] == "web" and otro["nombre"] == "Smart Plug X1"


def test_shelly_plus_con_contrasena_digest_lee_y_manda(red):
    sp = ShellyPlusFalso()
    try:
        with pytest.raises(ValueError, match="contraseña"):
            red.anadir(sp.ip, "Termo")
        r = red.anadir(sp.ip, "Termo", clave=ShellyPlusFalso.CLAVE)
        assert set(r["entidades"]) >= {"switch.termo", "cover.termo", "sensor.termo_potencia", "sensor.termo_energia"}
        assert red.secretos["red.termo"] == ShellyPlusFalso.CLAVE
        assert "secreta" not in (red._fichero.read_text(encoding="utf-8"))   # la contraseña no va al fichero
        e = red.casa.estados
        assert e["switch.termo"]["state"] == "off" and e["cover.termo"]["attributes"]["current_position"] == 30
        assert e["sensor.termo_energia"]["state"] == 12.346 and e["sensor.termo_energia"]["attributes"]["unit_of_measurement"] == "kWh"
        assert red.tiene("switch.termo")
        red.mandar("switch.termo", "turn_on")
        red.mandar("cover.termo", "set_cover_position", 75)
        assert sp.salida is True and sp.pos == 75
        red.leer_uno("termo")
        assert e["switch.termo"]["state"] == "on" and e["sensor.termo_potencia"]["state"] == 1800.0
        with pytest.raises(red_local.ErrorAparato):
            red.mandar("sensor.termo_potencia", "turn_on")
    finally:
        sp.cerrar()


def test_shelly1_tasmota_y_wled_se_anaden_leen_y_mandan(red):
    s1, ta, wl = Shelly1Falso(), TasmotaFalso(), WledFalso()
    try:
        red.anadir(s1.ip)
        red.anadir(ta.ip)
        red.anadir(wl.ip)
        with pytest.raises(ValueError, match="ya está"):
            red.anadir(ta.ip)
        e = red.casa.estados
        assert e["switch.enchufe_lavadora"]["state"] == "off"
        assert e["sensor.enchufe_nevera_potencia"]["state"] == 95
        assert e["sensor.enchufe_nevera_ds18b20_temperature"]["attributes"]["unit_of_measurement"] == "°C"
        assert e["light.tira_cocina"]["state"] == "on"
        red.mandar("switch.enchufe_lavadora", "toggle")
        red.mandar("switch.enchufe_nevera", "turn_on")
        red.mandar("light.tira_cocina", "turn_off")
        assert s1.rele is True and ta.power == "ON" and wl.on is False
        for aid in list(red.aparatos):
            assert red.leer_uno(aid)
        assert e["sensor.enchufe_lavadora_potencia"]["state"] == 61.5
        # se recuerda al volver a arrancar
        otra = red_local.RedLocal(CasaFalsa(), red.secretos, fichero=red._fichero)
        assert otra.cargar() == 3 and otra.tiene("light.tira_cocina")
        red.quitar("enchufe_nevera")
        assert "switch.enchufe_nevera" not in red.casa.estados and not red.tiene("switch.enchufe_nevera")
    finally:
        for a in (s1, ta, wl):
            a.cerrar()


def test_un_aparato_desconocido_no_se_anade_solo(red):
    otro = EnchufeSinMarca()
    try:
        with pytest.raises(ValueError, match="enséñale|Enséñale|botones"):
            red.anadir(otro.ip)
    finally:
        otro.cerrar()


def _navegador(puerto: int, metodo: str, ruta: str, cuerpo: dict | None = None) -> int:
    con = http.client.HTTPConnection("127.0.0.1", puerto, timeout=5)
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    con.request(metodo, ruta, body=datos, headers={"Content-Type": "application/json"} if datos else {})
    r = con.getresponse()
    r.read()
    con.close()
    return r.status


def test_ensenale_el_boton_aprende_encender_y_apagar(red):
    aparato = EnchufeSinMarca()
    g = red_local.Grabadora("127.0.0.1", aparato.puerto)
    try:
        p = g.puerto_local
        assert _navegador(p, "GET", "/") == 200            # la página del aparato, a través de IALABHOME
        assert _navegador(p, "GET", "/app.js") == 200
        for _ in range(2):
            _navegador(p, "GET", "/estado")                   # lo que la página pide sola cada segundo
        g.marcar("on")
        _navegador(p, "GET", "/estado")
        _navegador(p, "POST", "/api/rele", {"on": True})      # pulsa ON
        _navegador(p, "GET", "/estado")
        time.sleep(0.01)
        g.marcar("off")
        _navegador(p, "POST", "/api/rele", {"on": False})     # pulsa OFF
        _navegador(p, "GET", "/estado")
        cand = g.candidatas()
        assert [(c["metodo"], c["ruta"], c["cuerpo"]) for c in cand["on"]] == [("POST", "/api/rele", '{"on": true}')]
        assert [(c["metodo"], c["ruta"], c["cuerpo"]) for c in cand["off"]] == [("POST", "/api/rele", '{"on": false}')]
        assert aparato.on is False
        peticiones = {k: g.peticion_completa(v[0]) for k, v in cand.items()}
    finally:
        g.parar()
    try:
        eid = red.guardar_boton({"tipo": "interruptor", "nombre": "Calefactor baño", "peticiones": peticiones})
        assert eid == "switch.calefactor_bano" and red.tiene(eid)
        red.mandar(eid, "turn_on")
        assert aparato.on is True and red.casa.estados[eid]["state"] == "on"
        red.mandar(eid, "toggle")
        assert aparato.on is False and red.casa.estados[eid]["state"] == "off"
        with pytest.raises(ValueError, match="falta"):
            red.guardar_boton({"tipo": "interruptor", "nombre": "x", "peticiones": {"off": peticiones["off"]}})
    finally:
        aparato.cerrar()


def test_la_pasarela_avisa_si_el_aparato_no_contesta():
    g = red_local.Grabadora("127.0.0.1", 9)          # nadie escucha en el puerto 9
    try:
        assert _navegador(g.puerto_local, "GET", "/") == 502
        assert g.candidatas() == {}
    finally:
        g.parar()


def test_repetir_solo_manda_metodos_normales():
    with pytest.raises(red_local.ErrorAparato, match="método"):
        red_local.repetir({"ip": "127.0.0.1", "puerto": 9, "metodo": "CONNECT", "ruta": "/"})


# --- «Enséñale el dispositivo»: valores, datos y equipos de red -----------------------------------

class AireSinMarca:
    """Un aire con página propia: /api/set?temp=<décimas>&modo=<x>, y /api/estado en JSON."""

    def __init__(self, titulo="Aire acondicionado"):
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        import threading
        import urllib.parse as up
        yo = self
        self.temp, self.modo, self.titulo, self.recibidas = 24.0, "frio", titulo, []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _r(self, cod, cuerpo, tipo):
                b = cuerpo.encode()
                self.send_response(cod)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_GET(self):
                u = up.urlsplit(self.path)
                q = dict(up.parse_qsl(u.query))
                yo.recibidas.append(self.path)
                if u.path == "/":
                    return self._r(200, f"<html><title>{yo.titulo}</title></html>", "text/html")
                if u.path == "/api/estado":
                    return self._r(200, json.dumps({"aire": {"consigna": yo.temp * 10, "modo": yo.modo}, "sala": 23.4}), "application/json")
                if u.path == "/api/set":
                    if "temp" in q:
                        yo.temp = int(q["temp"]) / 10
                    if "modo" in q:
                        yo.modo = q["modo"]
                    return self._r(200, '{"ok":true}', "application/json")
                if u.path == "/apply.cgi":
                    return self._r(200, "aplicado", "text/plain")
                return self._r(404, "no", "text/plain")

            def do_POST(self):
                yo.recibidas.append("POST " + self.path)
                return self._r(200, "ok", "text/plain")

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.puerto = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cerrar(self):
        self.srv.shutdown()
        self.srv.server_close()


def test_ensenale_el_dispositivo_valor_selector_y_dato(red):
    from home import ensenar
    aire = AireSinMarca()
    g = red_local.Grabadora("127.0.0.1", aire.puerto)
    try:
        p = g.puerto_local
        _navegador(p, "GET", "/")
        _navegador(p, "GET", "/api/estado")
        g.marcar("valor:22")
        _navegador(p, "GET", "/api/set?temp=220")            # en la página pone 22 °C
        g.marcar("valor:25")
        _navegador(p, "GET", "/api/set?temp=250")            # y luego 25 °C
        g.marcar("opcion:calor")
        _navegador(p, "GET", "/api/set?modo=calor")
        g.marcar("opcion:frío")
        _navegador(p, "GET", "/api/set?modo=frio")
        _navegador(p, "GET", "/api/estado")                  # la página se refresca
        cand = g.candidatas()
        t = ensenar.plantilla_de_candidatas([g.peticion_completa(x) for x in cand["valor:22"]], "22",
                                            [g.peticion_completa(x) for x in cand["valor:25"]], "25")
        assert t["ruta"] == "/api/set?temp={valor}" and t["escala"] == 10
        fuentes = ensenar.buscar_dato(g.respuestas(), "23,4")         # lo que se ve en su página
        assert fuentes and fuentes[0]["camino"] == ["sala"] and fuentes[0]["ahora"] == 23.4
        opciones = {k.split(":", 1)[1]: g.peticion_completa(v[0]) for k, v in cand.items() if k.startswith("opcion:")}
    finally:
        g.parar()
    try:
        num = red.guardar_boton({"tipo": "numero", "nombre": "Temperatura", "dispositivo": "Aire salón", "plantilla": t,
                                 "min": 16, "max": 30, "unidad": "°C"})
        sel = red.guardar_boton({"tipo": "selector", "nombre": "Modo", "dispositivo": "Aire salón", "opciones": opciones})
        dat = red.guardar_boton({"tipo": "dato", "nombre": "Sala", "dispositivo": "Aire salón", "fuente": fuentes[0], "unidad": "°C"})
        assert (num, sel, dat) == ("number.aire_salon_temperatura", "select.aire_salon_modo", "sensor.aire_salon_sala")
        assert red.casa.estados[dat]["state"] == 23.4                  # leído del aparato al guardar
        assert red.casa.estados[sel]["attributes"]["options"] == ["calor", "frío"]
        red.mandar(num, "set_value", 21.5)
        assert aire.temp == 21.5 and red.casa.estados[num]["state"] == 21.5
        red.mandar(num, "set_value", 40)                               # se queda en el máximo
        assert aire.temp == 30
        red.mandar(sel, "select_option", "calor")
        assert aire.modo == "calor"
        with pytest.raises(red_local.ErrorAparato, match="opciones"):
            red.mandar(sel, "select_option", "turbo")
        # comprobar que una orden funciona: el dato del aparato cambia
        dat2 = red.guardar_boton({"tipo": "dato", "nombre": "Consigna", "dispositivo": "Aire salón",
                                  "fuente": {**fuentes[0], "camino": ["aire", "consigna"], "escala": 0.1}})
        r = red.probar(t, 19)
        assert any(c["id"] == dat2 and c["ahora"] == 19.0 for c in r["cambios"])
        # lo que nunca se repite
        with pytest.raises(red_local.ErrorAparato, match="reboot"):
            red_local.repetir({"ip": "127.0.0.1", "puerto": aire.puerto, "metodo": "GET", "ruta": "/cgi/reboot"})
        with pytest.raises(ValueError, match="nunca la repite"):
            red.guardar_boton({"tipo": "boton", "nombre": "x", "peticiones": {"press": {"ip": "127.0.0.1", "puerto": aire.puerto,
                                                                                         "metodo": "POST", "ruta": "/factory_reset"}}})
        # los datos guardados vuelven al cargar
        otra = red_local.RedLocal(red.casa, Secretos(), fichero=red._fichero)
        assert otra.cargar() == 4 and otra.tiene(num) and otra.tiene(dat)
    finally:
        aire.cerrar()


def test_equipo_de_red_solo_se_mira(red):
    router = AireSinMarca(titulo="ASUS RT-AX88U")
    g = red.empezar_grabar("127.0.0.1", router.puerto)
    try:
        assert "ASUS" in (g.protegido or "")
        p = g.puerto_local
        assert _navegador(p, "GET", "/api/estado") == 200            # mirar, sí
        assert _navegador(p, "GET", "/apply.cgi?wl_ssid=x&action=apply") == 403      # cambiar algo, no
        assert _navegador(p, "GET", "/api/set?temp=100") == 403
        assert router.temp == 24.0
        assert _navegador(p, "POST", "/start_apply.htm", {"x": 1}) == 403
        assert _navegador(p, "POST", "/login.cgi", {"u": "a"}) == 200                # entrar con su usuario, sí
        assert not any("start_apply" in x for x in router.recibidas)
        orden = {"ip": "127.0.0.1", "puerto": router.puerto, "metodo": "GET", "ruta": "/api/set?temp=100"}
        with pytest.raises(ValueError, match="equipo de red"):
            red.guardar_boton({"tipo": "boton", "nombre": "Wifi", "peticiones": {"press": orden}})
        with pytest.raises(red_local.ErrorAparato, match="equipo de red"):
            red.probar(orden)
        fuentes = [{"ip": "127.0.0.1", "puerto": router.puerto, "metodo": "GET", "ruta": "/api/estado",
                    "forma": "json", "camino": ["sala"], "escala": 1}]
        assert red.guardar_boton({"tipo": "dato", "nombre": "Algo", "fuente": fuentes[0]}).startswith("sensor.")   # leer, sí
    finally:
        g.parar()
        router.cerrar()
