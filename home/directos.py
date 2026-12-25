"""Aparatos que solo se LEEN, directos por la red (sin Home Assistant).

- IAMMETER WEM3080: su página /monitorjson en la red de casa.
- Tiempo: met.no (el mismo servicio que usa HA), con la posición de la casa.
"""
from __future__ import annotations

import json
import threading
import time
import urllib.request
from typing import Callable

AGENTE = "IALABHOME/1.0"


class Lector:
    """Hilo que pregunta cada N segundos y reparte los valores a la casa."""

    nombre = "lector"
    cada = 10.0

    def __init__(self, poner: Callable[[str, dict, str], None], log: Callable[[str], None]) -> None:
        self.poner, self.log = poner, log
        self.entidades: set[str] = set()
        self.ok = False
        self._parar = False

    def leer(self) -> dict[str, dict]:
        raise NotImplementedError

    def arrancar(self) -> None:
        threading.Thread(target=self._bucle, name=self.nombre, daemon=True).start()

    def _bucle(self) -> None:
        fallos = 0
        while not self._parar:
            try:
                for eid, estado in self.leer().items():
                    self.entidades.add(eid)
                    self.poner(eid, estado, self.nombre)
                if not self.ok:
                    self.log(f"{self.nombre.upper()} · leyendo directo ({len(self.entidades)} valores)")
                self.ok, fallos = True, 0
            except Exception as exc:
                fallos += 1
                if self.ok or fallos == 1:
                    self.log(f"{self.nombre.upper()} · no contesta ({exc})")
                self.ok = False
            time.sleep(self.cada)


class Iammeter(Lector):
    nombre = "iammeter"
    cada = 5.0
    # orden de Data en /monitorjson del WEM3080: V, A, W, kWh importados, kWh exportados, Hz, factor de potencia
    CAMPOS = [("voltage", "V", "voltage"), ("current", "A", "current"), ("power", "W", "power"),
              ("importenergy", "kWh", "energy"), ("exportgrid", "kWh", "energy")]

    def __init__(self, ip: str, prefijos: list[str], *a) -> None:
        super().__init__(*a)
        self.ip, self.prefijos = ip, prefijos

    def leer(self) -> dict[str, dict]:
        with urllib.request.urlopen(f"http://{self.ip}/monitorjson", timeout=5) as r:
            datos = json.load(r)["Data"]
        salida = {}
        for n, (clave, unidad, clase) in enumerate(self.CAMPOS):
            for pref in self.prefijos:
                salida[f"sensor.{pref}_{clave}"] = {"state": str(datos[n]),
                                                    "attributes": {"unit_of_measurement": unidad, "device_class": clase}}
        return salida


_CIELO = {  # símbolo de met.no -> condición al estilo HA
    "clearsky": "sunny", "fair": "partlycloudy", "partlycloudy": "partlycloudy", "cloudy": "cloudy", "fog": "fog",
    "lightrain": "rainy", "rain": "rainy", "heavyrain": "pouring", "lightrainshowers": "rainy", "rainshowers": "rainy",
    "heavyrainshowers": "pouring", "sleet": "snowy-rainy", "lightsleet": "snowy-rainy", "heavysleet": "snowy-rainy",
    "snow": "snowy", "lightsnow": "snowy", "heavysnow": "snowy", "snowshowers": "snowy", "lightsnowshowers": "snowy",
}


def condicion_metno(simbolo: str) -> str:
    base = simbolo.split("_")[0]
    if "thunder" in base:
        return "lightning-rainy"
    cond = _CIELO.get(base, "cloudy")
    if cond == "sunny" and simbolo.endswith("_night"):
        return "clear-night"
    return cond


def prevision_metno(serie: list, ahora: float | None = None) -> dict:
    """De la serie de met.no saca lo que se enseña: las próximas 24 horas y los próximos días (máxima, mínima, lluvia y cielo).
    Las horas van en la hora de la casa."""
    import time as _time
    from datetime import datetime

    ahora = ahora or _time.time()
    horas, dias = [], {}
    for p in serie:
        try:
            t = datetime.fromisoformat(p["time"].replace("Z", "+00:00")).timestamp()
        except (KeyError, ValueError):
            continue
        if t < ahora - 3600:
            continue
        d, det = p.get("data") or {}, ((p.get("data") or {}).get("instant") or {}).get("details") or {}
        tramo = d.get("next_1_hours") or d.get("next_6_hours") or d.get("next_12_hours") or {}
        simbolo = (tramo.get("summary") or {}).get("symbol_code", "")
        lluvia = (tramo.get("details") or {}).get("precipitation_amount") or 0
        temp, local = det.get("air_temperature"), datetime.fromtimestamp(t)
        if temp is None:
            continue
        if d.get("next_1_hours") and len(horas) < 24:
            horas.append({"t": round(t), "temp": temp, "cielo": condicion_metno(simbolo) if simbolo else "",
                          "lluvia": round(lluvia, 1), "viento": round((det.get("wind_speed") or 0) * 3.6)})
        dia = dias.setdefault(local.date().isoformat(), {"dia": local.date().isoformat(), "max": temp, "min": temp, "lluvia": 0.0,
                                                         "cielo": "", "_h": 99})
        dia["max"], dia["min"] = max(dia["max"], temp), min(dia["min"], temp)
        if d.get("next_1_hours") or d.get("next_6_hours"):
            dia["lluvia"] += lluvia
        if simbolo and abs(local.hour - 13) < dia["_h"]:      # el cielo del día es el de lo más cerca del mediodía
            dia["_h"], dia["cielo"] = abs(local.hour - 13), condicion_metno(simbolo.replace("_night", "_day"))
    lista = []
    for dia in sorted(dias.values(), key=lambda x: x["dia"])[:8]:
        dia.pop("_h")
        dia["lluvia"] = round(dia["lluvia"], 1)
        lista.append(dia)
    return {"horas": horas, "dias": lista}


class Tiempo(Lector):
    nombre = "tiempo"
    cada = 1800.0

    def __init__(self, lat: float, lon: float, entidad: str, *a) -> None:
        super().__init__(*a)
        self.lat, self.lon, self.entidad = round(lat, 4), round(lon, 4), entidad

    def leer(self) -> dict[str, dict]:
        req = urllib.request.Request(
            f"https://api.met.no/weatherapi/locationforecast/2.0/compact?lat={self.lat}&lon={self.lon}",
            headers={"User-Agent": AGENTE})
        with urllib.request.urlopen(req, timeout=20) as r:
            serie = json.load(r)["properties"]["timeseries"]
        ahora = serie[0]["data"]
        det = ahora["instant"]["details"]
        simbolo = (ahora.get("next_1_hours") or ahora.get("next_6_hours") or {}).get("summary", {}).get("symbol_code", "cloudy")
        return {self.entidad: {"state": condicion_metno(simbolo), "attributes": {
            "temperature": det.get("air_temperature"), "temperature_unit": "°C",
            "humidity": round(det.get("relative_humidity", 0)), "pressure": det.get("air_pressure_at_sea_level"),
            "wind_speed": round(det.get("wind_speed", 0) * 3.6, 1), "wind_speed_unit": "km/h",
            "wind_bearing": det.get("wind_from_direction"), "attribution": "met.no",
            "prevision": prevision_metno(serie)}}}


# --- Ecowitt GW1000 por su puerto local 45000 (protocolo de Ecowitt, solo lectura)
_ECO_TAM = {0x01: 2, 0x02: 2, 0x03: 2, 0x04: 2, 0x05: 2, 0x06: 1, 0x07: 1, 0x08: 2, 0x09: 2, 0x0A: 2, 0x0B: 2, 0x0C: 2,
            0x0D: 2, 0x0E: 2, 0x0F: 2, 0x10: 2, 0x11: 2, 0x12: 4, 0x13: 4, 0x14: 4, 0x15: 4, 0x16: 2, 0x17: 1, 0x18: 7,
            0x19: 2, **{i: 2 for i in range(0x1A, 0x22)}, **{i: 1 for i in range(0x22, 0x2A)}, 0x2A: 2, 0x2B: 2, 0x2C: 1}
# id -> (clave de HA, divisor, con signo, multiplicador)
_ECO_CAMPO = {
    0x01: ("tempinc", 10, True, 1), 0x02: ("tempc", 10, True, 1), 0x06: ("humidityin", 1, False, 1), 0x07: ("humidity", 1, False, 1),
    0x08: ("baromabshpa", 10, False, 1), 0x09: ("baromrelhpa", 10, False, 1), 0x0A: ("winddir", 1, False, 1),
    0x0B: ("windspeedkmh", 10, False, 3.6), 0x0C: ("windgustkmh", 10, False, 3.6), 0x19: ("maxdailygustkmh", 10, False, 3.6),
    0x0D: ("eventrainmm", 10, False, 1), 0x0E: ("rainratemm", 10, False, 1), 0x0F: ("hourlyrainmm", 10, False, 1),
    0x10: ("dailyrainmm", 10, False, 1), 0x11: ("weeklyrainmm", 10, False, 1), 0x12: ("monthlyrainmm", 10, False, 1),
    0x13: ("yearlyrainmm", 10, False, 1), 0x14: ("totalrainmm", 10, False, 1), 0x15: ("solarradiation_lux", 10, False, 1),
    0x17: ("uv", 1, False, 1),
}


def ecowitt_decodificar(paquete: bytes) -> dict[str, float]:
    """Respuesta de CMD_GW1000_LIVEDATA (0x27) -> {clave de HA: valor}."""
    if len(paquete) < 6 or paquete[:3] != b"\xff\xff\x27":
        raise ValueError("respuesta que no es de datos en vivo")
    largo = int.from_bytes(paquete[3:5], "big")
    if sum(paquete[2:largo + 1]) & 0xFF != paquete[largo + 1]:
        raise ValueError("suma de control mala")
    datos, i, salida = paquete[5:largo + 1], 0, {}
    while i < len(datos):
        campo = datos[i]
        tam = _ECO_TAM.get(campo)
        if tam is None:
            break  # campo que no conozco: paro aquí antes que leer mal lo que sigue
        crudo = datos[i + 1:i + 1 + tam]
        if campo in _ECO_CAMPO:
            clave, div, signo, mult = _ECO_CAMPO[campo]
            v = int.from_bytes(crudo, "big", signed=signo) / div * mult
            salida[clave] = round(v, 1)
        i += 1 + tam
    if "solarradiation_lux" in salida:
        salida["solarradiation"] = round(salida["solarradiation_lux"] / 126.7, 1)
    return salida


# clave -> (nombre en pantalla, unidad, clase): para dar entidades propias a una estación nueva
ECO_NOMBRES = {
    "tempinc": ("Temperatura interior", "°C", "temperature"), "tempc": ("Temperatura exterior", "°C", "temperature"),
    "humidityin": ("Humedad interior", "%", "humidity"), "humidity": ("Humedad exterior", "%", "humidity"),
    "baromrelhpa": ("Presión", "hPa", "pressure"), "baromabshpa": ("Presión absoluta", "hPa", "pressure"),
    "winddir": ("Dirección del viento", "°", None), "windspeedkmh": ("Viento", "km/h", "wind_speed"),
    "windgustkmh": ("Racha", "km/h", "wind_speed"), "maxdailygustkmh": ("Racha máxima de hoy", "km/h", "wind_speed"),
    "rainratemm": ("Lluvia ahora", "mm/h", "precipitation_intensity"), "dailyrainmm": ("Lluvia hoy", "mm", "precipitation"),
    "weeklyrainmm": ("Lluvia semana", "mm", "precipitation"), "monthlyrainmm": ("Lluvia mes", "mm", "precipitation"),
    "yearlyrainmm": ("Lluvia año", "mm", "precipitation"), "solarradiation": ("Radiación solar", "W/m²", "irradiance"),
    "solarradiation_lux": ("Luz", "lx", "illuminance"), "uv": ("Índice UV", None, None),
}


class Ecowitt(Lector):
    nombre = "ecowitt"
    cada = 16.0

    def __init__(self, ip: str, por_clave: dict[str, str], *a) -> None:
        super().__init__(*a)
        self.ip, self.por_clave = ip, por_clave

    def leer(self) -> dict[str, dict]:
        import socket

        pkt = bytes([0xFF, 0xFF, 0x27, 0x03, 0x2A])
        with socket.create_connection((self.ip, 45000), 5) as s:
            s.sendall(pkt)
            resp = s.recv(2048)
        valores = ecowitt_decodificar(resp)
        salida = {}
        for k, v in valores.items():
            if k not in self.por_clave:
                continue
            _n, unidad, clase = ECO_NOMBRES.get(k, (k, None, None))
            attrs = {k2: v2 for k2, v2 in (("unit_of_measurement", unidad), ("device_class", clase)) if v2}
            salida[self.por_clave[k]] = {"state": str(v), "attributes": attrs}
        return salida
