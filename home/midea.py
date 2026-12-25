"""Aires Midea por la red de casa, sin nube (librería msmart-ng, la misma que usa el HASS).

Cada aire necesita su IP, su id, el puerto (6444) y el token y la clave (k1) que da la nube de
Midea una sola vez; luego todo va directo por la red. Se pregunta al aire cada 15 s y cada orden
se aplica al momento. El entity_id es el del HASS (climate.midea_ac_<id>) para que el panel y las
autos sigan igual.
"""
from __future__ import annotations

import asyncio
import threading

MODOS = {"auto": "AUTO", "cool": "COOL", "dry": "DRY", "heat": "HEAT", "fan_only": "FAN_ONLY"}
VENTILADOR = {"auto": "AUTO", "silent": "SILENT", "low": "LOW", "medium": "MEDIUM", "high": "HIGH", "max": "MAX"}
CADA = 15.0


class Midea:
    def __init__(self, casa) -> None:
        self.casa = casa
        self.aires: dict[str, dict] = {}         # climate.x -> {cfg, dev}
        self._bucle = asyncio.new_event_loop()
        self._parar = threading.Event()

    def cargar(self, aparatos: list[dict]) -> int:
        for a in aparatos or []:
            try:
                ident = int(a["id"])
                eid = str(a.get("entidad") or f"climate.midea_ac_{ident}")
                self.aires[eid] = {"cfg": {"ip": str(a["ip"]), "id": ident, "puerto": int(a.get("puerto") or 6444),
                                           "token": str(a.get("token") or ""), "clave": str(a.get("clave") or ""),
                                           "nombre": str(a.get("nombre") or "Aire")}, "dev": None}
            except (KeyError, TypeError, ValueError) as exc:
                self.casa.log(f"MIDEA · aparato mal puesto en Ajustes: {exc}")
        return len(self.aires)

    # --- marcha
    def arrancar(self) -> None:
        threading.Thread(target=self._bucle.run_forever, name="midea", daemon=True).start()
        asyncio.run_coroutine_threadsafe(self._vigilar(), self._bucle)

    def parar(self) -> None:
        self._parar.set()

    async def _dev(self, eid: str):
        from msmart.device import AirConditioner as AC

        a = self.aires[eid]
        if a["dev"] is None:
            c = a["cfg"]
            d = AC(c["ip"], c["id"], c["puerto"])
            if c["token"] and c["clave"]:
                await d.authenticate(c["token"], c["clave"])
            a["dev"] = d
        return a["dev"]

    async def _vigilar(self) -> None:
        fallos: dict[str, int] = {}
        while not self._parar.is_set():
            for eid in list(self.aires):
                try:
                    d = await self._dev(eid)
                    await d.refresh()
                    self._publicar(eid, d)
                    fallos[eid] = 0
                except Exception as exc:  # noqa: BLE001 — se reintenta solo
                    self.aires[eid]["dev"] = None
                    fallos[eid] = fallos.get(eid, 0) + 1
                    if fallos[eid] in (1, 5) or fallos[eid] % 60 == 0:
                        self.casa.log(f"MIDEA · {self.aires[eid]['cfg']['ip']} no contesta: {exc}")
                    if fallos[eid] >= 3:
                        self.casa.desde_directo(eid, {"state": "unavailable", "attributes": self._base(eid)}, "midea")
            await asyncio.sleep(CADA)

    def _base(self, eid: str) -> dict:
        return {"friendly_name": self.aires[eid]["cfg"]["nombre"], "hvac_modes": ["off", *MODOS],
                "fan_modes": list(VENTILADOR), "min_temp": 16, "max_temp": 30, "target_temp_step": 1}

    def _publicar(self, eid: str, d) -> None:
        modo = "off"
        if d.power_state:
            nombre = getattr(d.operational_mode, "name", "")
            modo = next((k for k, v in MODOS.items() if v == nombre), "auto")
        vent = next((k for k, v in VENTILADOR.items() if v == getattr(d.fan_speed, "name", "")), None)
        attrs = self._base(eid)
        attrs.update({"temperature": d.target_temperature, "current_temperature": d.indoor_temperature,
                      "outdoor_temperature": d.outdoor_temperature, "fan_mode": vent})
        if d.min_target_temperature:
            attrs["min_temp"], attrs["max_temp"] = d.min_target_temperature, d.max_target_temperature
        self.casa.desde_directo(eid, {"state": modo, "attributes": attrs}, "midea")

    # --- órdenes
    def tiene(self, eid: str) -> bool:
        return eid in self.aires

    async def _orden(self, eid: str, accion: str, valor) -> None:
        from msmart.device import AirConditioner as AC

        d = await self._dev(eid)
        await d.refresh()
        if accion == "toggle":
            accion = "turn_off" if d.power_state else "turn_on"
        if accion == "turn_off":
            d.power_state = False
        elif accion == "turn_on":
            d.power_state = True
        elif accion == "set_hvac_mode":
            v = str(valor)
            if v == "off":
                d.power_state = False
            elif v in MODOS:
                d.power_state = True
                d.operational_mode = AC.OperationalMode[MODOS[v]]
            else:
                raise ValueError(f"el aire no tiene modo {v}")
        elif accion == "set_temperature":
            d.target_temperature = float(valor)
        elif accion == "set_fan_mode":
            v = str(valor)
            if v not in VENTILADOR:
                raise ValueError(f"el aire no tiene ventilador {v}")
            d.fan_speed = AC.FanSpeed[VENTILADOR[v]]
        else:
            raise ValueError(f"el aire no sabe «{accion}»")
        await d.apply()
        await d.refresh()
        self._publicar(eid, d)

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        f = asyncio.run_coroutine_threadsafe(self._orden(eid, accion, valor), self._bucle)
        f.result(timeout=20)
        return self.aires[eid]["cfg"]["ip"]
