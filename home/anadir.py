"""«＋ Añadir aparato»: una sola búsqueda por todo lo que la casa sabe buscar, y el emparejado Zigbee.

La persona no tiene que saber qué es una integración ni de qué familia es lo que ha comprado: pulsa, la casa mira
por la red, pregunta a las cámaras, al motor de integraciones y al Zigbee, y enseña lo que hay nuevo. Lo que hace
falta encender para añadirlo (una integración apagada) se enciende sola, sin reiniciar.
"""
from __future__ import annotations

import json
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlparse

from . import config, integraciones

_LIMITE = 25.0                       # lo que espera, como mucho, a cada buscador
_cerrojo = threading.Lock()
_NO_SON_APARATOS = {"motor", "copias", "apagon", "consumo", "tiempo", "solar"}   # servicios de la casa, no cosas que se compran


FICHERO = "anadir.json"


def _leer() -> dict:
    try:
        d = json.loads((config.DATOS / FICHERO).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _guardar(d: dict) -> None:
    try:
        (config.DATOS / FICHERO).write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def ignorar(casa, ident: str, si: bool = True) -> None:
    """«No es mío»: ese aparato no se vuelve a ofrecer ni a avisar (la cámara del vecino, la tele…)."""
    with _cerrojo:
        d = _leer()
        ig = set(d.get("ignorados") or [])
        ig.add(ident) if si else ig.discard(ident)
        d["ignorados"] = sorted(ig)
        _guardar(d)
    casa.novedades = [x for x in getattr(casa, "novedades", []) if x["id"] != ident]


def vigilar(casa, ahora: float | None = None) -> list[dict]:
    """La casa mira sola de vez en cuando. Devuelve lo que ha aparecido desde la última vez (para avisar una sola vez).

    La primera mirada solo toma nota de lo que ya había: no es novedad lo que lleva ahí desde siempre."""
    ahora = ahora or time.time()
    hallados = buscar(casa, todos=True)["encontrados"]
    with _cerrojo:
        d = _leer()
        primera, vistos, ig = "vistos" not in d, dict(d.get("vistos") or {}), set(d.get("ignorados") or [])
        frescos = [x for x in hallados if x["id"] not in vistos and x["id"] not in ig and not primera]
        for x in hallados:
            vistos.setdefault(x["id"], 0 if primera else ahora)
        d["vistos"] = vistos
        _guardar(d)
    # novedad = apareció después de la primera mirada, sigue ahí y nadie ha dicho que no; a la semana deja de serlo
    casa.novedades = [x for x in hallados if x["id"] not in ig and vistos.get(x["id"]) and ahora - vistos[x["id"]] < 7 * 86400]
    return frescos


def encender(casa, nombre: str) -> bool:
    """Pone en marcha ahora una integración apagada (y la deja activa para los próximos arranques)."""
    atributo = {"red": "red", "camaras": "camaras"}.get(nombre)
    if not atributo:
        return False
    if getattr(casa, atributo, None) is not None:
        return True
    arrancar = (getattr(casa, "encendedores", None) or {}).get(nombre)
    if not arrancar:
        return False
    with _cerrojo:
        if getattr(casa, atributo, None) is None:
            integraciones.guardar(nombre, True, dict(integraciones.datos(nombre)))
            arrancar()
            casa.log(f"AÑADIR · «{nombre}» encendida para añadir un aparato")
    return getattr(casa, atributo, None) is not None


def _por_la_red(casa) -> list[dict]:
    from . import onvif, red_local

    r = getattr(casa, "red", None)
    hallados = red_local.buscar(espera=config.avanzado("busqueda_espera"))
    try:
        con_onvif = {c["ip"] for c in onvif.descubrir(3.0)}
    except OSError:
        con_onvif = set()
    ya = red_local.ips_conocidas()
    for a in (r.aparatos.values() if r else []):
        ya |= {a["ip"], a["ip"].split(":")[0], a.get("mac") or a["ip"]}
    sal = []
    for h in hallados:
        if h["ip"].split(":")[0] in ya or (h.get("mac") and h["mac"] in ya) or h["familia"] not in red_local.CLASES:
            continue
        if red_local.es_camara(h["ip"], con_onvif, f"{h.get('nombre', '')} {h.get('modelo', '')}"):
            continue
        sal.append({"tipo": "red", "id": "red:" + h["ip"], "ip": h["ip"], "nombre": h.get("nombre") or h.get("modelo") or h["ip"],
                    "detalle": " · ".join(x for x in (red_local.FAMILIAS.get(h["familia"], ""), h.get("modelo") or "", h["ip"]) if x),
                    "pide_clave": bool(h.get("pide_clave")), "via": "Por la red de casa"})
    return sal


def _camaras(casa) -> list[dict]:
    from . import onvif

    k = getattr(casa, "camaras", None)
    ya = {urlparse(c["url"]).hostname for c in (k.lista if k else [])}
    sal = []
    for c in onvif.descubrir(4.0):
        if c["ip"] in ya:
            continue
        ficha, pide = {}, False
        try:
            ficha = onvif.ficha(c["url"])
        except onvif.ErrorOnvif as exc:
            pide = "clave" in str(exc) or "permiso" in str(exc)
        nombre = " ".join(x for x in (ficha.get("marca"), ficha.get("modelo")) if x) or c.get("nombre") or "Cámara"
        sal.append({"tipo": "camara", "id": "camara:" + c["ip"], "ip": c["ip"], "onvif": c["url"], "nombre": nombre,
                    "detalle": "Cámara · " + c["ip"] + (" · pide usuario y contraseña" if pide else ""),
                    "pide_clave": pide, "via": "Cámara"})
    return sal


def _del_motor(casa) -> list[dict]:
    mo = getattr(casa, "motor", None)
    if not mo:
        return []
    return [{"tipo": "motor", "id": "motor:" + str(p["id"]), "flujo": p["id"], "nombre": p["nombre"],
             "detalle": "Encontrado en tu red", "via": "Encontrado solo"}
            for p in mo.pendientes() if p.get("motivo") == "encontrado"]


def buscar(casa, todos: bool = False) -> dict:
    """Todo a la vez. Un buscador que falla o tarda no deja sin respuesta a los demás."""
    tareas = {"red": _por_la_red, "camaras": _camaras, "motor": _del_motor}
    encontrados, fallos = [], []
    ex = ThreadPoolExecutor(len(tareas))
    try:
        futuros = {n: ex.submit(f, casa) for n, f in tareas.items()}
        fin = time.time() + _LIMITE
        for n, f in futuros.items():
            try:
                encontrados += f.result(max(0.1, fin - time.time()))
            except Exception as exc:  # noqa: BLE001 - cada buscador es de su padre y de su madre
                fallos.append(n)
                casa.log(f"AÑADIR · el buscador «{n}» no contestó: {exc or exc.__class__.__name__}")
    finally:
        ex.shutdown(wait=False)
    ig = set() if todos else set(_leer().get("ignorados") or [])
    ocultos = sum(1 for x in encontrados if x["id"] in ig)
    nuevos = {x["id"] for x in getattr(casa, "novedades", [])}
    encontrados = sorted((dict(x, nuevo=x["id"] in nuevos) for x in encontrados if x["id"] not in ig), key=lambda x: not x["nuevo"])
    z = getattr(casa, "zigbee", None)
    return {"ok": True, "encontrados": encontrados, "fallos": fallos, "ocultos": ocultos, "zigbee": bool(z and z.puente == "online"),
            "motor": bool(getattr(casa, "motor", None) and casa.motor.conectado)}


def anadir_red(casa, datos: dict) -> dict:
    if not encender(casa, "red"):
        raise ValueError("no pude encender los aparatos por la red: actívalos en Ajustes y reinicia IALABHOME")
    return casa.red.anadir(str(datos["ip"]), str(datos.get("nombre") or ""), str(datos.get("usuario") or ""), str(datos.get("clave") or ""))


def anadir_camara(casa, datos: dict) -> dict:
    from . import camaras as _cam
    from . import onvif

    usuario, clave = str(datos.get("usuario") or ""), str(datos.get("clave") or "")
    f = onvif.ficha(str(datos["onvif"]), usuario, clave)
    if not f["url"]:
        raise ValueError("la cámara no da dirección de foto ni de vídeo")
    _cam.foto(f["url"], usuario, clave)                    # si no da imagen, mejor saberlo antes de guardarla
    if not encender(casa, "camaras"):
        raise ValueError("no pude encender las cámaras: actívalas en Ajustes y reinicia IALABHOME")
    nombre = str(datos.get("nombre") or "").strip() or " ".join(x for x in (f.get("marca"), f.get("modelo")) if x) or "Cámara"
    return {"id": casa.camaras.guardar({"nombre": nombre, "url": f["url"], "usuario": usuario, "clave": clave}), "nombre": nombre}


def catalogo(casa) -> list[dict]:
    """Para escribir la marca o lo que pone en la caja: lo propio de IALABHOME y lo que trae el motor."""
    sal = [{"de": "propia", "id": i["id"], "nombre": i["nombre"], "texto": i.get("descripcion") or "", "activa": i["activa"]}
           for i in integraciones.para_pantalla()
           if not i.get("siempre") and i.get("grupo") not in ("Avisos", "Acceso") and i["id"] not in _NO_SON_APARATOS]
    from . import motor_hass

    if motor_hass.instalado():
        propias = {re.sub(r"\W+", "", s["nombre"].lower()) for s in sal}
        ids = {s["id"] for s in integraciones.para_pantalla()}        # lo que IALABHOME ya lleva propio no sale dos veces
        sal += [{"de": "motor", "id": i["dominio"], "nombre": i["nombre"], "texto": "", "activa": False}
                for i in motor_hass.catalogo()
                if re.sub(r"\W+", "", i["nombre"].lower()) not in propias and i["dominio"] not in ids]
    return sal


def zigbee_estado(casa) -> dict:
    z = getattr(casa, "zigbee", None)
    if not z or not integraciones.activa("zigbee"):
        return {"puesto": False, "listo": False, "quedan": 0, "nuevos": []}
    return {"puesto": True, "listo": z.puente == "online", "quedan": max(0, int(z.emparejando_hasta - time.time())),
            "nuevos": sorted(z.unidos.values(), key=lambda u: u["cuando"])}
