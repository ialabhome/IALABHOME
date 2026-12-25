"""Aparatos de la red de casa que traen su propia página web: Shelly, Tasmota, WLED…

Tres cosas, todas por la red de casa y sin nube:
1. buscar(): mira qué hay en la red con página web y reconoce las familias conocidas por sus
   respuestas públicas y documentadas (Shelly /shelly y /rpc, Tasmota /cm, WLED /json).
2. RedLocal: el proveedor del motor; lee cada pocos segundos y manda las órdenes.
3. Grabadora («enséñale el botón»): para cualquier otro aparato con página. IALABHOME abre la
   página del aparato a través de un puerto suyo, apunta lo que el navegador le pide al aparato
   mientras tú pulsas ENCENDER y APAGAR, y te propone esas peticiones como interruptor o botón.
   Nada se guarda sin que lo pruebes y pulses Guardar.
"""
from __future__ import annotations

import base64
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import threading
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Callable

from . import config, ensenar

AGENTE = "IALABHOME/1.0"
FAMILIAS = {"shelly1": "Shelly (1.ª generación)", "shelly2": "Shelly (Plus, Pro, Gen3…)", "tasmota": "Tasmota",
            "wled": "WLED (tiras LED)", "esphome": "ESPHome", "web": "Aparato con página web"}


def slug(texto: str) -> str:
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_") or "aparato"


# --- HTTP con usuario y clave (Basic de Shelly 1 / Tasmota, Digest SHA-256 de Shelly Plus) -----------

class ErrorAparato(Exception):
    pass


def _digest(cabecera: str, metodo: str, ruta: str, usuario: str, clave: str) -> str:
    campos = dict(re.findall(r'(\w+)="?([^",]*)"?', cabecera))
    alg = campos.get("algorithm", "MD5").upper()
    h = (lambda s: hashlib.sha256(s.encode()).hexdigest()) if alg.startswith("SHA-256") else (lambda s: hashlib.md5(s.encode()).hexdigest())
    cnonce, nc = uuid.uuid4().hex[:16], "00000001"
    ha1, ha2 = h(f"{usuario}:{campos.get('realm', '')}:{clave}"), h(f"{metodo}:{ruta}")
    qop = "auth" if "auth" in campos.get("qop", "").split(",") else ""
    resp = h(f"{ha1}:{campos.get('nonce', '')}:{nc}:{cnonce}:{qop}:{ha2}") if qop else h(f"{ha1}:{campos.get('nonce', '')}:{ha2}")
    partes = [f'username="{usuario}"', f'realm="{campos.get("realm", "")}"', f'nonce="{campos.get("nonce", "")}"',
              f'uri="{ruta}"', f'response="{resp}"', f"algorithm={campos.get('algorithm', 'MD5')}"]
    if qop:
        partes += [f"qop={qop}", f"nc={nc}", f'cnonce="{cnonce}"']
    if campos.get("opaque"):
        partes.append(f'opaque="{campos["opaque"]}"')
    return "Digest " + ", ".join(partes)


def pedir(url: str, metodo: str = "GET", cuerpo: bytes | None = None, cabeceras: dict | None = None,
          usuario: str = "", clave: str = "", espera: float = 3.0) -> tuple[int, bytes, dict]:
    """Una petición HTTP; si el aparato pide usuario, reintenta con Basic o Digest."""
    cab = {"User-Agent": AGENTE, **(cabeceras or {})}
    for intento in range(2):
        req = urllib.request.Request(url, data=cuerpo, method=metodo, headers=cab)
        try:
            with urllib.request.urlopen(req, timeout=espera) as r:
                return r.status, r.read(2_000_000), dict(r.headers)
        except urllib.error.HTTPError as e:
            if e.code == 401 and intento == 0 and clave:
                pide = e.headers.get("WWW-Authenticate", "")
                if pide.lower().startswith("digest"):
                    u = urllib.parse.urlsplit(url)
                    cab["Authorization"] = _digest(pide, metodo, u.path + (f"?{u.query}" if u.query else ""), usuario or "admin", clave)
                else:
                    cab["Authorization"] = "Basic " + base64.b64encode(f"{usuario or 'admin'}:{clave}".encode()).decode()
                continue
            if e.code == 401:
                raise ErrorAparato("pide usuario y contraseña") from e
            return e.code, e.read(200_000), dict(e.headers)
        except (urllib.error.URLError, OSError, http.client.HTTPException) as e:
            raise ErrorAparato(f"no contesta ({getattr(e, 'reason', e)})") from e
    raise ErrorAparato("usuario o contraseña incorrectos")


def _json(ip: str, ruta: str, cfg: dict | None = None, espera: float = 3.0, metodo: str = "GET", cuerpo=None):
    cfg = cfg or {}
    datos = json.dumps(cuerpo).encode() if cuerpo is not None else None
    cod, txt, _ = pedir(f"http://{ip}{ruta}", metodo, datos, {"Content-Type": "application/json"} if datos else None,
                        cfg.get("usuario", ""), cfg.get("clave", ""), espera)
    if cod != 200:
        raise ErrorAparato(f"contesta {cod} a {ruta}")
    try:
        return json.loads(txt.decode("utf-8", "replace"))
    except ValueError as e:
        raise ErrorAparato(f"{ruta} no es JSON") from e


# --- las familias: qué canales tiene, cómo se leen y cómo se mandan --------------------------------
# Cada canal: {clave, dominio (switch/cover/light/sensor/binary_sensor), nombre, unidad?, clase?}

def _canal(clave, dominio, nombre, unidad=None, clase=None) -> dict:
    c = {"clave": clave, "dominio": dominio, "nombre": nombre}
    if unidad:
        c["unidad"] = unidad
    if clase:
        c["clase"] = clase
    return c


class Shelly1:
    familia = "shelly1"

    @staticmethod
    def describir(ip, cfg, info) -> dict:
        ajustes = _json(ip, "/settings", cfg)
        est = _json(ip, "/status", cfg)
        canales = []
        if ajustes.get("mode") == "roller":
            for i, _ in enumerate(est.get("rollers") or []):
                canales.append(_canal(f"persiana{i}", "cover", f"persiana {i + 1}" if i else "persiana"))
        else:
            for i, r in enumerate(est.get("relays") or []):
                nom = ((ajustes.get("relays") or [{}] * (i + 1))[i] or {}).get("name") or (f"salida {i + 1}" if i else "")
                canales.append(_canal(f"rele{i}", "switch", nom))
        for i, _ in enumerate(est.get("meters") or []):
            canales.append(_canal(f"potencia{i}", "sensor", f"potencia {i + 1}" if i else "potencia", "W", "power"))
        for i, _ in enumerate(est.get("emeters") or []):
            canales.append(_canal(f"potencia{i}", "sensor", f"potencia {i + 1}" if i else "potencia", "W", "power"))
            canales.append(_canal(f"energia{i}", "sensor", f"energía {i + 1}" if i else "energía", "kWh", "energy"))
        if isinstance(est.get("tmp"), dict) and est["tmp"].get("is_valid", True) and "tC" in est["tmp"]:
            canales.append(_canal("temperatura", "sensor", "temperatura", "°C", "temperature"))
        dev = ajustes.get("device") or {}
        return {"modelo": info.get("type") or dev.get("type") or "Shelly", "mac": (info.get("mac") or dev.get("mac") or "").lower(),
                "nombre": ajustes.get("name") or dev.get("hostname") or "", "canales": canales}

    @staticmethod
    def leer(ip, cfg) -> dict:
        est = _json(ip, "/status", cfg)
        v = {}
        for i, r in enumerate(est.get("relays") or []):
            v[f"rele{i}"] = "on" if r.get("ison") else "off"
        for i, r in enumerate(est.get("rollers") or []):
            pos = r.get("current_pos")
            st = r.get("state")
            v[f"persiana{i}"] = ({"open": "opening", "close": "closing"}.get(st) if st in ("open", "close") else
                                 ("closed" if pos == 0 else "open"), {"current_position": pos} if pos is not None else {})
        for i, m in enumerate(est.get("meters") or []):
            v[f"potencia{i}"] = m.get("power")
        for i, m in enumerate(est.get("emeters") or []):
            v[f"potencia{i}"] = m.get("power")
            if m.get("total") is not None:
                v[f"energia{i}"] = round(float(m["total"]) / 1000, 3)
        if isinstance(est.get("tmp"), dict) and "tC" in est["tmp"]:
            v["temperatura"] = est["tmp"]["tC"]
        return v

    @staticmethod
    def mandar(ip, cfg, clave, accion, valor) -> None:
        if clave.startswith("rele"):
            turn = {"turn_on": "on", "turn_off": "off", "toggle": "toggle"}.get(accion)
            if not turn:
                raise ErrorAparato(f"un relé no sabe «{accion}»")
            _json(ip, f"/relay/{clave[4:]}?turn={turn}", cfg)
        elif clave.startswith("persiana"):
            n = clave[8:]
            if accion == "set_cover_position":
                _json(ip, f"/roller/{n}?go=to_pos&roller_pos={int(valor)}", cfg)
            else:
                go = {"open_cover": "open", "close_cover": "close", "stop_cover": "stop"}.get(accion)
                if not go:
                    raise ErrorAparato(f"una persiana no sabe «{accion}»")
                _json(ip, f"/roller/{n}?go={go}", cfg)
        else:
            raise ErrorAparato("eso solo se lee")


class Shelly2:
    """Shelly Plus, Pro, Gen3, Gen4: su API RPC (/rpc/Metodo?parametros)."""
    familia = "shelly2"

    @staticmethod
    def describir(ip, cfg, info) -> dict:
        est = _json(ip, "/rpc/Shelly.GetStatus", cfg)
        try:
            conf = _json(ip, "/rpc/Shelly.GetConfig", cfg)
        except ErrorAparato:
            conf = {}
        canales = []
        for k in sorted(est):
            tipo, _, n = k.partition(":")
            nom = ((conf.get(k) or {}).get("name") or "") if isinstance(conf.get(k), dict) else ""
            d = est[k] if isinstance(est[k], dict) else {}
            sufijo = f" {int(n) + 1}" if n.isdigit() and int(n) else ""
            if tipo == "switch":
                canales.append(_canal(f"switch{n}", "switch", nom or (f"salida{sufijo}".strip() if sufijo else "")))
                if "apower" in d:
                    canales.append(_canal(f"potencia{n}", "sensor", f"{nom or 'potencia'}{sufijo if not nom else ''} potencia".replace("potencia potencia", "potencia"), "W", "power"))
                if isinstance(d.get("aenergy"), dict):
                    canales.append(_canal(f"energia{n}", "sensor", f"energía{sufijo}", "kWh", "energy"))
            elif tipo == "cover":
                canales.append(_canal(f"cover{n}", "cover", nom or f"persiana{sufijo}"))
            elif tipo == "light":
                canales.append(_canal(f"light{n}", "light", nom or f"luz{sufijo}"))
            elif tipo in ("pm1", "em1"):
                canales.append(_canal(f"{tipo}{n}", "sensor", nom or f"potencia{sufijo}", "W", "power"))
            elif tipo == "em":
                canales.append(_canal(f"em{n}", "sensor", nom or f"potencia total{sufijo}", "W", "power"))
            elif tipo == "temperature" and d.get("tC") is not None:
                canales.append(_canal(f"temperatura{n}", "sensor", nom or f"temperatura{sufijo}", "°C", "temperature"))
            elif tipo == "humidity" and d.get("rh") is not None:
                canales.append(_canal(f"humedad{n}", "sensor", nom or f"humedad{sufijo}", "%", "humidity"))
            elif tipo == "input" and isinstance(d.get("state"), bool):
                canales.append(_canal(f"entrada{n}", "binary_sensor", nom or f"entrada{sufijo}"))
        sys_conf = (conf.get("sys") or {}).get("device") or {}
        return {"modelo": info.get("model") or info.get("app") or "Shelly", "mac": (info.get("mac") or "").lower(),
                "nombre": info.get("name") or sys_conf.get("name") or "", "canales": canales}

    @staticmethod
    def leer(ip, cfg) -> dict:
        est = _json(ip, "/rpc/Shelly.GetStatus", cfg)
        v = {}
        for k, d in est.items():
            if not isinstance(d, dict):
                continue
            tipo, _, n = k.partition(":")
            if tipo == "switch":
                v[f"switch{n}"] = "on" if d.get("output") else "off"
                if "apower" in d:
                    v[f"potencia{n}"] = d.get("apower")
                if isinstance(d.get("aenergy"), dict):
                    v[f"energia{n}"] = round(float(d["aenergy"].get("total") or 0) / 1000, 3)
            elif tipo == "cover":
                pos = d.get("current_pos")
                st = {"open": "open", "closed": "closed", "opening": "opening", "closing": "closing"}.get(d.get("state"))
                if st is None:
                    st = "closed" if pos == 0 else "open"
                v[f"cover{n}"] = (st, {"current_position": pos} if pos is not None else {})
            elif tipo == "light":
                attrs = {"brightness": round(d["brightness"] * 255 / 100)} if d.get("brightness") is not None else {}
                v[f"light{n}"] = ("on" if d.get("output") else "off", attrs)
            elif tipo in ("pm1", "em1"):
                v[f"{tipo}{n}"] = d.get("apower", d.get("act_power"))
            elif tipo == "em":
                v[f"em{n}"] = d.get("total_act_power")
            elif tipo == "temperature":
                v[f"temperatura{n}"] = d.get("tC")
            elif tipo == "humidity":
                v[f"humedad{n}"] = d.get("rh")
            elif tipo == "input" and isinstance(d.get("state"), bool):
                v[f"entrada{n}"] = "on" if d["state"] else "off"
        return v

    @staticmethod
    def mandar(ip, cfg, clave, accion, valor) -> None:
        m = re.fullmatch(r"(switch|cover|light)(\d+)", clave)
        if not m:
            raise ErrorAparato("eso solo se lee")
        tipo, n = m.groups()
        if tipo in ("switch", "light"):
            obj = "Switch" if tipo == "switch" else "Light"
            if accion == "toggle":
                _json(ip, f"/rpc/{obj}.Toggle?id={n}", cfg)
            elif accion in ("turn_on", "turn_off"):
                _json(ip, f"/rpc/{obj}.Set?id={n}&on={'true' if accion == 'turn_on' else 'false'}", cfg)
            else:
                raise ErrorAparato(f"no sabe «{accion}»")
        else:
            if accion == "set_cover_position":
                _json(ip, f"/rpc/Cover.GoToPosition?id={n}&pos={int(valor)}", cfg)
            else:
                met = {"open_cover": "Open", "close_cover": "Close", "stop_cover": "Stop"}.get(accion)
                if not met:
                    raise ErrorAparato(f"una persiana no sabe «{accion}»")
                _json(ip, f"/rpc/Cover.{met}?id={n}", cfg)


def _tasmota(ip, cfg, orden: str):
    q = "cmnd=" + urllib.parse.quote(orden)
    if cfg.get("clave"):
        q += "&user=" + urllib.parse.quote(cfg.get("usuario") or "admin") + "&password=" + urllib.parse.quote(cfg["clave"])
    return _json(ip, "/cm?" + q, {})


def _numeros(d: dict, prefijo: str = "") -> dict:
    """Los valores numéricos de StatusSNS de Tasmota (sensores sueltos: DS18B20, AM2301, BME280…)."""
    salida = {}
    for k, v in d.items():
        if isinstance(v, dict):
            salida.update(_numeros(v, f"{prefijo}{k}_"))
        elif isinstance(v, (int, float)) and not isinstance(v, bool):
            salida[f"{prefijo}{k}"] = v
    return salida


_TASMOTA_UNIDAD = {"Temperature": ("°C", "temperature"), "Humidity": ("%", "humidity"), "Pressure": ("hPa", "pressure"),
                   "Power": ("W", "power"), "Total": ("kWh", "energy"), "Today": ("kWh", "energy"), "Voltage": ("V", "voltage"),
                   "Current": ("A", "current"), "Illuminance": ("lx", "illuminance")}


class Tasmota:
    familia = "tasmota"

    @staticmethod
    def describir(ip, cfg, info) -> dict:
        st = info if "StatusSTS" in info else _tasmota(ip, cfg, "Status 0")
        sts = st.get("StatusSTS") or {}
        nombres = (st.get("Status") or {}).get("FriendlyName") or []
        reles = sorted(k for k in sts if re.fullmatch(r"POWER\d*", k))
        canales = []
        for i, k in enumerate(reles):
            nom = nombres[i] if i < len(nombres) and len(reles) > 1 else ""
            canales.append(_canal(k.lower(), "light" if "Dimmer" in sts and len(reles) == 1 else "switch", nom))
        for k, v in _numeros(st.get("StatusSNS") or {}).items():
            if k.startswith("ENERGY_") and k[7:] not in ("Power", "Total", "Today", "Voltage", "Current"):
                continue
            ult = k.rsplit("_", 1)[-1]
            unidad, clase = _TASMOTA_UNIDAD.get(ult, (None, None))
            if unidad is None:
                continue
            nom = {"ENERGY_Power": "potencia", "ENERGY_Total": "energía total", "ENERGY_Today": "energía hoy",
                   "ENERGY_Voltage": "tensión", "ENERGY_Current": "corriente"}.get(k, k.replace("_", " ").lower())
            canales.append(_canal("sns_" + k.lower(), "sensor", nom, unidad, clase))
        stat = st.get("Status") or {}
        red = st.get("StatusNET") or {}
        return {"modelo": "Tasmota " + str((st.get("StatusFWR") or {}).get("Version", "")).split("(")[0],
                "mac": str(red.get("Mac") or "").lower(), "nombre": stat.get("DeviceName") or (nombres[0] if nombres else ""),
                "canales": canales}

    @staticmethod
    def leer(ip, cfg) -> dict:
        st = _tasmota(ip, cfg, "Status 0")
        sts = st.get("StatusSTS") or {}
        v = {}
        for k, x in sts.items():
            if re.fullmatch(r"POWER\d*", k):
                attrs = {"brightness": round(sts["Dimmer"] * 255 / 100)} if isinstance(sts.get("Dimmer"), (int, float)) else {}
                v[k.lower()] = ("on" if str(x).upper() == "ON" else "off", attrs)
        for k, x in _numeros(st.get("StatusSNS") or {}).items():
            v["sns_" + k.lower()] = x
        return v

    @staticmethod
    def mandar(ip, cfg, clave, accion, valor) -> None:
        if not clave.startswith("power"):
            raise ErrorAparato("eso solo se lee")
        que = {"turn_on": "On", "turn_off": "Off", "toggle": "Toggle"}.get(accion)
        if not que:
            raise ErrorAparato(f"no sabe «{accion}»")
        _tasmota(ip, cfg, f"{clave.capitalize()} {que}")


class Wled:
    familia = "wled"

    @staticmethod
    def describir(ip, cfg, info) -> dict:
        return {"modelo": f"WLED {info.get('ver', '')} · {(info.get('leds') or {}).get('count', '?')} LED",
                "mac": ":".join(re.findall("..", str(info.get("mac") or "").lower())) if info.get("mac") else "",
                "nombre": info.get("name") or "", "canales": [_canal("luz", "light", "")]}

    @staticmethod
    def leer(ip, cfg) -> dict:
        st = _json(ip, "/json/state", cfg)
        return {"luz": ("on" if st.get("on") else "off", {"brightness": st.get("bri")})}

    @staticmethod
    def mandar(ip, cfg, clave, accion, valor) -> None:
        cuerpo = {"turn_on": {"on": True}, "turn_off": {"on": False}, "toggle": {"on": "t"}}.get(accion)
        if cuerpo is None:
            raise ErrorAparato(f"no sabe «{accion}»")
        _json(ip, "/json/state", cfg, metodo="POST", cuerpo=cuerpo)


CLASES = {c.familia: c for c in (Shelly1, Shelly2, Tasmota, Wled)}


def _ultimo_numero(texto: str) -> int | None:
    m = re.search(r"(\d+)(?!.*\d)", str(texto or ""))
    return int(m.group(1)) if m and len(m.group(1)) <= 2 else None


def emparejar(canales: list[dict], hass: list[dict]) -> list[tuple[dict, str]]:
    """Cada canal de IALABHOME con su entidad de Home Assistant, solo cuando no hay duda:
    uno y uno del mismo tipo (y clase, en los sensores), o el mismo número de salida."""
    sal, usadas = [], set()
    for c in canales:
        mismos = [h for h in hass if h.get("dominio") == c["dominio"] and h["entity_id"] not in usadas
                  and (c["dominio"] != "sensor" or (h.get("clase") or "") == (c.get("clase") or ""))]
        hermanos = [x for x in canales if x["dominio"] == c["dominio"] and x.get("clase") == c.get("clase")]
        elegida = None
        if len(mismos) == 1 and len(hermanos) == 1:
            elegida = mismos[0]
        else:
            n = _ultimo_numero(c["clave"])
            por_numero = [h for h in mismos if n is not None and _ultimo_numero(h.get("unico")) == n]
            if len(por_numero) == 1:
                elegida = por_numero[0]
        if elegida:
            usadas.add(elegida["entity_id"])
            sal.append((c, elegida["entity_id"]))
    return sal


# --- reconocer y buscar -------------------------------------------------------------------------

def _titulo(html: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.I | re.S)
    return re.sub(r"\s+", " ", m.group(1)).strip()[:60] if m else ""


def _abierto(ip: str, puerto: int, espera: float) -> bool:
    try:
        with socket.create_connection((ip, puerto), timeout=espera):
            return True
    except OSError:
        return False


def identificar(ip: str, cfg: dict | None = None, espera: float = 2.5) -> dict:
    """Qué es lo que hay en esa IP. Solo lee: preguntas que cada familia publica en su documentación."""
    cfg = cfg or {}
    base = {"ip": ip, "familia": "", "modelo": "", "mac": "", "nombre": "", "canales": [], "nota": ""}
    try:
        cod, txt, _ = pedir(f"http://{ip}/shelly", espera=espera)
        if cod == 200:
            info = json.loads(txt)
            if isinstance(info, dict) and ("gen" in info or "type" in info):
                clase = Shelly2 if info.get("gen", 1) >= 2 else Shelly1
                if (info.get("auth_en") or info.get("auth")) and not cfg.get("clave"):
                    return {**base, "familia": clase.familia, "modelo": info.get("model") or info.get("type") or "Shelly",
                            "mac": str(info.get("mac") or "").lower(), "pide_clave": True,
                            "nota": "Tiene contraseña: escríbela para que IALABHOME pueda entrar."}
                return {**base, "familia": clase.familia, **clase.describir(ip, cfg, info)}
    except (ErrorAparato, ValueError):
        pass
    try:
        info = _json(ip, "/json/info", cfg, espera)
        if isinstance(info, dict) and (info.get("brand") == "WLED" or "leds" in info):
            return {**base, "familia": "wled", **Wled.describir(ip, cfg, info)}
    except (ErrorAparato, ValueError):
        pass
    try:
        st = _tasmota(ip, cfg, "Status 0")
        if isinstance(st, dict) and ("Status" in st or "StatusSTS" in st):
            return {**base, "familia": "tasmota", **Tasmota.describir(ip, cfg, st)}
        if isinstance(st, dict) and "WARNING" in st:          # Tasmota con contraseña web
            return {**base, "familia": "tasmota", "modelo": "Tasmota", "pide_clave": True,
                    "nota": "Tiene contraseña: escríbela para que IALABHOME pueda entrar."}
    except (ErrorAparato, ValueError):
        pass
    try:
        cod, txt, cab = pedir(f"http://{ip}/", espera=espera)
        html = txt.decode("utf-8", "replace")
        if _abierto(ip, 6053, 0.6):
            return {**base, "familia": "esphome", "modelo": "ESPHome", "nombre": _titulo(html),
                    "nota": "ESPHome: actívale MQTT en su configuración (mqtt: broker: la IP de IALABHOME) y sus "
                            "aparatos aparecen solos. O usa «Enséñale el dispositivo» con su página."}
        return {**base, "familia": "web", "modelo": cab.get("Server", "") or "página web", "nombre": _titulo(html),
                "nota": "No es de ninguna familia que IALABHOME conozca. Puedes enseñarle sus botones."}
    except ErrorAparato as exc:
        if "usuario" in str(exc):
            return {**base, "familia": "web", "modelo": "página con contraseña",
                    "nota": "Pide usuario y contraseña. Puedes enseñarle sus botones igualmente: entrarás con su contraseña."}
        return {**base, "nota": str(exc)}


def ips_propias() -> list[str]:
    from .inversor import ips_propias as _ips
    return _ips()


def buscar(ips: list[str] | None = None, espera: float = 0.4, excluir: set[str] | None = None) -> list[dict]:
    """Recorre la red de casa (/24) buscando aparatos con página web y los reconoce."""
    propias = set(ips_propias())
    if ips is None:
        ips = []
        for p in propias:
            ips += [str(h) for h in ipaddress.ip_network(f"{p}/24", strict=False).hosts()]
    ips = [i for i in dict.fromkeys(ips) if i not in propias and i not in (excluir or set())]
    with ThreadPoolExecutor(64) as ex:
        abiertos = [ip for ip, ok in zip(ips, ex.map(lambda i: _abierto(i, 80, espera), ips)) if ok]
    with ThreadPoolExecutor(16) as ex:
        hallados = list(ex.map(identificar, abiertos))
    orden = {"shelly2": 0, "shelly1": 0, "tasmota": 1, "wled": 2, "esphome": 3, "web": 4, "": 5}
    return sorted((h for h in hallados if h["familia"]), key=lambda h: (orden.get(h["familia"], 9), ipaddress.ip_address(h["ip"])))


def ips_conocidas(carpeta: Path | None = None) -> set[str]:
    """Las IP que IALABHOME ya usa en alguna integración (inversores, cámaras, Broadlink, Tuya, estación,
    aparatos y funciones enseñadas…): se sacan de sus ficheros de datos, sin lista fija."""
    carpeta = carpeta or config.DATOS
    ips: set[str] = set()
    for f in carpeta.glob("*.json"):
        try:
            if f.stat().st_size > 3_000_000 or f.name in ("estados.json", "autos_historial.json"):
                continue
            ips |= set(re.findall(r"(?<![\d.])(?:\d{1,3}\.){3}\d{1,3}(?![\d.])", f.read_text(encoding="utf-8", errors="replace")))
        except OSError:
            continue
    return {i for i in ips if not i.startswith(("127.", "0.", "255.")) and not i.endswith(".255")}


_CAMARA = re.compile(r"netsurveillance|dvr|nvr|ipcam|ip camera|webcam|network camera|hikvision|dahua|xmeye|surveillance", re.I)


def es_camara(ip: str, onvif: set[str] | None = None, titulo: str = "") -> bool:
    """Una cámara o grabador: contesta a ONVIF, tiene vídeo RTSP (554) o el puerto de los grabadores
    (34567 XMEye, 37777 Dahua), o su página lo dice. Esas van al menú Cámaras."""
    host = ip.split(":")[0]
    if host in (onvif or set()) or _CAMARA.search(titulo or ""):
        return True
    return any(_abierto(host, p, 0.5) for p in config.avanzado("puertos_camara"))


# --- «Enséñale el dispositivo»: la grabadora -----------------------------------------------------------

_ESTATICO = re.compile(r"\.(js|css|png|jpe?g|gif|ico|svg|woff2?|ttf|map|html?)$", re.I)
_SIN_COPIAR = {"host", "connection", "keep-alive", "accept-encoding", "content-length", "transfer-encoding",
               "upgrade", "proxy-connection", "te"}


def _firma(p: dict) -> str:
    return f"{p['metodo']} {p['ruta']} {p.get('cuerpo', '')}"


class Grabadora:
    """Un puerto de IALABHOME que hace de pasarela hacia la página del aparato y apunta lo que pasa por ella."""

    VIDA = 15 * 60

    def __init__(self, ip: str, puerto: int = 80, escuchar: int = 0, protegido: str | None = None) -> None:
        self.ip, self.puerto = ip, int(puerto or 80)
        self.protegido = protegido          # motivo si es un equipo de red: solo se mira
        self.id = uuid.uuid4().hex[:10]
        self.peticiones: list[dict] = []
        self.marcas: list[tuple[int, str]] = []      # (orden, paso: on / off / press / valor:… / opcion:…)
        self._n = 0                                  # contador: el orden en que pasan las cosas (el reloj va a saltos)
        self.creada = time.time()
        self._cerrojo = threading.Lock()
        grab = self

        class Pasarela(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *a):  # noqa: D401 - silencio
                pass

            def _pasar(self):
                largo = int(self.headers.get("Content-Length") or 0)
                cuerpo = self.rfile.read(largo) if largo else None
                if grab.protegido and not ensenar.permitido_en_equipo_red(self.command, self.path, (cuerpo or b"")[:4000].decode("utf-8", "replace")):
                    aviso = (f"IALABHOME: {grab.ip} es un equipo de red ({grab.protegido}). Mientras se enseña, "
                             "solo se deja mirar: no se cambia nada.").encode()
                    self.send_response(403)
                    self.send_header("Content-Type", "text/plain; charset=utf-8")
                    self.send_header("Content-Length", str(len(aviso)))
                    self.end_headers()
                    self.wfile.write(aviso)
                    grab._apuntar(self.command, self.path, cuerpo, {}, 403)
                    return
                cab = {k: v for k, v in self.headers.items() if k.lower() not in _SIN_COPIAR}
                cab["Host"] = f"{grab.ip}:{grab.puerto}" if grab.puerto != 80 else grab.ip
                for k in ("Referer", "Origin"):
                    if k in cab:
                        cab[k] = re.sub(r"^https?://[^/]+", f"http://{cab['Host']}", cab[k])
                try:
                    con = http.client.HTTPConnection(grab.ip, grab.puerto, timeout=8)
                    con.request(self.command, self.path, body=cuerpo, headers=cab)
                    r = con.getresponse()
                    datos = r.read()
                    estado, cab_r = r.status, r.getheaders()
                    con.close()
                except OSError as exc:
                    datos, estado, cab_r = f"IALABHOME: el aparato no contesta ({exc})".encode(), 502, [("Content-Type", "text/plain; charset=utf-8")]
                grab._apuntar(self.command, self.path, cuerpo, cab, estado, datos, dict(cab_r).get("Content-Type") or dict(cab_r).get("content-type") or "")
                self.send_response(estado)
                for k, v in cab_r:
                    if k.lower() in ("transfer-encoding", "connection", "content-length", "keep-alive"):
                        continue
                    if k.lower() == "location":
                        v = re.sub(rf"^https?://{re.escape(grab.ip)}(:\d+)?", "", v) or "/"
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(datos)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(datos)

            do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = _pasar

        self.servidor = ThreadingHTTPServer(("0.0.0.0", escuchar), Pasarela)
        self.servidor.daemon_threads = True
        self.puerto_local = self.servidor.server_address[1]
        threading.Thread(target=self.servidor.serve_forever, name=f"grabadora-{self.id}", daemon=True).start()
        t = threading.Timer(self.VIDA, self.parar)
        t.daemon = True
        t.start()

    def _apuntar(self, metodo, ruta, cuerpo, cab, estado, respuesta: bytes | None = None, tipo: str = "") -> None:
        txt = ""
        if cuerpo:
            try:
                txt = cuerpo.decode("utf-8")
            except UnicodeDecodeError:
                txt = "b64:" + base64.b64encode(cuerpo).decode()
        utiles = {k: v for k, v in cab.items() if k.lower() in ("content-type", "authorization", "cookie")}
        with self._cerrojo:
            texto = ""
            if respuesta and 200 <= estado < 300 and not _ESTATICO.search(urllib.parse.urlsplit(ruta).path) \
                    and re.search(r"json|xml|text|javascript", tipo or "text", re.I):
                texto = respuesta[:60000].decode("utf-8", "replace")
            self._n += 1
            self.peticiones.append({"t": time.time(), "n": self._n, "metodo": metodo, "ruta": ruta, "cuerpo": txt[:4000],
                                    "cabeceras": utiles, "estado": estado, "texto": texto})
            del self.peticiones[:-500]

    def marcar(self, paso: str) -> None:
        with self._cerrojo:
            self._n += 1
            self.marcas.append((self._n, paso))

    def candidatas(self) -> dict[str, list[dict]]:
        """Para cada paso marcado: las peticiones que solo aparecieron después de pulsar ese botón.

        Fuera: lo estático (páginas, scripts, imágenes) y lo que la página pide sola cada pocos
        segundos (sale antes de marcar o en más de un paso)."""
        with self._cerrojo:
            pets = [p for p in self.peticiones if not (p["metodo"] == "GET" and (_ESTATICO.search(urllib.parse.urlsplit(p["ruta"]).path)
                                                                                  or p["ruta"] in ("/", "")))]
            marcas = list(self.marcas)
        if not marcas:
            return {}
        tramos: dict[str, list[dict]] = {}
        base_firmas = {_firma(p) for p in pets if p["n"] < marcas[0][0]}
        for i, (n0, paso) in enumerate(marcas):
            n1 = marcas[i + 1][0] if i + 1 < len(marcas) else float("inf")
            tramos[paso] = [p for p in pets if n0 < p["n"] < n1 and 200 <= p["estado"] < 400]
        cuenta: dict[str, int] = {}
        for lista in tramos.values():
            for f in {_firma(p) for p in lista}:
                cuenta[f] = cuenta.get(f, 0) + 1
        salida = {}
        for paso, lista in tramos.items():
            vistas, buenas = set(), []
            for p in lista:
                f = _firma(p)
                if f in base_firmas or cuenta.get(f, 0) > 1 or f in vistas:
                    continue
                vistas.add(f)
                buenas.append({k: p[k] for k in ("metodo", "ruta", "cuerpo", "cabeceras")})
            buenas.sort(key=lambda p: (p["metodo"] == "GET" and "?" not in p["ruta"]))   # POST y GET con parámetros primero
            salida[paso] = buenas[:6]
        return salida

    def respuestas(self) -> list[dict]:
        """Las respuestas del aparato con texto (JSON, XML, texto), para buscar datos en ellas."""
        with self._cerrojo:
            return [{**self.peticion_completa(p), "texto": p["texto"]} for p in self.peticiones if p.get("texto")][-200:]

    def peticion_completa(self, p: dict) -> dict:
        return {"ip": self.ip, "puerto": self.puerto, **{k: p.get(k) for k in ("metodo", "ruta", "cuerpo", "cabeceras")}}

    def parar(self) -> None:
        try:
            self.servidor.shutdown()
            self.servidor.server_close()
        except OSError:
            pass


def repetir(p: dict, espera: float = 5.0) -> tuple[int, str]:
    """Manda otra vez una petición aprendida, tal como la mandó la página del aparato."""
    motivo = ensenar.motivo_prohibido(p)
    if motivo:
        raise ErrorAparato(motivo)
    cuerpo = p.get("cuerpo") or ""
    datos = base64.b64decode(cuerpo[4:]) if cuerpo.startswith("b64:") else (cuerpo.encode() if cuerpo else None)
    puerto = int(p.get("puerto") or 80)
    url = f"http://{p['ip']}{'' if puerto == 80 else f':{puerto}'}{p['ruta']}"
    metodo = str(p.get("metodo") or "GET").upper()
    if metodo not in ("GET", "POST", "PUT", "PATCH", "DELETE"):
        raise ErrorAparato(f"método «{metodo}» no permitido")
    cod, txt, _ = pedir(url, metodo, datos, dict(p.get("cabeceras") or {}), espera=espera)
    if cod >= 400:
        raise ErrorAparato(f"el aparato contesta {cod}")
    return cod, txt[:300].decode("utf-8", "replace")


def leer_fuente(f: dict, espera: float = 5.0):
    """Un dato aprendido, leído ahora del aparato (número o texto; None si ya no sale)."""
    if str(f.get("metodo") or "GET").upper() not in ("GET", "POST"):
        raise ErrorAparato("solo se leen datos con GET o POST")
    puerto = int(f.get("puerto") or 80)
    url = f"http://{f['ip']}{'' if puerto == 80 else f':{puerto}'}{f['ruta']}"
    cuerpo = f.get("cuerpo") or ""
    datos = base64.b64decode(cuerpo[4:]) if cuerpo.startswith("b64:") else (cuerpo.encode() if cuerpo else None)
    cod, txt, _ = pedir(url, str(f.get("metodo") or "GET").upper(), datos, dict(f.get("cabeceras") or {}), espera=espera)
    if cod >= 400:
        raise ErrorAparato(f"el aparato contesta {cod}")
    return ensenar.extraer(txt.decode("utf-8", "replace"), f)


# --- el proveedor del motor ----------------------------------------------------------------------

class RedLocal:
    """Lee los aparatos añadidos cada pocos segundos y les manda las órdenes de las autos y las tarjetas."""

    cada = 5.0

    def __init__(self, casa, secretos=None, fichero: Path | None = None) -> None:
        self.casa, self.secretos = casa, secretos
        self._fichero = fichero or (config.DATOS / "red_local.json")
        self.aparatos: dict[str, dict] = {}     # id -> {id, ip, familia, nombre, modelo, mac, canales, usuario}
        self.botones: dict[str, dict] = {}      # eid -> {id, tipo, nombre, peticiones{on/off/press}}
        self.entidad: dict[str, tuple[str, str]] = {}   # eid -> (aparato, canal)
        self.ok: dict[str, bool] = {}
        self.fallos: dict[str, int] = {}
        self.grabadoras: dict[str, Grabadora] = {}
        self._buscando_ip: dict[str, float] = {}
        self._parar = False
        self._cerrojo = threading.Lock()

    # --- fichero
    def cargar(self) -> int:
        try:
            d = json.loads(self._fichero.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        self.aparatos = {a["id"]: a for a in d.get("aparatos") or [] if isinstance(a, dict) and a.get("id")}
        self.botones = {b["id"]: b for b in d.get("botones") or [] if isinstance(b, dict) and b.get("id")}
        for aid in self.aparatos:
            self._sembrar(aid)
        for eid in self.botones:
            self._sembrar_boton(eid)
        return len(self.aparatos) + len(self.botones)

    def _escribir(self) -> None:
        self._fichero.parent.mkdir(parents=True, exist_ok=True)
        tmp = self._fichero.with_suffix(".tmp")
        tmp.write_text(json.dumps({"aparatos": list(self.aparatos.values()), "botones": list(self.botones.values())},
                                  ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self._fichero)
        try:
            os.chmod(self._fichero, 0o600)     # puede llevar la cookie o el usuario de alguna página
        except OSError:
            pass

    def _cfg(self, a: dict) -> dict:
        clave = (self.secretos.get(f"red.{a['id']}") if self.secretos is not None else "") or ""
        return {"usuario": a.get("usuario", ""), "clave": clave}

    # --- añadir y quitar aparatos reconocidos
    def anadir(self, ip: str, nombre: str = "", usuario: str = "", clave: str = "") -> dict:
        host, _, pto = ip.strip().partition(":")          # «192.168.1.20» o, si su página no va en el 80, «…:8080»
        ip = str(ipaddress.ip_address(host)) + (f":{int(pto)}" if pto else "")
        info = identificar(ip, {"usuario": usuario, "clave": clave})
        if info["familia"] not in CLASES:
            raise ValueError(info.get("nota") or "no es un aparato que IALABHOME sepa manejar solo: enséñale el botón")
        if info.get("pide_clave"):
            raise ValueError("ese aparato pide contraseña: escríbela")
        if not info["canales"]:
            raise ValueError("lo reconozco, pero no tiene nada que leer ni mandar")
        for a in self.aparatos.values():
            if (info["mac"] and a.get("mac") == info["mac"]) or a["ip"] == ip:
                raise ValueError(f"ya está añadido como «{a['nombre']}»")
        nombre = (nombre or info["nombre"] or info["modelo"] or ip).strip()
        aid = slug(nombre)
        while aid in self.aparatos:
            aid += "_2"
        a = {"id": aid, "ip": ip, "familia": info["familia"], "nombre": nombre, "modelo": info["modelo"],
             "mac": info["mac"], "canales": info["canales"], "usuario": usuario}
        if clave and self.secretos is not None:
            self.secretos.set(f"red.{aid}", clave)
        with self._cerrojo:
            self.aparatos[aid] = a
            self._escribir()
        ents = self._sembrar(aid)
        self.leer_uno(aid)
        self.casa.log(f"RED · «{nombre}» añadido ({FAMILIAS[a['familia']]}, {len(ents)} entidades)")
        return {"id": aid, "entidades": ents}

    def traer_pendientes(self, fichero: Path | None = None) -> int:
        """Los aparatos que venían de Home Assistant (Shelly, WLED, Tasmota): se añaden solos por su IP,
        con los entity_id que tenían allí. Los que no contestan se vuelven a probar en el próximo arranque."""
        f = fichero or (config.DATOS / "red_pendiente.json")
        try:
            lista = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return 0
        quedan, puestos = [], 0
        for p in lista if isinstance(lista, list) else []:
            ip = str(p.get("ip") or "")
            clave = (self.secretos.get(f"red.pendiente.{ip}") if self.secretos is not None else "") or ""
            try:
                info = identificar(ip, {"usuario": p.get("usuario", ""), "clave": clave})
                if info.get("familia") in CLASES and info.get("canales"):
                    for c, eid in emparejar(info["canales"], p.get("hass") or []):
                        try:
                            self.casa.asignar_id("red", f"{info.get('mac') or ip}:{c['clave']}", eid)
                        except Exception:  # noqa: BLE001
                            pass
                self.anadir(ip, p.get("nombre") or "", p.get("usuario", ""), clave)
                puestos += 1
            except ValueError as exc:
                if "ya está añadido" not in str(exc):
                    quedan.append(p)
                    self.casa.log(f"RED · «{p.get('nombre') or ip}» aún no: {exc}")
                    continue
            except Exception as exc:  # noqa: BLE001 - apagado, sin red...
                quedan.append(p)
                self.casa.log(f"RED · «{p.get('nombre') or ip}» no contesta; lo pruebo en el próximo arranque ({exc})")
                continue
            if self.secretos is not None:
                self.secretos.delete(f"red.pendiente.{ip}")
        if quedan:
            f.write_text(json.dumps(quedan, ensure_ascii=False, indent=1), encoding="utf-8")
        else:
            f.unlink(missing_ok=True)
        return puestos

    def quitar(self, ident: str) -> None:
        with self._cerrojo:
            if ident in self.aparatos:
                a = self.aparatos.pop(ident)
                for eid in [e for e, (x, _) in self.entidad.items() if x == ident]:
                    self.entidad.pop(eid, None)
                    self.casa.estados.pop(eid, None)
                if self.secretos is not None:
                    self.secretos.delete(f"red.{ident}")
            elif ident in self.botones:
                a = self.botones.pop(ident)
                self.casa.estados.pop(ident, None)
            else:
                raise ValueError(f"«{ident}» no existe")
            self._escribir()
        self.casa.log(f"RED · «{a['nombre']}» quitado")

    def _eid(self, a: dict, c: dict) -> str:
        unico = f"{a.get('mac') or a['ip']}:{c['clave']}"
        solo = sum(1 for x in a["canales"] if x["dominio"] == c["dominio"]) == 1
        cola = "" if (solo and c["dominio"] != "sensor") else "_" + slug(c["nombre"] or c["clave"])
        propuesto = f"{c['dominio']}.{slug(a['nombre'])}{cola}"
        try:
            return self.casa.asignar_id("red", unico, propuesto)
        except Exception:  # noqa: BLE001 - en las pruebas sin registro
            return propuesto

    def _sembrar(self, aid: str) -> list[str]:
        a = self.aparatos[aid]
        ents = []
        for c in a["canales"]:
            eid = self._eid(a, c)
            self.entidad[eid] = (aid, c["clave"])
            nombre = f"{a['nombre']} {c['nombre']}".strip() if c["nombre"] else a["nombre"]
            attrs = {"friendly_name": nombre}
            if c.get("unidad"):
                attrs["unit_of_measurement"] = c["unidad"]
            if c.get("clase"):
                attrs["device_class"] = c["clase"]
            if c["dominio"] == "cover":
                attrs["supported_features"] = 15
            if eid not in self.casa.estados:
                self.casa.desde_directo(eid, {"state": "unavailable", "attributes": attrs}, "red")
            else:
                self.casa.desde_directo(eid, {"state": self.casa.estados[eid].get("state"), "attributes": attrs}, "red")
            ents.append(eid)
        return ents

    # --- leer
    def leer_uno(self, aid: str) -> bool:
        a = self.aparatos.get(aid)
        if not a:
            return False
        clase = CLASES[a["familia"]]
        try:
            valores = clase.leer(a["ip"], self._cfg(a))
        except Exception as exc:  # noqa: BLE001 - un aparato que no contesta no para a los demás
            self.fallos[aid] = self.fallos.get(aid, 0) + 1
            if self.ok.get(aid, True) and self.fallos[aid] >= 3:
                self.casa.log(f"RED · «{a['nombre']}» ({a['ip']}) no contesta: {exc}")
                self.ok[aid] = False
                for eid, (x, _) in self.entidad.items():
                    if x == aid:
                        self.casa.desde_directo(eid, {"state": "unavailable", "attributes": {}}, "red")
                self._buscar_ip_nueva(aid)
            return False
        if not self.ok.get(aid, False):
            self.casa.log(f"RED · «{a['nombre']}» leyendo directo ({a['ip']})")
        self.ok[aid], self.fallos[aid] = True, 0
        for eid, (x, clave) in list(self.entidad.items()):
            if x != aid or clave not in valores or valores[clave] is None:
                continue
            v = valores[clave]
            estado, attrs = v if isinstance(v, tuple) else (v, {})
            if isinstance(estado, float):
                estado = round(estado, 3)
            self.casa.desde_directo(eid, {"state": estado, "attributes": attrs}, "red")
        return True

    def _buscar_ip_nueva(self, aid: str) -> None:
        """Si el router le dio otra IP, se busca por su MAC (como mucho cada 10 minutos)."""
        a = self.aparatos[aid]
        if not a.get("mac") or time.time() - self._buscando_ip.get(aid, 0) < 600:
            return
        self._buscando_ip[aid] = time.time()

        def trabajo():
            for h in buscar(excluir={x["ip"] for x in self.aparatos.values()}):
                if h.get("mac") == a["mac"]:
                    viejo, a["ip"] = a["ip"], h["ip"]
                    with self._cerrojo:
                        self._escribir()
                    self.casa.log(f"RED · «{a['nombre']}» ha cambiado de IP: {viejo} → {h['ip']}")
                    return

        threading.Thread(target=trabajo, name=f"red-ip-{aid}", daemon=True).start()

    def arrancar(self) -> None:
        def bucle():
            ultimo_datos = 0.0
            while not self._parar:
                for aid in list(self.aparatos):
                    self.leer_uno(aid)
                if time.time() - ultimo_datos >= 30:          # los datos enseñados, cada 30 s
                    ultimo_datos = time.time()
                    for eid, b in list(self.botones.items()):
                        if b.get("tipo") == "dato":
                            self.leer_dato(eid)
                for gid, g in list(self.grabadoras.items()):
                    if time.time() - g.creada > Grabadora.VIDA:
                        self.grabadoras.pop(gid, None)
                time.sleep(self.cada)

        threading.Thread(target=bucle, name="red-local", daemon=True).start()

    # --- motor
    def tiene(self, eid: str) -> bool:
        return eid in self.entidad or eid in self.botones

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        if eid in self.botones:
            return self._mandar_boton(eid, accion, valor)
        aid, clave = self.entidad[eid]
        a = self.aparatos[aid]
        CLASES[a["familia"]].mandar(a["ip"], self._cfg(a), clave, accion, valor)
        t = threading.Timer(0.6, self.leer_uno, args=(aid,))
        t.daemon = True
        t.start()     # que la pantalla vea el cambio enseguida
        return a["ip"]

    # --- funciones enseñadas («Enséñale el dispositivo»)
    # tipo -> dominio de la entidad que sale
    TIPOS = {"interruptor": "switch", "boton": "button", "numero": "number", "selector": "select", "dato": "sensor"}

    def protegido(self, ip: str, puerto: int = 80) -> str | None:
        """Si ese aparato es un equipo de red (solo lectura): el motivo."""
        host = ip.split(":")[0]
        extra = set(str(x) for x in (config.leer().get("red_protegidos") or []))
        titulo = servidor = ""
        try:
            cod, txt, cab = pedir(f"http://{host}{'' if int(puerto or 80) == 80 else f':{puerto}'}/", espera=2.0)
            titulo, servidor = _titulo(txt.decode("utf-8", "replace")), cab.get("Server", "")
        except ErrorAparato:
            pass
        return ensenar.equipo_de_red(host, titulo, servidor, extra)

    def guardar_boton(self, datos: dict) -> str:
        """Guarda una función enseñada como entidad: interruptor, botón, número, selector o dato."""
        tipo = str(datos.get("tipo") or "")
        if tipo not in self.TIPOS:
            raise ValueError("tipo: interruptor, botón, número, selector o dato")
        nombre = str(datos.get("nombre") or "").strip()
        if not nombre:
            raise ValueError("ponle un nombre")
        f: dict = {"tipo": tipo, "nombre": nombre, "dispositivo": str(datos.get("dispositivo") or "").strip()}
        if tipo in ("interruptor", "boton"):
            peticiones = {k: v for k, v in dict(datos.get("peticiones") or {}).items() if k in ("on", "off", "press") and v}
            necesarias = ("on",) if tipo == "interruptor" else ("press",)
            if any(k not in peticiones for k in necesarias):
                raise ValueError("falta enseñarle: " + ", ".join(necesarias))
            f["peticiones"] = peticiones
            ordenes = list(peticiones.values())
        elif tipo == "numero":
            t = dict(datos.get("plantilla") or {})
            if "{valor}" not in f"{t.get('ruta', '')}{t.get('cuerpo', '')}":
                raise ValueError("falta deducir dónde va el valor: enséñale dos valores distintos")
            mn, mx = float(datos.get("min", 0)), float(datos.get("max", 100))
            if mn >= mx:
                raise ValueError("el mínimo tiene que ser menor que el máximo")
            f.update(plantilla=t, min=mn, max=mx, paso=float(datos.get("paso") or 1), unidad=str(datos.get("unidad") or ""))
            ordenes = [t]
        elif tipo == "selector":
            ops = {str(k).strip(): v for k, v in dict(datos.get("opciones") or {}).items() if str(k).strip() and v}
            if len(ops) < 2:
                raise ValueError("enséñale al menos dos opciones")
            f["opciones"] = ops
            ordenes = list(ops.values())
        else:
            fu = dict(datos.get("fuente") or {})
            if not fu.get("ruta") or fu.get("forma") not in ("json", "xml", "texto"):
                raise ValueError("falta encontrar el dato en lo que contesta el aparato")
            f.update(fuente=fu, unidad=str(datos.get("unidad") or ""), clase=str(datos.get("clase") or ""))
            ordenes = []
        for p in ordenes + ([f["fuente"]] if tipo == "dato" else []):
            ipaddress.ip_address(str(p.get("ip")).split(":")[0])
            if not str(p.get("ruta", "")).startswith("/"):
                raise ValueError("petición no válida")
            motivo = ensenar.motivo_prohibido(p)
            if motivo:
                raise ValueError(motivo)
        if ordenes:
            motivo = self.protegido(str(ordenes[0]["ip"]), int(ordenes[0].get("puerto") or 80))
            if motivo:
                raise ValueError(f"no se guardan órdenes para ese aparato: {motivo}. De él solo se aprenden datos.")
        eid = str(datos.get("id") or "")
        if not eid:
            base = f"{self.TIPOS[tipo]}.{slug((f['dispositivo'] + ' ' + nombre).strip())}"
            eid, n = base, 2
            while eid in self.casa.estados or eid in self.botones:
                eid, n = f"{base}_{n}", n + 1
        elif eid not in self.botones:
            raise ValueError(f"«{eid}» no existe")
        f["id"] = eid
        with self._cerrojo:
            self.botones[eid] = f
            self._escribir()
        self._sembrar_boton(eid)
        if tipo == "dato":
            self.leer_dato(eid)
        self.casa.log(f"RED · función enseñada «{nombre}» guardada ({tipo} → {eid})")
        return eid

    def _sembrar_boton(self, eid: str) -> None:
        b = self.botones[eid]
        tipo = b.get("tipo", "interruptor")
        previo = (self.casa.estados.get(eid) or {}).get("state")
        nombre = f"{b.get('dispositivo', '')} {b['nombre']}".strip()
        attrs: dict = {"friendly_name": nombre}
        if tipo in ("interruptor", "boton", "numero", "selector"):
            attrs["assumed_state"] = True
        if tipo == "numero":
            attrs.update(min=b["min"], max=b["max"], step=b.get("paso", 1), mode="box")
        if tipo == "selector":
            attrs["options"] = list(b["opciones"])
        if b.get("unidad"):
            attrs["unit_of_measurement"] = b["unidad"]
        if b.get("clase"):
            attrs["device_class"] = b["clase"]
        inicial = {"interruptor": "off"}.get(tipo, "unknown")
        self.casa.desde_directo(eid, {"state": previo or inicial, "attributes": attrs}, "red")

    def _mandar_boton(self, eid: str, accion: str, valor=None) -> str:
        b = self.botones[eid]
        tipo = b.get("tipo", "interruptor")
        if tipo == "interruptor":
            ps = b["peticiones"]
            if accion == "toggle":
                accion = "turn_off" if (self.casa.estados.get(eid) or {}).get("state") == "on" else "turn_on"
            if accion not in ("turn_on", "turn_off"):
                raise ErrorAparato(f"«{b['nombre']}» no sabe «{accion}»")
            p = ps["on"] if accion == "turn_on" else (ps.get("off") or ps["on"])
            nuevo = "on" if accion == "turn_on" else "off"
        elif tipo == "boton":
            if accion not in ("press", "turn_on"):
                raise ErrorAparato(f"«{b['nombre']}» solo se pulsa")
            p, nuevo = b["peticiones"]["press"], time.strftime("%Y-%m-%dT%H:%M:%S")
        elif tipo == "numero":
            if accion != "set_value":
                raise ErrorAparato(f"«{b['nombre']}» solo acepta un valor")
            n = ensenar._num(valor)
            if n is None:
                raise ErrorAparato(f"«{valor}» no es un número")
            n = min(b["max"], max(b["min"], n))
            p, nuevo = ensenar.rellenar(b["plantilla"], n), n
        elif tipo == "selector":
            if accion != "select_option" or str(valor) not in b["opciones"]:
                raise ErrorAparato(f"«{b['nombre']}» tiene estas opciones: {', '.join(b['opciones'])}")
            p, nuevo = b["opciones"][str(valor)], str(valor)
        else:
            raise ErrorAparato(f"«{b['nombre']}» es un dato: solo se lee")
        repetir(p)
        self.casa.desde_directo(eid, {"state": nuevo, "attributes": {}}, "red")
        ip = str(p["ip"])
        t = threading.Timer(1.5, self.leer_datos_de, args=(ip,))    # que se vea el efecto en sus datos
        t.daemon = True
        t.start()
        return ip

    # --- datos enseñados
    def leer_dato(self, eid: str):
        b = self.botones.get(eid)
        if not b or b.get("tipo") != "dato":
            return None
        try:
            v = leer_fuente(b["fuente"])
        except ErrorAparato:
            v = None
        if v is None:
            self.casa.desde_directo(eid, {"state": "unavailable", "attributes": {}}, "red")
        else:
            self.casa.desde_directo(eid, {"state": v, "attributes": {}}, "red")
        return v

    def leer_datos_de(self, ip: str) -> dict:
        """Lee ahora todos los datos enseñados de ese aparato: {eid: valor}."""
        return {eid: self.leer_dato(eid) for eid, b in list(self.botones.items())
                if b.get("tipo") == "dato" and str(b["fuente"].get("ip")) == str(ip)}

    def probar(self, p: dict, valor=None) -> dict:
        """Manda una orden enseñada (con su valor si es una plantilla) y mira si sus datos cambian."""
        motivo = self.protegido(str(p.get("ip")), int(p.get("puerto") or 80))
        if motivo:
            raise ErrorAparato(f"no se manda nada a ese aparato: {motivo}")
        if "{valor}" in f"{p.get('ruta', '')}{p.get('cuerpo', '')}":
            p = ensenar.rellenar(p, valor)
        ip = str(p["ip"])
        antes = self.leer_datos_de(ip)
        cod, txt = repetir(p)
        cambios = []
        if antes:
            time.sleep(2.0)
            despues = self.leer_datos_de(ip)
            cambios = [{"id": e, "nombre": self.botones[e]["nombre"], "antes": antes[e], "ahora": despues.get(e)}
                       for e in antes if antes[e] != despues.get(e)]
        return {"codigo": cod, "respuesta": txt, "datos": len(antes), "cambios": cambios}

    # --- grabadoras
    def empezar_grabar(self, ip: str, puerto: int = 80) -> Grabadora:
        ip = str(ipaddress.ip_address(ip.strip()))
        if not ipaddress.ip_address(ip).is_private:
            raise ValueError("solo aparatos de la red de casa")
        if not _abierto(ip, int(puerto or 80), 2.0):
            raise ValueError(f"{ip} no tiene página web en el puerto {puerto or 80}")
        for gid, g in list(self.grabadoras.items()):      # una a la vez: la anterior se cierra
            g.parar()
            self.grabadoras.pop(gid, None)
        g = Grabadora(ip, puerto, protegido=self.protegido(ip, puerto))
        self.grabadoras[g.id] = g
        self.casa.log(f"RED · enseñando botones de {ip} (pasarela en el puerto {g.puerto_local})")
        return g
