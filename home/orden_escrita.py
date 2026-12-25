"""Órdenes al momento, escritas o dictadas en la app: «enciende la luz del salón», «baja las
persianas», «pon el aire a 22». Las entiende el mismo motor de frases que las autos escritas;
aquí solo se comprueba que no haya duda y se hacen como cualquier botón de la app.
Si la frase no dice cuál (dos luces y «apaga la luz»), no se adivina: se devuelven las opciones."""
from __future__ import annotations

import re
import time
import unicodedata

import yaml

_VACIAS = {"el", "la", "los", "las", "un", "una", "de", "del", "al", "a", "en", "y", "o", "por", "para",
           "pon", "poner", "ponme", "enciende", "encender", "apaga", "apagar", "sube", "subir", "baja", "bajar",
           "abre", "abrir", "cierra", "cerrar", "para", "parar", "todo", "toda", "todos", "todas", "me", "mi",
           "que", "esta", "este", "luz", "luces"}
# palabras genéricas de tipo de aparato: no distinguen uno de otro
_GENERICAS = {"luz", "luces", "persiana", "persianas", "aire", "enchufe", "lampara", "foco", "tira", "led",
              "cortina", "toldo", "ventilador", "calefaccion", "termostato", "interruptor"}

_VERBO = {"turn_on": "Encender", "turn_off": "Apagar", "toggle": "Cambiar", "open_cover": "Abrir",
          "close_cover": "Cerrar", "stop_cover": "Parar", "set_cover_position": "Poner al {position} %",
          "set_temperature": "Poner a {temperature} °C", "set_hvac_mode": "Poner en modo {hvac_mode}",
          "set_fan_mode": "Poner el ventilador en {fan_mode}", "set_percentage": "Poner al {percentage} %",
          "press": "Pulsar", "lock": "Cerrar con llave", "unlock": "Abrir la cerradura",
          "select_option": "Elegir «{option}» en", "set_value": "Poner a {value}"}


def _palabras(texto: str) -> set[str]:
    t = unicodedata.normalize("NFD", str(texto).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return {p for p in re.findall(r"[a-z0-9]+", t) if len(p) > 1}


def _acciones(texto_yaml: str) -> list[dict]:
    cfg = yaml.safe_load(texto_yaml or "") or {}
    if isinstance(cfg, list):
        lista = cfg
    else:
        lista = cfg.get("actions") or cfg.get("action") or cfg.get("sequence") or []
        lista = lista if isinstance(lista, list) else [lista]
    salida = []
    for a in lista:
        if not isinstance(a, dict):
            continue
        srv = str(a.get("action") or a.get("service") or "")
        if "." not in srv:
            continue
        objetivo = a.get("target") or {}
        ids = objetivo.get("entity_id") if isinstance(objetivo, dict) else None
        ids = ids or (a.get("data") or {}).get("entity_id") or a.get("entity_id")
        ids = [ids] if isinstance(ids, str) else list(ids or [])
        datos = {k: v for k, v in dict(a.get("data") or {}).items() if k != "entity_id"}
        salida.append({"servicio": srv, "ids": ids, "datos": datos})
    return salida


def _dudosa(casa, frase: str, eid: str) -> list[str]:
    """Si la frase no distingue el aparato elegido de otros del mismo tipo, las opciones; si no, []."""
    from .salir import es_luz_de_verdad

    dicho = _palabras(frase) - _VACIAS
    dom = eid.split(".", 1)[0]
    # las luces se comparan con todas las luces (también los relés que se llaman «luz…»), no solo las «light»
    es_luz = es_luz_de_verdad(eid, casa.vista(eid)["nombre"]) or bool(_palabras(frase) & {"luz", "luces"})
    puntos = {}
    for otro in casa.estados:
        mismo = (es_luz_de_verdad(otro, casa.vista(otro)["nombre"]) if es_luz and dom in ("light", "switch")
                 else otro.split(".", 1)[0] == dom)
        if not mismo:
            continue
        v = casa.vista(otro)
        if otro != eid and (v.get("oculta") or v.get("estado") in ("unavailable", None)):
            continue
        nombre = v["nombre"]
        propias = _palabras(nombre) - _GENERICAS
        puntos[otro] = len(propias & dicho)
    mejor = max(puntos.values(), default=0)
    empatados = [e for e, p in puntos.items() if p == mejor]
    if mejor == 0 or len(empatados) > 1 or eid not in empatados:
        # sin nada que lo distinga: las del mismo tipo que encajen con lo dicho (o todas si son pocas)
        cand = empatados if mejor > 0 else [e for e in puntos]
        generica = _palabras(frase) & _GENERICAS
        if generica:
            cand = [e for e in cand if _palabras(casa.vista(e)["nombre"]) & generica] or cand
        return sorted(cand, key=lambda e: casa.vista(e)["nombre"].lower())[:12] if len(cand) > 1 else []
    return []


def _texto(casa, a: dict) -> str:
    srv = a["servicio"].split(".", 1)[1]
    verbo = _VERBO.get(srv, srv)
    try:
        verbo = verbo.format(**a["datos"])
    except (KeyError, IndexError):
        pass
    nombres = ", ".join(f"«{casa.vista(e)['nombre']}»" for e in a["ids"])
    return f"{verbo} {nombres}".strip()


def hacer(casa, frase: str, elegido: str = "", idioma: str = "") -> dict:
    from .escritas import Escritas
    from .idioma import de_la_casa
    from .motor import causa

    if getattr(casa, "escritas", None) is None:
        casa.escritas = Escritas(casa)
    # el motor de frases entiende español, inglés y portugués: primero el idioma de la casa, luego español
    idioma = idioma or {"pt-BR": "pt"}.get(de_la_casa(), de_la_casa())
    r = casa.escritas.traducir(frase, idioma)
    if idioma != "es" and not r.get("orden_directa") and not r.get("completa"):
        r2 = casa.escritas.traducir(frase, "es")
        if r2.get("orden_directa") or r2.get("completa"):
            r = r2
    if not r.get("orden_directa"):
        if r.get("completa"):
            return {"ok": False, "error": "Eso es una auto (dice «cuando…»). Créala en Autos."}
        return {"ok": False, "error": "No te he entendido. Prueba con «enciende la luz del salón»."}
    acciones = _acciones(r.get("yaml", ""))
    if not acciones:
        return {"ok": False, "error": "No te he entendido. Prueba con «enciende la luz del salón»."}
    if elegido:
        if elegido not in casa.estados:
            return {"ok": False, "error": "Ese aparato ya no está."}
        for a in acciones:
            if len(a["ids"]) == 1 and a["ids"][0].split(".", 1)[0] == elegido.split(".", 1)[0]:
                a["ids"] = [elegido]
    else:
        for a in acciones:
            if len(a["ids"]) == 1:
                opciones = _dudosa(casa, frase, a["ids"][0])
                if opciones:
                    return {"ok": True, "pregunta": f"¿Cuál? ({_texto(casa, {**a, 'ids': []}).strip()})",
                            "opciones": [{"id": e, "nombre": casa.vista(e)["nombre"]} for e in opciones]}
    antes = {e: casa.vista(e).get("estado") for a in acciones for e in a["ids"]}
    hecho = []
    fallos = []
    for a in acciones:
        dom, srv = a["servicio"].split(".", 1)
        try:
            with causa("la app (orden escrita)"):
                casa.servicio(dom, srv, {"entity_id": a["ids"], **a["datos"]})
            hecho.append(_texto(casa, a))
        except Exception as exc:  # noqa: BLE001 — el aparato no contesta: se dice, no se rompe
            fallos.append(f"{_texto(casa, a)}: no responde ({exc})")
    if fallos and not hecho:
        casa.log(f"ORDEN · escrita en la app: «{frase}» → no responde")
        return {"ok": False, "error": "\n".join(fallos)}
    casa.log(f"ORDEN · escrita en la app: «{frase}» → {'; '.join(hecho)}")
    # un momento para ver si los aparatos han respondido
    limite = time.time() + 4
    while time.time() < limite and all(casa.vista(e).get("estado") == v for e, v in antes.items()):
        time.sleep(0.3)
    quedan = [{"id": e, "nombre": casa.vista(e)["nombre"], "estado": casa.vista(e).get("estado")} for e in antes]
    return {"ok": True, "hecho": hecho + fallos, "aparatos": quedan}
