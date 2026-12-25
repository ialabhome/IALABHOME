"""Modo apagón: se va la luz de la calle y la casa sigue con la batería.

- Lo nota por la tensión de la red que mide el inversor (o el sensor que se ponga en Ajustes):
  por debajo del mínimo durante unos segundos = apagón. Un sensor «sin datos» NO es un apagón
  (puede ser la nube del inversor): solo cuenta una tensión medida y baja.
- Avisa por Telegram (y Alexa si se pone) al empezar y al volver la luz. No calcula la batería:
  es de ácido y su % no es fiable.
- Si en Ajustes se pide, apaga lo que se haya marcado como prescindible (nunca nada más) y,
  al volver la luz, vuelve a encender lo que apagó él.
Publica un sensor para las autos: «Apagón» (binary_sensor.apagon).
"""
from __future__ import annotations

import threading
import time
from typing import Callable


def _num(v) -> float | None:
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    return x if x == x else None


def buscar_sensor_red(casa) -> str | None:
    """El sensor de tensión de la red del inversor, si se reconoce por su nombre."""
    for eid, e in casa.estados.items():
        a = (e.get("attributes") or {})
        txt = (eid + " " + str(a.get("friendly_name") or "")).lower()
        if eid.startswith("sensor.") and a.get("unit_of_measurement") == "V" and "grid" in txt and "volt" in txt:
            return eid
    return None


def horas_texto(h: float | None) -> str:
    if h is None:
        return "—"
    if h >= 48:
        return f"{round(h / 24)} días"
    if h >= 1:
        hh, mm = int(h), round((h - int(h)) * 60)
        if mm == 60:
            hh, mm = hh + 1, 0
        return f"{hh} h" + (f" {mm} min" if mm else "")
    return f"{max(1, round(h * 60))} min"


def candidatos(casa) -> list[dict]:
    """Lo que apaga «todos los aires y luces»: los aires y las luces (también los relés que se llaman «luz…»).
    Enchufes nunca. Para que Ajustes enseñe la lista y se pueda quitar lo que no se quiera."""
    from .salir import es_luz_de_verdad

    r = []
    for eid, e in sorted(casa.estados.items()):
        if (e.get("attributes") or {}).get("restored"):
            continue        # restos del HASS viejo que nada maneja ya: no son aparatos de verdad
        nombre = str((e.get("attributes") or {}).get("friendly_name") or eid).strip()
        if eid.startswith("climate."):
            tipo = "aire"
        elif es_luz_de_verdad(eid, nombre):
            tipo = "luz"
        else:
            continue
        r.append({"id": eid, "nombre": nombre, "tipo": tipo, "estado": e.get("state")})
    return r


class Apagon:
    def __init__(self, casa, cfg: dict, avisar: Callable[[str], None] | None = None) -> None:
        self.casa = casa
        self.cfg = cfg
        self.avisar = avisar or (lambda t: None)
        self.sensor = str(cfg.get("sensor_red") or "").strip() or buscar_sensor_red(casa)
        self.vmin = _num(cfg.get("voltios_min")) or 180.0
        # interruptores de la red (diferencial, magnetotérmico con relé…): si uno está apagado, es un apagón,
        # aunque el aparato siga midiendo tensión del lado de la calle
        self.interruptores = [x.strip() for x in str(cfg.get("interruptor_red") or "").replace(";", ",").split(",") if x.strip()]
        self.segundos = _num(cfg.get("segundos")) or 30.0
        self.prescindibles = [x.strip() for x in str(cfg.get("prescindibles") or "").replace(";", ",").split(",") if x.strip()]
        modo = str(cfg.get("apagar") or "no").lower()
        self.todo = modo.startswith("todos")            # todos los aires y todas las luces (nunca enchufes)
        self.apagar = self.todo or modo.startswith("s") or modo.startswith("lo ")
        self.no_apagar = {x.strip() for x in str(cfg.get("no_apagar") or "").replace(";", ",").split(",") if x.strip()}
        self.alexa = [x for x in str(cfg.get("alexa") or "").replace(",", " ").split() if x]
        m = _num(cfg.get("minutos_vuelta"))
        self.vuelta = 60 * (5.0 if m is None else m)      # la luz tiene que llevar este rato de vuelta
        vuelta = str(cfg.get("reencender") or "sí").lower()
        self.reencender = vuelta.startswith("s")
        self.solo_luces = "luces" in vuelta                # al volver la luz, los aires se quedan apagados
        self.hay_apagon = False
        self.desde: float | None = None
        self._raro_desde: float | None = None
        self._bien_desde: float | None = None
        self._apagados: list[str] = []
        self._parar = threading.Event()

    # --- lo que se ve
    def tension(self) -> float | None:
        if not self.sensor:
            return None
        e = self.casa.estados.get(self.sensor) or {}
        return _num(e.get("state"))

    def cortado(self) -> str | None:
        """El primer interruptor de la red que está apagado (su nombre interno), o nada."""
        for eid in self.interruptores:
            if str((self.casa.estados.get(eid) or {}).get("state")).lower() == "off":
                return eid
        return None

    def _interruptores_dados(self) -> bool:
        return any(str((self.casa.estados.get(eid) or {}).get("state")).lower() == "on" for eid in self.interruptores)

    def resumen(self) -> dict:
        return {"sensor": self.sensor, "tension": self.tension(), "voltios_min": self.vmin, "apagon": self.hay_apagon,
                "interruptores": self.interruptores, "cortado": self.cortado(),
                "desde": self.desde, "apagados": list(self._apagados), "prescindibles": self.prescindibles,
                "apagar": self.apagar}

    # --- marcha
    def arrancar(self) -> None:
        threading.Thread(target=self._bucle, name="apagon", daemon=True).start()

    def parar(self) -> None:
        self._parar.set()

    def _bucle(self) -> None:
        while not self._parar.wait(10):
            try:
                self.paso(time.time())
            except Exception as exc:  # noqa: BLE001
                self.casa.log(f"APAGÓN · {exc}")

    def paso(self, ahora: float) -> None:
        v = self.tension()
        cortado = self.cortado()
        if cortado or (v is not None and v < self.vmin):
            self._bien_desde = None
            self._raro_desde = self._raro_desde or ahora
            if not self.hay_apagon and ahora - self._raro_desde >= self.segundos:
                self._empieza(ahora, v, cortado)
        elif v is not None or self._interruptores_dados():
            self._raro_desde = None
            self._bien_desde = self._bien_desde or ahora
            if self.hay_apagon and ahora - self._bien_desde >= max(self.segundos, self.vuelta):
                self._acaba(ahora)
        self._publicar()

    def _empieza(self, ahora: float, v: float | None, cortado: str | None = None) -> None:
        self.hay_apagon, self.desde = True, ahora
        if cortado:
            motivo = f"{self.casa.vista(cortado)['nombre']} está apagado"
        else:
            motivo = f"{v:.0f} V"
        self.casa.log(f"APAGÓN · la red ha caído ({motivo})")
        caja = getattr(self.casa, "caja", None)
        if caja:
            caja.abrir("apagon", "apagon", "Corte de luz de la calle", [], f"La red cae ({motivo}): la casa sigue con la batería", "mal", ahora)
        apagados = []
        if self.apagar:
            from .motor import causa

            with causa("Modo apagón"):
                for eid in (self._aires_y_luces() if self.todo else self.prescindibles):
                    st = (self.casa.estados.get(eid) or {}).get("state")
                    if st == "on" or (eid.startswith("climate.") and st not in (None, "off", "unavailable", "unknown")):
                        try:
                            self.casa.accion(eid, "turn_off")
                            apagados.append(eid)
                        except Exception as exc:  # noqa: BLE001
                            self.casa.log(f"APAGÓN · no pude apagar {eid}: {exc}")
        self._apagados = apagados
        nombres = ", ".join(self.casa.vista(e)["nombre"] for e in apagados)
        if caja and nombres:
            caja.paso("apagon", f"Apago para ahorrar batería: {nombres}", "info", ahora)
        self._decir(f"⚡ Se ha ido la luz de la calle. La casa sigue con la batería."
                    + (f" He apagado: {nombres}." if nombres else ""))

    def _acaba(self, ahora: float) -> None:
        dur = ahora - (self.desde or ahora)
        self.hay_apagon = False
        self.casa.log(f"APAGÓN · vuelve la red tras {round(dur / 60)} min")
        vueltos = []
        if self.reencender and self._apagados:
            from .motor import causa

            with causa("Modo apagón"):
                for eid in self._apagados:
                    if self.solo_luces and eid.startswith("climate."):
                        continue
                    try:
                        self.casa.accion(eid, "turn_on")
                        vueltos.append(eid)
                    except Exception as exc:  # noqa: BLE001
                        self.casa.log(f"APAGÓN · no pude volver a encender {eid}: {exc}")
        self._apagados = []
        nombres = ", ".join(self.casa.vista(e)["nombre"] for e in vueltos)
        caja = getattr(self.casa, "caja", None)
        if caja:
            caja.paso("apagon", f"Vuelve la red tras {horas_texto(dur / 3600)}", "bien", ahora)
            if nombres:
                caja.paso("apagon", f"Vuelvo a encender: {nombres}", "info", ahora)

            def revisar_vuelta() -> None:
                # a los 10 min: cuánto de la casa funciona, qué sigue sin responder y qué autos no pueden ir
                from .caja_negra import diagnostico
                try:
                    d = diagnostico(self.casa, ahora, estricto=False)
                    caja.paso("apagon", "A los 10 min: " + d["texto"], "mal" if d["grave"] or d["pct"] < 100 else "bien")
                finally:
                    caja.cerrar("apagon", "Comprobación tras el apagón terminada")

            t = threading.Timer(600, revisar_vuelta)
            t.daemon = True
            t.start()
        self._decir(f"🔌 Vuelve la luz tras {horas_texto(dur / 3600)} de apagón."
                    + (f" He vuelto a encender: {nombres}." if nombres else ""))

    def _aires_y_luces(self) -> list[str]:
        """Todos los aires y todas las luces, menos los que se quitaron en Ajustes. Enchufes nunca."""
        return [c["id"] for c in candidatos(self.casa) if c["id"] not in self.no_apagar]

    def _decir(self, texto: str) -> None:
        """Telegram y, si hay Echos puestos en Ajustes, en voz alta por Alexa."""
        self.avisar(texto)
        if self.alexa:
            try:
                self.casa.servicio("notify", "alexa_media", {"message": texto.lstrip("⚡🪫🔌 "), "target": self.alexa,
                                                             "data": {"type": "announce"}})
            except Exception as exc:  # noqa: BLE001
                self.casa.log(f"APAGÓN · no pude avisar por Alexa: {exc}")

    def _publicar(self) -> None:
        self.casa.desde_directo("binary_sensor.apagon", {"state": "on" if self.hay_apagon else "off", "attributes": {
            "friendly_name": "Apagón", "device_class": "problem", "icon": "mdi:transmission-tower-off"}}, "ialabhome")
