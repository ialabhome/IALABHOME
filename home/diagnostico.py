"""IALABHOME revisa sus autos sola y dice qué falla, sin inventar.

Solo mira hechos que puede comprobar:
- lo que no entiende (y por qué);
- aparatos que la auto nombra y ya no existen, no están disponibles, no mandan datos en vivo
  (solo queda su último dato guardado) o llevan días callados;
- lo que pasó al saltar: si falló la última vez, si salta pero el «si» no se cumple nunca,
  si en días no ha saltado ni una vez;
- dos autos encendidas que hacen lo contrario con el mismo aparato ante lo mismo.

Para un aparato que ya no existe propone un arreglo SOLO si hay un único sustituto claro
(mismo nombre, o mismo nombre interno en luz/enchufe). El arreglo no se aplica solo: lo
aplica él con un botón, y pasa por la misma comprobación que guardar una auto a mano.
"""
from __future__ import annotations

import re
import time
import unicodedata

DIA = 86400
SIN_VIVO = ("copia", "nada", "guardado")
CONTRARIOS = {"turn_on": "turn_off", "turn_off": "turn_on", "open_cover": "close_cover", "close_cover": "open_cover"}


def ids_de(obj) -> list[str]:
    """Todos los entity_id que aparecen en una auto (traducida u original)."""
    vistos: list[str] = []

    def r(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k == "entity_id":
                    for e in (v if isinstance(v, list) else [v]):
                        if isinstance(e, str) and re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", e) and e not in vistos:
                            vistos.append(e)
                else:
                    r(v)
        elif isinstance(x, list):
            for v in x:
                r(v)

    r(obj)
    return vistos


def _norm(t: str) -> str:
    t = unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def sustituto(eid: str, casa) -> str | None:
    """Un único aparato que existe y es claramente el mismo; si hay dudas, None."""
    dom, obj = eid.split(".", 1)
    vivos = [e for e in casa.estados if e != eid]
    nombre = _norm(casa.nombres.get(eid) or obj.replace("_", " "))
    mismos = [e for e in vivos if e.split(".", 1)[0] == dom and _norm(casa.vista(e)["nombre"]) == nombre]
    if len(mismos) == 1:
        return mismos[0]
    hermanos = {"light": ("switch",), "switch": ("light",)}.get(dom, ())
    otros = [e for e in vivos if e.split(".", 1)[0] in hermanos and e.split(".", 1)[1] == obj]
    if len(otros) == 1:
        return otros[0]
    return None


_GENERICAS = {"binary", "sensor", "contact", "contacto", "occupancy", "switch", "cover", "light", "luz", "de", "la", "el"}


def _palabras(eid: str, casa) -> set[str]:
    nombre = casa.vista(eid)["nombre"] if eid in casa.estados else ""
    return set(_norm(eid.replace("_", " ").replace(".", " ") + " " + nombre).split()) - _GENERICAS


def aparatos_perdidos(cfg, tr) -> list[tuple[str, str]]:
    """(aparato, dominio) de las acciones que mandan a un aparato que ya no existe."""
    perdidos: list[tuple[str, str]] = []

    def r(x, en_acciones):
        if isinstance(x, dict):
            dev = x.get("device_id") if en_acciones else None
            tgt = x.get("target") if en_acciones and isinstance(x.get("target"), dict) else {}
            if dev and x.get("domain") and x.get("type"):
                eid = x.get("entity_id")
                if not (isinstance(eid, str) and (eid in tr.por_id or re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", eid))):
                    perdidos.append((dev, x["domain"]))
            srv = str(x.get("action") or x.get("service") or "")
            for d in (tgt.get("device_id") if isinstance(tgt.get("device_id"), list) else [tgt.get("device_id")]):
                if d and "." in srv and d not in tr.del_aparato and d not in getattr(tr, "telegram", set()):
                    perdidos.append((d, srv.split(".", 1)[0]))
            for k, v in x.items():
                r(v, en_acciones or k in ("action", "actions", "sequence", "then", "else", "default"))
        elif isinstance(x, list):
            for v in x:
                r(v, en_acciones)

    for k in ("actions", "action"):
        r(cfg.get(k), True)
    return list(dict.fromkeys(perdidos))


def candidato_para(dominio: str, cfg, casa, tr) -> tuple[str | None, list[str]]:
    """Por qué aparato cambiar uno perdido: el del mismo dominio que más se parece (por nombre) a los
    sensores que disparan la auto. Uno claro → (ese, []); si hay empate → (None, los empatados)."""
    disparos: list[str] = []
    for t in (cfg.get("triggers") or cfg.get("trigger") or []):
        for e in (t.get("entity_id") if isinstance(t.get("entity_id"), list) else [t.get("entity_id")]):
            if isinstance(e, str):
                try:
                    disparos.append(tr.entidad(e))
                except Exception:  # noqa: BLE001
                    pass
    pistas = set().union(*[_palabras(e, casa) for e in disparos]) if disparos else set()
    if not pistas:
        return None, []
    puntos = {e: len(_palabras(e, casa) & pistas) for e in casa.estados if e.split(".", 1)[0] == dominio}
    mejor = max(puntos.values(), default=0)
    if mejor < 2:
        return None, []
    top = sorted(e for e, p in puntos.items() if p == mejor)
    return (top[0], []) if len(top) == 1 else (None, top)


def como_arreglar(texto: str) -> str:
    """Qué hacer con un fallo que IALABHOME no puede arreglar sola."""
    t = texto.lower()
    if "plantilla" in t:
        return ("Pulsa Editar y cambia la parte con {{ … }} por un valor fijo. IALABHOME solo entiende "
                "{{ states('…') }} solo, o «script.{{ states('…') }}».")
    if "aparato sin entidad" in t or "ya no existe" in t:
        return ("Ese aparato ya no está. Pulsa Editar y pon en su lugar el aparato que toque "
                "(p. ej. entity_id: cover.persiana_salon); al guardar, IALABHOME comprueba que existe.")
    if "disparador de aparato" in t or "condición de aparato" in t or "acción de aparato" in t:
        return ("Pulsa Editar y cámbialo por la forma normal: trigger: state / condition: state / "
                "action: dominio.servicio con entity_id.")
    if "no lo controla nadie" in t:
        return "Ese aparato ya no lo lleva nadie: bórrala o cambia el aparato por uno que IALABHOME controle."
    if "no manda datos en vivo" in t:
        return "Cambia el aparato del «cuándo» por uno que mande datos (Zigbee, Tuya, Ecowitt…) o bórrala."
    if "no está disponible" in t or "no manda datos desde" in t:
        return "Mira que tenga corriente o batería y que esté en la red (botón ZIGBEE para los Zigbee)."
    if "falló" in t:
        return "Mira en ACTIVIDAD qué pasó a esa hora; si es un aparato, comprueba que responde."
    if "choca con" in t:
        return "Apaga una de las dos o pon una condición distinta en cada una."
    if "bucle" in t or "en cadena" in t:
        return ("Pon una condición que corte la cadena (p. ej. «solo si está apagado») o que una de ellas "
                "solo reaccione a un cambio concreto (to: \"on\"), o apaga una de las dos.")
    if "no respondió" in t or "no responde" in t:
        return ("La orden salió bien pero el aparato no cambió: mira que tenga corriente y cobertura "
                "(Zigbee: botón ZIGBEE, su LQI), o que no lo esté parando otra cosa (un mando, su app, otra auto).")
    if "sin saltar desde" in t:
        return "Si ya no la necesitas, bórrala o apágala; si debería saltar, revisa el «cuándo» y el «si»."
    if "llama a script" in t:
        return "Arregla primero ese script (pestaña Scripts) o quita la llamada."
    return "Pulsa Editar y cambia esa parte; al guardar, IALABHOME te dice si ya la entiende."


def _hace(segundos: float) -> str:
    d = int(segundos // DIA)
    if d >= 1:
        return f"{d} día{'s' if d > 1 else ''}"
    h = int(segundos // 3600)
    return f"{h} h" if h else f"{int(segundos // 60)} min"


def revisar(autos, casa, ahora: float | None = None) -> list[dict]:
    ahora = ahora or time.time()
    hist = getattr(autos, "historial", {}) or {}
    desde = (hist.get("_desde") or {}).get("ts") or ahora
    resultado = []
    firmas: dict[tuple, list[tuple[str, str, str]]] = {}

    for rid, r in list(autos.reglas.items()):
        problemas: list[dict] = []

        def apunta(nivel: str, texto: str, arreglo: dict | None = None, como: str | None = None):
            if nivel != "info" and not como:
                como = como_arreglar(texto)
            problemas.append({"nivel": nivel, "texto": texto, "arreglo": arreglo, "como": como})

        trad = r.get("traducida")
        if not trad:
            tr = getattr(autos, "tr", None)
            perdidos = aparatos_perdidos(r.get("original") or {}, tr) if tr else []
            for dev, dom in perdidos:
                otro, dudas = candidato_para(dom, r.get("original") or {}, casa, tr)
                if otro:
                    apunta("error", f"manda a un aparato ({dom}) que ya no existe; por el sensor que la dispara, "
                                    f"parece que es «{otro}» ({casa.vista(otro)['nombre']})",
                           {"cambiar": dev, "por": otro},
                           f"Pulsa Arreglar para usar «{casa.vista(otro)['nombre']}», o Editar si es otro.")
                elif dudas:
                    apunta("error", f"manda a un aparato ({dom}) que ya no existe",
                           como="Puede ser " + " o ".join(f"«{d}»" for d in dudas) + ": pulsa Editar y pon el bueno.")
                else:
                    apunta("error", f"manda a un aparato ({dom}) que ya no existe")
            resto = [f for f in (r.get("faltas") or []) if not (perdidos and "aparato sin entidad" in f)]
            if resto or not perdidos:
                apunta("error", "IALABHOME no la entiende: " + "; ".join(resto or ["sin detalle"]))
        cuerpo = trad or r.get("original") or {}
        en_cuando = set(ids_de(trad["cuando"])) if trad else set()
        en_entonces = set(ids_de(trad["entonces"])) if trad else set()
        for eid in ids_de(cuerpo):
            if eid.split(".", 1)[0] in ("script", "scene", "automation", "notify", "input_boolean", "input_number",
                                        "input_select", "input_text", "input_datetime", "timer", "counter"):
                if eid not in casa.estados and not eid.startswith(("notify.", "script.", "scene.")):
                    apunta("aviso", f"«{eid}» no existe en IALABHOME")
                continue
            if eid not in casa.estados:
                otro = sustituto(eid, casa)
                if otro:
                    apunta("error", f"«{eid}» ya no existe; parece que ahora es «{otro}» ({casa.vista(otro)['nombre']})",
                           {"cambiar": eid, "por": otro})
                else:
                    apunta("error", f"«{eid}» ya no existe y no encuentro por cuál cambiarlo: pulsa Editar")
                continue
            v = casa.vista(eid)
            nombre = f"«{v['nombre']}»"
            z = getattr(casa, "zigbee", None)
            if v["fuente"] in SIN_VIVO and z is not None and z.tiene(eid):
                # el aparato está en Zigbee, pero este dato aún no ha llegado (algunos solo lo mandan al cambiar)
                if eid in en_cuando:
                    apunta("info", f"{nombre} está en Zigbee pero aún no ha mandado este dato (lo manda cuando cambia); "
                                   "para probar la auto, provócalo (p. ej. moja el sensor de agua)")
                continue
            if v["fuente"] in SIN_VIVO:
                if eid in en_entonces:
                    apunta("error", f"{nombre} no lo lleva ninguna integración ahora mismo (¿apagado, sin conexión o sin configurar en Ajustes?): la orden no llegará")
                elif eid in en_cuando:
                    apunta("aviso", f"{nombre} no manda datos en vivo (ninguna integración lo lleva ahora mismo): por él la auto no saltará")
                continue
            if v["estado"] in ("unavailable", "unknown", None):
                apunta("aviso", f"{nombre} no está disponible ahora (sin corriente, sin batería o fuera de la red)")
            elif eid in en_cuando and v.get("ts") and ahora - v["ts"] > 3 * DIA:
                apunta("aviso", f"{nombre} no manda datos desde hace {_hace(ahora - v['ts'])} (¿batería?)")

        h = hist.get(rid) or {}
        if h.get("error"):
            apunta("error", f"la última vez que saltó falló ({_hace(ahora - h.get('error_ts', ahora))}): {h['error']}")
        if h.get("bucle_ts") and ahora - h["bucle_ts"] < 7 * DIA:
            apunta("error", f"posible bucle: saltó {h.get('bucle_veces', 0)} veces en un minuto "
                            f"(hace {_hace(ahora - h['bucle_ts'])})")
        if r.get("activa") and trad and h.get("ultima") and ahora - h["ultima"] >= 30 * DIA:
            apunta("aviso", f"lleva {_hace(ahora - h['ultima'])} sin saltar desde la última vez "
                            f"({time.strftime('%d-%m-%Y', time.localtime(h['ultima']))})")
        if r.get("activa") and trad and ahora - desde >= 7 * DIA:
            solo_hora = all(t.get("trigger") in ("time", "sol", "arranque") for t in trad["cuando"])
            if not h.get("veces") and h.get("no_si"):
                apunta("aviso", f"salta, pero en {_hace(ahora - desde)} el «si» no se ha cumplido nunca ({h['no_si']} veces)")
            elif not h.get("veces") and not solo_hora:
                apunta("info", f"no ha saltado ni una vez en {_hace(ahora - desde)}")

        if r.get("activa") and trad:   # para buscar choques entre autos
            for t in trad["cuando"]:
                if t.get("trigger") != "state":
                    continue
                for e in t.get("entity_id") or []:
                    clave = (e, str(t.get("to")), str(t.get("from")), str(t.get("attribute")))
                    for paso in trad["entonces"]:
                        srv = str(paso.get("servicio", "")).split(".", 1)[-1]
                        if srv in CONTRARIOS:
                            for objetivo in paso.get("entity_id") or []:
                                firmas.setdefault(clave, []).append((rid, objetivo, srv))

        resultado.append({"id": rid, "nombre": r.get("nombre", rid), "activa": bool(r.get("activa")),
                          "problemas": problemas})

    por_id = {x["id"]: x for x in resultado}
    for ciclo, por in bucles(autos):
        nombres = " → ".join(f"«{autos.reglas[c]['nombre']}»" for c in ciclo + [ciclo[0]])
        for rid in ciclo:
            if rid in por_id:
                por_id[rid]["problemas"].append({"nivel": "aviso", "arreglo": None, "texto":
                    (f"puede entrar en bucle: se dispara a sí misma al cambiar «{por}»" if len(ciclo) == 1 else
                     f"pueden llamarse en cadena sin fin: {nombres} (por «{por}»)"), "como": como_arreglar("bucle")})
    for clave, lista in firmas.items():
        for i, (rid_a, obj_a, srv_a) in enumerate(lista):
            for rid_b, obj_b, srv_b in lista[i + 1:]:
                if rid_a != rid_b and obj_a == obj_b and CONTRARIOS.get(srv_a) == srv_b:
                    nom = casa.vista(obj_a)["nombre"] if obj_a in casa.estados else obj_a
                    for yo, otra in ((rid_a, rid_b), (rid_b, rid_a)):
                        por_id[yo]["problemas"].append({"nivel": "aviso", "arreglo": None, "texto":
                            f"choca con «{por_id[otra]['nombre']}»: ante lo mismo, una enciende y otra apaga «{nom}»",
                            "como": como_arreglar("choca con")})

    orden = {"error": 0, "aviso": 1, "info": 2}
    for x in resultado:
        x["nivel"] = min((orden[p["nivel"]] for p in x["problemas"]), default=3)
    resultado.sort(key=lambda x: (x["nivel"], x["nombre"].lower()))
    return resultado


_RESULTADO = {"turn_on": "on", "turn_off": "off", "toggle": None, "open_cover": "open", "close_cover": "closed"}


def bucles(autos) -> list[tuple[list[str], str]]:
    """Ciclos entre autos encendidas: la acción de una cambia el aparato que dispara a la siguiente, y vuelve.
    Una sola auto solo cuenta si conmuta (toggle) el mismo aparato que la dispara con cualquier cambio."""
    acciones: dict[str, list[tuple[str, str | None]]] = {}
    disparos: dict[str, list[tuple[str, str | None]]] = {}
    for rid, r in autos.reglas.items():
        trad = r.get("traducida")
        if not r.get("activa") or not trad:
            continue
        for t in trad["cuando"]:
            if t.get("trigger") == "state" and not t.get("attribute"):
                for e in t.get("entity_id") or []:
                    disparos.setdefault(rid, []).append((e, None if t.get("to") in (None, "") else str(t.get("to"))))
        def mirar(pasos):
            for paso in pasos or []:
                srv = str(paso.get("servicio", "")).split(".", 1)[-1]
                if srv in _RESULTADO:
                    for e in paso.get("entity_id") or []:
                        acciones.setdefault(rid, []).append((e, _RESULTADO[srv]))
                if "orden" in paso and paso["orden"] in _RESULTADO:
                    for e in paso.get("entity_id") or []:
                        acciones.setdefault(rid, []).append((e, _RESULTADO[paso["orden"]]))
                for k in ("entonces", "si_no", "pasos", "secuencia"):
                    if isinstance(paso.get(k), list):
                        mirar(paso[k])
        mirar(trad["entonces"])

    def enlaces(a):
        for b, ds in disparos.items():
            for e, to in ds:
                for e2, res in acciones.get(a, []):
                    if e == e2 and (to is None or res is None or to == res):
                        yield b, e
    hallados, vistos = [], set()
    for rid in acciones:
        for b, e in enlaces(rid):
            if b == rid:
                if any(res is None for e2, res in acciones[rid] if e2 == e) and any(to is None for e3, to in disparos[rid] if e3 == e):
                    hallados.append(([rid], e))
                continue
            for c, e2 in enlaces(b):                    # ciclos de 2 (los de más pasos son raros y dan falsos)
                if c == rid and frozenset((rid, b)) not in vistos:
                    vistos.add(frozenset((rid, b)))
                    hallados.append(([rid, b], e))
    return hallados


def aparatos_sin_respuesta(casa, ahora: float | None = None) -> list[dict]:
    """Aparatos que hoy no hicieron caso a una orden (venga de una auto, de Alexa o de la pantalla)."""
    ahora = ahora or time.time()
    sal = []
    for eid, fallos in sorted((getattr(casa, "sin_respuesta", {}) or {}).items()):
        hoy = [f for f in fallos if ahora - f["ts"] < DIA]
        if hoy:
            u = hoy[-1]
            sal.append({"nivel": "aviso", "arreglo": None, "como": como_arreglar("no responde"),
                        "texto": f"«{casa.vista(eid)['nombre'] if eid in casa.estados else eid}» no respondió {len(hoy)} "
                                 f"{'vez' if len(hoy) == 1 else 'veces'} hoy (última {time.strftime('%H:%M', time.localtime(u['ts']))}: "
                                 f"{u['accion']}{'' if u['valor'] is None else ' ' + str(u['valor'])}, siguió «{u['quedo']}»"
                                 f"{', ' + u['causa'] if u['causa'] else ''})"})
    return sal


def resumen(diag: list[dict]) -> dict:
    cuenta = {"error": 0, "aviso": 0, "info": 0}
    for x in diag:
        for p in x["problemas"]:
            cuenta[p["nivel"]] += 1
    return {"autos_con_problemas": sum(1 for x in diag if x["problemas"]), **cuenta}


def cambiar_en(cfg, viejo: str, nuevo: str):
    """Copia de la auto con un entity_id cambiado por otro (solo donde aparece entero)."""
    if isinstance(cfg, dict):
        return {k: cambiar_en(v, viejo, nuevo) for k, v in cfg.items()}
    if isinstance(cfg, list):
        return [cambiar_en(v, viejo, nuevo) for v in cfg]
    if isinstance(cfg, str):
        return re.sub(rf"(?<![a-z0-9_.]){re.escape(viejo)}(?![a-z0-9_])", nuevo, cfg)
    return cfg


def cambiar_aparato(cfg, aparato: str, eid: str):
    """Copia de la auto donde las acciones al aparato perdido pasan a ir a la entidad «eid»."""
    from .autos import _DEVICE_ACCION

    if isinstance(cfg, list):
        return [cambiar_aparato(v, aparato, eid) for v in cfg]
    if not isinstance(cfg, dict):
        return cfg
    if cfg.get("device_id") == aparato and cfg.get("type") and cfg.get("domain"):
        srv = _DEVICE_ACCION.get(cfg["type"], cfg["type"])
        return {"action": f"{eid.split('.', 1)[0]}.{srv}", "target": {"entity_id": eid}}
    nuevo = {}
    for k, v in cfg.items():
        if k == "target" and isinstance(v, dict) and v.get("device_id"):
            devs = v["device_id"] if isinstance(v["device_id"], list) else [v["device_id"]]
            if aparato in devs:
                v = dict(v)
                resto = [d for d in devs if d != aparato]
                if resto:
                    v["device_id"] = resto
                else:
                    v.pop("device_id")
                ids = v.get("entity_id") or []
                v["entity_id"] = (ids if isinstance(ids, list) else [ids]) + [eid]
        nuevo[k] = cambiar_aparato(v, aparato, eid)
    return nuevo
