"""Mapas de registros de inversores: qué hay en cada registro Modbus y cómo convertirlo.

Los mapas están en mapas/inversores/*.yaml con el formato de ha-solarman (licencia MIT,
© David Rapan y colaboradores; ver mapas/inversores/LICENCIA-ha-solarman.txt). Así, cada marca
nueva es un fichero, no código. Los mapas propios de IALABHOME usan el mismo formato y añaden un
bloque «ialabhome:» con la forma de conectarse y cómo reconocer el aparato.

Este intérprete es de IALABHOME y entiende lo que hace falta para LEER:
- rule 1/3 sin signo, 2/4 con signo (16 o 32 bits; la lista de registros va de la palabra baja a la alta),
  5 texto; scale, offset, divide, mask, bit, magnitude, inverted, uint, lookup, range y validation min/max;
- «sensors»: un valor que es la suma (o resta…) de varios registros;
- mppt / l (fases) / pack / mod: lo que depende del modelo concreto.
Lo demás (fechas, horas, bits de alarma, ajustes que se escriben) se salta.
"""
from __future__ import annotations

import re
from pathlib import Path

import yaml

from . import config

MIN_HUECO = 25        # registros sueltos más separados que esto van en peticiones distintas
MAX_PETICION = 125

# clase de ha-solarman → clase de sensor de IALABHOME (las mismas palabras que usa el panel)
CLASES = {"power": "power", "energy": "energy", "voltage": "voltage", "current": "current",
          "temperature": "temperature", "battery": "battery", "frequency": "frequency",
          "apparent_power": "apparent_power", "reactive_power": "reactive_power", "power_factor": "power_factor"}


def carpeta() -> Path:
    return config.RAIZ / "mapas" / "inversores"


def _slug(texto: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", texto.lower()).strip("_")


def _abrir(ruta: Path) -> dict:
    return yaml.safe_load(ruta.read_text(encoding="utf-8")) or {}


def listar() -> list[dict]:
    salida = []
    for f in sorted(carpeta().glob("*.yaml")):
        try:
            y = _abrir(f)
        except yaml.YAMLError:
            continue
        info, ia = y.get("info") or {}, y.get("ialabhome") or {}
        salida.append({"id": f.stem, "fabricante": info.get("manufacturer") or f.stem.split("_")[0].capitalize(),
                       "modelo": info.get("model") or "", "conexion": ia.get("conexion") or "solarman",
                       "puerto": ia.get("puerto") or (502 if ia.get("conexion") == "tcp" else 8899),
                       "unidad": ia.get("unidad", 1), "probado": bool(ia.get("probado", True)),
                       "fuente": ia.get("fuente") or "ha-solarman (MIT)"})
    return salida


def _codigo(item: dict, defecto: int) -> int:
    c = item.get("code")
    if isinstance(c, int):
        return c
    if isinstance(c, dict) and isinstance(c.get("read"), int):
        return c["read"]
    return defecto


def _elegir(valor, mod: int):
    """Algunos valores son listas, una por variante del modelo (mod)."""
    if isinstance(valor, list):
        return valor[mod] if mod < len(valor) else valor[-1]
    return valor


class Mapa:
    def __init__(self, ident: str, mppt: int = 4, fases: int = 3, mod: int = 0, pack: int = -1) -> None:
        ruta = carpeta() / f"{ident}.yaml"
        if not ruta.is_file() or "/" in ident or "\\" in ident:
            raise ValueError(f"no tengo el mapa «{ident}»")
        y = _abrir(ruta)
        self.id, self.info, self.ia = ident, y.get("info") or {}, y.get("ialabhome") or {}
        d = y.get("default") or {}
        self.codigo = int(d.get("code", 3))
        self.cada = float(d.get("update_interval") or 10)
        limites = {"mppt": mppt, "l": fases, "pack": pack}
        tabla = {}
        for r in y.get("requests") or []:
            for reg in range(r["start"], r["end"] + 1):
                tabla[reg] = r.get("code", r.get("mb_functioncode", self.codigo))
        self.items: list[dict] = []
        vistos: set[str] = set()
        for grupo in y.get("parameters") or []:
            for it in grupo.get("items") or []:
                it = dict(it)
                if not it.get("name") or not it.get("rule") or it.get("disabled") or it.get("rule") not in (1, 2, 3, 4, 5):
                    continue
                if "configurable" in it or it.get("platform") not in (None, "sensor", "binary_sensor"):
                    continue        # ajustes del inversor: no se leen como medidas (y nunca se escriben)
                if any(k in it and it[k] > v for k, v in limites.items() if isinstance(it.get(k), int)):
                    continue        # p. ej. PV3 en un inversor de 2 MPPT
                for k in ("scale", "min", "max", "default", "offset"):
                    if k in it:
                        it[k] = _elegir(it[k], mod)
                regs = it.get("registers")
                if regs and isinstance(regs[0], list):
                    regs = _elegir(regs, mod)
                if it.get("sensors"):
                    subs = []
                    for s in it["sensors"]:
                        if s.get("enabled_lookup") or not s.get("registers"):
                            continue        # depende de otro ajuste del inversor: no se adivina
                        s = dict(s)
                        if "scale" in s:
                            s["scale"] = _elegir(s["scale"], mod)
                        subs.append(s)
                    if not subs:
                        continue
                    it["sensors"] = subs
                    regs = [r for s in subs for r in s["registers"]]
                if not regs:
                    continue
                it["registers"] = regs
                it["_codigo"] = _codigo(it, tabla.get(regs[0], self.codigo))
                it["_clave"] = _slug(it["name"])
                if it["_clave"] in vistos:
                    continue        # dos datos con el mismo nombre: vale el primero
                vistos.add(it["_clave"])
                it["_grupo"] = grupo.get("group") or ""
                self.items.append(it)

    # ---- qué pedir
    def peticiones(self) -> list[tuple[int, int, int]]:
        regs = sorted({(it["_codigo"], r) for it in self.items for r in it["registers"]})
        salida: list[list[int]] = []
        for cod, r in regs:
            if salida and salida[-1][0] == cod and r - salida[-1][2] <= MIN_HUECO and r - salida[-1][1] < MAX_PETICION:
                salida[-1][2] = r
            else:
                salida.append([cod, r, r])
        return [(c, a, b - a + 1) for c, a, b in salida]

    # ---- cómo leerlo
    @staticmethod
    def _crudo(datos: dict, cod: int, regs: list[int]) -> int | None:
        v, despl = 0, 0
        for r in regs:
            x = datos.get((cod, r))
            if x is None:
                return None
            v += (x & 0xFFFF) << despl
            despl += 16
        return v

    def _numero(self, datos: dict, cod: int, d: dict, con_signo: bool) -> float | None:
        regs = d["registers"]
        v = self._crudo(datos, cod, regs)
        if v is None:
            return None
        if con_signo:
            maximo = (1 << (16 * len(regs))) - 1
            if v > maximo >> 1:
                v = -(v & (maximo >> 1)) if d.get("magnitude") else v - maximo - 1
        rango = d.get("range")
        if isinstance(rango, dict) and ((rango.get("min") is not None and v < rango["min"]) or
                                        (rango.get("max") is not None and v > rango["max"])):
            return rango.get("default")
        if not con_signo:
            if d.get("mask") is not None:
                v &= d["mask"]
            if d.get("bit") is not None:
                v = (v >> d["bit"]) & 1
        if "lookup" in d:
            return v
        if d.get("offset") is not None:
            v -= d["offset"]
        if d.get("scale") is not None:
            v *= d["scale"]
        if d.get("divide"):
            v //= d["divide"]
        return v

    def _valor(self, datos: dict, it: dict):
        cod, regla = it["_codigo"], it["rule"]
        if regla == 5:
            texto = ""
            for r in it["registers"]:
                x = datos.get((cod, r))
                if x is None:
                    return None
                par = chr(x >> 8) + chr(x & 0xFF)
                texto += par[::-1] if "reverse_bytes" in it else par
            return texto.replace("\x00", "").strip() or None
        con_signo = regla in (2, 4)
        if it.get("sensors"):
            v = 0
            for s in it["sensors"]:
                n = self._numero(datos, cod, s, "signed" in s)
                if n is None:
                    return None
                op = s.get("operator")
                v = v - n if op == "subtract" else v * n if op == "multiply" else (v / n if n else v) if op == "divide" else v + n
        else:
            v = self._numero(datos, cod, it, con_signo)
            if v is None:
                return None
        if it.get("inverted"):
            v = -v
        if "uint" in it and v < 0:
            v = 0
        if "lookup" in it:
            return _buscar(v, it["lookup"])
        val = it.get("validation") or {}
        if (val.get("min") is not None and v < val["min"]) or (val.get("max") is not None and v > val["max"]):
            return val.get("default")
        return round(v, 3) if isinstance(v, float) else v

    def interpretar(self, leidos: dict[tuple[int, int], list[int]]) -> dict[str, dict]:
        """leidos: (código, primer registro) → valores. Devuelve clave → {valor, nombre, unidad, clase, grupo}."""
        datos = {}
        for (cod, inicio), vals in leidos.items():
            for i, x in enumerate(vals):
                datos[(cod, inicio + i)] = x
        salida = {}
        for it in self.items:
            v = self._valor(datos, it)
            if v is None:
                continue
            salida[it["_clave"]] = {"valor": v, "nombre": it["name"], "unidad": it.get("uom") or "",
                                    "clase": CLASES.get(it.get("class") or "", ""), "grupo": it["_grupo"]}
        return salida

    def leer(self, con) -> dict[str, dict]:
        leidos = {}
        for cod, inicio, n in self.peticiones():
            try:
                leidos[(cod, inicio)] = con.leer(cod, inicio, n)
            except Exception as e:
                if "registro" not in str(e):
                    raise
                # el bloque tiene huecos que el aparato no admite: se piden los datos uno a uno
                for it in self.items:
                    if it["_codigo"] != cod:
                        continue
                    for regs in ([s["registers"] for s in it["sensors"]] if it.get("sensors") else [it["registers"]]):
                        a = min(regs)
                        if not (inicio <= a and max(regs) < inicio + n) or (cod, a) in leidos:
                            continue
                        try:
                            leidos[(cod, a)] = con.leer(cod, a, max(regs) - a + 1)
                        except Exception as e2:
                            if "registro" not in str(e2):
                                raise
        if not leidos:
            raise LookupError("el inversor no da ningún dato con este mapa")
        return self.interpretar(leidos)


def _buscar(v, tabla: list[dict]):
    defecto = tabla[0].get("value") if tabla else v
    for o in tabla:
        k = o.get("key")
        if "default" in o or k == "default":
            defecto = o.get("value")
        if (v in k) if isinstance(k, list) else (k == v):
            return o.get("value")
    return defecto


def puntuar(valores: dict[str, dict]) -> float:
    """Lo creíble que es lo leído: tensiones, frecuencias y porcentajes en su sitio suman; disparates restan."""
    p = 0.0
    for d in valores.values():
        v, u = d["valor"], d["unidad"]
        if not isinstance(v, (int, float)) or isinstance(v, bool):
            continue
        if v == 0:
            continue            # un cero no demuestra nada: cualquier aparato da ceros
        if u == "Hz":
            p += 3 if 45 <= v <= 65 else -2
        elif u == "V":      # red 230 V, batería 12/24/48 V, placas 100-1000 V; lo demás es sospechoso
            p += 2 if 180 <= v <= 260 else 1 if (40 <= v <= 60 or 11 <= v <= 30) else 0.5 if 100 <= v <= 1000 else -2 if v > 1000 else -0.5
        elif u == "A":
            p += 0.3 if abs(v) <= 300 else -2
        elif u == "%":
            p += 1 if 0 <= v <= 100 else -2
        elif u in ("°C", "℃"):
            p += 1 if -30 <= v <= 110 else -2
        elif u in ("W", "VA", "var"):
            p += 0.3 if abs(v) <= 100000 else -1
        elif u == "kWh":
            p += 0.2 if 0 <= v < 10_000_000 else -1
    return round(p, 1)


# Para la pestaña Solar: qué dato del inversor es la producción, el consumo, la red y la batería
_PARA_SOLAR = {
    "produccion": ("pv_power", "dc_power", "input_power", "total_pv_power"),
    "consumo": ("load_power", "total_load_power", "ac_consumption"),
    "red": ("grid_power", "total_grid_power", "meter_active_power", "meter_power"),
    "bateria": ("battery", "battery_soc", "battery_state_of_charge", "soc"),
    "bateria_potencia": ("battery_power", "total_battery_power", "battery_charge_power"),
}


def para_solar(claves: dict[str, str]) -> dict[str, str]:
    """claves: clave del mapa → entity_id. Devuelve lo que encaja con los ajustes de Placas solares."""
    salida = {}
    for ajuste, opciones in _PARA_SOLAR.items():
        for o in opciones:
            if o in claves:
                salida[ajuste] = claves[o]
                break
    return salida
