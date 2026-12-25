"""Sonoff (eWeLink) sin Home Assistant: el ventilador de techo iFan de la habitación.

El HASS lo tenía con SonoffLAN: fan.sonoff_<id> y light.sonoff_<id>_1. Aquí se usa
la misma cuenta de eWeLink con su canal en tiempo real (el aparato empuja cada cambio)
y las órdenes salen por ese canal (o por el POST si el canal está caído).

iFan (uiid 34): salida 0 = luz; salida 1 = ventilador encendido; la velocidad la
dan las salidas 2 y 3 (1: ninguna, 2: la 2, 3: la 3).
"""
from __future__ import annotations

from .ewelink import ClienteEwelink, TiempoRealEwelink

VELOCIDAD = {1: (False, False), 2: (True, False), 3: (False, True)}


def _salidas(params: dict) -> dict[int, bool]:
    return {int(s.get("outlet", -1)): s.get("switch") == "on" for s in params.get("switches") or []}


class Sonoff:
    def __init__(self, casa, cliente: ClienteEwelink, tiempo_real: TiempoRealEwelink | None = None) -> None:
        self.casa = casa
        self.cliente = cliente
        self.tr = tiempo_real
        self.entidades: dict[str, tuple[str, str]] = {}   # eid -> (deviceid, "fan" | "light")
        self._salidas: dict[str, dict[int, bool]] = {}

    def cargar(self, aparatos: list[dict], ids: set[str] | None = None) -> int:
        """iFan (uiid 34) de la cuenta. Con ids=None se dan de alta todos los que haya."""
        for a in aparatos:
            did = str(a.get("deviceid") or "")
            if (a.get("extra") or {}).get("uiid") != 34:
                continue
            for eid, tipo in ((f"fan.sonoff_{did}", "fan"), (f"light.sonoff_{did}_1", "light")):
                if ids is None or eid in ids:
                    self.entidades[eid] = (did, tipo)
                    nom = a.get("name") or did
                    self.casa.nombres.setdefault(eid, nom if tipo == "fan" else f"{nom} luz")
            self.al_cambiar(did, a.get("params") or {})
        return len(self.entidades)

    def al_cambiar(self, did: str, params: dict) -> None:
        if "switches" not in params:
            return
        s = self._salidas.setdefault(did, {})
        s.update(_salidas(params))
        for eid, (d, tipo) in self.entidades.items():
            if d != did:
                continue
            if tipo == "light":
                self.casa.desde_directo(eid, {"state": "on" if s.get(0) else "off", "attributes": {}}, "sonoff")
            else:
                vel = 3 if s.get(3) else 2 if s.get(2) else 1
                encendido = bool(s.get(1))
                attrs = {"percentage": round(vel * 100 / 3) if encendido else 0, "percentage_step": 100 / 3,
                         "velocidad": vel}
                self.casa.desde_directo(eid, {"state": "on" if encendido else "off", "attributes": attrs}, "sonoff")

    def tiene(self, eid: str) -> bool:
        return eid in self.entidades

    def params_para(self, eid: str, accion: str, valor=None) -> dict:
        did, tipo = self.entidades[eid]
        estado = (self.casa.estados.get(eid) or {})
        if accion == "toggle":
            accion = "turn_off" if estado.get("state") == "on" else "turn_on"
        if tipo == "light":
            if accion not in ("turn_on", "turn_off"):
                raise ValueError(accion)
            return {"switches": [{"outlet": 0, "switch": "on" if accion == "turn_on" else "off"}]}
        if accion == "turn_off":
            return {"switches": [{"outlet": 1, "switch": "off"}]}
        if accion == "set_percentage":
            vel = max(1, min(3, round(float(valor) * 3 / 100))) if float(valor) > 0 else 0
            if vel == 0:
                return {"switches": [{"outlet": 1, "switch": "off"}]}
        elif accion == "turn_on":
            vel = int((estado.get("attributes") or {}).get("velocidad") or 1)
        else:
            raise ValueError(accion)
        dos, tres = VELOCIDAD[vel]
        return {"switches": [{"outlet": 1, "switch": "on"}, {"outlet": 2, "switch": "on" if dos else "off"},
                             {"outlet": 3, "switch": "on" if tres else "off"}]}

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        params = self.params_para(eid, accion, valor)
        did = self.entidades[eid][0]
        if self.tr and self.tr.mandar(did, params):
            via = "eWeLink tiempo real"
        else:
            self.cliente.controlar(did, params)
            via = "eWeLink"
        self.al_cambiar(did, params)
        return via
