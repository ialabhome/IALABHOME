"""Puente Hue local: Alexa maneja los aparatos de IALABHOME por voz, sin nube, sin skill y sin pagar.

Los Echo buscan en la red puentes Philips Hue (SSDP, UDP 1900) y les hablan por HTTP en el puerto 80.
IALABHOME contesta como un puente Hue y enseña cada aparato elegido como una «luz»:
- luces, enchufes, interruptores, ventiladores, aires y scripts: encender / apagar;
- luces con brillo: «pon la luz del salón al 40 %»;
- persianas: «abre / cierra la persiana…» y «pon la persiana al 30 %».

Lo que se enseña se elige en Ajustes → Alexa → Aparatos por voz (por defecto, lo que sale en las pestañas
del panel). Los números de cada aparato se guardan en datos/hue.json para que Alexa no los pierda.
Tras cambiar la lista: «Alexa, descubre dispositivos».
"""
from __future__ import annotations

import hashlib
import json
import re
import socket
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .config import DATOS

FICHERO = DATOS / "hue.json"
DOMINIOS = ("light", "switch", "fan", "cover", "climate", "script", "input_boolean", "media_player")
SSDP = ("239.255.255.250", 1900)


def _ip_local() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 9))   # no sale nada: solo para saber la IP propia
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def _leer(fichero: Path) -> dict:
    try:
        d = json.loads(fichero.read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


class PuenteHue:
    def __init__(self, casa, puerto: int = 80, fichero: Path = FICHERO, ip: str | None = None) -> None:
        self.casa, self.puerto, self.fichero = casa, puerto, fichero
        self.ip = ip or _ip_local()
        d = _leer(fichero)
        self.numeros: dict[str, int] = {k: int(v) for k, v in (d.get("numeros") or {}).items()}
        self.elegidos: list[str] | None = d.get("elegidos")      # None = lo del panel
        self.serie = hashlib.md5(f"ialabhome-{self.ip}".encode()).hexdigest()[:12]
        self.bridgeid = (self.serie[:6] + "FFFE" + self.serie[6:]).upper()
        self.ultima_busqueda = 0.0
        self.ok = False
        self.error = ""
        self.ultimas: list[str] = []          # últimas peticiones de los Echo, para ver dónde se corta
        self._http = None

    # ---- qué se enseña
    def del_panel(self) -> list[str]:
        ids: list[str] = []
        panel = getattr(self.casa, "panel", None)
        try:
            if panel is None:
                p = DATOS / "panel.json"
                panel = json.loads(p.read_text(encoding="utf-8")) if p.is_file() else {}
        except (OSError, ValueError):
            panel = {}

        def mirar(x):
            if isinstance(x, dict):
                for k, v in x.items():
                    if k in ("entity", "entity_id") and isinstance(v, str):
                        ids.append(v)
                    else:
                        mirar(v)
            elif isinstance(x, list):
                for v in x:
                    if isinstance(v, str) and re.fullmatch(r"[a-z_]+\.[\w]+", v):
                        ids.append(v)
                    else:
                        mirar(v)
        mirar(panel)
        vistos: list[str] = []
        for e in ids:
            if e.split(".", 1)[0] in DOMINIOS and e in self.casa.estados and e not in vistos:
                vistos.append(e)
        return vistos

    def lista(self) -> list[str]:
        base = self.elegidos if self.elegidos is not None else self.del_panel()
        return [e for e in base if e in self.casa.estados and e.split(".", 1)[0] in DOMINIOS]

    def candidatos(self) -> list[dict]:
        """Todo lo que se puede enseñar, para elegir en la pantalla."""
        elegidos = set(self.lista())
        sal = []
        for e in sorted(self.casa.estados):
            if e.split(".", 1)[0] not in DOMINIOS:
                continue
            v = self.casa.vista(e)
            if v["fuente"] in ("copia", "guardado", "nada"):
                continue
            sal.append({"id": e, "nombre": v["nombre"], "elegido": e in elegidos})
        return sal

    def elegir(self, ids: list[str] | None) -> None:
        self.elegidos = None if ids is None else [str(x) for x in ids]
        self._guardar()

    def _numero(self, eid: str) -> int:
        if eid not in self.numeros:
            self.numeros[eid] = max(self.numeros.values(), default=0) + 1
            self._guardar()
        return self.numeros[eid]

    def _guardar(self) -> None:
        self.fichero.parent.mkdir(parents=True, exist_ok=True)
        self.fichero.write_text(json.dumps({"numeros": self.numeros, "elegidos": self.elegidos}, ensure_ascii=False, indent=1),
                                encoding="utf-8")

    def _eid(self, numero: str) -> str | None:
        for e, n in self.numeros.items():
            if str(n) == str(numero):
                return e
        return None

    # ---- lo que ve Alexa
    def _encendido(self, eid: str) -> bool:
        st = str(self.casa.vista(eid)["estado"])
        dom = eid.split(".", 1)[0]
        if dom == "cover":
            return st in ("open", "opening")
        if dom == "climate":
            return st not in ("off", "unavailable", "unknown", "None")
        return st in ("on", "playing", "heat", "cool", "auto", "dry", "fan_only")

    def _brillo(self, eid: str) -> int:
        v = self.casa.vista(eid)
        a = v["attrs"] or {}
        dom = eid.split(".", 1)[0]
        if dom == "light" and a.get("brightness") is not None:
            return max(1, min(254, int(float(a["brightness"]))))
        if dom == "cover" and a.get("current_position") is not None:
            return max(1, min(254, round(float(a["current_position"]) * 2.54)))
        return 254 if self._encendido(eid) else 1

    def luz(self, eid: str) -> dict:
        v = self.casa.vista(eid)
        n = self._numero(eid)
        return {
            "state": {"on": self._encendido(eid), "bri": self._brillo(eid), "alert": "none", "mode": "homeautomation",
                      "reachable": v["estado"] not in ("unavailable", None)},
            "type": "Dimmable light", "name": str(v["nombre"])[:32], "modelid": "LWB010", "manufacturername": "Philips",
            "productname": "Hue white lamp", "uniqueid": f"00:17:88:01:{n // 65536 % 256:02x}:{n // 256 % 256:02x}:{n % 256:02x}:01-0b",
            "swversion": "1.46.13_r26312", "swupdate": {"state": "noupdates", "lastinstall": "2026-01-01T00:00:00"},
            "capabilities": {"certified": True, "control": {"mindimlevel": 5000, "maxlumen": 800}, "streaming": {"renderer": False, "proxy": False}},
            "config": {"archetype": "classicbulb", "function": "functional", "direction": "omnidirectional"},
        }

    def luces(self) -> dict:
        return {str(self._numero(e)): self.luz(e) for e in self.lista()}

    def mandar(self, eid: str, cambio: dict) -> list:
        dom = eid.split(".", 1)[0]
        hechos = []
        try:
            if "bri" in cambio and dom in ("light", "cover"):
                pct = max(0, min(100, round(int(cambio["bri"]) * 100 / 254)))
                if dom == "light":
                    self.casa.servicio("light", "turn_on", {"entity_id": eid, "brightness": int(cambio["bri"])})
                else:
                    self.casa.servicio("cover", "set_cover_position", {"entity_id": eid, "position": pct})
                hechos.append({"success": {f"/lights/{self._numero(eid)}/state/bri": int(cambio["bri"])}})
            elif "on" in cambio:
                on = bool(cambio["on"])
                if dom == "cover":
                    self.casa.servicio("cover", "open_cover" if on else "close_cover", {"entity_id": eid})
                elif dom == "script":
                    if on:
                        self.casa.servicio("script", "turn_on", {"entity_id": eid})
                elif dom == "media_player":
                    self.casa.servicio("media_player", "turn_on" if on else "turn_off", {"entity_id": eid})
                else:
                    self.casa.servicio(dom, "turn_on" if on else "turn_off", {"entity_id": eid})
            if "on" in cambio:
                hechos.append({"success": {f"/lights/{self._numero(eid)}/state/on": bool(cambio["on"])}})
            self.casa.log(f"ALEXA (voz) · {self.casa.vista(eid)['nombre']}: {cambio}")
        except Exception as exc:  # noqa: BLE001 - Alexa recibe el fallo, IALABHOME sigue
            self.casa.log(f"ALEXA (voz) · no pude con {eid}: {exc}")
            hechos.append({"error": {"type": 901, "address": f"/lights/{self._numero(eid)}", "description": str(exc)}})
        return hechos

    def config(self) -> dict:
        return {"name": "IALABHOME", "datastoreversion": "126", "swversion": "1958077010", "apiversion": "1.56.0",
                "mac": ":".join(self.serie[i:i + 2] for i in range(0, 12, 2)), "bridgeid": self.bridgeid,
                "factorynew": False, "replacesbridgeid": None, "modelid": "BSB002", "ipaddress": self.ip,
                "linkbutton": True, "zigbeechannel": 15, "dhcp": True}

    def descripcion(self) -> str:
        return f"""<?xml version="1.0" encoding="UTF-8" ?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
<specVersion><major>1</major><minor>0</minor></specVersion>
<URLBase>http://{self.ip}:{self.puerto}/</URLBase>
<device>
<deviceType>urn:schemas-upnp-org:device:Basic:1</deviceType>
<friendlyName>IALABHOME ({self.ip})</friendlyName>
<manufacturer>Royal Philips Electronics</manufacturer>
<manufacturerURL>http://www.philips.com</manufacturerURL>
<modelDescription>Philips hue Personal Wireless Lighting</modelDescription>
<modelName>Philips hue bridge 2015</modelName>
<modelNumber>BSB002</modelNumber>
<modelURL>http://www.meethue.com</modelURL>
<serialNumber>{self.serie}</serialNumber>
<UDN>uuid:2f402f80-da50-11e1-9b23-{self.serie}</UDN>
</device>
</root>"""

    # ---- servidores
    def arrancar(self) -> None:
        puente = self

        class Manejador(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, formato, *a):  # noqa: D401 - se apunta, sin ruido en el registro
                puente.ultimas = (puente.ultimas + [time.strftime("%H:%M:%S ") + self.client_address[0] + " " + (formato % a)])[-40:]

            def _enviar(self, cuerpo, tipo="application/json"):
                datos = cuerpo.encode() if isinstance(cuerpo, str) else json.dumps(cuerpo).encode()
                self.send_response(200)
                self.send_header("Content-Type", tipo)
                self.send_header("Content-Length", str(len(datos)))
                self.end_headers()
                self.wfile.write(datos)

            def _cuerpo(self):
                n = int(self.headers.get("Content-Length") or 0)
                try:
                    return json.loads(self.rfile.read(n) or b"{}")
                except ValueError:
                    return {}

            def do_GET(self):
                p = self.path.split("?")[0].rstrip("/")
                partes = [x for x in p.split("/") if x]
                if p in ("/description.xml", "/upnp/description.xml"):
                    return self._enviar(puente.descripcion(), "text/xml")
                if len(partes) >= 1 and partes[0] == "api":
                    puente.ultima_busqueda = time.time()
                    if len(partes) <= 2:
                        if len(partes) == 2 and partes[1] == "config":
                            return self._enviar(puente.config())
                        return self._enviar({"lights": puente.luces(), "config": puente.config(), "groups": {}, "scenes": {},
                                             "rules": {}, "schedules": {}, "sensors": {}, "resourcelinks": {}})
                    if partes[2] == "config":
                        return self._enviar(puente.config())
                    if partes[2] == "lights":
                        if len(partes) == 3:
                            return self._enviar(puente.luces())
                        eid = puente._eid(partes[3])
                        if eid and eid in puente.lista():
                            return self._enviar(puente.luz(eid))
                        return self._enviar([{"error": {"type": 3, "address": f"/lights/{partes[3]}", "description": "resource not available"}}])
                    if partes[2] in ("groups", "scenes", "rules", "schedules", "sensors", "resourcelinks"):
                        return self._enviar({})
                self.send_error(404)

            def do_POST(self):
                p = self.path.split("?")[0].rstrip("/")
                if p == "/api":
                    self._cuerpo()
                    return self._enviar([{"success": {"username": "ialabhomealexa0000000000000000000"}}])
                self.send_error(404)

            def do_PUT(self):
                partes = [x for x in self.path.split("?")[0].split("/") if x]
                if len(partes) == 5 and partes[0] == "api" and partes[2] == "lights" and partes[4] == "state":
                    eid = puente._eid(partes[3])
                    if eid and eid in puente.lista():
                        return self._enviar(puente.mandar(eid, self._cuerpo()))
                    return self._enviar([{"error": {"type": 3, "address": f"/lights/{partes[3]}", "description": "resource not available"}}])
                self.send_error(404)

        try:
            self._http = ThreadingHTTPServer(("0.0.0.0", self.puerto), Manejador)
        except OSError as exc:
            self.error = f"no puedo abrir el puerto {self.puerto}: {exc}"
            self.casa.log(f"ALEXA (voz) · {self.error}")
            return
        self._http.daemon_threads = True
        threading.Thread(target=self._http.serve_forever, name="hue-http", daemon=True).start()
        threading.Thread(target=self._ssdp, name="hue-ssdp", daemon=True).start()
        self.ok = True
        self.casa.log(f"ALEXA (voz) · puente Hue en {self.ip}:{self.puerto} con {len(self.lista())} aparatos")

    def _ssdp(self) -> None:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("", SSDP[1]))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
                         struct.pack("4s4s", socket.inet_aton(SSDP[0]), socket.inet_aton(self.ip)))
        except OSError as exc:
            self.error = f"no puedo escuchar la búsqueda de Alexa (UDP 1900): {exc}"
            self.casa.log(f"ALEXA (voz) · {self.error}")
            return
        while True:
            try:
                datos, quien = s.recvfrom(2048)
            except OSError:
                time.sleep(1)
                continue
            texto = datos.decode("utf-8", "replace")
            if "M-SEARCH" not in texto:
                continue
            st = re.search(r"(?im)^ST:\s*(.+?)\s*$", texto)
            st = (st.group(1) if st else "").lower()
            if st not in ("ssdp:all", "upnp:rootdevice", "urn:schemas-upnp-org:device:basic:1"):
                continue
            puesto = "upnp:rootdevice" if st == "upnp:rootdevice" else "urn:schemas-upnp-org:device:basic:1"
            usn = f"uuid:2f402f80-da50-11e1-9b23-{self.serie}" + ("::upnp:rootdevice" if puesto == "upnp:rootdevice" else "")
            resp = ("HTTP/1.1 200 OK\r\nCACHE-CONTROL: max-age=60\r\nEXT:\r\n"
                    f"LOCATION: http://{self.ip}:{self.puerto}/description.xml\r\n"
                    "SERVER: FreeRTOS/6.0.5, UPnP/1.0, IpBridge/1.17.0\r\n"
                    f"hue-bridgeid: {self.bridgeid}\r\nST: {puesto}\r\nUSN: {usn}\r\n\r\n")
            try:
                time.sleep(0.05)
                s.sendto(resp.encode(), quien)
                self.ultima_busqueda = time.time()
            except OSError:
                pass

    def estado(self) -> dict:
        return {"activo": self.ok, "error": self.error, "ip": self.ip, "puerto": self.puerto,
                "aparatos": len(self.lista()), "por_defecto": self.elegidos is None,
                "ultima_busqueda": self.ultima_busqueda, "ultimas": self.ultimas[-40:]}
