"""Lo último que ha pasado en la casa, por canal, para la página «Neuronas».

La página solo veía lo ocurrido desde que se abría: al pulsar «Movimiento» salía «Esperando actividad…»
aunque los sensores llevaran todo el día saltando. Aquí se saca de la historia que ya guarda la casa.
"""
from __future__ import annotations

import time

MOVIMIENTO = {"motion", "occupancy", "presence", "door", "window", "opening", "garage_door", "vibration"}
ABRE = {"door", "window", "opening", "garage_door"}
APARATOS = {"light", "switch", "fan", "cover", "climate", "lock", "media_player", "siren", "humidifier", "vacuum"}
TEXTO = {"on": "Activado", "off": "Desactivado", "unavailable": "No disponible", "unknown": "Desconocido"}


def _clasificar(casa, ev: dict):
    if ev.get("k") == "auto":
        return ("autos", str(ev.get("n") or ev.get("r") or ""), str(ev.get("m") or "Automatización ejecutada")) if ev.get("si") else None
    if ev.get("k") != "c":
        return None
    eid = str(ev.get("e") or "")
    try:
        v = casa.vista(eid)
    except Exception:
        return None
    attrs = v.get("attrs") or {}
    dominio, clase, estado = eid.split(".")[0], str(attrs.get("device_class") or ""), str(ev.get("v"))
    nombre, texto = v.get("nombre") or eid, TEXTO.get(estado, estado)
    if dominio == "binary_sensor" and clase in MOVIMIENTO:
        abre = clase in ABRE
        detalle = (("Apertura detectada" if abre else "Actividad detectada") if estado == "on"
                   else ("Cierre detectado" if abre else "Sensor en reposo") if estado == "off" else texto)
        return "movimiento", nombre, detalle
    unidad = str(attrs.get("unit_of_measurement") or "")
    if dominio == "sensor" and (clase == "power" or unidad.lower() in ("w", "kw")):
        return "energia", nombre, f"{texto} {unidad}".strip()
    if dominio in APARATOS:
        return "dispositivos", nombre, texto
    return None


def _atras(historial, desde: float):
    """Del más nuevo al más viejo. Si la historia no sabe leer hacia atrás, por tramos: primero lo más reciente."""
    if hasattr(historial, "leer_atras"):
        yield from historial.leer_atras(desde=desde)
        return
    hasta = time.time() + 1
    while hasta > desde:
        ini = max(desde, hasta - 2 * 3600)
        yield from reversed(list(historial.leer(ini, hasta)))
        hasta = ini


def reciente(casa, horas: float = 24, por_canal: int = 12, tope: int = 20000) -> list[dict]:
    """Los últimos sucesos de cada canal (del más nuevo al más viejo)."""
    cuenta: dict[str, int] = {}
    out, vistos = [], 0
    for ev in _atras(casa.historial, time.time() - horas * 3600):
        vistos += 1
        if vistos > tope:
            break
        d = _clasificar(casa, ev)
        if not d or cuenta.get(d[0], 0) >= por_canal:
            continue
        cuenta[d[0]] = cuenta.get(d[0], 0) + 1
        out.append({"canal": d[0], "nombre": d[1], "detalle": d[2], "t": ev.get("t")})
        if len(cuenta) == 4 and all(n >= por_canal for n in cuenta.values()):
            break
    return out
