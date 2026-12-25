"""Lo que IALABHOME saca de la historia de la casa (home/historial.py):

  simular()      ¿cuándo habría saltado esta auto los últimos días?
  porque()       ¿por qué ha pasado esto? (quién dio la orden, y por qué saltó la auto)
  pregunta()     lo mismo, preguntado en castellano: «¿por qué se encendió la luz del recibidor a las 3?»
  costumbres()   lo que se hace a mano casi cada día a la misma hora → auto propuesta (apagada)
  pilas()        cuántos días le quedan a cada pila, por lo que baja cada día
  consumo()      qué aparatos gastan, por los saltos del medidor de consumo de la casa
  Presencia      simular que hay alguien: repite las luces de hace una semana
Todo propone; nada se enciende ni se guarda sin que lo pida alguien.
"""
from __future__ import annotations

import json
import random
import re
import statistics
import threading
import time
import unicodedata
from datetime import datetime, timedelta

from . import config

DOMINIOS_MANDABLES = ("light.", "switch.", "cover.", "fan.", "input_boolean.", "climate.")


def _sin_tildes(t: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", str(t).lower()) if unicodedata.category(c) != "Mn")


def _hora(ts: float) -> str:
    d = datetime.fromtimestamp(ts)
    hoy = datetime.now().date()
    if d.date() == hoy:
        dia = "hoy"
    elif d.date() == hoy - timedelta(days=1):
        dia = "ayer"
    else:
        dia = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"][d.weekday()] + f" {d.day}"
    return f"{dia} a las {d:%H:%M}"


_PALABRA_ESTADO = {"on": "encendido", "off": "apagado", "open": "abierta", "closed": "cerrada", "opening": "abriéndose",
                   "closing": "cerrándose", "unavailable": "sin conexión", "unknown": "sin dato"}
_PALABRA_ORDEN = {"turn_on": "encender", "turn_off": "apagar", "toggle": "cambiar", "open_cover": "subir",
                  "close_cover": "bajar", "stop_cover": "parar", "set_cover_position": "poner al", "press": "pulsar"}


def _estado(v, clase: str = "") -> str:
    if clase in ("occupancy", "motion", "presence"):
        return {"on": "detecta a alguien", "off": "ya no detecta a nadie"}.get(str(v), _PALABRA_ESTADO.get(str(v), str(v)))
    if clase in ("door", "window", "opening", "garage_door"):
        return {"on": "abierta", "off": "cerrada"}.get(str(v), _PALABRA_ESTADO.get(str(v), str(v)))
    return _PALABRA_ESTADO.get(str(v), str(v))


def _motivo(texto: str) -> str:
    """«PIR recibidor → on» → «PIR recibidor → encendido»."""
    return re.sub(r"→ (\w+)$", lambda m: "→ " + _estado(m.group(1)), texto)


# --------------------------------------------------------------------------- simular una auto
def simular(autos, traducida: dict, dias: int = 7, hasta: float | None = None) -> dict:
    """Repasa los últimos `dias` de la historia y dice cuándo habría saltado la auto.
    Devuelve {"saltos": [{t, cuando, motivo, si}], "veces", "bloqueadas", "sin_datos", "avisos"}."""
    from .autos import _dia_vale, _en_rango, _lista, _num, _segundos, _segundos_con_signo, hora_del_sol

    casa = autos.casa
    hasta = hasta or time.time()
    desde = hasta - dias * 86400
    cuando = traducida.get("cuando") or []
    avisos: list[str] = []
    # los estados de partida: los de ahora, corregidos con el valor de antes del primer cambio que se vea
    est = {e: {"state": v.get("state"), "attributes": dict(v.get("attributes") or {}), "ts": 0}
           for e, v in casa.estados.items()}
    eventos = list(casa.historial.leer(desde, hasta, tipos={"c", "boton"}))
    vistos: set[str] = set()
    for ev in eventos:
        if ev["k"] == "c" and ev["e"] not in vistos:
            vistos.add(ev["e"])
            est.setdefault(ev["e"], {"state": None, "attributes": {}, "ts": 0})["state"] = ev.get("a")
    # las horas fijas y el sol, como sucesos más
    reloj = []
    dia = datetime.fromtimestamp(desde).replace(hour=0, minute=0, second=0, microsecond=0)
    while dia.timestamp() <= hasta:
        for n, t in enumerate(cuando):
            if t["trigger"] == "time" and _dia_vale(dia, t.get("weekday")):
                for at in _lista(t["at"]):
                    try:
                        h, m, s = (list(map(int, str(at).split(":"))) + [0, 0])[:3]
                    except ValueError:
                        continue
                    reloj.append({"t": dia.replace(hour=h, minute=m, second=s).timestamp(), "k": "reloj",
                                  "m": f"son las {h:02d}:{m:02d}"})
            elif t["trigger"] == "sol" and autos.lugar:
                h = hora_del_sol(dia, t["evento"], *autos.lugar)
                if h:
                    reloj.append({"t": (h + timedelta(seconds=_segundos_con_signo(t.get("offset", 0)))).timestamp(),
                                  "k": "reloj", "m": "se pone el sol" if t["evento"] == "sunset" else "sale el sol"})
        dia += timedelta(days=1)
    sucesos = sorted([e for e in eventos] + [r for r in reloj if desde <= r["t"] <= hasta], key=lambda e: e["t"])
    if any(t["trigger"] not in ("state", "numeric_state", "time", "sol", "accion_zigbee") for t in cuando):
        avisos.append("algún «cuándo» no se puede repasar sobre la historia (solo cambios, horas, sol y botones)")
    if any(t.get("attribute") for t in cuando if t["trigger"] in ("state", "numeric_state")):
        avisos.append("los «cuándo» que miran un atributo no se repasan: la historia guarda solo el estado")
    saltos: list[dict] = []
    pendientes: dict = {}            # (n, eid) -> (ts en que saltaría, motivo)

    def saltar(ts: float, motivo: str) -> None:
        ahora = datetime.fromtimestamp(ts)
        si = all(autos.cumple(c, est, ahora) for c in traducida.get("si") or [])
        saltos.append({"t": ts, "cuando": _hora(ts), "motivo": motivo, "si": si})

    def vencer(hasta_ts: float) -> None:
        for clave, (ts, motivo) in sorted(list(pendientes.items()), key=lambda x: x[1][0]):
            if ts <= hasta_ts:
                pendientes.pop(clave)
                saltar(ts, motivo)

    for ev in sucesos:
        vencer(ev["t"])
        if ev["k"] == "reloj":
            saltar(ev["t"], ev["m"])
            continue
        if ev["k"] == "boton":
            for t in cuando:
                if t["trigger"] == "accion_zigbee" and t.get("ieee") == ev.get("ieee") and t.get("accion") == ev.get("acc"):
                    saltar(ev["t"], f"botón Zigbee: {ev.get('acc')}")
            continue
        eid = ev["e"]
        previo = dict(est.get(eid) or {"state": None, "attributes": {}})
        nuevo = {"state": ev.get("v"), "attributes": previo.get("attributes") or {}, "ts": ev["t"]}
        est[eid] = nuevo
        nombre = casa.vista(eid)["nombre"]
        clase = str((casa.vista(eid)["attrs"] or {}).get("device_class") or "")
        for n, t in enumerate(cuando):
            if t["trigger"] not in ("state", "numeric_state") or eid not in t["entity_id"] or t.get("attribute"):
                continue
            clave = (n, eid)
            if autos._dispara(t, eid, previo, nuevo, ""):
                espera = _segundos(t.get("for"))
                pendientes.pop(clave, None)
                if espera <= 0:
                    saltar(ev["t"], f"{nombre} → {_estado(nuevo['state'], clase)}")
                else:
                    pendientes[clave] = (ev["t"] + espera, f"{nombre} lleva {int(espera)} s: {_estado(nuevo['state'], clase)}")
            elif clave in pendientes:
                sigue = (t["trigger"] == "state" and (t.get("to") is None or str(nuevo["state"]) in [str(x) for x in _lista(t["to"])])) or \
                        (t["trigger"] == "numeric_state" and _en_rango(_num(nuevo), t))
                if not sigue:
                    pendientes.pop(clave)
    vencer(hasta)
    dias_con = casa.historial.dias_con_datos()
    return {"saltos": saltos[-200:], "veces": sum(1 for s in saltos if s["si"]),
            "bloqueadas": sum(1 for s in saltos if not s["si"]), "dias": dias,
            "sin_datos": not dias_con, "desde_dia": dias_con[0] if dias_con else None, "avisos": avisos}


# --------------------------------------------------------------------------- ¿por qué?
def porque(casa, eid: str, hasta: float | None = None) -> dict:
    """El último cambio de `eid` (antes de `hasta`) y su causa."""
    hasta = hasta or time.time() + 1          # +1: los sucesos se apuntan redondeados a la décima
    nombre = casa.vista(eid)["nombre"]
    autos = getattr(casa, "autos", None)
    if autos is not None and eid in autos.reglas:      # una auto no «cambia»: salta
        h = autos.historial.get(eid) or {}
        if h.get("ultima"):
            motivo = str(h.get("motivo") or "").strip()
            return {"ok": True, "texto": f"«{nombre}» saltó por última vez {_hora(h['ultima'])}"
                                         + (f" ({motivo})." if motivo else ".")}
        return {"ok": False, "texto": f"«{nombre}» aún no ha saltado desde que la lleva IALABHOME."}
    cambio = None
    for ev in casa.historial.leer(hasta - 3 * 86400, hasta, eids={eid}, tipos={"c"}):
        if str(ev.get("v")) not in ("unavailable", "unknown"):
            cambio = ev
    if not cambio:
        return {"ok": False, "texto": f"No tengo apuntado ningún cambio de «{nombre}» en los últimos días."}
    t = cambio["t"]
    orden = None
    for ev in casa.historial.leer(t - 20, t + 1, eids={eid}, tipos={"o"}):
        orden = ev
    clase = str((casa.vista(eid)["attrs"] or {}).get("device_class") or "")
    que = f"«{nombre}»: {_estado(cambio.get('v'), clase)}, {_hora(t)}"
    if not orden:
        return {"ok": True, "t": t, "texto": que + ". Nadie lo mandó desde IALABHOME: fue a mano (en el aparato o su "
                "interruptor), desde la app del fabricante o por su cuenta."}
    quien = orden.get("c") or "alguien desde IALABHOME"
    texto = f"{que}. Lo mandó {quien}"
    m = re.match(r"la auto «(.+)»", quien)
    if m:
        motivo = None
        for ev in casa.historial.leer(t - 6 * 3600, t + 1, tipos={"auto"}):
            if ev.get("n") == m.group(1) and ev.get("si"):
                motivo = ev
        if motivo:
            texto += f", que saltó porque {_motivo(motivo['m'])}"
            if motivo["t"] < t - 30:
                texto += f" (a las {datetime.fromtimestamp(motivo['t']):%H:%M}, y esperó hasta las {datetime.fromtimestamp(t):%H:%M})"
    return {"ok": True, "t": t, "texto": texto + "."}


_NUM = {"una": 1, "uno": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8,
        "nueve": 9, "diez": 10, "once": 11, "doce": 12}
_VACIAS = set("por que porque se ha he el la los las de del en a al y o un una esta este esto mi me lo le ayer hoy "
              "noche manana tarde madrugada encendio apago encendido apagado abrio cerro subio bajo abierto cerrado "
              "abierta cerrada pasa paso ha sido quien mando sobre las hora horas ".split())


def pregunta(casa, texto: str) -> str:
    """«¿por qué se encendió la luz del recibidor a las 3?» → la explicación."""
    t = _sin_tildes(texto)
    palabras = [p for p in re.findall(r"[a-z0-9ñ]+", t) if p not in _VACIAS]
    mejor, puntos = None, 0
    for eid in casa.estados:
        if not eid.startswith(DOMINIOS_MANDABLES + ("binary_sensor.", "lock.")):
            continue
        nom = set(re.findall(r"[a-z0-9ñ]+", _sin_tildes(casa.vista(eid)["nombre"]))) | set(eid.split(".", 1)[1].split("_"))
        p = sum(1 for w in palabras if w in nom)
        if p > puntos or (p == puntos and mejor and len(eid) < len(mejor)):
            mejor, puntos = eid, p
    if not mejor or puntos == 0:
        return "No sé de qué aparato me hablas. Prueba con su nombre, como sale en la pantalla."
    hasta = time.time() + 1
    ayer = re.search(r"\b(ayer|yesterday|ontem)\b", t)
    m = re.search(r"\b(?:a las|at|as) (\d{1,2}|" + "|".join(_NUM) + r")(?:[:.h ](\d{2}))?", t)
    if m:
        h = int(m.group(1)) if m.group(1).isdigit() else _NUM[m.group(1)]
        if re.search(r"tarde|noche|noite|pm|evening|night|afternoon", t) and h < 12:
            h += 12
        dia = datetime.now() - (timedelta(days=1) if ayer else timedelta())
        momento = dia.replace(hour=h % 24, minute=int(m.group(2) or 59), second=59)
        if momento.timestamp() > hasta:
            momento -= timedelta(days=1)
        hasta = momento.timestamp()
    elif ayer:
        hasta = (datetime.now().replace(hour=23, minute=59, second=59) - timedelta(days=1)).timestamp()
    return porque(casa, mejor, hasta)["texto"]


# --------------------------------------------------------------------------- costumbres
MIN_DIAS_COSTUMBRE = 4
VENTANA_MIN = 25


def _descartadas() -> set:
    try:
        return set(json.loads((config.DATOS / "costumbres_descartadas.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return set()


def descartar_costumbre(clave: str) -> None:
    d = _descartadas() | {clave}
    (config.DATOS / "costumbres_descartadas.json").write_text(json.dumps(sorted(d)), encoding="utf-8")


def costumbres(autos, dias: int = 14) -> list[dict]:
    """Lo que se hace a mano (o desde la pantalla) casi cada día a la misma hora y ninguna auto hace ya."""
    casa = autos.casa
    hasta = time.time()
    ordenes_auto: list[tuple[float, str]] = []
    a_mano: dict[tuple[str, str], list[float]] = {}
    ultimo_orden: dict[str, tuple[float, str]] = {}
    for ev in casa.historial.leer(hasta - dias * 86400, hasta, tipos={"c", "o"}):
        e = ev.get("e", "")
        if not e.startswith(DOMINIOS_MANDABLES) or e.startswith("climate."):
            continue
        if ev["k"] == "o":
            ultimo_orden[e] = (ev["t"], ev.get("c") or "")
            continue
        v = str(ev.get("v"))
        if v not in ("on", "off", "open", "closed"):
            continue
        orden = ultimo_orden.get(e)
        if orden and ev["t"] - orden[0] < 20 and orden[1] and orden[1] != "la pantalla":
            continue                 # lo hizo una auto, un script o la presencia: no es costumbre
        a_mano.setdefault((e, v), []).append(ev["t"])
    # lo que ya hacen a su hora las autos encendidas: (aparato, estado, minuto del día)
    hechos = []
    for r in autos.reglas.values():
        if not (r.get("activa") and r.get("traducida")):
            continue
        horas = []
        for t in r["traducida"].get("cuando") or []:
            if t.get("trigger") == "time":
                for at in (t["at"] if isinstance(t["at"], list) else [t["at"]]):
                    try:
                        h_, m_ = map(int, str(at).split(":")[:2])
                        horas.append(h_ * 60 + m_)
                    except ValueError:
                        pass
        for eid_, est_ in _hace(r["traducida"].get("entonces")):
            hechos += [(eid_, est_, m) for m in horas]
    fuera = _descartadas()
    salida = []
    for (eid, v), marcas in a_mano.items():
        sol = _atado_al_sol(marcas)
        if sol:                       # va con el sol (al anochecer…) mejor que con el reloj
            clave_sol = f"{eid}|{v}|{sol['evento']}{sol['offset']:+d}"
            if clave_sol not in fuera and not _ya_lo_hace_al_sol(autos, eid, v, sol["evento"]):
                salida.append(_propuesta_sol(eid, v, casa.vista(eid)["nombre"], sol, dias, clave_sol))
            continue
        minutos = sorted((datetime.fromtimestamp(x).hour * 60 + datetime.fromtimestamp(x).minute, x) for x in marcas)
        mejor: list = []
        for i, (m0, _) in enumerate(minutos):
            grupo = [(m, x) for m, x in minutos if abs(m - m0) <= VENTANA_MIN]
            dias_distintos = {datetime.fromtimestamp(x).date() for _, x in grupo}
            if len(dias_distintos) > len({datetime.fromtimestamp(x).date() for _, x in mejor}):
                mejor = grupo
        n_dias = len({datetime.fromtimestamp(x).date() for _, x in mejor})
        if n_dias < MIN_DIAS_COSTUMBRE:
            continue
        med = int(statistics.median(m for m, _ in mejor))
        hh, mm = divmod(med, 60)
        mm = mm - mm % 5
        clave = f"{eid}|{v}|{hh:02d}:{mm:02d}"
        if clave in fuera or any(e == eid and x == v and abs(m - med) <= 45 for e, x, m in hechos):
            continue
        nombre = casa.vista(eid)["nombre"]

        dominio = eid.split(".")[0]
        servicio = {"on": "turn_on", "off": "turn_off", "open": "open_cover", "closed": "close_cover"}[v]
        verbo = {"on": "enciende", "off": "apaga", "open": "sube", "closed": "baja"}[v]
        if dominio == "cover":
            dominio_srv = "cover"
        else:
            dominio_srv = dominio
        yaml_txt = (f"alias: \"{verbo.capitalize()} {nombre} a las {hh:02d}:{mm:02d}\"\n"
                    f"description: \"Propuesta por IALABHOME: lo has hecho {n_dias} de los últimos {dias} días hacia esa hora\"\n"
                    f"triggers:\n  - trigger: time\n    at: \"{hh:02d}:{mm:02d}:00\"\n"
                    f"actions:\n  - action: {dominio_srv}.{servicio}\n    target:\n      entity_id: {eid}\n")
        salida.append({"clave": clave, "eid": eid, "nombre": nombre, "estado": v, "hora": f"{hh:02d}:{mm:02d}",
                       "dias": n_dias, "de": dias, "frase": f"Durante los últimos {dias} días has {VERBOS[v][1]} «{nombre}» "
                       f"hacia las {hh:02d}:{mm:02d} ({n_dias} días). ¿Quieres automatizarlo?", "yaml": yaml_txt})
    return sorted(salida, key=lambda c: -c["dias"])


VERBOS = {"on": ("enciende", "encendido"), "off": ("apaga", "apagado"), "open": ("sube", "subido"), "closed": ("baja", "bajado")}
SERVICIOS = {"on": "turn_on", "off": "turn_off", "open": "open_cover", "closed": "close_cover"}


def _lugar() -> tuple[float, float] | None:
    u = config.leer().get("ubicacion") or {}
    try:
        return float(u["lat"]), float(u["lon"])
    except (KeyError, TypeError, ValueError):
        return None


def _atado_al_sol(marcas: list[float], lugar: tuple[float, float] | None = None) -> dict | None:
    """Si lo que se hace va con el sol (al anochecer, al amanecer) mejor que con el reloj: {evento, offset, dias}.
    Se mira la hora de cada día respecto a la puesta (o salida) de ese mismo día: si así se agrupa más
    apretado que por la hora del reloj, es «al anochecer»."""
    from .autos import hora_del_sol

    lugar = lugar or _lugar()
    if not lugar or len(marcas) < MIN_DIAS_COSTUMBRE:
        return None
    mejor = None
    for evento in ("sunset", "sunrise"):
        por_dia: dict = {}
        for x in marcas:
            t = datetime.fromtimestamp(x)
            ref = hora_del_sol(t, evento, *lugar)
            if ref is None:
                continue
            dif = (t - ref).total_seconds() / 60
            if abs(dif) <= 120:
                por_dia.setdefault(t.date(), []).append((dif, t.hour * 60 + t.minute))
        if len(por_dia) < MIN_DIAS_COSTUMBRE:
            continue
        difs = [min(v, key=lambda d: abs(d[0]))[0] for v in por_dia.values()]
        relojes = [min(v, key=lambda d: abs(d[0]))[1] for v in por_dia.values()]
        med = statistics.median(difs)
        dentro = [d for d in difs if abs(d - med) <= VENTANA_MIN]
        if len(dentro) < MIN_DIAS_COSTUMBRE:
            continue
        disp_sol = statistics.pstdev(dentro)
        disp_reloj = statistics.pstdev(relojes)
        # con el sol si lo explica mejor que el reloj, o si va pegado a la puesta/salida y no peor que el reloj
        # (en dos semanas de invierno la puesta casi no se mueve: ahí manda la cercanía)
        if not (disp_reloj - disp_sol >= 10 or (abs(med) <= 45 and disp_sol <= disp_reloj + 1)):
            continue
        off = int(round(med / 5) * 5)
        if not mejor or len(dentro) > mejor["dias"]:
            mejor = {"evento": evento, "offset": off, "dias": len(dentro)}
    return mejor


def _ya_lo_hace_al_sol(autos, eid: str, v: str, evento: str) -> bool:
    for r in autos.reglas.values():
        tr = r.get("traducida") or {}
        if r.get("activa") and any(t.get("trigger") == "sol" and t.get("evento") == evento for t in tr.get("cuando") or []):
            if (eid, v) in _hace(tr.get("entonces")):
                return True
    return False


def _cuando_sol(evento: str, offset: int) -> str:
    base = "al anochecer" if evento == "sunset" else "al amanecer"
    if abs(offset) < 10:
        return base
    cuanto = f"{abs(offset)} min"
    return f"{cuanto} {'después de' if offset > 0 else 'antes de'} {'anochecer' if evento == 'sunset' else 'amanecer'}"


def _propuesta_sol(eid: str, v: str, nombre: str, sol: dict, dias: int, clave: str) -> dict:
    verbo, participio = VERBOS[v]
    cuando = _cuando_sol(sol["evento"], sol["offset"])
    dominio = eid.split(".")[0]
    off = sol["offset"]
    offset_yaml = f"\n    offset: \"{'-' if off < 0 else ''}00:{abs(off):02d}:00\"" if off else ""
    yaml_txt = (f"alias: \"{verbo.capitalize()} {nombre} {cuando}\"\n"
                f"description: \"Propuesta por IALABHOME: lo has hecho {sol['dias']} de los últimos {dias} días {cuando}\"\n"
                f"triggers:\n  - trigger: sun\n    event: {sol['evento']}{offset_yaml}\n"
                f"actions:\n  - action: {dominio}.{SERVICIOS[v]}\n    target:\n      entity_id: {eid}\n")
    return {"clave": clave, "eid": eid, "nombre": nombre, "estado": v, "hora": cuando, "sol": sol,
            "dias": sol["dias"], "de": dias,
            "frase": f"Durante los últimos {dias} días has {participio} «{nombre}» {cuando} ({sol['dias']} días). "
                     f"¿Quieres automatizarlo?", "yaml": yaml_txt}


def aviso_costumbres(autos) -> str:
    """Texto con las costumbres que aún no se habían avisado (y las apunta como avisadas)."""
    f = config.DATOS / "costumbres_avisadas.json"
    try:
        ya = set(json.loads(f.read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        ya = set()
    nuevas = [c for c in costumbres(autos) if c["clave"] not in ya]
    if not nuevas:
        return ""
    f.write_text(json.dumps(sorted(ya | {c["clave"] for c in nuevas})), encoding="utf-8")
    lineas = ["🧠 La casa ha visto costumbres nuevas:"] + [f"• {c['frase']}" for c in nuevas[:8]]
    lineas.append("Para crear la auto: «Qué pasa» → Costumbres (se guarda apagada).")
    return "\n".join(lineas)


def _hace(acciones) -> list[tuple[str, str]]:
    """(aparato, estado en que lo deja) de las acciones de una auto, también dentro de si/elegir/repetir."""
    salida = []
    estado_de = {"turn_on": "on", "turn_off": "off", "open_cover": "open", "close_cover": "closed"}

    def mirar(x):
        if isinstance(x, dict):
            srv = str(x.get("servicio") or "")
            if srv:
                est = estado_de.get(srv.split(".")[-1])
                ids = x.get("entity_id") or []
                for e in ([ids] if isinstance(ids, str) else ids):
                    if est:
                        salida.append((e, est))
            for v in x.values():
                mirar(v)
        elif isinstance(x, list):
            for v in x:
                mirar(v)

    mirar(acciones)
    return salida


# --------------------------------------------------------------------------- pilas
PILA_MUERTA = 10          # %: por debajo, muchos sensores Zigbee ya fallan


def pilas(casa, dias: int = 30) -> list[dict]:
    hasta = time.time()
    serie: dict[str, list[tuple[float, float]]] = {}
    for ev in casa.historial.leer(hasta - dias * 86400, hasta, tipos={"bat"}):
        serie.setdefault(ev["e"], []).append((ev["t"], float(ev["v"])))
    salida = []
    for eid, v in casa.estados.items():
        b = (v.get("attributes") or {}).get("battery")
        try:
            ahora = float(b)
        except (TypeError, ValueError):
            continue
        puntos = serie.get(eid, [])
        # desde el último cambio de pila (subida grande), que no cuente lo de antes
        for i in range(len(puntos) - 1, 0, -1):
            if puntos[i][1] - puntos[i - 1][1] > 20:
                puntos = puntos[i:]
                break
        quedan = None
        baja_dia = None
        if len(puntos) >= 2 and puntos[-1][0] - puntos[0][0] >= 3 * 86400:
            xs = [(t - puntos[0][0]) / 86400 for t, _ in puntos]
            ys = [p for _, p in puntos]
            mx, my = statistics.fmean(xs), statistics.fmean(ys)
            den = sum((x - mx) ** 2 for x in xs)
            if den > 0:
                pend = sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / den
                if pend < -0.02:
                    baja_dia = -pend
                    quedan = max(0, round((ahora - PILA_MUERTA) / baja_dia))
        salida.append({"eid": eid, "nombre": casa.vista(eid)["nombre"], "pila": ahora, "quedan_dias": quedan,
                       "baja_dia": round(baja_dia, 2) if baja_dia else None, "medidas": len(puntos)})
    return sorted(salida, key=lambda p: (p["quedan_dias"] is None, p["quedan_dias"] or 0, p["pila"]))


# --------------------------------------------------------------------------- consumo por aparato
SALTO_MIN_W = 150


def _w(casa, eid, v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    unidad = str(((casa.estados.get(eid) or {}).get("attributes") or {}).get("unit_of_measurement") or "W").lower()
    return x * 1000 if unidad == "kw" else x


def _nombres_consumo() -> dict:
    try:
        return dict(json.loads((config.DATOS / "consumo_nombres.json").read_text(encoding="utf-8")))
    except (OSError, ValueError, TypeError):
        return {}


def nombrar_consumo(clave: str, nombre: str) -> None:
    d = _nombres_consumo()
    if nombre.strip():
        d[clave] = nombre.strip()[:60]
    else:
        d.pop(clave, None)
    (config.DATOS / "consumo_nombres.json").write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")


def consumo(casa, eid: str, dias: int = 7) -> dict:
    """Busca en el medidor de la casa los «escalones»: algo que entra con X W y, más tarde, sale con ~X W.
    Los que se repiten con la misma potencia son un aparato. Si un enchufe o luz de la casa se enciende a la
    vez casi siempre, se le pone su nombre; si no, se queda como «aparato de ~X W» para que se le ponga."""
    hasta = time.time()
    puntos = [(ev["t"], _w(casa, eid, ev.get("v"))) for ev in casa.historial.leer(hasta - dias * 86400, hasta, eids={eid}, tipos={"c"})]
    puntos = [(t, w) for t, w in puntos if w is not None]
    if len(puntos) < 50:
        return {"listo": False, "puntos": len(puntos)}
    total_kwh = sum(max(w, 0) * min(t2 - t1, 600) for (t1, w), (t2, _) in zip(puntos, puntos[1:])) / 3.6e6
    # escalones
    subidas, bajadas = [], []
    for (t1, w1), (t2, w2) in zip(puntos, puntos[1:]):
        d = w2 - w1
        if t2 - t1 < 120 and abs(d) >= SALTO_MIN_W:
            (subidas if d > 0 else bajadas).append((t2, abs(d)))
    usadas = set()
    episodios = []
    for t, w in subidas:
        for j, (tb, wb) in enumerate(bajadas):
            if j in usadas or tb <= t or tb - t > 6 * 3600:
                continue
            if abs(wb - w) <= max(0.2 * w, 60):
                usadas.add(j)
                episodios.append({"t": t, "fin": tb, "w": (w + wb) / 2})
                break
    # agrupar por potencia
    grupos: list[dict] = []
    for e in sorted(episodios, key=lambda e: e["w"]):
        g = grupos[-1] if grupos else None
        if g and abs(e["w"] - g["w"]) <= 0.15 * g["w"]:
            g["ep"].append(e)
            g["w"] = statistics.median(x["w"] for x in g["ep"])
        else:
            grupos.append({"w": e["w"], "ep": [e]})
    # quién se enciende a la vez
    encendidos = [(ev["t"], ev["e"]) for ev in casa.historial.leer(hasta - dias * 86400, hasta, tipos={"c"})
                  if ev.get("v") == "on" and ev.get("e", "").startswith(("switch.", "light.", "fan.", "climate."))]
    nombres = _nombres_consumo()
    aparatos = []
    for g in grupos:
        if len(g["ep"]) < 3:
            continue
        votos: dict[str, int] = {}
        for e in g["ep"]:
            for t, sw in encendidos:
                if abs(t - e["t"]) <= 15:
                    votos[sw] = votos.get(sw, 0) + 1
        sw, n = max(votos.items(), key=lambda x: x[1]) if votos else (None, 0)
        clave = f"{int(round(g['w'] / 50) * 50)}W"
        kwh = sum(e["w"] * (e["fin"] - e["t"]) for e in g["ep"]) / 3.6e6
        dur = statistics.median((e["fin"] - e["t"]) / 60 for e in g["ep"])
        horas = sorted(datetime.fromtimestamp(e["t"]).hour for e in g["ep"])
        nombre = nombres.get(clave) or (casa.vista(sw)["nombre"] if sw and n >= 0.6 * len(g["ep"]) else None)
        aparatos.append({"clave": clave, "nombre": nombre, "w": int(g["w"]), "veces": len(g["ep"]),
                         "minutos": int(dur), "kwh": round(kwh, 2), "parte": round(100 * kwh / total_kwh, 1) if total_kwh else 0,
                         "hora_tipica": f"{statistics.median(horas):02.0f}:00", "por_enchufe": bool(sw and n >= 0.6 * len(g["ep"]))})
    aparatos.sort(key=lambda a: -a["kwh"])
    medidos = _medidos(casa, eid, hasta - dias * 86400, hasta, total_kwh)
    sabido = sum(a["kwh"] for a in aparatos[:15]) + sum(m["kwh"] for m in medidos if not m["general"])
    return {"listo": True, "dias": dias, "total_kwh": round(total_kwh, 1), "aparatos": aparatos[:15], "medidos": medidos,
            "resto_kwh": round(max(total_kwh - sabido, 0.0), 1)}


def _medidos(casa, eid_casa: str, desde: float, hasta: float, total_kwh: float) -> list[dict]:
    """Lo que la casa ya mide aparato por aparato (enchufes y pinzas con sensor de potencia): eso no hay que
    adivinarlo por saltos. No cuentan el medidor de la casa ni los sensores del inversor o de las placas."""
    from . import dispositivos, integraciones

    todo = integraciones._leer_todo()
    puestos = {eid_casa} | {str(v).strip() for sec in ("solar", "consumo") for v in (todo.get(sec) or {}).values()
                            if isinstance(v, str) and v.strip().startswith("sensor.")}
    try:                                        # una sola vez: de qué aparato es cada sensor
        de = {i: a["id"] for a in dispositivos.todo(casa)["aparatos"] for i in a["ids"]}
    except Exception:
        de = {}
    aparatos_fuera = {de[e] for e in puestos if e in de}
    candidatos = set()
    for e, s in list(casa.estados.items()):
        if not e.startswith("sensor.") or e in puestos or casa.fuente.get(e) == "ialabhome":
            continue
        if str((s.get("attributes") or {}).get("unit_of_measurement") or "").lower() not in ("w", "kw"):
            continue
        if de.get(e) in aparatos_fuera:
            continue
        candidatos.add(e)
    if not candidatos:
        return []
    puntos: dict[str, list] = {}
    lista = sorted(candidatos)
    for i in range(0, len(lista), 12):          # de doce en doce: así la historia descarta las líneas sin descifrarlas
        for ev in casa.historial.leer(desde, hasta, eids=set(lista[i:i + 12]), tipos={"c"}):
            w = _w(casa, ev["e"], ev.get("v"))
            if w is not None:
                puntos.setdefault(ev["e"], []).append((ev["t"], w))
    out, vistos = [], set()
    for e, ps in puntos.items():
        if len(ps) < 20:
            continue
        ps.append((hasta, ps[-1][1]))
        kwh = sum(max(w, 0) * min(t2 - t1, 1800) for (t1, w), (t2, _) in zip(ps, ps[1:])) / 3.6e6
        if kwh < 0.05:
            continue
        firma = (round(kwh, 1), len(ps))
        if firma in vistos:                      # el mismo medidor visto por dos caminos
            continue
        vistos.add(firma)
        ahora = _w(casa, e, (casa.estados.get(e) or {}).get("state"))
        out.append({"eid": e, "nombre": casa.vista(e)["nombre"], "kwh": round(kwh, 2),
                    "parte": round(100 * kwh / total_kwh, 1) if total_kwh else 0,
                    "w": None if ahora is None else int(round(ahora)),
                    "general": bool(total_kwh and kwh >= 0.6 * total_kwh)})      # mide casi toda la casa: es otro medidor general
    out.sort(key=lambda m: -m["kwh"])
    return out


# --------------------------------------------------------------------------- simular presencia
PRESENCIA = "switch.simular_presencia"


class Presencia:
    """Con el interruptor «Simular que hay alguien» encendido, repite cada minuto los encendidos y
    apagados de las luces (y persianas, si se quiere) de hace 7 días, movidos unos minutos al azar."""

    def __init__(self, casa) -> None:
        self.casa = casa
        self._fichero = config.DATOS / "presencia.json"
        self.ajustes = self._leer()
        self._parar = False
        self._desfase = 0
        self._dia = ""
        self.casa.desde_directo(PRESENCIA, {"state": "on" if self.ajustes.get("activa") else "off",
                                            "attributes": {"friendly_name": "Simular que hay alguien", "icon": "mdi:home-account"}}, "ialabhome")

    def _leer(self) -> dict:
        try:
            return dict(json.loads(self._fichero.read_text(encoding="utf-8")))
        except (OSError, ValueError, TypeError):
            return {"activa": False, "persianas": False}

    def _escribir(self) -> None:
        self._fichero.write_text(json.dumps(self.ajustes), encoding="utf-8")

    def tiene(self, eid: str) -> bool:
        return eid == PRESENCIA

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        si = {"turn_on": True, "turn_off": False, "toggle": not self.ajustes.get("activa")}.get(accion)
        if si is None:
            raise ValueError(f"{accion} no se puede")
        self.poner(si)
        return "ialabhome"

    def poner(self, activa: bool, persianas: bool | None = None) -> None:
        self.ajustes["activa"] = bool(activa)
        if persianas is not None:
            self.ajustes["persianas"] = bool(persianas)
        self._escribir()
        self.casa.desde_directo(PRESENCIA, {"state": "on" if activa else "off", "attributes": {}}, "ialabhome")
        self.casa.log(f"PRESENCIA · simular que hay alguien: {'SÍ' if activa else 'no'}")

    def _vale(self, eid: str) -> bool:
        if eid.startswith("light."):
            return True
        if eid.startswith("switch."):
            n = _sin_tildes(self.casa.vista(eid)["nombre"] + " " + eid)
            return any(p in n for p in ("luz", "lampara", "light", "lamp", "foco", "aplique", "tira"))
        return eid.startswith("cover.") and self.ajustes.get("persianas")

    def que_haria(self, ahora: float) -> list[tuple[str, str]]:
        """Lo que pasó hace 7 días en este minuto (con el desfase del día)."""
        hace = ahora - 7 * 86400 - self._desfase * 60
        out = []
        for ev in self.casa.historial.leer(hace - 60, hace, tipos={"c"}):
            if self._vale(ev["e"]) and str(ev.get("v")) in ("on", "off", "open", "closed"):
                out.append((ev["e"], str(ev["v"])))
        return out

    def arrancar(self) -> None:
        threading.Thread(target=self._bucle, name="presencia", daemon=True).start()

    def _bucle(self) -> None:
        from .motor import causa
        while not self._parar:
            time.sleep(60 - time.time() % 60 + 1)
            if not self.ajustes.get("activa"):
                continue
            hoy = datetime.now().date().isoformat()
            if hoy != self._dia:
                self._dia, self._desfase = hoy, random.randint(-12, 12)
            for eid, v in self.que_haria(time.time()):
                accion = {"on": "turn_on", "off": "turn_off", "open": "open_cover", "closed": "close_cover"}[v]
                try:
                    with causa("«Simular que hay alguien»"):
                        self.casa.accion(eid, accion)
                except Exception as exc:
                    self.casa.log(f"PRESENCIA · no he podido {accion} {eid}: {exc}")


def sensor_consumo() -> str:
    """El medidor de consumo de toda la casa: el de «Qué aparato gasta», o si no el de Placas solares."""
    from . import integraciones

    if integraciones.activa("consumo"):
        p = str(integraciones._leer_todo().get("consumo", {}).get("potencia") or "").strip()
        if p:
            return p
    if integraciones.activa("solar"):
        return str(integraciones._leer_todo().get("solar", {}).get("consumo") or "").strip()
    return ""


# --------------------------------------------------------------------------- Telegram contesta
AYUDA = ("Puedes preguntarme:\n"
         "• «¿por qué se encendió la luz del recibidor?» (también «… a las 3», «… ayer»)\n"
         "• «pilas»: las que se acaban antes\n"
         "• «sol»: si sobra sol ahora (para poner la lavadora)\n"
         "• «presencia sí» / «presencia no»: simular que hay alguien en casa")


def responder(casa, texto: str) -> str:
    t = _sin_tildes(texto).strip(" ¿?¡!.")
    # entiende las preguntas en español, inglés y portugués (la respuesta sale en el idioma de la pregunta)
    if t in ("ayuda", "/start", "/help", "hola", "que sabes hacer", "help", "hello", "hi", "ajuda", "oi", "ola",
             "what can you do", "o que voce sabe fazer"):
        return AYUDA
    if re.search(r"\b(por que|porque|quien|why|who|quem)\b", t):
        return pregunta(casa, texto)
    if re.search(r"pila|bateria|batter|pilha", t):
        ps = [p for p in pilas(casa)][:6]
        if not ps:
            return "No veo ningún aparato con pila."
        return "🔋 " + "\n".join(
            f"{p['nombre']}: {p['pila']:.0f} %" + (f", unos {p['quedan_dias']} días" if p["quedan_dias"] is not None else "")
            for p in ps)
    if t.startswith(("sol", "sobra", "solar", "placas", "lavadora", "sun", "panels", "spare", "washing", "paineis", "maquina")):
        if not casa.solar:
            return "Las placas solares no están puestas en Ajustes."
        return casa.solar.semaforo()["texto"]
    if t.startswith(("presencia", "presence", "presenca")) and casa.presencia:
        if t.endswith((" si", " on", " activa", " encender", " yes", " sim", " ativa", " ligar")):
            casa.presencia.poner(True)
            return "Hecho: simulo que hay alguien (repito las luces de hace una semana)."
        if t.endswith((" no", " off", " apaga", " apagar", " nao", " desligar")):
            casa.presencia.poner(False)
            return "Hecho: ya no simulo que hay alguien."
        return f"Simular que hay alguien: {'SÍ' if casa.presencia.ajustes.get('activa') else 'no'}."
    return "No te he entendido.\n" + AYUDA


# --------------------------------------------------------------------------- lo último que ha pasado
CADA_SENSOR = 900     # s: en la lista general, un sensor de números sale como mucho cada cuarto de hora


def registro(casa, texto: str = "", clase: str = "todo", n: int = 150, horas: float = 24,
             eid: str = "", hasta: float | None = None) -> list[dict]:
    """El registro de la casa: los últimos valores de todo, del más nuevo al más viejo.

    `texto` busca por el nombre del aparato; `clase` deja «aparatos» (lo que se manda, puertas,
    movimiento…) o «sensores» (temperatura, potencia…); `eid` enseña un solo aparato con todas
    sus lecturas. En la lista general los sensores de números se aclaran para que no la tapen."""
    hasta = hasta or time.time()
    busca = [p for p in _sin_tildes(texto).split() if p]
    aparatos = DOMINIOS_MANDABLES + ("binary_sensor.", "lock.")
    nombres: dict[str, tuple[str, str, dict]] = {}
    salida: list[dict] = []
    sin_dueno: dict[str, dict] = {}      # último cambio de cada aparato al que aún no se le ha visto la orden
    ultimo_num: dict[str, float] = {}
    for ev in casa.historial.leer_atras(hasta, hasta - horas * 3600):
        k, e = ev.get("k"), ev.get("e", "")
        if k == "o":
            fila = sin_dueno.pop(e, None)
            if fila is not None and 0 <= fila["t"] - ev["t"] < 20:
                fila["quien"] = ev.get("c") or "la pantalla u otro"
            continue
        if k != "c" or not e or (eid and e != eid) or str(ev.get("v")) in ("unavailable", "unknown"):
            continue
        es_aparato = e.startswith(aparatos)
        if (clase == "aparatos" and not es_aparato) or (clase == "sensores" and es_aparato):
            continue
        if e not in nombres:
            v = casa.vista(e)
            nombres[e] = (str(v["nombre"]), _sin_tildes(v["nombre"]), v["attrs"] or {})
        nombre, plano, attrs = nombres[e]
        if busca and not all(p in plano for p in busca):
            continue
        numero = None if es_aparato else _numero_de(ev.get("v"))
        if numero is not None and not eid and not busca:
            if ultimo_num.get(e, float("inf")) - ev["t"] < CADA_SENSOR:
                continue
            ultimo_num[e] = ev["t"]
        if numero is not None:
            estado = f"{numero:g} {attrs.get('unit_of_measurement') or ''}".strip()
        else:
            estado = _estado(ev.get("v"), str(attrs.get("device_class") or ""))
        fila = {"t": ev["t"], "cuando": _hora(ev["t"]), "eid": e, "nombre": nombre, "estado": estado,
                "quien": "", "sensor": not es_aparato}
        if es_aparato and not e.startswith("binary_sensor."):
            fila["quien"] = "a mano o desde su app"
            sin_dueno[e] = fila
        salida.append(fila)
        if len(salida) >= n:
            break
    return salida


def _numero_de(v):
    try:
        return round(float(v), 2)
    except (TypeError, ValueError):
        return None


def ultimos(casa, n: int = 40, horas: float = 48) -> list[dict]:
    """Los últimos cambios de luces, enchufes, persianas, puertas…, con quién los mandó."""
    hasta = time.time()
    ordenes: dict[str, tuple[float, str]] = {}
    salida = []
    for ev in casa.historial.leer(hasta - horas * 3600, hasta, tipos={"c", "o"}):
        e = ev.get("e", "")
        if ev["k"] == "o":
            ordenes[e] = (ev["t"], ev.get("c") or "la pantalla u otro")
            continue
        if not e.startswith(DOMINIOS_MANDABLES + ("binary_sensor.", "lock.")) or str(ev.get("v")) in ("unavailable", "unknown"):
            continue
        o = ordenes.get(e)
        quien = o[1] if o and 0 <= ev["t"] - o[0] < 20 else ("" if e.startswith("binary_sensor.") else "a mano o desde su app")
        salida.append({"t": ev["t"], "cuando": _hora(ev["t"]), "eid": e, "nombre": casa.vista(e)["nombre"],
                       "estado": _estado(ev.get("v"), str((casa.vista(e)["attrs"] or {}).get("device_class") or "")), "quien": quien})
    return salida[-n:][::-1]
