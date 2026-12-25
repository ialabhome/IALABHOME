"""La tablet de pared (app IALABTABLET): bajarla, emparejarla y sus aparatos.

- El APK: si está en movil/IALABTABLET.apk, se baja desde /app/IALABTABLET.apk.
- Emparejar: la tablet busca la casa sola (con /api/hola) y se presenta desde la red de casa.
  La casa le contesta con la página que tiene que enseñar y con su MQTT, para que no haya
  que escribir nada en la tablet.
- Cada tablet emparejada deja tres aparatos en la casa: movimiento (lo que ve su cámara),
  pantalla (encendida o no) y conectada. Sirven para autos como cualquier otro sensor.
- Órdenes a la tablet por MQTT: «despertar», «recargar», «url <dirección>».
"""
from __future__ import annotations

import json
import re
import threading
import time
import unicodedata

from . import config

_cerrojo = threading.Lock()
_MQTT: dict = {}   # lo que hay que decirle a la tablet para que entre en el MQTT de la casa
ORDENES = ("despertar", "recargar")


def apk():
    return config.RAIZ / "movil" / "IALABTABLET.apk"


def _f():
    return config.DATOS / "tablets.json"


def tablets() -> list[dict]:
    try:
        datos = json.loads(_f().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [t for t in datos if isinstance(t, dict) and t.get("id")]


def _guardar(lista: list[dict]) -> None:
    config.DATOS.mkdir(parents=True, exist_ok=True)
    _f().write_text(json.dumps(lista, ensure_ascii=False, indent=1), encoding="utf-8")


def _slug(texto: str) -> str:
    sin = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()   # salón → salon
    s = re.sub(r"[^a-z0-9]+", "_", sin.lower()).strip("_")
    return s[:40] or "tablet"


def base(ident: str) -> str:
    return f"ialabtablet/{ident}"


def panel() -> str:
    """La página que enseñan las tablets. Vacío = la propia pantalla de IALABHOME."""
    return str(config.leer().get("tablet_panel") or "").strip()


def poner_panel(url: str) -> None:
    datos = config.leer()
    datos["tablet_panel"] = str(url or "").strip()
    config.guardar(datos)


def preparar(casa, usuario: str, clave: str, puerto: int, externo: str = "") -> None:
    """Al arrancar la casa: se apunta el MQTT y se vuelven a crear los aparatos de cada tablet."""
    host = ""
    if externo:
        host, _, p = str(externo).partition(":")
        puerto = int(p or 1883)
    _MQTT.update({"host": host, "puerto": int(puerto), "usuario": usuario, "clave": clave})
    for t in tablets():
        registrar(casa, t)


def registrar(casa, t: dict) -> int:
    z = getattr(casa, "zigbee", None)
    if z is None:
        return 0
    ident, nombre = t["id"], t.get("nombre") or t["id"]

    def uno(que: str, tema: str, clase: str | None) -> dict:
        d = {"name": f"{nombre} {que}", "unique_id": f"ialabtablet_{ident}_{que}", "object_id": f"{_slug(nombre)}_{que}",
             "state_topic": f"{base(ident)}/{tema}", "value_template": "{{ value_json.%s }}" % que,
             "payload_on": "ON", "payload_off": "OFF"}
        if clase:
            d["device_class"] = clase
        return d

    return z.cargar_yaml({"binary_sensor": [uno("movimiento", "estado", "motion"), uno("pantalla", "estado", None),
                                            uno("conectada", "conexion", "connectivity")]}, lambda dom, nom: None)


def emparejar(casa, nombre: str, ident: str = "") -> dict:
    """La tablet se presenta. Si ya venía con su identidad se le respeta (no se duplica)."""
    nombre = (str(nombre or "").strip() or "Tablet")[:40]
    with _cerrojo:
        lista = tablets()
        t = next((x for x in lista if ident and x["id"] == ident), None)
        if t is None:
            ident = _slug(nombre)
            usados = {x["id"] for x in lista}
            n = 2
            while ident in usados:
                ident = f"{_slug(nombre)}_{n}"
                n += 1
            t = {"id": ident, "alta": int(time.time())}
            lista.append(t)
        t["nombre"] = nombre
        t["visto"] = int(time.time())
        _guardar(lista)
    registrar(casa, t)
    return {"id": t["id"], "base": base(t["id"]), "panel": panel(), "mqtt": dict(_MQTT) if _MQTT.get("clave") else None,
            "nombre_casa": config.leer().get("nombre_casa") or "IALABHOME"}


def quitar(ident: str) -> bool:
    with _cerrojo:
        lista = tablets()
        queda = [t for t in lista if t["id"] != ident]
        if len(queda) == len(lista):
            return False
        _guardar(queda)
    return True


def mandar(casa, ident: str, orden: str) -> None:
    orden = str(orden or "").strip()
    if not (orden in ORDENES or orden.startswith("url ")):
        raise ValueError("orden desconocida")
    if not any(t["id"] == ident for t in tablets()):
        raise ValueError("esa tablet no está emparejada")
    z = getattr(casa, "zigbee", None)
    if z is None or getattr(z, "cliente", None) is None:
        raise ValueError("la casa no tiene el MQTT en marcha")
    z.cliente.publish(f"{base(ident)}/orden", orden, qos=0, retain=False)
