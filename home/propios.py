"""Lo que el HASS calculaba él mismo y ahora calcula IALABHOME:

- sun.sun (por encima / por debajo del horizonte, próximas salida y puesta).
- Ayudantes de HASS, los del configuration.yaml y los hechos desde su pantalla:
  input_select / input_boolean / input_number / input_text / input_datetime / input_button,
  counter y timer (su valor se guarda en datos/propios_estados.json).
- script.*: los scripts importados corren en el motor de autos de IALABHOME.
"""
from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta

from . import config
from .autos import hora_del_sol


DOMINIOS = ("input_select", "input_boolean", "input_number", "input_text", "input_datetime", "input_button",
            "counter", "timer")


def _numero(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _segundos(d) -> float:
    """«0:05:00», «300», {"minutes": 5}… en segundos."""
    if isinstance(d, dict):
        return timedelta(**{k: float(v) for k, v in d.items() if k in ("days", "hours", "minutes", "seconds")}).total_seconds()
    if isinstance(d, (int, float)):
        return float(d)
    partes = [float(x) for x in str(d or "0").split(":")]
    while len(partes) < 3:
        partes.insert(0, 0.0)
    return partes[-3] * 3600 + partes[-2] * 60 + partes[-1]


class Propios:
    def __init__(self, casa, lat: float | None = None, lon: float | None = None) -> None:
        self.casa = casa
        self.lat, self.lon = lat, lon
        self.ayudantes: dict[str, dict] = {}
        self.autos = None
        self._fichero = config.DATOS / "propios_estados.json"
        self._parar = threading.Event()
        self._relojes: dict[str, threading.Timer] = {}

    # --- ayudantes del YAML
    def cargar_yaml(self, cfg: dict) -> int:
        for dominio in DOMINIOS:
            for nombre, d in (cfg.get(dominio) or {}).items():
                d = d or {}
                self.ayudantes[f"{dominio}.{nombre}"] = {"dominio": dominio, "cfg": d}
        return len(self.ayudantes)

    def cargar_pantalla(self, por_dominio: dict, registro: list[dict]) -> int:
        """Los ayudantes hechos desde la pantalla de HASS (.storage/<dominio>): su entity_id sale del registro."""
        eid_de = {(e.get("platform"), str(e.get("unique_id"))): e.get("entity_id") for e in registro if e.get("entity_id")}
        n = 0
        for dominio, items in (por_dominio or {}).items():
            if dominio not in DOMINIOS:
                continue
            for d in items or []:
                eid = eid_de.get((dominio, str(d.get("id")))) or f"{dominio}.{d.get('id')}"
                self.ayudantes[eid] = {"dominio": dominio, "cfg": d}
                n += 1
        return n

    def sembrar(self) -> None:
        try:
            guardado = json.loads(self._fichero.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            guardado = {}
        for eid, a in self.ayudantes.items():
            d = a["cfg"]
            previo = guardado.get(eid) or (self.casa.estados.get(eid) or {}).get("state")
            attrs = {"friendly_name": d.get("name") or eid.split(".", 1)[1]}
            if d.get("icon"):
                attrs["icon"] = d["icon"]
            if a["dominio"] == "input_select":
                opciones = [str(o) for o in d.get("options") or []]
                attrs["options"] = opciones
                estado = previo if previo in opciones else (d.get("initial") or (opciones[0] if opciones else "unknown"))
            elif a["dominio"] == "input_boolean":
                estado = previo if previo in ("on", "off") else ("on" if d.get("initial") else "off")
            elif a["dominio"] == "input_text":
                attrs.update({"min": d.get("min", 0), "max": d.get("max", 100), "mode": d.get("mode", "text")})
                estado = previo if previo is not None else str(d.get("initial") or "")
            elif a["dominio"] in ("input_button", "input_datetime"):
                if a["dominio"] == "input_datetime":
                    attrs.update({"has_date": bool(d.get("has_date")), "has_time": bool(d.get("has_time", True))})
                estado = previo if previo not in (None, "") else (str(d.get("initial")) if d.get("initial") else "unknown")
            elif a["dominio"] == "counter":
                attrs.update({"step": d.get("step", 1), "minimum": d.get("minimum"), "maximum": d.get("maximum"),
                              "initial": d.get("initial", 0)})
                estado = previo if _numero(previo) is not None else str(int(d.get("initial", 0)))
            elif a["dominio"] == "timer":
                attrs.update({"duration": str(d.get("duration") or "0:00:00")})
                estado = "idle"                           # un temporizador no sobrevive a un reinicio
            else:
                attrs.update({"min": d.get("min", 0), "max": d.get("max", 100), "step": d.get("step", 1)})
                estado = previo if previo not in (None, "unknown", "unavailable") else str(d.get("initial", d.get("min", 0)))
            self.casa.desde_directo(eid, {"state": estado, "attributes": attrs}, "ialabhome")

    def _temporizador(self, eid: str, accion: str, valor) -> str:
        previo = self.casa.estados.get(eid) or {}
        viejo = self._relojes.pop(eid, None)
        if viejo:
            viejo.cancel()
        if accion == "start":
            dur = (valor.get("duration") if isinstance(valor, dict) else valor) or (previo.get("attributes") or {}).get("duration")
            segundos = _segundos(dur)
            fin = datetime.now().astimezone() + timedelta(seconds=segundos)
            t = threading.Timer(segundos, lambda: self._temporizador(eid, "finish", None))
            t.daemon = True
            self._relojes[eid] = t
            t.start()
            self.casa.desde_directo(eid, {"state": "active", "attributes": {"finishes_at": fin.isoformat(timespec="seconds"),
                                                                              "remaining": str(timedelta(seconds=segundos))}}, "ialabhome")
        else:
            self.casa.desde_directo(eid, {"state": "paused" if accion == "pause" else "idle",
                                          "attributes": {"finishes_at": None, "remaining": None}}, "ialabhome")
        return "ayudante"

    def _guardar(self) -> None:
        datos = {eid: (self.casa.estados.get(eid) or {}).get("state") for eid in self.ayudantes}
        self._fichero.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")

    # --- el sol
    def estado_sol(self, ahora: datetime | None = None) -> dict:
        ahora = ahora or datetime.now()
        hoy = ahora.date()
        sale = hora_del_sol(datetime(hoy.year, hoy.month, hoy.day), "sunrise", self.lat, self.lon)
        pone = hora_del_sol(datetime(hoy.year, hoy.month, hoy.day), "sunset", self.lat, self.lon)
        manana = hoy + timedelta(days=1)
        arriba = bool(sale and pone and sale <= ahora < pone)
        prox_sale = sale if sale and ahora < sale else hora_del_sol(datetime(manana.year, manana.month, manana.day), "sunrise", self.lat, self.lon)
        prox_pone = pone if pone and ahora < pone else hora_del_sol(datetime(manana.year, manana.month, manana.day), "sunset", self.lat, self.lon)
        return {"state": "above_horizon" if arriba else "below_horizon",
                "attributes": {"friendly_name": "Sol", "next_rising": prox_sale.astimezone().isoformat() if prox_sale else None,
                               "next_setting": prox_pone.astimezone().isoformat() if prox_pone else None}}

    def arrancar(self) -> None:
        if self.lat is None:
            return

        def bucle() -> None:
            while not self._parar.is_set():
                nuevo = self.estado_sol()
                if (self.casa.estados.get("sun.sun") or {}).get("state") != nuevo["state"] or "sun.sun" not in self.casa.propias:
                    self.casa.desde_directo("sun.sun", nuevo, "ialabhome")
                self._parar.wait(30)

        threading.Thread(target=bucle, name="sol", daemon=True).start()

    # --- órdenes
    def _script(self, eid: str):
        if not self.autos:
            return None
        s = self.autos.scripts.get(eid)
        return s if s and s.get("traducida") else None

    def tiene(self, eid: str) -> bool:
        return eid in self.ayudantes or self._script(eid) is not None

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        if eid in self.ayudantes:
            a = self.ayudantes[eid]
            previo = self.casa.estados.get(eid) or {}
            if a["dominio"] == "input_select" and accion == "select_option":
                if str(valor) not in (previo.get("attributes") or {}).get("options", []):
                    raise ValueError(f"opción {valor!r} no existe")
                estado = str(valor)
            elif a["dominio"] == "input_boolean" and accion in ("turn_on", "turn_off", "toggle"):
                if accion == "toggle":
                    accion = "turn_off" if previo.get("state") == "on" else "turn_on"
                estado = "on" if accion == "turn_on" else "off"
            elif a["dominio"] == "input_number" and accion == "set_value":
                estado = str(float(valor))
            elif a["dominio"] == "input_number" and accion in ("increment", "decrement"):
                attrs = previo.get("attributes") or {}
                paso = float(attrs.get("step", 1)) * (1 if accion == "increment" else -1)
                estado = str(min(float(attrs.get("max", 100)), max(float(attrs.get("min", 0)), (_numero(previo.get("state")) or 0) + paso)))
            elif a["dominio"] == "input_text" and accion == "set_value":
                estado = str(valor if valor is not None else "")
            elif a["dominio"] == "input_button" and accion == "press":
                estado = datetime.now().astimezone().isoformat(timespec="seconds")
            elif a["dominio"] == "input_datetime" and accion == "set_datetime":
                estado = str(valor.get("datetime") or valor.get("time") or valor.get("date") if isinstance(valor, dict) else valor)
            elif a["dominio"] == "counter" and accion in ("increment", "decrement", "reset", "set_value"):
                attrs = previo.get("attributes") or {}
                n = int(_numero(previo.get("state")) or 0)
                paso = int(attrs.get("step") or 1)
                n = {"increment": n + paso, "decrement": n - paso, "reset": int(attrs.get("initial") or 0)}.get(accion, None) \
                    if accion != "set_value" else int(float(valor))
                if attrs.get("maximum") is not None:
                    n = min(n, int(attrs["maximum"]))
                if attrs.get("minimum") is not None:
                    n = max(n, int(attrs["minimum"]))
                estado = str(n)
            elif a["dominio"] == "timer" and accion in ("start", "cancel", "finish", "pause"):
                return self._temporizador(eid, accion, valor)
            else:
                raise ValueError(f"{eid}: {accion} no se puede")
            self.casa.desde_directo(eid, {"state": estado, "attributes": {}}, "ialabhome")
            self._guardar()
            return "ayudante"
        s = self._script(eid)
        if accion not in ("turn_on", "toggle"):
            raise ValueError(f"{eid}: {accion} no se puede")
        parar = threading.Event()
        from .motor import causa, causa_actual
        quien = causa_actual()

        def correr() -> None:
            self.casa.desde_directo(eid, {"state": "on", "attributes": {}}, "ialabhome")
            try:
                with causa(f"el script «{s['nombre']}»" + (f", lanzado por {quien}" if quien else "")):
                    self.autos.ejecutar(s["traducida"]["entonces"], parar, eid)
                s.pop("error", None)
            except Exception as exc:  # noqa: BLE001
                s["error"] = str(exc)          # la pantalla lo enseña al lanzarlo
                self.casa.log(f"AUTOS · script «{s['nombre']}» falló: {exc}")
            finally:
                self.casa.desde_directo(eid, {"state": "off", "attributes": {}}, "ialabhome")

        threading.Thread(target=correr, name=f"script-{eid}", daemon=True).start()
        return "script en IALABHOME"
