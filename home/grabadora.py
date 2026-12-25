"""Grabadora de rutinas: pulsas «Grabar», manejas la casa como siempre (desde la pantalla, el móvil, los
interruptores de la pared o la voz) y pulsas «Guardar». Lo que ha cambiado se convierte en un script.

- Se graba lo que se puede mandar: luces, enchufes, persianas, aires, ventiladores y altavoces.
- De cada aparato cuenta cómo queda al final (si una luz se enciende y se apaga, no sale), en el orden
  en que se tocaron. Persianas con su posición, aires con modo, temperatura y ventilador, luces con brillo.
- Con «esperas», entre un paso y otro se deja el tiempo que pasó de verdad (si fue más de 5 s).
- El script se guarda y no se ejecuta: se prueba o se edita después en Scripts.
"""
from __future__ import annotations

import threading
import time

import yaml

MANDABLES = ("light.", "switch.", "cover.", "climate.", "fan.", "media_player.", "input_boolean.")
ESPERA_MIN = 5


class Grabadora:
    def __init__(self, casa) -> None:
        self.casa = casa
        self.desde: float | None = None
        self.inicio: dict[str, dict] = {}
        self._cola = None
        self._primero: dict[str, float] = {}

    @property
    def grabando(self) -> bool:
        return self.desde is not None

    def empezar(self) -> dict:
        self.cancelar()
        self.desde = time.time()
        self._cola = self.casa.oyente()          # cada cambio de la casa, con su hora, mientras se graba
        cola = self._cola

        def vaciar():                            # apunta la hora de verdad de cada cambio (para las esperas)
            while self._cola is cola:
                self._tocados(time.time())
                time.sleep(0.5)

        threading.Thread(target=vaciar, name="grabadora", daemon=True).start()
        self.inicio = {e: {"state": v.get("state"), "attributes": dict(v.get("attributes") or {})}
                       for e, v in self.casa.estados.items() if e.startswith(MANDABLES)}
        return {"grabando": True, "desde": self.desde}

    def cancelar(self) -> None:
        if self._cola is not None:
            self.casa.soltar(self._cola)
        self.desde, self.inicio, self._cola, self._primero = None, {}, None, {}

    def _tocados(self, hasta: float) -> list[tuple[float, str]]:
        """(primera vez, aparato) de lo tocado durante la grabación, en orden."""
        while self._cola is not None and not self._cola.empty():
            ev = self._cola.get_nowait()
            e = ev.get("id", "")
            if ev.get("tipo") == "estado" and e.startswith(MANDABLES) and e not in self._primero:
                self._primero[e] = time.time() + len(self._primero) * 1e-6    # mismo instante: manda el orden
        primero = dict(self._primero)
        for e, v in self.casa.estados.items():      # por si la cola se llenó: lo que cambió y no se vio
            if e.startswith(MANDABLES) and e not in primero and e in self.inicio and _foto(v) != _foto(self.inicio[e]):
                primero[e] = hasta + len(primero) * 1e-6
        return sorted((t, e) for e, t in primero.items())

    def pasos(self, hasta: float | None = None) -> list[dict]:
        hasta = hasta or time.time()
        salida = []
        for t, eid in self._tocados(hasta):
            ahora = self.casa.estados.get(eid) or {}
            antes = self.inicio.get(eid)
            if antes is not None and _foto(ahora) == _foto(antes):
                continue                      # tocado pero quedó como estaba
            acciones = acciones_para(eid, ahora)
            if acciones:
                salida.append({"t": t, "eid": eid, "nombre": self.casa.vista(eid)["nombre"], "acciones": acciones,
                               "texto": describir(self.casa.vista(eid)["nombre"], eid, ahora)})
        return salida

    def estado(self) -> dict:
        if not self.grabando:
            return {"grabando": False}
        return {"grabando": True, "desde": self.desde, "segundos": round(time.time() - self.desde),
                "pasos": [{"nombre": p["nombre"], "texto": p["texto"]} for p in self.pasos()]}

    def yaml(self, nombre: str, esperas: bool = False, hasta: float | None = None) -> str:
        pasos = self.pasos(hasta)
        if not pasos:
            raise ValueError("no has cambiado nada durante la grabación")
        secuencia, previo = [], None
        for p in pasos:
            if esperas and previo is not None and p["t"] - previo >= ESPERA_MIN:
                s = int(round(p["t"] - previo))
                secuencia.append({"delay": f"{s // 3600:02d}:{s % 3600 // 60:02d}:{s % 60:02d}"})
            secuencia += p["acciones"]
            previo = p["t"]
        cfg = {"alias": nombre or "Rutina grabada", "description": "Grabada con la grabadora de IALABHOME",
               "sequence": secuencia}
        return yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False)

    def guardar(self, autos, nombre: str, esperas: bool = False) -> str:
        texto = self.yaml(nombre, esperas)
        sid = autos.guardar_script(None, texto)
        self.cancelar()
        return sid


def _foto(v: dict) -> tuple:
    a = v.get("attributes") or {}
    return (v.get("state"), a.get("brightness"), a.get("current_position"), a.get("temperature"),
            a.get("fan_mode"), a.get("volume_level"))


def acciones_para(eid: str, v: dict) -> list[dict]:
    dom = eid.split(".")[0]
    st = v.get("state")
    a = v.get("attributes") or {}
    obj = {"entity_id": eid}
    if st in (None, "unavailable", "unknown"):
        return []
    if dom == "cover":
        pos = a.get("current_position")
        if isinstance(pos, (int, float)) and 0 < pos < 100:
            return [{"action": "cover.set_cover_position", "target": obj, "data": {"position": int(pos)}}]
        if st in ("open", "opening"):
            return [{"action": "cover.open_cover", "target": obj}]
        if st in ("closed", "closing"):
            return [{"action": "cover.close_cover", "target": obj}]
        return []
    if dom == "climate":
        if st == "off":
            return [{"action": "climate.set_hvac_mode", "target": obj, "data": {"hvac_mode": "off"}}]
        out = [{"action": "climate.set_hvac_mode", "target": obj, "data": {"hvac_mode": st}}]
        if a.get("temperature") is not None:
            out.append({"action": "climate.set_temperature", "target": obj, "data": {"temperature": a["temperature"]}})
        if a.get("fan_mode"):
            out.append({"action": "climate.set_fan_mode", "target": obj, "data": {"fan_mode": a["fan_mode"]}})
        return out
    if dom == "media_player":
        if st == "playing":
            return [{"action": "media_player.media_play", "target": obj}]
        if st in ("paused", "idle", "off"):
            return [{"action": "media_player.media_pause", "target": obj}]
        return []
    if st == "on":
        acc = {"action": f"{dom}.turn_on", "target": obj}
        if dom == "light" and isinstance(a.get("brightness"), (int, float)) and a["brightness"] < 255:
            acc["data"] = {"brightness": int(a["brightness"])}
        return [acc]
    if st == "off":
        return [{"action": f"{dom}.turn_off", "target": obj}]
    return []


def describir(nombre: str, eid: str, v: dict) -> str:
    dom, st, a = eid.split(".")[0], v.get("state"), v.get("attributes") or {}
    if dom == "cover":
        pos = a.get("current_position")
        if isinstance(pos, (int, float)) and 0 < pos < 100:
            return f"{nombre}: al {int(pos)} %"
        return f"{nombre}: {'subida' if st in ('open', 'opening') else 'bajada'}"
    if dom == "climate":
        if st == "off":
            return f"{nombre}: apagado"
        modo = {"cool": "frío", "heat": "calor", "dry": "seco", "fan_only": "ventilador", "auto": "auto"}.get(st, st)
        t = f", {a['temperature']} °" if a.get("temperature") is not None else ""
        return f"{nombre}: {modo}{t}"
    if dom == "media_player":
        return f"{nombre}: {'sonando' if st == 'playing' else 'parado'}"
    return f"{nombre}: {'encendido' if st == 'on' else 'apagado'}"
