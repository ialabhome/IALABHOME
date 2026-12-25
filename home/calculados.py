"""Lo que en HASS eran «ayudantes calculados» y ahora calcula IALABHOME, igual para cualquier casa.

Sale de la copia (las entradas de core.config_entries y, para las plantillas, también del configuration.yaml):
- integration   suma en el tiempo (de W a kWh, por ejemplo)
- utility_meter contador por periodo (hora, día, semana, mes, año), con tarifas
- template      plantillas (sensor y binary_sensor)
- group         grupos de luces, enchufes, sensores…; los de luces y enchufes también mandan
- min_max       mínimo, máximo, media, mediana, suma… de varios sensores
- threshold     encendido si un valor pasa de un límite
- derivative    cuánto cambia un valor por unidad de tiempo
- tod           encendido entre dos horas

Lo que va sumando se guarda en datos/calculados.json para no perderlo al reiniciar.
"""
from __future__ import annotations

import json
import math
import re
import statistics
import threading
import time
from datetime import datetime, timedelta

from . import anterior, config

TIPOS = ("integration", "utility_meter", "template", "group", "min_max", "threshold", "derivative", "tod")
PREFIJO = {None: 1, "": 1, "k": 1e3, "M": 1e6, "G": 1e9, "T": 1e12}
TIEMPO = {"s": 1, "min": 60, "h": 3600, "d": 86400}
_ENCENDIDO = {"light": "on", "switch": "on", "fan": "on", "binary_sensor": "on", "input_boolean": "on",
              "media_player": "playing", "cover": "open", "lock": "unlocked"}


def _num(v):
    try:
        f = float(v)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _redondo(v: float, cifras) -> str:
    try:
        return str(round(v, int(cifras)))
    except (TypeError, ValueError):
        return str(round(v, 3))


def _juntar(valores: list[float], tipo: str) -> float | None:
    if not valores:
        return None
    return {"min": min, "max": max, "sum": sum, "mean": statistics.fmean, "median": statistics.median,
            "last": lambda v: v[-1], "first": lambda v: v[0], "range": lambda v: max(v) - min(v),
            "product": math.prod, "stdev": lambda v: statistics.pstdev(v)}.get(tipo, statistics.fmean)(valores)


class Calculado:
    def __init__(self, tipo: str, eid: str, nombre: str, op: dict, extra: dict | None = None) -> None:
        self.tipo, self.eid, self.nombre, self.op = tipo, eid, nombre, op or {}
        self.extra = extra or {}

    def fuentes(self) -> list[str]:
        o = self.op
        if self.tipo in ("integration", "utility_meter", "derivative"):
            return [o.get("source")] if o.get("source") else []
        if self.tipo == "threshold":
            return [o.get("entity_id")] if o.get("entity_id") else []
        if self.tipo == "group":
            return list(o.get("entities") or [])
        if self.tipo == "min_max":
            return list(o.get("entity_ids") or [])
        return []


class Calculados:
    """Un proveedor más de la casa: pone los estados calculados y manda a los grupos."""

    def __init__(self, casa) -> None:
        self.casa = casa
        self.lista: list[Calculado] = []
        self.por_fuente: dict[str, list[Calculado]] = {}
        self._fichero = config.DATOS / "calculados.json"
        self._memoria: dict = {}
        self._cerrojo = threading.RLock()
        self._parar = threading.Event()
        self._jinja = None

    # ------------------------------------------------------------ cargar
    def cargar(self) -> int:
        entidades = anterior.entidades()
        try:
            entradas = (json.loads((anterior.carpeta() / "ha_config_entries.json").read_text(encoding="utf-8"))
                        .get("data") or {}).get("entries") or []
        except (OSError, ValueError, AttributeError):
            entradas = []
        de_entrada: dict[str, list[dict]] = {}
        for e in entidades:
            if e.get("config_entry_id") and e.get("entity_id"):
                de_entrada.setdefault(e["config_entry_id"], []).append(e)
        for en in entradas:
            tipo = en.get("domain")
            if tipo not in TIPOS:
                continue
            op = {**(en.get("data") or {}), **(en.get("options") or {})}
            ents = de_entrada.get(en.get("entry_id")) or []
            nombre = op.get("name") or en.get("title") or tipo
            if tipo == "utility_meter" and op.get("tariffs"):
                self._tarifas(op, ents, nombre)
                continue
            for e in ents[:1] or [{"entity_id": self._eid_nuevo(tipo, op, nombre)}]:
                self.lista.append(Calculado(tipo, e["entity_id"], e.get("name") or e.get("original_name") or nombre, op))
        self._plantillas_yaml(entidades)
        for c in self.lista:
            for f in c.fuentes():
                self.por_fuente.setdefault(f, []).append(c)
        try:
            self._memoria = json.loads(self._fichero.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._memoria = {}
        return len(self.lista)

    @staticmethod
    def _eid_nuevo(tipo: str, op: dict, nombre: str) -> str:
        dom = {"threshold": "binary_sensor", "tod": "binary_sensor"}.get(tipo)
        if tipo == "template":
            dom = op.get("template_type") or "sensor"
        if tipo == "group":
            dom = op.get("group_type") or "sensor"
        return f"{dom or 'sensor'}.{re.sub(r'[^a-z0-9]+', '_', nombre.lower()).strip('_') or tipo}"

    def _tarifas(self, op: dict, ents: list[dict], nombre: str) -> None:
        tarifas = [str(t) for t in op.get("tariffs") or []]
        selector = next((e["entity_id"] for e in ents if e["entity_id"].startswith("select.")), None)
        if selector:
            self.lista.append(Calculado("tarifa", selector, nombre, {"options": tarifas}))
        for e in ents:
            if not e["entity_id"].startswith("sensor."):
                continue
            texto = f"{e['entity_id']} {e.get('original_name') or ''} {e.get('unique_id') or ''}".lower()
            tarifa = next((t for t in tarifas if t.lower() in texto), tarifas[0] if tarifas else None)
            self.lista.append(Calculado("utility_meter", e["entity_id"], e.get("name") or e.get("original_name") or nombre,
                                        op, {"tarifa": tarifa, "selector": selector}))

    def _plantillas_yaml(self, entidades: list[dict]) -> None:
        """Las plantillas escritas en el configuration.yaml (template: y las viejas platform: template)."""
        cfg = anterior.yaml() or {}
        por_unico = {str(e.get("unique_id")): e["entity_id"] for e in entidades
                     if e.get("platform") == "template" and e.get("entity_id")}
        bloques = cfg.get("template") or []
        for b in bloques if isinstance(bloques, list) else [bloques]:
            if not isinstance(b, dict) or b.get("trigger") or b.get("triggers"):
                continue                                    # las de disparador las hace mejor una auto
            for dom in ("sensor", "binary_sensor"):
                for d in b.get(dom) or []:
                    if not isinstance(d, dict) or not d.get("state"):
                        continue
                    nombre = str(d.get("name") or "plantilla")
                    eid = por_unico.get(str(d.get("unique_id"))) or self._eid_nuevo("template", {"template_type": dom}, nombre)
                    self.lista.append(Calculado("template", eid, nombre, {**d, "template_type": dom}))
        for dom in ("sensor", "binary_sensor"):
            for p in cfg.get(dom) or []:
                if not isinstance(p, dict) or p.get("platform") != "template":
                    continue
                for clave, d in (p.get("sensors") or {}).items():
                    d = d or {}
                    if d.get("value_template"):
                        self.lista.append(Calculado("template", f"{dom}.{clave}", str(d.get("friendly_name") or clave),
                                                    {**d, "state": d["value_template"], "template_type": dom}))

    # ------------------------------------------------------------ arrancar
    def arrancar(self) -> None:
        if not self.lista:
            return
        for c in self.lista:
            self._calcular(c, inicio=True)
        self.casa.al_cambiar.append(self._cambio)

        def bucle() -> None:
            while not self._parar.wait(30):
                for c in self.lista:
                    if c.tipo in ("template", "tod", "utility_meter"):
                        try:
                            self._calcular(c)
                        except Exception as exc:  # noqa: BLE001 - un calculado roto no para los demás
                            self.casa.log(f"CALCULADOS · {c.eid}: {exc}")
                self._guardar()

        threading.Thread(target=bucle, name="calculados", daemon=True).start()

    def _cambio(self, eid: str, previo: dict, nuevo: dict) -> None:
        for c in self.por_fuente.get(eid, []):
            try:
                self._calcular(c, previo=previo, nuevo=nuevo)
            except Exception as exc:  # noqa: BLE001
                self.casa.log(f"CALCULADOS · {c.eid}: {exc}")
        for c in self.lista:                                # plantillas: cualquier cambio puede tocarlas
            if c.tipo == "template" and eid != c.eid and eid in c.op.get("state", ""):
                try:
                    self._calcular(c)
                except Exception as exc:  # noqa: BLE001
                    self.casa.log(f"CALCULADOS · {c.eid}: {exc}")

    def _poner(self, c: Calculado, estado, attrs: dict | None = None) -> None:
        a = {"friendly_name": c.nombre, **(attrs or {})}
        actual = self.casa.estados.get(c.eid) or {}
        if c.eid in self.casa.propias and actual.get("state") == str(estado) and all(
                (actual.get("attributes") or {}).get(k) == v for k, v in a.items()):
            return
        self.casa.desde_directo(c.eid, {"state": str(estado), "attributes": a}, "ialabhome")

    def _estado(self, eid: str):
        return (self.casa.estados.get(eid) or {}).get("state")

    def _unidad(self, eid: str) -> str:
        return str(((self.casa.estados.get(eid) or {}).get("attributes") or {}).get("unit_of_measurement") or "")

    def _guardado(self, c: Calculado):
        """Lo que llevaba sumado: lo guardado aquí o, la primera vez, lo que marcaba en HASS."""
        m = self._memoria.get(c.eid)
        if m is not None:
            return m
        return {"total": _num(self._estado(c.eid)) or 0.0}

    def _guardar(self) -> None:
        with self._cerrojo:
            try:
                self._fichero.write_text(json.dumps(self._memoria, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass

    # ------------------------------------------------------------ cálculos
    def _calcular(self, c: Calculado, inicio: bool = False, previo: dict | None = None, nuevo: dict | None = None) -> None:
        o = c.op
        with self._cerrojo:
            if c.tipo == "integration":
                m = self._guardado(c)
                if previo is not None and nuevo is not None:
                    v0, v1 = _num(previo.get("state")), _num(nuevo.get("state"))
                    t0, t1 = previo.get("ts") or 0, nuevo.get("ts") or time.time()
                    if v0 is not None and v1 is not None and t1 > t0 > 0:
                        horas = (t1 - t0) / TIEMPO.get(o.get("unit_time") or "h", 3600)
                        metodo = o.get("method") or "trapezoidal"
                        alto = {"left": v0, "right": v1}.get(metodo, (v0 + v1) / 2)
                        m["total"] = m["total"] + alto * horas / PREFIJO.get(o.get("unit_prefix"), 1)
                        self._memoria[c.eid] = m
                unidad = f"{o.get('unit_prefix') or ''}{self._unidad(o.get('source'))}{o.get('unit_time') or 'h'}"
                self._poner(c, _redondo(m["total"], o.get("round", 3)),
                            {"unit_of_measurement": unidad, "state_class": "total", "source": o.get("source"),
                             **({"device_class": "energy"} if unidad.endswith("Wh") else {})})
            elif c.tipo == "utility_meter":
                self._contador(c, previo, nuevo)
            elif c.tipo == "tarifa":
                actual = self._estado(c.eid)
                opciones = c.op.get("options") or []
                self._poner(c, actual if actual in opciones else (opciones[0] if opciones else "unknown"), {"options": opciones})
            elif c.tipo == "min_max" or (c.tipo == "group" and (o.get("group_type") or "") == "sensor"):
                valores = [v for v in (_num(self._estado(e)) for e in c.fuentes()) if v is not None]
                r = _juntar(valores, o.get("type") or "mean")
                fuente = next(iter(c.fuentes()), "")
                self._poner(c, "unavailable" if r is None else _redondo(r, o.get("round_digits", 2)),
                            {"unit_of_measurement": self._unidad(fuente)} if self._unidad(fuente) else {})
            elif c.tipo == "group":
                self._grupo(c)
            elif c.tipo == "threshold":
                v = _num(self._estado(o.get("entity_id")))
                if v is None:
                    return self._poner(c, "unavailable")
                bajo, alto, h = _num(o.get("lower")), _num(o.get("upper")), _num(o.get("hysteresis")) or 0
                antes = self._estado(c.eid) == "on"
                margen = -h if antes else h
                if bajo is not None and alto is not None:
                    on = bajo - margen < v < alto + margen if antes else bajo + h < v < alto - h
                elif alto is not None:
                    on = v > alto + margen
                elif bajo is not None:
                    on = v < bajo - margen
                else:
                    on = False
                self._poner(c, "on" if on else "off", {"sensor_value": v, "lower": bajo, "upper": alto, "hysteresis": h})
            elif c.tipo == "derivative":
                if previo is not None and nuevo is not None:
                    v0, v1 = _num(previo.get("state")), _num(nuevo.get("state"))
                    t0, t1 = previo.get("ts") or 0, nuevo.get("ts") or time.time()
                    if v0 is not None and v1 is not None and t1 > t0 > 0:
                        r = (v1 - v0) / ((t1 - t0) / TIEMPO.get(o.get("unit_time") or "h", 3600)) / PREFIJO.get(o.get("unit_prefix"), 1)
                        unidad = f"{o.get('unit_prefix') or ''}{self._unidad(o.get('source'))}/{o.get('unit_time') or 'h'}"
                        self._poner(c, _redondo(r, o.get("round", 2)), {"unit_of_measurement": unidad})
                elif inicio and self._estado(c.eid) is None:
                    self._poner(c, "unknown")
            elif c.tipo == "tod":
                ahora = datetime.now().time()
                desde, hasta = (datetime.strptime(":".join((str(o.get(k) or "00:00").split(":") + ["00", "00"])[:3]),
                                                  "%H:%M:%S").time() for k in ("after_time", "before_time"))
                on = desde <= ahora < hasta if desde <= hasta else (ahora >= desde or ahora < hasta)
                self._poner(c, "on" if on else "off")
            elif c.tipo == "template":
                self._plantilla(c)

    def _contador(self, c: Calculado, previo: dict | None, nuevo: dict | None) -> None:
        o = c.op
        m = self._guardado(c)
        periodo = self._periodo(o.get("cycle") or "none", o.get("offset"))
        if m.get("periodo") is None:
            m["periodo"] = periodo
        if m["periodo"] != periodo:                          # empieza otro periodo: a cero
            m["ultimo_periodo"] = m["total"]
            m["total"], m["periodo"], m["reiniciado"] = 0.0, periodo, datetime.now().astimezone().isoformat(timespec="seconds")
        if previo is not None and nuevo is not None and (not c.extra.get("selector")
                                                         or self._estado(c.extra["selector"]) == c.extra.get("tarifa")):
            v0, v1 = _num(previo.get("state")), _num(nuevo.get("state"))
            if v1 is not None:
                if o.get("delta_values"):
                    d = v1
                elif v0 is None:
                    d = 0.0
                elif v1 < v0 and o.get("periodically_resetting", True) and not o.get("net_consumption"):
                    d = v1                                    # la fuente se puso a cero: cuenta desde cero
                else:
                    d = v1 - v0
                if d >= 0 or o.get("net_consumption"):
                    m["total"] += d
        self._memoria[c.eid] = m
        self._poner(c, _redondo(m["total"], 3),
                    {"unit_of_measurement": self._unidad(o.get("source")), "state_class": "total_increasing",
                     "source": o.get("source"), "meter_period": o.get("cycle") or "none",
                     "last_period": m.get("ultimo_periodo", 0), "last_reset": m.get("reiniciado"),
                     **({"tariff": c.extra["tarifa"]} if c.extra.get("tarifa") else {})})

    @staticmethod
    def _periodo(ciclo: str, desfase) -> str:
        ahora = datetime.now()
        if isinstance(desfase, dict):
            ahora -= timedelta(**{k: float(v) for k, v in desfase.items() if k in ("days", "hours", "minutes", "seconds")})
        if ciclo == "quarter-hourly":
            return ahora.strftime("%Y%m%d%H") + str(ahora.minute // 15)
        if ciclo == "hourly":
            return ahora.strftime("%Y%m%d%H")
        if ciclo == "daily":
            return ahora.strftime("%Y%m%d")
        if ciclo == "weekly":
            return "%d-%02d" % ahora.isocalendar()[:2]
        if ciclo == "monthly":
            return ahora.strftime("%Y%m")
        if ciclo == "bimonthly":
            return f"{ahora.year}-{(ahora.month - 1) // 2}"
        if ciclo == "quarterly":
            return f"{ahora.year}-{(ahora.month - 1) // 3}"
        if ciclo == "yearly":
            return str(ahora.year)
        return "siempre"

    def _grupo(self, c: Calculado) -> None:
        tipo = c.op.get("group_type") or c.eid.split(".", 1)[0]
        estados = [self._estado(e) for e in c.fuentes()]
        vivos = [s for s in estados if s not in (None, "unavailable", "unknown")]
        if not vivos:
            return self._poner(c, "unavailable", {"entity_id": c.fuentes()})
        if tipo == "lock":
            estado = "locked" if all(s == "locked" for s in vivos) else "unlocked"
        elif tipo == "cover":
            estado = "open" if any(s in ("open", "opening") for s in vivos) else "closed"
        else:
            on = _ENCENDIDO.get(tipo, "on")
            enc = [s == on for s in vivos]
            estado = ("on" if (all(enc) if c.op.get("all") else any(enc)) else "off") if tipo != "media_player" else (
                "playing" if any(enc) else "idle")
        self._poner(c, estado, {"entity_id": c.fuentes()})

    # ------------------------------------------------------------ plantillas
    def _entorno(self):
        if self._jinja is None:
            from jinja2.sandbox import SandboxedEnvironment

            env = SandboxedEnvironment()
            casa = self.casa

            class Estado:
                def __init__(self, eid):
                    d = casa.estados.get(eid) or {}
                    self.entity_id, self.state = eid, str(d.get("state", "unknown"))
                    self.attributes = dict(d.get("attributes") or {})
                    self.name = self.attributes.get("friendly_name") or eid
                    self.domain, self.object_id = eid.split(".", 1)
                    ts = datetime.fromtimestamp(d.get("desde") or d.get("ts") or time.time()).astimezone()
                    self.last_changed = self.last_updated = ts

            class Dominio:
                def __init__(self, dom):
                    self._dom = dom

                def __getattr__(self, nombre):
                    if nombre.startswith("_") or nombre in ("unsafe_callable", "alters_data"):
                        raise AttributeError(nombre)
                    eid = f"{self._dom}.{nombre}"
                    return Estado(eid) if eid in casa.estados else None

                def __iter__(self):
                    return iter([Estado(e) for e in list(casa.estados) if e.startswith(self._dom + ".")])

            class Estados:
                def __call__(self, eid, *a, **k):
                    return str((casa.estados.get(eid) or {}).get("state", "unknown"))

                def __getattr__(self, dom):
                    if dom.startswith("_") or dom in ("unsafe_callable", "alters_data"):   # lo que mira el arenero de Jinja
                        raise AttributeError(dom)
                    return Dominio(dom)

            def numero(v, defecto=None):
                n = _num(v)
                if n is None:
                    if defecto is None:
                        raise ValueError(f"«{v}» no es un número")
                    return defecto
                return n

            def entero(v, defecto=0):
                n = _num(v)
                return int(n) if n is not None else defecto

            def atributo(eid, a):
                return ((casa.estados.get(eid) or {}).get("attributes") or {}).get(a)

            def marca(v, defecto=None):
                try:
                    return v.timestamp() if isinstance(v, datetime) else datetime.fromisoformat(str(v)).timestamp()
                except (TypeError, ValueError):
                    return defecto

            env.globals.update(
                states=Estados(), is_state=lambda e, v: Estados()(e) in (v if isinstance(v, list) else [str(v)]),
                state_attr=atributo, is_state_attr=lambda e, a, v: atributo(e, a) == v,
                has_value=lambda e: Estados()(e) not in ("unknown", "unavailable"),
                now=lambda: datetime.now().astimezone(), utcnow=lambda: datetime.now().astimezone(),
                as_timestamp=marca, float=numero, int=entero, bool=lambda v, d=None: str(v).lower() in ("1", "true", "on", "yes"),
                iif=lambda c, s=True, n=False, x=None: (x if c is None and x is not None else (s if c else n)),
                min=min, max=max, abs=abs, round=round, today_at=lambda h="00:00": datetime.combine(
                    datetime.now().date(), datetime.strptime(h[:5], "%H:%M").time()).astimezone(),
                timedelta=timedelta)
            env.filters.update(float=numero, int=entero, as_timestamp=marca, multiply=lambda v, f: numero(v) * f,
                               is_defined=lambda v: v is not None, bool=lambda v, d=None: str(v).lower() in ("1", "true", "on", "yes"),
                               timestamp_custom=lambda v, f="%Y-%m-%d %H:%M:%S", local=True: datetime.fromtimestamp(float(v)).strftime(f))
            env.tests.update(is_number=lambda v: _num(v) is not None)
            self._jinja = env
        return self._jinja

    def _plantilla(self, c: Calculado) -> None:
        o = c.op
        try:
            texto = self._entorno().from_string(str(o.get("state") or "")).render().strip()
        except Exception:  # noqa: BLE001 - plantilla que no se puede calcular: no disponible, como en HASS
            return self._poner(c, "unavailable")
        dom = o.get("template_type") or c.eid.split(".", 1)[0]
        if dom == "binary_sensor":
            texto = "on" if texto.lower() in ("true", "on", "1", "yes", "open") else "off"
        attrs = {k2: o[k] for k, k2 in (("unit_of_measurement", "unit_of_measurement"), ("device_class", "device_class"),
                                        ("state_class", "state_class"), ("icon", "icon")) if o.get(k)}
        self._poner(c, texto or "unknown", attrs)

    # ------------------------------------------------------------ órdenes (grupos de luces, enchufes…)
    def tiene(self, eid: str) -> bool:
        return any(c.eid == eid and (c.tipo == "group" and (c.op.get("group_type") or "") in
                                     ("light", "switch", "fan", "cover", "lock", "media_player")
                                     or c.tipo == "tarifa") for c in self.lista)

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        c = next(c for c in self.lista if c.eid == eid)
        if c.tipo == "tarifa":
            opciones = c.op.get("options") or []
            if accion == "select_option" and str(valor) in opciones:
                self._poner(c, str(valor), {"options": opciones})
            elif accion in ("select_next", "select_previous") and opciones:
                i = opciones.index(self._estado(eid)) if self._estado(eid) in opciones else 0
                self._poner(c, opciones[(i + (1 if accion == "select_next" else -1)) % len(opciones)], {"options": opciones})
            else:
                raise ValueError(f"{eid}: {accion} no se puede")
            return "tarifa"
        if accion == "toggle":
            accion = "turn_off" if self._estado(eid) in ("on", "open", "playing", "unlocked") else "turn_on"
        fallos = []
        for e in c.fuentes():
            try:
                self.casa.accion(e, accion, valor)
            except Exception as exc:  # noqa: BLE001 - un miembro apagado no para a los demás
                fallos.append(f"{e}: {exc}")
        if fallos and len(fallos) == len(c.fuentes()):
            raise RuntimeError("; ".join(fallos))
        return "grupo"
