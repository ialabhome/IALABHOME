"""Busca solo el coordinador Zigbee de la casa: un pincho USB o uno de red (los que dan su radio por TCP).

Para cada candidato se le pregunta a la propia radio qué habla, con el saludo que publica cada fabricante
de chip: Z-Stack de Texas Instruments (SYS_PING) o EmberZNet de Silicon Labs (reinicio ASH). Así se sabe
el «adaptador» que necesita Zigbee2MQTT sin preguntárselo a nadie. Los ConBee/RaspBee (deCONZ) se reconocen
por el fabricante del USB. Lo que no contesta pero tiene pinta de coordinador se deja en «auto».
Solo lee: no cambia nada en la radio ni en la red.
"""
from __future__ import annotations

import ipaddress
import os
import socket
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import config

# (vendedor USB, producto USB) → adaptador conocido sin preguntar a la radio; None = hay que preguntarle
USB_CONOCIDOS: dict[tuple[int, int], str | None] = {
    (0x1CF1, 0x0030): "deconz",    # ConBee II
    (0x0403, 0x6015): None,        # FTDI (ConBee I, otros)
    (0x10C4, 0xEA60): None,        # CP210x: Sonoff ZBDongle-P, SLZB-07, muchos más
    (0x1A86, 0x55D4): None,        # CH9102: Sonoff ZBDongle-E
    (0x1A86, 0x7523): None,        # CH340
    (0x0451, 0x16A8): "zstack",    # CC2531
    (0x0451, 0xBEF3): "zstack",    # CC1352/CC2652 LaunchPad
    (0x10C4, 0x8A2A): None,        # HUSBZB-1
    (0x303A, 0x1001): None,        # ESP32 con radio (SMLight)
}
PALABRAS_ZIGBEE = ("zigbee", "zbdongle", "sonoff", "conbee", "slzb", "skyconnect", "zbt", "cc26", "cc13", "efr32",
                   "ember", "zstack", "z-stack", "tube", "zigstar", "uzg")

_ZNP_SALTO = b"\xef"                          # salta el cargador de arranque de las CC2652
_ZNP_PING = b"\xfe\x00\x21\x01\x20"           # SYS_PING
_ZNP_RESP = b"\xfe\x02\x61\x01"
_ASH_RST = b"\x1a\xc0\x38\xbc\x7e"            # CANCEL + RST
_ASH_RSTACK = b"\xc1\x02"                     # RSTACK, versión 2 de ASH


def _znp_ok(datos: bytes) -> bool:
    return _ZNP_RESP in datos


def _ash_ok(datos: bytes) -> bool:
    return _ASH_RSTACK in datos and b"\x7e" in datos[datos.index(_ASH_RSTACK):]   # RSTACK … FLAG


def _leer(recibir, hasta: float) -> bytes:
    junto = b""
    while time.time() < hasta:
        try:
            t = recibir()
        except (OSError, socket.timeout):
            t = b""
        if t:
            junto += t
            if _znp_ok(junto) or _ash_ok(junto):
                break
        else:
            time.sleep(0.05)
    return junto


def _preguntar(abrir) -> str:
    """«zstack», «ember» o «» según conteste la radio. abrir() → (mandar, recibir, cerrar)."""
    for nombre, saludo, espera, ok in (("zstack", (_ZNP_SALTO, _ZNP_PING), 2.0, _znp_ok),
                                       ("ember", (_ASH_RST,), 3.0, _ash_ok)):
        try:
            mandar, recibir, cerrar = abrir()
        except OSError:
            return ""
        try:
            for i, trozo in enumerate(saludo):
                mandar(trozo)
                if i + 1 < len(saludo):
                    time.sleep(0.6)
            if ok(_leer(recibir, time.time() + espera)):
                return nombre
        except OSError:
            pass
        finally:
            try:
                cerrar()
            except OSError:
                pass
    return ""


def _abrir_serie(puerto: str):
    import serial

    def abrir():
        s = serial.Serial(puerto, 115200, timeout=0.2, rtscts=False)
        s.reset_input_buffer()
        return s.write, lambda: s.read(256), s.close
    return abrir


def _abrir_tcp(ip: str, puerto: int):
    def abrir():
        s = socket.create_connection((ip, puerto), timeout=2.0)
        s.settimeout(0.2)
        return s.sendall, lambda: s.recv(256), s.close
    return abrir


def _ruta_estable(dispositivo: str) -> str:
    """En Linux, /dev/serial/by-id/… (no cambia al reenchufar); si no, el que hay."""
    carpeta = Path("/dev/serial/by-id")
    if carpeta.is_dir():
        real = os.path.realpath(dispositivo)
        for e in sorted(carpeta.iterdir()):
            if os.path.realpath(e) == real:
                return str(e)
    return dispositivo


def _en_uso() -> set[str]:
    """El puerto que ya tiene puesto la integración Zigbee activa (Zigbee2MQTT lo tiene abierto)."""
    from . import integraciones

    if not integraciones.activa("zigbee"):
        return set()
    c = str(integraciones.datos("zigbee").get("coordinador") or "")
    if not c or c == "auto":
        return set()
    return {c} if "://" in c else {os.path.realpath(c)}


def _adaptador_en_uso() -> str:
    from . import integraciones

    return str(integraciones.datos("zigbee").get("adaptador") or "auto")


def _por_su_pagina(ip: str) -> tuple[str, str]:
    """(adaptador, nombre) de lo que dice la página del propio coordinador (SLZB, ZigStar/UZG): el chip de su
    radio. Así no hace falta hablarle a la radio. («», «») si no tiene esa página."""
    import json
    import urllib.request

    for ruta in ("/ha_info", "/api?action=0&page=0"):
        try:
            with urllib.request.urlopen(f"http://{ip}{ruta}", timeout=2.0) as r:
                info = json.loads(r.read().decode("utf-8", "replace"))
        except (OSError, ValueError):
            continue
        i = info.get("Info", info) if isinstance(info, dict) else {}
        chip = str(i.get("zb_hw") or i.get("zigbee_hw") or i.get("radio") or "").upper()
        nombre = str(i.get("model") or i.get("hostname") or "").strip()
        if any(x in chip for x in ("CC26", "CC13", "CC25")):
            return "zstack", nombre
        if any(x in chip for x in ("EFR32", "MG21", "MG24", "MG13", "MG12")):
            return "ember", nombre
    return "", ""


def buscar_usb(preguntar=_preguntar) -> list[dict]:
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    hallados = []
    for p in list_ports.comports():
        clave = (p.vid, p.pid) if p.vid is not None else None
        texto = " ".join(str(x or "") for x in (p.description, p.manufacturer, p.product, p.hwid)).lower()
        if clave not in USB_CONOCIDOS and not any(w in texto for w in PALABRAS_ZIGBEE):
            continue
        adaptador = USB_CONOCIDOS.get(clave) if clave else None
        if os.path.realpath(p.device) in _en_uso():      # es el que ya usa Zigbee2MQTT: no se le habla encima
            hallados.append({"tipo": "usb", "coordinador": _ruta_estable(p.device), "adaptador": adaptador or "auto",
                             "nombre": (p.product or p.description or p.device).strip(), "confirmado": True, "en_uso": True})
            continue
        if not adaptador:
            adaptador = preguntar(_abrir_serie(p.device))
        if not adaptador and not any(w in texto for w in PALABRAS_ZIGBEE):
            continue      # un USB-serie cualquiera que no habla Zigbee (un cable, un Arduino…)
        hallados.append({"tipo": "usb", "coordinador": _ruta_estable(p.device), "adaptador": adaptador or "auto",
                         "nombre": (p.product or p.description or p.device).strip(), "confirmado": bool(adaptador)})
    return hallados


def _abierto(ip: str, puerto: int, espera: float) -> bool:
    try:
        with socket.create_connection((ip, puerto), timeout=espera):
            return True
    except OSError:
        return False


def buscar_red(ips: list[str] | None = None, preguntar=_preguntar, pagina=_por_su_pagina) -> list[dict]:
    from .red_local import ips_propias

    puertos = config.avanzado("puertos_zigbee")
    espera = config.avanzado("busqueda_espera")
    propias = set(ips_propias())
    if ips is None:
        ips = [str(h) for p in propias for h in ipaddress.ip_network(f"{p}/24", strict=False).hosts()]
    pares = [(ip, pu) for ip in dict.fromkeys(ips) if ip not in propias for pu in puertos]
    with ThreadPoolExecutor(64) as ex:
        abiertos = [par for par, ok in zip(pares, ex.map(lambda x: _abierto(x[0], x[1], espera), pares)) if ok]
    hallados, en_uso = [], _en_uso()
    for ip, pu in abiertos:
        ruta, nombre = f"tcp://{ip}:{pu}", ""
        if ruta in en_uso:         # ya lo usa Zigbee2MQTT: no se le habla encima
            hallados.append({"tipo": "red", "coordinador": ruta, "adaptador": _adaptador_en_uso(),
                             "nombre": f"Coordinador de red {ip}", "confirmado": True, "en_uso": True})
            continue
        adaptador, nombre = pagina(ip)
        if not adaptador:
            adaptador = preguntar(_abrir_tcp(ip, pu))
        if adaptador:     # por red solo vale si se sabe qué radio es: Zigbee2MQTT lo necesita
            hallados.append({"tipo": "red", "coordinador": ruta, "adaptador": adaptador,
                             "nombre": f"{nombre or 'Coordinador de red'} {ip}", "confirmado": True})
    return hallados


def buscar() -> list[dict]:
    """Todos los coordinadores que hay: primero los USB (no dependen de la red), luego los de red."""
    return buscar_usb() + buscar_red()
