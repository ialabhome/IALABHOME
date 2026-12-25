"""Rutas y ajustes de IALABHOME (todo dentro de la carpeta de la app)."""
from __future__ import annotations

import json
import os
from pathlib import Path

RAIZ = Path(os.environ.get("IALABHOME_RAIZ") or Path(__file__).resolve().parent.parent)
DATOS = Path(os.environ.get("IALABHOME_DATOS") or RAIZ / "datos")
WEB = RAIZ / "web"
CONFIG = DATOS / "config.json"

POR_DEFECTO = {
    "nombre_casa": "Mi casa",
    "puerto": 8124,
    "escuchar_en": "0.0.0.0",
    "mqtt_puerto": 1883,
    "z2m_base": "zigbee2mqtt",
    "ubicacion": {},          # {"lat": …, "lon": …, "zona": "la zona horaria de la casa"}
    "moneda": "€",            # el símbolo con que se enseñan los precios y los ahorros
    "avanzado": {},           # esperas y puertos de búsqueda que la casa ha cambiado (ver AVANZADO)
    "configurada": False,     # False hasta acabar el asistente del primer arranque
    "casa_sin_clave": False,  # True: desde la red de casa se entra sin contraseña (no recomendado)
}


# Lo que antes iba fijo en el programa: cada casa lo puede cambiar en Ajustes → Avanzado.
AVANZADO = {
    "espera_respuesta": 20.0,              # s que se espera a que una luz, un enchufe o un aire hagan caso
    "espera_persiana": 60.0,               # s para una persiana
    "espera_reintento": 8.0,               # s antes de repetir la orden a un Zigbee que no contesta
    "busqueda_espera": 0.4,                # s que se espera a cada aparato al buscar por la red
    "puertos_inversor": [502, 8899],       # dónde se buscan los inversores
    "puertos_camara": [554, 34567, 37777], # dónde se buscan cámaras y grabadores
    "puertos_zigbee": [6638],              # dónde se buscan los coordinadores Zigbee de red
}


def avanzado(clave: str):
    """El valor de un ajuste avanzado: el de la casa si lo ha cambiado y vale; si no, el de fábrica."""
    fabrica = AVANZADO[clave]
    v = (leer().get("avanzado") or {}).get(clave)
    try:
        if isinstance(fabrica, list):
            puertos = [int(x) for x in (v or []) if 0 < int(x) < 65536]
            return puertos or list(fabrica)
        v = float(v)
        return v if v > 0 else fabrica
    except (TypeError, ValueError):
        return list(fabrica) if isinstance(fabrica, list) else fabrica


def zona() -> str:
    """La zona horaria de la casa: la puesta en Ajustes; si no, la del propio PC."""
    z = str((leer().get("ubicacion") or {}).get("zona") or "").strip()
    if z:
        return z
    z = os.environ.get("TZ", "").strip()
    if z and "/" in z:
        return z
    try:
        z = Path("/etc/timezone").read_text(encoding="utf-8").strip()
        if z:
            return z
    except OSError:
        pass
    try:
        destino = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in destino:
            return destino.split("zoneinfo/", 1)[1]
    except OSError:
        pass
    return "UTC"


def moneda() -> str:
    return str(leer().get("moneda") or "€").strip()[:6] or "€"


def leer() -> dict:
    datos = dict(POR_DEFECTO)
    try:
        datos.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return datos


def guardar(datos: dict) -> None:
    DATOS.mkdir(parents=True, exist_ok=True)
    CONFIG.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
