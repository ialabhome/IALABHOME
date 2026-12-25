"""Aparatos de mentira con su página web: Shelly 1, Shelly Plus (con contraseña Digest SHA-256), Tasmota,
WLED y un enchufe «sin marca» con una página que manda POST /api/rele y se refresca sola."""
from __future__ import annotations

import hashlib
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit


class _Base:
    def __init__(self) -> None:
        self.recibidas: list[tuple[str, str, bytes]] = []
        yo = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _todo(self):
                largo = int(self.headers.get("Content-Length") or 0)
                cuerpo = self.rfile.read(largo) if largo else b""
                yo.recibidas.append((self.command, self.path, cuerpo))
                cod, tipo, datos, extra = yo.contestar(self.command, self.path, cuerpo, self.headers)
                datos = datos if isinstance(datos, bytes) else (json.dumps(datos) if not isinstance(datos, str) else datos).encode()
                self.send_response(cod)
                self.send_header("Content-Type", tipo)
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            do_GET = do_POST = _todo

        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.srv.daemon_threads = True
        self.puerto = self.srv.server_address[1]
        self.ip = f"127.0.0.1:{self.puerto}"
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def cerrar(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()

    def contestar(self, metodo, ruta, cuerpo, cab):
        return 404, "text/plain", "no", None


class Shelly1Falso(_Base):
    def __init__(self) -> None:
        self.rele, self.w = False, 61.5
        super().__init__()

    def contestar(self, metodo, ruta, cuerpo, cab):
        u = urlsplit(ruta)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/shelly":
            return 200, "application/json", {"type": "SHSW-PM", "mac": "A4CF12AABBCC", "auth": False}, None
        if u.path == "/settings":
            return 200, "application/json", {"mode": "relay", "name": "Enchufe lavadora", "relays": [{"name": None}],
                                             "device": {"hostname": "shelly1pm-AABBCC", "mac": "A4CF12AABBCC"}}, None
        if u.path == "/status":
            return 200, "application/json", {"relays": [{"ison": self.rele}], "meters": [{"power": self.w if self.rele else 0}],
                                             "tmp": {"tC": 41.2, "is_valid": True}}, None
        if u.path == "/relay/0":
            self.rele = {"on": True, "off": False, "toggle": not self.rele}[q["turn"]]
            return 200, "application/json", {"ison": self.rele}, None
        return 404, "text/plain", "no", None


class ShellyPlusFalso(_Base):
    """Shelly Plus 1PM con contraseña (Digest SHA-256, usuario admin) y una persiana Plus 2PM a la vez."""

    CLAVE = "secreta"

    def __init__(self) -> None:
        self.salida, self.pos = False, 30
        super().__init__()

    def _autorizado(self, metodo, ruta, cab) -> bool:
        a = cab.get("Authorization") or ""
        if not a.startswith("Digest "):
            return False
        c = dict(re.findall(r'(\w+)="?([^",]*)"?', a))
        h = lambda s: hashlib.sha256(s.encode()).hexdigest()
        ha1, ha2 = h(f"admin:shellyplus1pm-x:{self.CLAVE}"), h(f"{metodo}:{c['uri']}")
        return c["response"] == h(f"{ha1}:{c['nonce']}:{c['nc']}:{c['cnonce']}:{c['qop']}:{ha2}") and c["uri"] == ruta

    def contestar(self, metodo, ruta, cuerpo, cab):
        u = urlsplit(ruta)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/shelly":
            return 200, "application/json", {"name": "Termo", "id": "shellyplus1pm-x", "mac": "B48A0A112233",
                                             "model": "SNSW-001P16EU", "gen": 2, "app": "Plus1PM", "auth_en": True}, None
        if not self._autorizado(metodo, ruta, cab):
            return 401, "application/json", {"code": 401}, {
                "WWW-Authenticate": 'Digest qop="auth", realm="shellyplus1pm-x", nonce="1702", algorithm=SHA-256'}
        if u.path == "/rpc/Shelly.GetStatus":
            return 200, "application/json", {
                "switch:0": {"id": 0, "output": self.salida, "apower": 1800.0 if self.salida else 0.0,
                             "aenergy": {"total": 12345.6}, "temperature": {"tC": 50.1}},
                "cover:0": {"id": 0, "state": "stopped", "current_pos": self.pos},
                "input:0": {"id": 0, "state": False}, "sys": {"uptime": 10}, "wifi": {"rssi": -60}}, None
        if u.path == "/rpc/Shelly.GetConfig":
            return 200, "application/json", {"switch:0": {"name": None}, "cover:0": {"name": "Persiana salón"},
                                             "input:0": {"name": None}, "sys": {"device": {"name": "Termo"}}}, None
        if u.path == "/rpc/Switch.Set":
            self.salida = q["on"] == "true"
            return 200, "application/json", {"was_on": not self.salida}, None
        if u.path == "/rpc/Cover.GoToPosition":
            self.pos = int(q["pos"])
            return 200, "application/json", None, None
        return 404, "application/json", {"code": 404}, None


class TasmotaFalso(_Base):
    def __init__(self) -> None:
        self.power = "OFF"
        super().__init__()

    def contestar(self, metodo, ruta, cuerpo, cab):
        u = urlsplit(ruta)
        if u.path != "/cm":
            return 404, "text/plain", "no", None
        orden = parse_qs(u.query)["cmnd"][0]
        if orden == "Status 0":
            return 200, "application/json", {
                "Status": {"DeviceName": "Enchufe nevera", "FriendlyName": ["Enchufe nevera"]},
                "StatusFWR": {"Version": "14.3.0(release-tasmota)"}, "StatusNET": {"Mac": "84:F3:EB:01:02:03"},
                "StatusSTS": {"POWER": self.power, "Wifi": {"RSSI": 70}},
                "StatusSNS": {"Time": "2026-12-12T10:00:00", "ENERGY": {"Total": 152.3, "Today": 1.2, "Power": 95,
                                                                       "Voltage": 231, "Current": 0.41, "Factor": 0.9},
                              "DS18B20": {"Temperature": 4.5}, "TempUnit": "C"}}, None
        m = re.fullmatch(r"Power1? (On|Off|Toggle)", orden)
        if m:
            self.power = {"On": "ON", "Off": "OFF", "Toggle": "OFF" if self.power == "ON" else "ON"}[m.group(1)]
            return 200, "application/json", {"POWER": self.power}, None
        return 200, "application/json", {"Command": "Unknown"}, None


class WledFalso(_Base):
    def __init__(self) -> None:
        self.on, self.bri = True, 128
        super().__init__()

    def contestar(self, metodo, ruta, cuerpo, cab):
        if ruta == "/json/info":
            return 200, "application/json", {"ver": "0.15.0", "name": "Tira cocina", "brand": "WLED", "mac": "c45bbe010203",
                                             "leds": {"count": 120}}, None
        if ruta == "/json/state" and metodo == "GET":
            return 200, "application/json", {"on": self.on, "bri": self.bri}, None
        if ruta == "/json/state" and metodo == "POST":
            d = json.loads(cuerpo)
            self.on = (not self.on) if d.get("on") == "t" else bool(d.get("on", self.on))
            return 200, "application/json", {"success": True}, None
        return 404, "text/plain", "no", None


PAGINA = """<!DOCTYPE html><html><head><title>Smart Plug X1</title><script src="/app.js"></script></head>
<body><button onclick="poner(true)">ON</button><button onclick="poner(false)">OFF</button></body></html>"""
APP = """function poner(on){fetch('/api/rele',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({on:on})})}
setInterval(()=>fetch('/estado'),1000);"""


class EnchufeSinMarca(_Base):
    """Una página cualquiera: no es Shelly, ni Tasmota, ni WLED. Solo se puede enseñar."""

    def __init__(self) -> None:
        self.on = False
        super().__init__()

    def contestar(self, metodo, ruta, cuerpo, cab):
        if ruta == "/":
            return 200, "text/html; charset=utf-8", PAGINA, None
        if ruta == "/app.js":
            return 200, "application/javascript", APP, None
        if ruta == "/estado":
            return 200, "application/json", {"on": self.on}, None
        if ruta == "/api/rele" and metodo == "POST":
            self.on = bool(json.loads(cuerpo)["on"])
            return 200, "application/json", {"ok": True}, None
        return 404, "text/plain", "no", None
