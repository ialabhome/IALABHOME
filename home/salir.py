"""«Me voy de casa»: repasa lo que hay en el panel (ventanas, persianas, luces, aires, altavoces,
alarmas) y dice qué está abierto o encendido, con su botón para arreglarlo antes de salir.

Mira solo los aparatos que él ha puesto en el panel. Lo que marca como «no revisar» (p. ej. el SAI,
que siempre está encendido) no vuelve a salir. Nada se apaga solo: se apaga lo que él pulsa. «Arreglarlo todo» toca luces, persianas, aires y
altavoces; los enchufes (switch, fan, input_boolean) solo con su propio botón.
"""
from __future__ import annotations

import json
import time
import unicodedata

from . import config

CONMUTABLES = ("switch.", "light.", "fan.", "input_boolean.")
ALARMAS = {"moisture", "smoke", "gas"}
ABERTURAS = {"door", "window", "opening", "garage_door"}
PAUSA = 1.0          # segundos entre una orden y la siguiente en «Arreglarlo todo»
_ESTADO_AIRE = {"cool": "frío", "heat": "calor", "dry": "seco", "fan_only": "ventilador", "heat_cool": "auto", "auto": "auto"}


def _fichero():
    return config.DATOS / "salir_ignorar.json"


def ignorados() -> set[str]:
    try:
        return set(json.loads(_fichero().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return set()


def ignorar(eid: str, si: bool = True) -> None:
    d = ignorados()
    (d.add if si else d.discard)(eid)
    _fichero().write_text(json.dumps(sorted(d), ensure_ascii=False), encoding="utf-8")


def _ids_panel(panel) -> list[str]:
    ids: list[str] = []

    def ver(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k == "entity" and isinstance(v, str):
                    ids.append(v)
                elif k == "entities" and isinstance(v, list):
                    for x in v:
                        if isinstance(x, str):
                            ids.append(x)
                        elif isinstance(x, dict) and isinstance(x.get("entity"), str):
                            ids.append(x["entity"])
                    ver(v)
                else:
                    ver(v)
        elif isinstance(o, list):
            for v in o:
                ver(v)

    ver(panel)
    return list(dict.fromkeys(ids))


def _clave_nombre(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", t.lower()) if unicodedata.category(c) != "Mn").strip()


PALABRAS_LUZ = ("luz", "luces", "lampara", "foco", "focos", "tira led", "aplique", "plafon", "bombilla")


# lo que se llama así no es una luz aunque su tipo sea «light» (canal de un ventilador, extractor…)
PALABRAS_NO_LUZ = ("ventilador", "ventiladores", "ventilacion", "extractor", "fan", "ventilateur", "ventilatore")


def es_luz_de_verdad(eid: str, nombre: str) -> bool:
    """Una luz de verdad: tipo light o relé que se llama «luz…», y que no se llame ventilador ni extractor."""
    k = f" {_clave_nombre(nombre)} "
    if any(f" {p} " in k for p in PALABRAS_NO_LUZ):
        return False
    return eid.startswith("light.") or (eid.startswith("switch.") and _es_luz(nombre))


PALABRAS_SIEMPRE = ("sai", "ups")      # un SAI está siempre encendido: ni sale ni se apaga


def _es_sai(nombre: str) -> bool:
    k = _clave_nombre(nombre)
    return any(k == p or k.startswith(p + " ") or f" {p} " in f" {k} " for p in PALABRAS_SIEMPRE)


def _es_luz(nombre: str) -> bool:
    """Un relé que se llama «luz …» es una luz aunque sea switch (en la casa casi todas lo son)."""
    k = _clave_nombre(nombre)
    return any(k == p or k.startswith(p + " ") or f" {p} " in f" {k} " for p in PALABRAS_LUZ)


def revisar(casa, panel) -> dict:
    ign = ignorados()
    puntos: list[dict] = []
    nombres_vistos: set[str] = set()

    def apunta(eid, grupo, texto, accion=None, valor=None, boton=None, todo=True):
        puntos.append({"id": eid, "grupo": grupo, "texto": texto, "accion": accion, "valor": valor, "boton": boton,
                       "a_mano": accion is None, "todo": todo and accion is not None})

    ids = _ids_panel(panel)
    # el contacto de una persiana (p. ej. «persiana salón contacto») es la misma persiana: sale una vez, con «Bajar»
    persianas = {_clave_nombre(str(casa.vista(e)["nombre"])) for e in ids if e.startswith("cover.") and e in casa.estados}
    for eid in ids:
        if eid in ign or eid not in casa.estados:
            continue
        v = casa.vista(eid)
        s, a, n = v["estado"], v["attrs"], str(v["nombre"]).strip()
        if s in ("unavailable", "unknown", None):
            continue
        clase = a.get("device_class")
        if eid.startswith("binary_sensor.") and s == "on":
            if clase in ALARMAS:
                apunta(eid, "Alarmas", f"{n}: ¡salta la alarma!")
            elif clase in ABERTURAS:
                if _clave_nombre(n.replace(" contacto", "")) in persianas:
                    continue
                apunta(eid, "Puertas y ventanas", f"{n.replace(' contacto', '')} está abierta")
        elif eid.startswith("cover.") and s in ("open", "opening"):
            apunta(eid, "Persianas", f"{n} está abierta", "close_cover", None, "Bajar")
        elif eid.startswith(CONMUTABLES) and s == "on":
            if _es_sai(n):
                continue
            k = _clave_nombre(n)
            if k in nombres_vistos:
                continue          # el mismo aparato con dos entidades (p. ej. luz y ventilador)
            nombres_vistos.add(k)
            if a.get("assumed_state"):
                # Va por mando a distancia: la casa manda la orden pero el aparato no contesta. No se afirma lo que no se sabe.
                apunta(eid, "Luces y aparatos", f"{n}: va por mando y no dice cómo está (lo último que se le mandó fue encender)",
                       "turn_off", None, "Apagar", todo=False)
            elif eid.startswith("light.") or _es_luz(n):
                apunta(eid, "Luces y aparatos", f"{n} está encendida", "turn_off", None, "Apagar")
            else:
                # Un enchufe puede ser el SAI, la nevera o el router: solo se apaga si él pulsa SU botón,
                # nunca con «Arreglarlo todo».
                apunta(eid, "Luces y aparatos", f"{n} está encendido", "turn_off", None, "Apagar", todo=False)
        elif eid.startswith("climate.") and s not in ("off",):
            if a.get("assumed_state"):
                apunta(eid, "Aires", f"{n}: va por mando y no dice cómo está (lo último que se le mandó fue {_ESTADO_AIRE.get(s, s)})",
                       "set_hvac_mode", "off", "Apagar", todo=False)
            else:
                apunta(eid, "Aires", f"{n} está en {_ESTADO_AIRE.get(s, s)}", "set_hvac_mode", "off", "Apagar")
        elif eid.startswith("media_player.") and s == "playing":
            apunta(eid, "Luces y aparatos", f"{n} está sonando", "media_play_pause", None, "Parar")

    orden = ["Alarmas", "Puertas y ventanas", "Persianas", "Aires", "Luces y aparatos"]
    puntos.sort(key=lambda p: orden.index(p["grupo"]))
    return {"puntos": puntos, "ignorados": sorted(ign), "nombres_ignorados": [casa.vista(e)["nombre"] for e in sorted(ign) if e in casa.estados]}


def arreglar(casa, panel, ids: list[str] | None = None) -> list[dict]:
    """Arregla lo que se puede desde aquí (todo, o solo los ids pedidos). Devuelve lo que hizo."""
    hecho = []
    for p in revisar(casa, panel)["puntos"]:
        if p["a_mano"]:
            continue
        if ids is None and not p["todo"]:
            continue              # los enchufes nunca entran en «Arreglarlo todo»
        if ids is not None and p["id"] not in ids:
            continue
        if hecho:
            time.sleep(PAUSA)     # de una en una: con todas a la vez alguna persiana no llega a moverse
        try:
            casa.accion(p["id"], p["accion"], p["valor"])
            hecho.append({"id": p["id"], "ok": True})
        except Exception as exc:  # noqa: BLE001
            hecho.append({"id": p["id"], "ok": False, "error": str(exc)})
    return hecho
