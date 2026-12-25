"""Panel hecho solo a partir de los aparatos que ha encontrado IALABHOME.

Es lo que se ve hasta que alguien guarda un panel con el editor: una pestaña «Casa» con
una tarjeta por tipo de aparato (luces, enchufes, persianas, aire, sensores…) y, si hay
datos de energía o tiempo, sus tarjetas. Con el editor se cambia todo a partir de aquí.
"""
from __future__ import annotations

_GRUPOS = [  # (título, dominios, filtro por device_class o None)
    ("Luces", ("light",), None),
    ("Enchufes e interruptores", ("switch",), None),
    ("Persianas", ("cover",), None),
    ("Clima", ("climate", "fan"), None),
    ("Puertas y ventanas", ("binary_sensor",), {"door", "window", "opening", "garage_door"}),
    ("Movimiento", ("binary_sensor",), {"motion", "occupancy", "presence"}),
    ("Avisos", ("binary_sensor",), {"moisture", "smoke", "gas", "problem", "safety", "tamper"}),
    ("Temperatura y humedad", ("sensor",), {"temperature", "humidity"}),
    ("Energía", ("sensor",), {"power", "energy", "voltage", "current", "battery"}),
]
_FUERA = {"linkquality", "update_available", "last_seen"}   # lo que cada aparato Zigbee trae de más


def panel_automatico(casa) -> dict:
    if casa is None:
        return {"views": [{"title": "Casa", "path": "casa", "cards": []}]}
    todo = casa.todo() if hasattr(casa, "todo") else {}
    usados: set[str] = set()
    tarjetas: list[dict] = []
    for eid, e in todo.items():  # el tiempo, arriba del todo
        if eid.startswith("weather."):
            tarjetas.append({"type": "weather-forecast", "entity": eid})
            usados.add(eid)
            break
    for titulo, dominios, clases in _GRUPOS:
        filas = []
        for eid, e in sorted(todo.items(), key=lambda kv: (kv[1].get("nombre") or kv[0]).lower()):
            dom = eid.split(".", 1)[0]
            if eid in usados or dom not in dominios or any(f in eid for f in _FUERA):
                continue
            dc = (e.get("attrs") or e.get("attributes") or {}).get("device_class")
            if clases is not None and dc not in clases:
                continue
            if clases is None and dom == "switch" and eid.endswith(("_child_lock", "_led", "_indicator")):
                continue
            filas.append(eid)
            usados.add(eid)
        if filas:
            tarjetas.append({"type": "entities", "title": titulo, "entities": filas})
    resto = [eid for eid in sorted(todo) if eid not in usados and eid.split(".", 1)[0] in ("sensor", "binary_sensor", "select", "number")
             and not any(f in eid for f in _FUERA)]
    vistas = [{"title": "Casa", "path": "casa", "cards": tarjetas}]
    if resto:
        vistas.append({"title": "Todo lo demás", "path": "resto", "cards": [{"type": "entities", "title": "Otros datos", "entities": resto}]})
    return {"views": vistas, "automatico": True}
