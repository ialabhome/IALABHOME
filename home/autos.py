"""Autos y scripts de IALABHOME: cuándo / si / entonces, escritas en YAML (formato compatible
con el habitual en domótica, para poder pegar autos que ya se tengan).

Lo que se entiende:
- cuándo: state (to/from/for), numeric_state, time, device de sensores
  (occupied, opened, smoke...), que se traducen a state/numeric_state;
- si: state, numeric_state, time (after/before/weekday), and/or/not;
- entonces: servicios (action/service + target/entity_id + data), acciones de
  aparato (turn_on/off, open/close/stop), delay, wait_for_trigger, choose, if,
  y llamar a scripts.
Lo que no (plantillas {{ }} raras, eventos...) se marca y esa auto no se puede
encender: el diagnóstico dice qué falla. Nada de inventar.
"""
from __future__ import annotations

import json
import re
import threading
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from . import config

GUARDADO = "autos_ialabhome.json"
HISTORIAL = "autos_historial.json"   # para el diagnóstico: veces que salta, última vez, último fallo
EDITADAS = "autos_editadas.json"   # cambios hechos en IALABHOME: {cambiadas: {id: cfg}, nuevas: {id: cfg}, borradas: [id]}

_DEVICE_ESTADO = {
    "occupied": "on", "not_occupied": "off", "opened": "on", "not_opened": "off", "motion": "on", "no_motion": "off",
    "smoke": "on", "no_smoke": "off", "vibration": "on", "no_vibration": "off", "moist": "on", "not_moist": "off",
    "turned_on": "on", "turned_off": "off", "present": "on", "not_present": "off", "gas": "on", "no_gas": "off",
}
_DEVICE_NUMERO = {"battery_level", "temperature", "humidity", "illuminance", "irradiance", "power", "energy", "voltage", "current"}
_DEVICE_ACCION = {"turn_on": "turn_on", "turn_off": "turn_off", "toggle": "toggle", "open": "open_cover",
                  "close": "close_cover", "stop": "stop_cover"}


class NoSe(Exception):
    """Algo de la auto que IALABHOME aún no entiende."""


def _lista(x) -> list:
    if x is None:
        return []
    return x if isinstance(x, list) else [x]


def _segundos(v) -> float:
    if v is None:
        return 0.0
    if isinstance(v, (int, float)):
        return float(v)
    if isinstance(v, dict):
        return (float(v.get("days", 0)) * 86400 + float(v.get("hours", 0)) * 3600 + float(v.get("minutes", 0)) * 60
                + float(v.get("seconds", 0)) + float(v.get("milliseconds", 0)) / 1000)
    if isinstance(v, str):
        if "{{" in v:
            raise NoSe("tiempo con plantilla")
        partes = [float(p) for p in v.split(":")]
        while len(partes) < 3:
            partes.insert(0, 0.0)
        return partes[0] * 3600 + partes[1] * 60 + partes[2]
    raise NoSe(f"tiempo raro: {v!r}")


# La única plantilla que se entiende: el estado de una entidad, tal cual («{{ states('sensor.x') }}»).
_ESTADO_DE = re.compile(r"\{\{\s*states\(\s*['\"]([a-z_]+\.[\w]+)['\"]\s*\)\s*\}\}")
# Servicio que sale de un estado: «script.{{ states('input_select.menu') }}» (el menú del aire).
_SERVICIO_DE = re.compile(r"([a-z_]+\.)?(\{\{\s*states\(\s*['\"][a-z_]+\.[\w]+['\"]\s*\)\s*\}\})")


_IS_STATE = re.compile(r"""is_state\(\s*['"]([a-z_]+\.[\w]+)['"]\s*,\s*['"]([^'"]*)['"]\s*\)""")


def plantilla_a_condicion(texto) -> dict | None:
    """«{{ is_state('a', 'on') and (is_state('b', 'off') or not is_state('c', 'x')) }}» → condición de IALABHOME.
    Es lo que escriben los editores de automatizaciones al juntar dos cosas («pir on y puerta abierta»).
    Cualquier otra plantilla → None (no se adivina)."""
    t = str(texto or "").strip()
    if not (t.startswith("{{") and t.endswith("}}")):
        return None
    t = t[2:-2]
    fichas: list[tuple[str, object]] = []
    i = 0
    while i < len(t):
        if t[i].isspace():
            i += 1
            continue
        m = _IS_STATE.match(t, i)
        if m:
            fichas.append(("estado", (m.group(1), m.group(2))))
            i = m.end()
            continue
        m = re.match(r"(and|or|not)\b|[()]", t[i:])
        if not m:
            return None
        fichas.append((m.group(0), None))
        i += len(m.group(0))
    pos = 0

    def ver():
        return fichas[pos][0] if pos < len(fichas) else None

    def tomar():
        nonlocal pos
        pos += 1
        return fichas[pos - 1]

    def o():
        partes = [y()]
        while ver() == "or":
            tomar()
            partes.append(y())
        return partes[0] if len(partes) == 1 else {"condition": "or", "conditions": partes}

    def y():
        partes = [no()]
        while ver() == "and":
            tomar()
            partes.append(no())
        return partes[0] if len(partes) == 1 else {"condition": "and", "conditions": partes}

    def no():
        if ver() == "not":
            tomar()
            return {"condition": "not", "conditions": [no()]}
        if ver() == "(":
            tomar()
            r = o()
            if tomar()[0] != ")":
                raise ValueError
            return r
        tipo, val = tomar()
        if tipo != "estado":
            raise ValueError
        return {"condition": "state", "entity_id": [val[0]], "state": val[1], "for": None, "attribute": None}

    try:
        r = o()
    except (ValueError, IndexError):
        return None
    return r if pos == len(fichas) else None


def _ids_condicion(c: dict) -> list[str]:
    if c["condition"] in ("and", "or", "not"):
        return [e for x in c["conditions"] for e in _ids_condicion(x)]
    return list(c.get("entity_id") or [])


def _sin_plantillas(x, donde: str) -> None:
    if isinstance(x, str) and ("{{" in x or "{%" in x) and not (donde == "entonces" and _ESTADO_DE.fullmatch(x.strip())):
        raise NoSe(f"plantilla en {donde}")
    if isinstance(x, dict):
        for k, v in x.items():
            _sin_plantillas(v, donde)
    if isinstance(x, list):
        for v in x:
            _sin_plantillas(v, donde)


class Traductor:
    """Pasa lo de «aparato» (device_id + id interno) a entity_id normales."""

    def __init__(self, entidades: list[dict], aparatos: list[dict] | None = None) -> None:
        self.por_id = {e["id"]: e["entity_id"] for e in entidades if e.get("id")}
        self.del_aparato: dict[str, list[str]] = {}
        for e in entidades:
            if e.get("device_id") and not e.get("disabled_by"):
                self.del_aparato.setdefault(e["device_id"], []).append(e["entity_id"])
        area_ap = {a["id"]: a.get("area_id") for a in aparatos or [] if a.get("id")}
        self.de_area: dict[str, list[str]] = {}
        for e in entidades:
            ar = e.get("area_id") or area_ap.get(e.get("device_id"))
            if ar and e.get("entity_id") and not e.get("disabled_by"):
                self.de_area.setdefault(ar, []).append(e["entity_id"])
        self.ieee: dict[str, str] = {}
        self.telegram: set[str] = set()   # el bot de Telegram del HASS: IALABHOME lo manda por su propio Telegram
        for a in aparatos or []:
            if any(len(i) == 2 and i[0] == "telegram_bot" for i in a.get("identifiers") or []):
                self.telegram.add(a["id"])
            for ident in a.get("identifiers") or []:
                if len(ident) == 2 and ident[0] == "mqtt" and str(ident[1]).startswith("zigbee2mqtt_0x"):
                    self.ieee[a["id"]] = str(ident[1])[len("zigbee2mqtt_"):]

    def entidades_de(self, aparato: str, dominio: str) -> list[str]:
        ids = [e for e in self.del_aparato.get(aparato, []) if e.split(".", 1)[0] == dominio]
        if not ids:
            raise NoSe(f"aparato sin entidad de {dominio} ({aparato})")
        return ids

    def entidad(self, x: str) -> str:
        if re.fullmatch(r"[a-z_]+\.[a-z0-9_]+", x or ""):
            return x
        if x in self.por_id:
            return self.por_id[x]
        raise NoSe(f"aparato sin entidad conocida ({x})")

    def disparador(self, t: dict) -> dict:
        tipo = t.get("trigger") or t.get("platform")
        if tipo == "device":
            dom = t.get("domain")
            if dom == "binary_sensor" and t.get("type") in _DEVICE_ESTADO:
                return {"trigger": "state", "entity_id": [self.entidad(t["entity_id"])],
                        "to": _DEVICE_ESTADO[t["type"]], "for": t.get("for")}
            if dom == "sensor" and t.get("type") in _DEVICE_NUMERO:
                return {"trigger": "numeric_state", "entity_id": [self.entidad(t["entity_id"])],
                        "above": t.get("above"), "below": t.get("below"), "for": t.get("for")}
            if dom in ("switch", "light", "fan") and t.get("type") in ("turned_on", "turned_off"):
                return {"trigger": "state", "entity_id": [self.entidad(t["entity_id"])],
                        "to": _DEVICE_ESTADO[t["type"]], "for": t.get("for")}
            if dom == "mqtt" and t.get("type") == "action" and t.get("subtype") and t.get("device_id") in self.ieee:
                return {"trigger": "accion_zigbee", "ieee": self.ieee[t["device_id"]], "accion": t["subtype"]}
            raise NoSe(f"disparador de aparato {dom}/{t.get('type')}/{t.get('subtype') or ''}")
        if tipo == "state":
            _sin_plantillas(t, "cuándo")
            return {"trigger": "state", "entity_id": [self.entidad(e) for e in _lista(t.get("entity_id"))],
                    "to": t.get("to"), "from": t.get("from"), "for": t.get("for"), "attribute": t.get("attribute")}
        if tipo == "numeric_state":
            _sin_plantillas(t, "cuándo")
            if t.get("value_template"):
                raise NoSe("numeric_state con plantilla")
            return {"trigger": "numeric_state", "entity_id": [self.entidad(e) for e in _lista(t.get("entity_id"))],
                    "above": t.get("above"), "below": t.get("below"), "for": t.get("for"), "attribute": t.get("attribute")}
        if tipo == "time":
            horas = []
            for h in _lista(t.get("at")):
                if not isinstance(h, str) or not re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", h):
                    raise NoSe(f"hora que no es fija ({h})")
                horas.append(h if h.count(":") == 2 else h + ":00")
            return {"trigger": "time", "at": horas, "weekday": t.get("weekday")}
        if tipo == "sun":
            if t.get("event") not in ("sunset", "sunrise"):
                raise NoSe(f"sol «{t.get('event')}»")
            return {"trigger": "sol", "evento": t["event"], "offset": _segundos_con_signo(t.get("offset"))}
        if tipo == "homeassistant":
            return {"trigger": "arranque"}
        if tipo == "template":
            cond = plantilla_a_condicion(t.get("value_template"))
            if not cond:
                raise NoSe("disparador «template» que no es de estados («is_state»)")
            cond = self.condicion(cond)
            return {"trigger": "plantilla", "condicion": cond, "entity_id": sorted(set(_ids_condicion(cond))), "for": t.get("for")}
        raise NoSe(f"disparador «{tipo}»")

    def condicion(self, c) -> dict:
        if isinstance(c, str):
            raise NoSe("condición con plantilla")
        tipo = c.get("condition")
        if tipo in ("and", "or", "not"):
            return {"condition": tipo, "conditions": [self.condicion(x) for x in _lista(c.get("conditions"))]}
        if tipo == "template":
            cond = plantilla_a_condicion(c.get("value_template"))
            if not cond:
                raise NoSe("condición con plantilla que no es de estados («is_state»)")
            return self.condicion(cond)
        _sin_plantillas(c, "si")
        if tipo == "state":
            return {"condition": "state", "entity_id": [self.entidad(e) for e in _lista(c.get("entity_id"))],
                    "state": c.get("state"), "for": c.get("for"), "attribute": c.get("attribute")}
        if tipo == "numeric_state":
            return {"condition": "numeric_state", "entity_id": [self.entidad(e) for e in _lista(c.get("entity_id"))],
                    "above": c.get("above"), "below": c.get("below"), "attribute": c.get("attribute")}
        if tipo == "time":
            for k in ("after", "before"):
                v = c.get(k)
                if v is not None and not re.fullmatch(r"\d{1,2}:\d{2}(:\d{2})?", str(v)):
                    raise NoSe(f"hora de condición que no es fija ({v})")
            return {"condition": "time", "after": c.get("after"), "before": c.get("before"), "weekday": c.get("weekday")}
        if tipo == "device":
            dom = c.get("domain")
            mapa = {"is_on": "on", "is_off": "off", "is_occupied": "on", "is_not_occupied": "off",
                    "is_open": "on", "is_not_open": "off"}
            if c.get("type") in mapa:
                return {"condition": "state", "entity_id": [self.entidad(c["entity_id"])], "state": mapa[c["type"]],
                        "for": c.get("for")}
            raise NoSe(f"condición de aparato {dom}/{c.get('type')}")
        raise NoSe(f"condición «{tipo}»")

    def accion(self, a: dict) -> dict:
        if not isinstance(a, dict):
            raise NoSe("acción rara")
        if "service_template" in a or "action_template" in a:
            plantilla = str(a.get("service_template") or a.get("action_template") or "").strip()
            if not _SERVICIO_DE.fullmatch(plantilla):
                raise NoSe("acción con plantilla")
            _sin_plantillas({k: v for k, v in a.items() if k not in ("alias", "service_template", "action_template")}, "entonces")
            datos = dict(a.get("data") or {})
            ids = _lista((a.get("target") or {}).get("entity_id")) + _lista(a.get("entity_id")) + _lista(datos.pop("entity_id", None))
            return {"servicio_plantilla": plantilla, "entity_id": [self.entidad(e) for e in ids], "datos": datos}
        if "delay" in a:
            return {"delay": _segundos(a["delay"])}
        if "wait_for_trigger" in a:
            return {"wait_for_trigger": [self.disparador(t) for t in _lista(a["wait_for_trigger"])],
                    "timeout": _segundos(a.get("timeout")) if a.get("timeout") is not None else None,
                    "continue_on_timeout": a.get("continue_on_timeout", True)}
        if "wait_template" in a:
            raise NoSe("esperar con plantilla")
        if "choose" in a:
            return {"choose": [{"conditions": [self.condicion(c) for c in _lista(op.get("conditions"))],
                                "sequence": [self.accion(x) for x in _lista(op.get("sequence"))]} for op in _lista(a["choose"])],
                    "default": [self.accion(x) for x in _lista(a.get("default"))]}
        if "if" in a:
            return {"if": [self.condicion(c) for c in _lista(a["if"])],
                    "then": [self.accion(x) for x in _lista(a.get("then"))],
                    "else": [self.accion(x) for x in _lista(a.get("else"))]}
        if "condition" in a:
            return {"condicion": self.condicion(a)}
        if a.get("type") and a.get("device_id"):
            acc = _DEVICE_ACCION.get(a["type"])
            if not acc:
                raise NoSe(f"acción de aparato «{a['type']}»")
            return {"orden": acc, "entity_id": [self.entidad(a["entity_id"])]}
        servicio = a.get("action") or a.get("service")
        if servicio:
            _sin_plantillas({k: v for k, v in a.items() if k not in ("alias",)}, "entonces")
            datos = dict(a.get("data") or {})
            ids = _lista((a.get("target") or {}).get("entity_id")) + _lista(a.get("entity_id")) + _lista(datos.pop("entity_id", None))
            dom_srv = servicio.split(".", 1)[0]
            aparatos = _lista((a.get("target") or {}).get("device_id"))
            if dom_srv == "notify" and aparatos and all(x in self.telegram for x in aparatos):
                return {"servicio": "telegram_bot.send_message", "entity_id": [],
                        "datos": {k: v for k, v in datos.items() if k in ("message", "title")}}
            for aparato in aparatos:
                ids += self.entidades_de(aparato, dom_srv)
            for area in _lista((a.get("target") or {}).get("area_id")):
                suyas = [e for e in self.de_area.get(area, []) if e.split(".", 1)[0] == dom_srv]
                if not suyas:
                    raise NoSe(f"habitación sin aparatos de {dom_srv} ({area})")
                ids += suyas
            return {"servicio": servicio, "entity_id": [self.entidad(e) for e in ids], "datos": datos}
        if "scene" in a:
            return {"servicio": "scene.turn_on", "entity_id": [a["scene"]], "datos": {}}
        if "stop" in a:
            return {"stop": True}
        if "variables" in a or "event" in a or "repeat" in a or "parallel" in a:
            raise NoSe(f"acción «{next(k for k in ('variables', 'event', 'repeat', 'parallel') if k in a)}»")
        raise NoSe(f"acción «{', '.join(a.keys())}»")


def traducir(cfg: dict, tr: Traductor) -> tuple[dict | None, list[str]]:
    """(auto traducida, lo que no entiende). Si algo no se entiende, la auto es None."""
    faltas: list[str] = []

    def probar(f, x):
        try:
            return f(x)
        except NoSe as e:
            faltas.append(str(e))
            return None

    dis = [probar(tr.disparador, t) for t in _lista(cfg.get("triggers") or cfg.get("trigger"))]
    con = [probar(tr.condicion, c) for c in _lista(cfg.get("conditions") or cfg.get("condition"))]
    acc = [probar(tr.accion, a) for a in _lista(cfg.get("actions") or cfg.get("action") or cfg.get("sequence"))]
    if faltas:
        return None, sorted(set(faltas))
    return {"cuando": dis, "si": con, "entonces": acc, "modo": cfg.get("mode", "single")}, []


class Autos:
    """Corre las autos encendidas y los scripts. Escucha los cambios de la casa."""

    def __init__(self, casa, calma: float = 0) -> None:
        self.casa = casa
        self.reglas: dict[str, dict] = {}     # id -> {nombre, origen, traducida, faltas, activa, ha_entity}
        self.scripts: dict[str, dict] = {}    # script.x -> {traducida, faltas}
        self._cerrojo = threading.RLock()
        self._pendientes: dict[tuple, threading.Timer] = {}
        self._corriendo: dict[str, list[threading.Event]] = {}
        self._esperas: list[dict] = []
        self._ultimo_minuto = ""
        self._parar = False
        self.lugar: tuple[float, float] | None = None
        # Al arrancar, Zigbee2MQTT repite el último estado guardado de cada aparato (p. ej. un PIR
        # con «movimiento» de hace horas). No es un cambio de verdad: las autos no lo miran.
        self._calma_hasta = time.monotonic() + calma
        self.historial: dict[str, dict] = self._leer_historial()
        self._rafagas: dict[str, list[float]] = {}

    # --- cargar
    def importar(self) -> dict:
        """Carga las autos y scripts de esta casa (datos/autos_editadas.json y datos/scripts.json)."""
        try:
            scripts = json.loads((config.DATOS / "scripts.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            scripts = {}
        datos = {"autos": [], "scripts": [{"entity_id": k, "cfg": v} for k, v in (scripts or {}).items() if isinstance(v, dict)]}
        entidades: list[dict] = []
        aparatos: list[dict] = []
        from . import anterior

        if anterior.hay():
            # la casa viene de la instalación anterior: sus autos y scripts, y sus aparatos para entenderlos
            previo = anterior.autos_y_scripts()
            propios = {x["entity_id"] for x in datos["scripts"]}
            datos["scripts"] = [x for x in previo["scripts"] if x.get("entity_id") not in propios] + datos["scripts"]
            datos["autos"] = [{**x, "origen": "anterior"} for x in previo["autos"] if x.get("entity_id")]
            entidades, aparatos = anterior.entidades(), anterior.aparatos()
        u = config.leer().get("ubicacion") or {}
        try:
            self.lugar = (float(u["lat"]), float(u["lon"]))
        except (KeyError, TypeError, ValueError):
            self.lugar = None
        guardadas = self._leer_guardado()
        ed = self._leer_editadas()
        lista = []
        for a in datos.get("autos", []):
            if a["entity_id"] in ed["borradas"]:
                continue
            if a["entity_id"] in ed["cambiadas"]:
                a = {**a, "cfg": ed["cambiadas"][a["entity_id"]]}
            lista.append(a)
        for rid, cfg in ed["nuevas"].items():
            lista.append({"entity_id": rid, "cfg": cfg, "estado": "on", "origen": "IALABHOME"})
        datos["autos"] = lista
        tr = Traductor(entidades, aparatos)
        self.tr = tr
        for s in datos.get("scripts", []):
            trad, faltas = traducir(s["cfg"], tr) if "_error" not in s["cfg"] else (None, ["sin configuración"])
            self.scripts[s["entity_id"]] = {"nombre": s["cfg"].get("alias") or s["entity_id"], "traducida": trad,
                                            "faltas": faltas, "original": s["cfg"]}
            self._publicar_script(s["entity_id"])
        for a in datos.get("autos", []):
            cfg = a["cfg"]
            trad, faltas = traducir(cfg, tr) if "_error" not in cfg else (None, ["sin configuración"])
            if trad:
                faltas = self._scripts_que_faltan(trad["entonces"])
                if faltas:
                    trad = None
            rid = a["entity_id"]
            self.reglas[rid] = {
                "id": rid, "nombre": cfg.get("alias") or rid, "descripcion": cfg.get("description") or "",
                "traducida": trad, "faltas": faltas, "activa": bool(guardadas.get(rid)) and trad is not None,
                "en_hass": a.get("estado"), "original": cfg, "origen": a.get("origen", "IALABHOME"),
            }
        return {"autos": len(self.reglas), "entiende": sum(1 for r in self.reglas.values() if r["traducida"]),
                "scripts": len(self.scripts), "scripts_entiende": sum(1 for s in self.scripts.values() if s["traducida"])}

    # --- scripts: una lista de cosas que hacer, sin «cuándo». Se lanzan a mano, desde una
    # tarjeta, por voz o desde una auto. Viven en datos/scripts.json (mismo formato YAML).
    def _publicar_script(self, sid: str) -> None:
        """El script aparece como aparato (apagado; encendido mientras corre) con su nombre."""
        s = self.scripts[sid]
        previo = self.casa.estados.get(sid) or {}
        estado = previo.get("state") if previo.get("state") in ("on", "off") else "off"
        self.casa.desde_directo(sid, {"state": estado, "attributes": {"friendly_name": s["nombre"]}}, "ialabhome")

    def _escribir_scripts(self) -> None:
        todos = {sid: s["original"] for sid, s in self.scripts.items() if s.get("original")}
        fichero = config.DATOS / "scripts.json"
        tmp = fichero.with_suffix(".tmp")
        tmp.write_text(json.dumps(todos, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(fichero)

    def guardar_script(self, sid: str | None, texto: str) -> str:
        """Comprueba y guarda un script escrito en YAML (alias + sequence). Si no se entiende, no guarda."""
        import yaml

        try:
            cfg = yaml.safe_load(texto)
        except yaml.YAMLError as exc:
            raise ValueError(f"el texto no es YAML válido: {exc}") from exc
        if isinstance(cfg, list):                      # solo la lista de acciones: se le pone nombre
            cfg = {"alias": "Script nuevo", "sequence": cfg}
        if not isinstance(cfg, dict):
            raise ValueError("tiene que ser un script (alias y sequence)")
        if not (cfg.get("sequence") or cfg.get("actions") or cfg.get("action")):
            raise ValueError("falta «sequence» (qué hace)")
        if cfg.get("triggers") or cfg.get("trigger"):
            raise ValueError("un script no lleva «cuándo»: eso es una auto")
        trad, faltas = traducir(cfg, self.tr)
        if trad:
            faltas = self._scripts_que_faltan(trad["entonces"])
            if faltas:
                trad = None
        if not trad:
            raise ValueError("IALABHOME no entiende: " + "; ".join(faltas))
        if not sid:
            base = "script." + (re.sub(r"[^a-z0-9]+", "_", str(cfg.get("alias") or "nuevo").lower()).strip("_") or "nuevo")
            sid, n = base, 2
            while sid in self.scripts or sid in self.casa.estados:
                sid, n = f"{base}_{n}", n + 1
        elif sid not in self.scripts:
            raise ValueError(f"«{sid}» no existe")
        self.scripts[sid] = {"nombre": cfg.get("alias") or sid, "traducida": trad, "faltas": [], "original": cfg}
        self._escribir_scripts()
        self._publicar_script(sid)
        self.casa.log(f"AUTOS · script «{self.scripts[sid]['nombre']}» guardado desde la pantalla")
        return sid

    def borrar_script(self, sid: str) -> None:
        usado = [r["nombre"] for r in self.reglas.values() if sid in json.dumps(r.get("original") or {})]
        if usado:
            raise ValueError("lo usan estas autos: " + ", ".join(usado[:5]) + ". Cámbialas antes.")
        s = self.scripts.pop(sid)
        self._escribir_scripts()
        self.casa.estados.pop(sid, None)
        self.casa.log(f"AUTOS · script «{s['nombre']}» borrado desde la pantalla")

    def texto_script(self, sid: str) -> str:
        import yaml

        return yaml.safe_dump(self.scripts[sid].get("original") or {}, allow_unicode=True, sort_keys=False)

    def _scripts_que_faltan(self, acciones: list[dict]) -> list[str]:
        faltas = []
        for paso in self._pasos(acciones):
            srv = paso.get("servicio", "")
            ids = []
            if srv.startswith("script.") and srv not in ("script.turn_on", "script.turn_off", "script.toggle"):
                ids = [srv]
            elif srv == "script.turn_on":
                ids = paso.get("entity_id", [])
            for sid in ids:
                s = self.scripts.get(sid)
                if s and not s["traducida"]:
                    faltas.append(f"llama a {sid}, que no se entiende ({'; '.join(s['faltas'])})")
        return faltas

    def _pasos(self, acciones):
        for a in acciones or []:
            yield a
            for k in ("then", "else", "default"):
                yield from self._pasos(a.get(k))
            for op in a.get("choose", []) or []:
                yield from self._pasos(op.get("sequence"))

    def _leer_guardado(self) -> dict:
        try:
            return json.loads((config.DATOS / GUARDADO).read_text(encoding="utf-8")).get("activas", {})
        except (OSError, ValueError):
            return {}

    def _guardar(self) -> None:
        activas = {rid: True for rid, r in self.reglas.items() if r["activa"]}
        (config.DATOS / GUARDADO).write_text(json.dumps({"activas": activas}, ensure_ascii=False, indent=1), encoding="utf-8")

    # --- editar desde IALABHOME (el mismo YAML que en Home Assistant)
    def _leer_editadas(self) -> dict:
        try:
            d = json.loads((config.DATOS / EDITADAS).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            d = {}
        return {"cambiadas": d.get("cambiadas") or {}, "nuevas": d.get("nuevas") or {}, "borradas": d.get("borradas") or []}

    def _escribir_editadas(self, d: dict) -> None:
        fichero = config.DATOS / EDITADAS
        tmp = fichero.with_suffix(".tmp")
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(fichero)

    def texto(self, rid: str) -> str:
        import yaml

        return yaml.safe_dump(self.reglas[rid]["original"], allow_unicode=True, sort_keys=False, width=120)

    def guardar_texto(self, rid: str | None, texto: str, activa: bool | None = None) -> str:
        """Comprueba y guarda una auto escrita en YAML. Si IALABHOME no la entiende, no guarda (ValueError)."""
        import yaml

        try:
            cfg = yaml.safe_load(texto)
        except yaml.YAMLError as exc:
            raise ValueError(f"el texto no es YAML válido: {exc}") from exc
        if not isinstance(cfg, dict):
            raise ValueError("tiene que ser una auto (alias, triggers, conditions, actions)")
        if not (cfg.get("triggers") or cfg.get("trigger")):
            raise ValueError("falta «triggers» (cuándo salta)")
        if not (cfg.get("actions") or cfg.get("action")):
            raise ValueError("falta «actions» (qué hace)")
        trad, faltas = traducir(cfg, self.tr)
        if trad:
            faltas = self._scripts_que_faltan(trad["entonces"])
            if faltas:
                trad = None
        if not trad:
            raise ValueError("IALABHOME no entiende: " + "; ".join(faltas))
        ed = self._leer_editadas()
        if not rid:
            base = "automation." + (re.sub(r"[^a-z0-9]+", "_", str(cfg.get("alias") or "nueva").lower()).strip("_") or "nueva")
            rid, n = base, 2
            while rid in self.reglas:
                rid, n = f"{base}_{n}", n + 1
            ed["nuevas"][rid] = cfg
            origen, activa = "IALABHOME", True if activa is None else activa
        else:
            r = self.reglas[rid]
            (ed["nuevas"] if rid in ed["nuevas"] else ed["cambiadas"])[rid] = cfg
            origen = r["origen"]
            activa = r["activa"] if activa is None else activa
        self._escribir_editadas(ed)
        self.reglas[rid] = {"id": rid, "nombre": cfg.get("alias") or rid, "descripcion": cfg.get("description") or "",
                            "traducida": trad, "faltas": [], "activa": activa, "en_hass": "on",
                            "original": cfg, "origen": origen}
        self._guardar()
        self.casa.log(f"AUTOS · «{cfg.get('alias') or rid}» guardada desde la pantalla")
        return rid

    def arreglar(self, rid: str, cambiar: str, por: str) -> None:
        """Aplica un arreglo del diagnóstico: cambia un aparato que ya no existe por su sustituto."""
        import yaml

        from .diagnostico import cambiar_en

        from .diagnostico import cambiar_aparato

        if por not in self.casa.estados:
            raise ValueError(f"«{por}» no existe")
        if re.fullmatch(r"[0-9a-f]{32}", cambiar):   # un aparato (id de 32 cifras) que ya no está
            cfg = cambiar_aparato(self.reglas[rid]["original"], cambiar, por)
        else:
            cfg = cambiar_en(self.reglas[rid]["original"], cambiar, por)
        self.guardar_texto(rid, yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False))
        self.casa.log(f"AUTOS · diagnóstico: en «{self.reglas[rid]['nombre']}» cambiado {cambiar} → {por}")

    def diagnostico_diario(self) -> None:
        """Cada mañana: si hay fallos nuevos, aviso a Telegram (sin nadie que mire la pantalla)."""
        from .diagnostico import revisar

        try:
            diag = revisar(self, self.casa)
            errores = sorted(f"{x['nombre']}: {p['texto']}" for x in diag if x["activa"]
                             for p in x["problemas"] if p["nivel"] == "error")
            nuevos = [e for e in errores if e not in set(self.historial.get("_avisados", {}).get("lista", []))]
            self._apuntar("_avisados", lista=errores)
            self.casa.log(f"AUTOS · diagnóstico diario: {len(errores)} fallos ({len(nuevos)} nuevos)")
            if nuevos:
                texto = "🔧 IALABHOME ha revisado las autos y hay fallos nuevos:\n- " + "\n- ".join(nuevos[:10])
                texto += "\nMíralo en IALABHOME → Autos → Diagnóstico."
                self.casa.servicio("telegram_bot", "send_message", {"message": texto})
        except Exception as exc:  # noqa: BLE001
            self.casa.log(f"AUTOS · el diagnóstico diario falló: {exc}")
        # pilas que se acaban en dos semanas: un aviso por aparato (otro si se cambia la pila y vuelve a bajar)
        try:
            from .sabe import pilas

            avisadas = dict(self.historial.get("_pilas", {}).get("eids", {}))
            nuevas = [p for p in pilas(self.casa) if p["quedan_dias"] is not None and p["quedan_dias"] <= 14
                      and p["eid"] not in avisadas]
            if nuevas:
                for p in nuevas:
                    avisadas[p["eid"]] = p["pila"]
                self._apuntar("_pilas", eids=avisadas)
                texto = "🔋 Pilas que se acaban pronto:\n- " + "\n- ".join(
                    f"{p['nombre']}: {p['pila']:.0f} %, unos {p['quedan_dias']} días" for p in nuevas[:10])
                self.casa.servicio("telegram_bot", "send_message", {"message": texto})
            # pila cambiada (vuelve a estar alta): se olvida el aviso
            for p in pilas(self.casa):
                if p["eid"] in avisadas and p["pila"] > avisadas[p["eid"]] + 20:
                    avisadas.pop(p["eid"])
                    self._apuntar("_pilas", eids=avisadas)
        except Exception as exc:  # noqa: BLE001
            self.casa.log(f"AUTOS · el repaso de pilas falló: {exc}")

    def borrar(self, rid: str) -> None:
        r = self.reglas.pop(rid)
        ed = self._leer_editadas()
        if rid in ed["nuevas"]:
            del ed["nuevas"][rid]
        else:
            ed["cambiadas"].pop(rid, None)
            if rid not in ed["borradas"]:
                ed["borradas"].append(rid)
        self._escribir_editadas(ed)
        self._guardar()
        self.casa.log(f"AUTOS · «{r['nombre']}» borrada desde la pantalla")

    def activar(self, rid: str, si: bool) -> None:
        r = self.reglas[rid]
        if si and not r["traducida"]:
            raise ValueError("esta auto tiene cosas que IALABHOME aún no entiende: pulsa «Editar» y cámbialas")
        r["activa"] = si
        self._guardar()
        self.casa.log(f"AUTOS · «{r['nombre']}» {'ENCENDIDA en IALABHOME' if si else 'apagada en IALABHOME'}")

    def lista(self) -> list[dict]:
        return [{"id": r["id"], "nombre": r["nombre"], "descripcion": r["descripcion"], "entiende": bool(r["traducida"]),
                 "faltas": r["faltas"], "activa": r["activa"],
                 "en_hass": (self.casa.estados.get(r["id"]) or {}).get("state", r["en_hass"]),
                 "resumen": resumen(r["original"], self.casa, getattr(self, "tr", None))} for r in self.reglas.values()]

    # --- escuchar
    def arrancar(self) -> None:
        if "_desde" not in self.historial:     # desde cuándo se lleva la cuenta (para «no ha saltado en N días»)
            self._apuntar("_desde", ts=time.time())
        threading.Thread(target=self._reloj, name="autos-reloj", daemon=True).start()

    def al_cambio(self, eid: str, previo: dict | None, nuevo: dict) -> None:
        if time.monotonic() < self._calma_hasta:
            return
        for espera in list(self._esperas):
            if any(self._dispara(t, eid, previo, nuevo, espera["rid"]) for t in espera["disparadores"]):
                espera["evento"].set()
        for rid, r in list(self.reglas.items()):
            if not r["activa"]:
                continue
            for n, t in enumerate(r["traducida"]["cuando"]):
                self._mirar(rid, n, t, eid, previo, nuevo)

    def al_accion_zigbee(self, ieee: str, accion: str) -> None:
        """Botón Zigbee pulsado (single, double, hold...)."""
        try:
            self.casa.historial._escribir({"t": round(time.time(), 1), "k": "boton", "ieee": ieee, "acc": accion})
        except Exception:
            pass
        for rid, r in list(self.reglas.items()):
            if r["activa"] and any(t["trigger"] == "accion_zigbee" and t["ieee"] == ieee and t["accion"] == accion
                                   for t in r["traducida"]["cuando"]):
                self._lanzar(rid, f"botón Zigbee: {accion}")

    def _dispara(self, t: dict, eid: str, previo, nuevo, rid) -> bool:
        if t["trigger"] == "plantilla" and eid in t["entity_id"]:
            # salta cuando la plantilla pasa de no cumplirse a cumplirse (como en Home Assistant)
            antes = {**self.casa.estados, eid: previo or {}}
            ahora = {**self.casa.estados, eid: nuevo}
            return self.cumple(t["condicion"], ahora) and not self.cumple(t["condicion"], antes)
        if t["trigger"] not in ("state", "numeric_state") or eid not in t["entity_id"]:
            return False
        if t["trigger"] == "state":
            atr = t.get("attribute")
            v_nuevo = (nuevo.get("attributes") or {}).get(atr) if atr else nuevo.get("state")
            v_viejo = ((previo or {}).get("attributes") or {}).get(atr) if atr else (previo or {}).get("state")
            if v_nuevo == v_viejo:
                return False
            if t.get("to") is not None and str(v_nuevo) not in [str(x) for x in _lista(t["to"])]:
                return False
            if t.get("from") is not None and str(v_viejo) not in [str(x) for x in _lista(t["from"])]:
                return False
            return True
        dentro_nuevo = _en_rango(_num(nuevo, t.get("attribute")), t, self.casa.estados)
        dentro_viejo = _en_rango(_num(previo or {}, t.get("attribute")), t, self.casa.estados)
        return dentro_nuevo and not dentro_viejo

    def _mirar(self, rid, n, t, eid, previo, nuevo) -> None:
        clave = (rid, n, eid)
        if t["trigger"] not in ("state", "numeric_state", "plantilla") or eid not in t["entity_id"]:
            return
        if self._dispara(t, eid, previo, nuevo, rid):
            espera = _segundos(t.get("for"))
            viejo = self._pendientes.pop(clave, None)
            if viejo:
                viejo.cancel()
            if espera <= 0:
                self._lanzar(rid, f"{self.casa.vista(eid)['nombre']} → {self.casa.vista(eid)['estado']}")
            else:
                tm = threading.Timer(espera, self._lanzar, (rid, f"{self.casa.vista(eid)['nombre']} lleva {int(espera)} s así"))
                tm.daemon = True
                self._pendientes[clave] = tm
                tm.start()
        elif clave in self._pendientes:
            # cambió y ya no cumple: se anula la cuenta atrás de «durante»
            sigue = (t["trigger"] == "plantilla" and self.cumple(t["condicion"], {**self.casa.estados, eid: nuevo})) or \
                    (t["trigger"] == "state" and (t.get("to") is None or str(nuevo.get("state")) in [str(x) for x in _lista(t["to"])])) or \
                    (t["trigger"] == "numeric_state" and _en_rango(_num(nuevo, t.get("attribute")), t))
            if not sigue:
                self._pendientes.pop(clave).cancel()

    def _reloj(self) -> None:
        while not self._parar:
            ahora = datetime.now()
            marca = ahora.strftime("%H:%M:%S")
            if marca != self._ultimo_minuto:
                self._ultimo_minuto = marca
                if marca == "09:00:00":
                    threading.Thread(target=self.diagnostico_diario, name="diagnostico", daemon=True).start()
                for rid, r in list(self.reglas.items()):
                    if not r["activa"]:
                        continue
                    for t in r["traducida"]["cuando"]:
                        if t["trigger"] == "time" and marca in t["at"] and _dia_vale(ahora, t.get("weekday")):
                            self._lanzar(rid, f"son las {marca[:5]}")
                        elif t["trigger"] == "sol" and self.lugar:
                            h = hora_del_sol(ahora, t["evento"], *self.lugar)
                            if h and (h + timedelta(seconds=t["offset"])).strftime("%H:%M:%S") == marca:
                                self._lanzar(rid, "se pone el sol" if t["evento"] == "sunset" else "sale el sol")
            time.sleep(0.25)

    BUCLE_POR_MINUTO = 15

    # --- historial (lo usa el diagnóstico)
    def _leer_historial(self) -> dict:
        try:
            d = json.loads((config.DATOS / HISTORIAL).read_text(encoding="utf-8"))
            return d if isinstance(d, dict) else {}
        except (OSError, ValueError):
            return {}

    def _apuntar(self, rid: str, **campos) -> None:
        with self._cerrojo:
            h = self.historial.setdefault(rid, {"veces": 0, "no_si": 0})
            if campos.pop("salta", False):
                h["veces"] = h.get("veces", 0) + 1
                h["ultima"] = time.time()
            if campos.pop("sin_si", False):
                h["no_si"] = h.get("no_si", 0) + 1
                h["ultimo_intento"] = time.time()
            h.update(campos)
            try:
                fichero = config.DATOS / HISTORIAL
                tmp = fichero.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.historial, ensure_ascii=False), encoding="utf-8")
                tmp.replace(fichero)
            except OSError:
                pass

    # --- ejecutar
    def _lanzar(self, rid: str, motivo: str) -> None:
        r = self.reglas.get(rid)
        if not r or not r["activa"]:
            return
        if not all(self.cumple(c) for c in r["traducida"]["si"]):
            self.casa.log(f"AUTOS · «{r['nombre']}»: {motivo}, pero no se cumple el «si»")
            self._apuntar(rid, sin_si=True)
            self.casa.historial.auto(rid, r["nombre"], motivo, False)
            return
        modo = r["traducida"].get("modo", "single")
        with self._cerrojo:
            vivos = [e for e in self._corriendo.get(rid, []) if not e.is_set()]
            if vivos and modo == "single":
                self.casa.log(f"AUTOS · «{r['nombre']}» ya está en marcha (modo single)")
                return
            if vivos and modo == "restart":
                for e in vivos:
                    e.set()
            parar = threading.Event()
            self._corriendo.setdefault(rid, []).append(parar)
        self.casa.log(f"AUTOS · «{r['nombre']}» salta: {motivo}")
        ahora = time.time()
        rafaga = [t for t in self._rafagas.get(rid, []) if ahora - t < 60] + [ahora]
        self._rafagas[rid] = rafaga
        if len(rafaga) >= self.BUCLE_POR_MINUTO and ahora - (self.historial.get(rid) or {}).get("bucle_ts", 0) > 600:
            self.casa.log(f"AUTOS · «{r['nombre']}» ha saltado {len(rafaga)} veces en un minuto: ¿bucle?")
            self._apuntar(rid, bucle_ts=ahora, bucle_veces=len(rafaga))
        self._apuntar(rid, salta=True, motivo=motivo)
        self.casa.historial.auto(rid, r["nombre"], motivo, True)
        threading.Thread(target=self._correr, args=(rid, r["traducida"]["entonces"], parar), daemon=True).start()

    def _correr(self, rid: str, acciones: list[dict], parar: threading.Event) -> None:
        from .motor import causa
        try:
            with causa(f"la auto «{self.reglas.get(rid, {}).get('nombre', rid)}»"):
                self.ejecutar(acciones, parar, rid)
            self._apuntar(rid, error="", ok_ts=time.time())
        except Exception as exc:
            self.casa.log(f"AUTOS · «{self.reglas.get(rid, {}).get('nombre', rid)}» falló: {exc}")
            self._apuntar(rid, error=str(exc)[:300], error_ts=time.time())
        finally:
            parar.set()

    def ejecutar(self, acciones: list[dict], parar: threading.Event, rid: str = "") -> bool:
        """Devuelve False si hay que cortar (stop o condición que no se cumple)."""
        for a in acciones:
            if parar.is_set() and "delay" not in a:
                return False
            if "delay" in a:
                if parar.wait(a["delay"]):
                    return False
            elif "wait_for_trigger" in a:
                ev = threading.Event()
                espera = {"rid": rid, "disparadores": a["wait_for_trigger"], "evento": ev}
                self._esperas.append(espera)
                try:
                    limite = a.get("timeout")
                    fin = time.time() + limite if limite else None
                    while not ev.is_set() and not parar.is_set():
                        if fin and time.time() >= fin:
                            break
                        ev.wait(0.2)
                finally:
                    self._esperas.remove(espera)
                if parar.is_set() or (not ev.is_set() and not a.get("continue_on_timeout", True)):
                    return False
            elif "choose" in a:
                for op in a["choose"]:
                    if all(self.cumple(c) for c in op["conditions"]):
                        if not self.ejecutar(op["sequence"], parar, rid):
                            return False
                        break
                else:
                    if not self.ejecutar(a.get("default") or [], parar, rid):
                        return False
            elif "if" in a:
                rama = a["then"] if all(self.cumple(c) for c in a["if"]) else a.get("else") or []
                if not self.ejecutar(rama, parar, rid):
                    return False
            elif "condicion" in a:
                if not self.cumple(a["condicion"]):
                    return False
            elif "stop" in a:
                return False
            elif "orden" in a:
                for eid in a["entity_id"]:
                    self.casa.accion(eid, a["orden"])
            elif "servicio" in a:
                self._servicio(a, parar, rid)
            elif "servicio_plantilla" in a:
                nombre = self._con_estados(a["servicio_plantilla"]).strip()
                if nombre.startswith("script.") and nombre not in self.scripts:
                    # p. ej. el menú del aire vuelve a «menu»: no hay script con ese nombre, no se hace nada
                    self.casa.log(f"AUTOS · «{nombre}» no es un script: nada que hacer")
                    continue
                self._servicio({**a, "servicio": nombre}, parar, rid)
        return True

    def _servicio(self, a: dict, parar: threading.Event, rid: str) -> None:
        dom, _, srv = a["servicio"].partition(".")
        ids = a.get("entity_id") or []
        # scripts importados: corren aquí mismo
        if dom == "script":
            objetivos = ids if srv in ("turn_on", "toggle") else ([a["servicio"]] if srv not in ("turn_off", "reload") else [])
            for sid in objetivos:
                s = self.scripts.get(sid)
                if s and s["traducida"]:
                    self.casa.log(f"AUTOS · script «{s['nombre']}»")
                    self.ejecutar(s["traducida"]["entonces"], parar, rid)
                    return
        traduccion = {"turn_on": "turn_on", "turn_off": "turn_off", "toggle": "toggle", "open_cover": "open_cover",
                      "close_cover": "close_cover", "stop_cover": "stop_cover"}
        datos = a.get("datos") or {}
        if ids and srv in traduccion and not datos and dom in ("switch", "light", "fan", "cover", "homeassistant", "input_boolean"):
            for eid in ids:
                self.casa.accion(eid, traduccion[srv])
            return
        if ids and dom == "cover" and srv == "set_cover_position":
            for eid in ids:
                self.casa.accion(eid, "set_cover_position", datos.get("position"))
            return
        cuerpo = {k: self._con_estados(v) for k, v in datos.items()}
        if ids:
            cuerpo["entity_id"] = ids if len(ids) > 1 else ids[0]
        self.casa.servicio(dom, srv, cuerpo)

    def _con_estados(self, v):
        """Pone el estado de ahora donde la acción decía «{{ states('…') }}»."""
        if isinstance(v, str) and "{{" in v:
            return _ESTADO_DE.sub(lambda m: str((self.casa.estados.get(m.group(1)) or {}).get("state", "unknown")), v)
        return v

    # --- condiciones
    def cumple(self, c: dict, estados: dict | None = None, ahora: datetime | None = None) -> bool:
        """¿Se cumple la condición? Con `estados`/`ahora` se mira un momento pasado (simular)."""
        est = self.casa.estados if estados is None else estados
        tipo = c["condition"]
        if tipo == "and":
            return all(self.cumple(x, estados, ahora) for x in c["conditions"])
        if tipo == "or":
            return any(self.cumple(x, estados, ahora) for x in c["conditions"])
        if tipo == "not":
            return not any(self.cumple(x, estados, ahora) for x in c["conditions"])
        if tipo == "state":
            for eid in c["entity_id"]:
                e = est.get(eid) or {}
                v = (e.get("attributes") or {}).get(c["attribute"]) if c.get("attribute") else e.get("state")
                if str(v) not in [str(x) for x in _lista(c["state"])]:
                    return False
                if c.get("for") and (ahora.timestamp() if ahora else time.time()) - e.get("ts", 0) < _segundos(c["for"]):
                    return False
            return True
        if tipo == "numeric_state":
            return all(_en_rango(_num(est.get(eid) or {}, c.get("attribute")), c, est) for eid in c["entity_id"])
        if tipo == "time":
            ahora = ahora or datetime.now()
            if not _dia_vale(ahora, c.get("weekday")):
                return False
            hhmm = ahora.strftime("%H:%M:%S")
            desde = _hms(c.get("after")) if c.get("after") else "00:00:00"
            hasta = _hms(c.get("before")) if c.get("before") else "24:00:00"
            return desde <= hhmm < hasta if desde <= hasta else (hhmm >= desde or hhmm < hasta)
        return False


def _segundos_con_signo(v) -> float:
    if isinstance(v, str) and v.startswith("-"):
        return -_segundos(v[1:])
    return _segundos(v)


def hora_del_sol(dia: datetime, evento: str, lat: float, lon: float) -> datetime | None:
    """Salida/puesta del sol (hora local) con la fórmula de la NOAA; ±1 min."""
    import math

    n = dia.timetuple().tm_yday
    g = 2 * math.pi / 365 * (n - 1)
    ecu = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
           - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    la = math.radians(lat)
    x = math.cos(math.radians(90.833)) / (math.cos(la) * math.cos(dec)) - math.tan(la) * math.tan(dec)
    if abs(x) > 1:
        return None
    ha = math.degrees(math.acos(x))
    minutos_utc = 720 - 4 * (lon + (ha if evento == "sunrise" else -ha)) - ecu
    base = datetime(dia.year, dia.month, dia.day, tzinfo=timezone.utc)
    return (base + timedelta(minutes=minutos_utc)).astimezone().replace(tzinfo=None)


def _hms(h: str) -> str:
    h = str(h)
    p = h.split(":")
    return f"{int(p[0]):02d}:{int(p[1]):02d}:{int(p[2]) if len(p) > 2 else 0:02d}"


def _num(estado: dict, atributo=None):
    v = (estado.get("attributes") or {}).get(atributo) if atributo else estado.get("state")
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _limite(x, est):
    """El umbral: un número, o el valor de ahora de otro aparato («más que input_number.maximo_de_hoy»)."""
    try:
        return float(x)
    except (TypeError, ValueError):
        return _num((est or {}).get(str(x)) or {})


def _en_rango(v, t, est=None) -> bool:
    if v is None:
        return False
    for clave, cumple in (("above", lambda lim: v > lim), ("below", lambda lim: v < lim)):
        if t.get(clave) is not None:
            lim = _limite(t[clave], est)
            if lim is None or not cumple(lim):      # umbral que no se puede leer: no se da por cumplido
                return False
    return True


_DIAS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _dia_vale(ahora: datetime, dias) -> bool:
    return not dias or _DIAS[ahora.weekday()] in _lista(dias)


# --- resumen en castellano para la pantalla
_PALABRA = {"on": "encendido", "off": "apagado", "open": "abierta", "closed": "cerrada",
            "occupied": "detecta a alguien", "not_occupied": "deja de detectar", "opened": "se abre", "not_opened": "se cierra",
            "smoke": "detecta humo", "vibration": "vibra", "battery_level": "batería", "irradiance": "radiación",
            "temperature": "temperatura", "sunset": "se pone el sol", "sunrise": "sale el sol"}
_SERVICIO = {"cover.close_cover": "bajar", "cover.open_cover": "subir", "cover.stop_cover": "parar",
             "switch.turn_on": "encender", "switch.turn_off": "apagar", "light.turn_on": "encender", "light.turn_off": "apagar",
             "climate.turn_on": "encender aire", "climate.turn_off": "apagar aire", "climate.set_fan_mode": "ventilador del aire",
             "climate.set_hvac_mode": "modo del aire", "climate.set_temperature": "grados del aire",
             "telegram_bot.send_message": "Telegram", "notify.alexa_media": "Alexa dice", "script.turn_on": "script",
             "homeassistant.turn_on": "encender", "homeassistant.turn_off": "apagar", "mqtt.publish": "MQTT",
             "turn_on": "encender", "turn_off": "apagar", "toggle": "cambiar", "open": "subir", "close": "bajar", "stop": "parar"}


def resumen(cfg: dict, casa, tr: "Traductor | None" = None) -> str:
    def nom(x):
        x = str(x)
        if tr and "." not in x:
            try:
                x = tr.entidad(x)
            except NoSe:
                return "aparato que ya no existe"
        return casa.vista(x)["nombre"] if x in casa.estados else x

    def valor(v):
        return " o ".join(_PALABRA.get(str(x), str(x)) for x in _lista(v))

    partes = []
    for t in _lista(cfg.get("triggers") or cfg.get("trigger")):
        tipo = t.get("trigger") or t.get("platform")
        espera = _segundos(t.get("for")) if t.get("for") and not isinstance(t.get("for"), str) or isinstance(t.get("for"), (int, float)) else 0
        extra = f" durante {int(espera)} s" if espera else ""
        if tipo == "time":
            partes.append("a las " + ", ".join(str(h)[:5] for h in _lista(t.get("at"))))
        elif tipo == "state":
            partes.append(f"{', '.join(nom(e) for e in _lista(t.get('entity_id')))} pasa a {valor(t.get('to')) if t.get('to') is not None else 'otro estado'}{extra}")
        elif tipo == "template":
            c = plantilla_a_condicion(t.get("value_template"))
            ids = _ids_condicion(c) if c else []
            partes.append(("se cumple a la vez: " + ", ".join(nom(e) for e in ids)) if ids else "plantilla")
        elif tipo == "numeric_state":
            lim = f"más de {t['above']}" if t.get("above") is not None else f"menos de {t.get('below')}"
            partes.append(f"{', '.join(nom(e) for e in _lista(t.get('entity_id')))} {lim}")
        elif tipo == "device":
            quien = nom(t["entity_id"]) if t.get("entity_id") else "botón"
            que = _PALABRA.get(t.get("type"), t.get("type"))
            if t.get("domain") == "mqtt":
                que = {"single": "un toque", "double": "doble toque", "hold": "mantener"}.get(t.get("subtype"), t.get("subtype"))
            lim = f" más de {t['above']}" if t.get("above") is not None else (f" menos de {t['below']}" if t.get("below") is not None else "")
            partes.append(f"{quien}: {que}{lim}{extra}")
        elif tipo == "sun":
            partes.append(_PALABRA.get(t.get("event"), "sol"))
        else:
            partes.append(str(tipo))
    hace = []
    for a in _lista(cfg.get("actions") or cfg.get("action")):
        if not isinstance(a, dict):
            continue
        if "delay" in a:
            try:
                hace.append(f"espera {int(_segundos(a['delay']))} s")
            except NoSe:
                hace.append("espera")
            continue
        s = a.get("action") or a.get("service") or a.get("type") or ("plantilla" if "service_template" in a else next(iter(a), "?"))
        ids = _lista((a.get("target") or {}).get("entity_id")) + _lista(a.get("entity_id"))
        if a.get("type") and a.get("entity_id"):
            ids = [a["entity_id"]]
        mensaje = (a.get("data") or {}).get("message")
        txt = f"{_SERVICIO.get(s, s)} {', '.join(nom(e) for e in ids)}".strip()
        if (a.get("target") or {}).get("device_id"):
            txt += f" ({len(_lista(a['target']['device_id']))} aparato/s)"
        if mensaje:
            txt += f" «{mensaje}»"
        hace.append(txt)
    return f"Cuándo: {' o '.join(partes) or '—'} · Hace: {'; '.join(hace) or '—'}"
