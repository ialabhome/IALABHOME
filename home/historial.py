"""La historia de la casa: qué cambió, qué orden se dio y QUIÉN la dio.

Un fichero por día en datos/historial/AAAA-MM-DD.jsonl (una línea por suceso); se guardan
35 días. De aquí salen «¿por qué ha pasado esto?», «¿cuándo habría saltado esta auto?», las
costumbres, las pilas que se acaban y lo que gasta cada aparato.

Sucesos:
  {"t": ts, "k": "c",   "e": eid, "v": nuevo, "a": anterior}        un aparato cambia
  {"t": ts, "k": "bat", "e": eid, "v": 87}                            su batería (%)
  {"t": ts, "k": "o",   "e": eid, "acc": "turn_on", "val": .., "c": causa}   una orden
  {"t": ts, "k": "auto", "r": rid, "n": nombre, "m": motivo, "si": true/false}
Los sensores de números (temperatura, potencia…) se apuntan como mucho cada 20 s, salvo un
salto grande; los de potencia elegidos para «qué aparato gasta» van más finos (cada 5 s).
"""
from __future__ import annotations

import json
import threading
import time
from datetime import date, datetime, timedelta

from . import config

DIAS = 35
CADA_NUMERO = 20          # s entre dos apuntes del mismo sensor de números
CADA_FINO = 5             # s, para los sensores de potencia que se estudian
SALTO = 0.10              # un cambio de más del 10 % se apunta aunque no haya pasado el rato


def _numero(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


class Historial:
    def __init__(self) -> None:
        self.dir = config.DATOS / "historial"
        self._cerrojo = threading.Lock()
        self._ultimo: dict[str, tuple[float, float]] = {}   # eid -> (ts, valor) del último apunte numérico
        self.finos: dict[str, float] = {}                    # sensores de potencia que se estudian -> salto mínimo
        self._limpiado = ""

    # --- apuntar
    def _escribir(self, ev: dict) -> None:
        dia = datetime.fromtimestamp(ev["t"]).date().isoformat()
        linea = json.dumps(ev, ensure_ascii=False, separators=(",", ":")) + "\n"
        with self._cerrojo:
            try:
                self.dir.mkdir(parents=True, exist_ok=True)
                with open(self.dir / f"{dia}.jsonl", "a", encoding="utf-8") as f:
                    f.write(linea)
            except OSError:
                return
            if self._limpiado != dia:
                self._limpiado = dia
                self._limpiar()

    def _limpiar(self) -> None:
        limite = (date.today() - timedelta(days=DIAS)).isoformat()
        for f in self.dir.glob("*.jsonl"):
            if f.stem < limite:
                try:
                    f.unlink()
                except OSError:
                    pass

    def cambio(self, eid: str, previo: dict, nuevo: dict, ts: float | None = None) -> None:
        ts = ts or time.time()
        bn = (nuevo.get("attributes") or {}).get("battery")
        bv = (previo.get("attributes") or {}).get("battery")
        if bn is not None and bn != bv and _numero(bn) is not None:
            self._escribir({"t": round(ts, 1), "k": "bat", "e": eid, "v": _numero(bn)})
        v, a = nuevo.get("state"), previo.get("state")
        if v == a:
            return
        n = _numero(v)
        if n is not None and not eid.startswith(("switch.", "light.", "cover.", "binary_sensor.", "input_", "climate.")):
            ult = self._ultimo.get(eid)
            if eid in self.finos:
                kw = str((nuevo.get("attributes") or {}).get("unit_of_measurement") or "").lower() == "kw"
                if ult and ts - ult[0] < CADA_FINO and abs(n - ult[1]) < self.finos[eid] / (1000 if kw else 1):
                    return
            elif ult and ts - ult[0] < CADA_NUMERO and abs(n - ult[1]) <= abs(ult[1]) * SALTO:
                return
            self._ultimo[eid] = (ts, n)
        self._escribir({"t": round(ts, 1), "k": "c", "e": eid, "v": v, "a": a})

    def orden(self, eid: str, accion: str, valor, causa: str, ts: float | None = None) -> None:
        ev = {"t": round(ts or time.time(), 1), "k": "o", "e": eid, "acc": accion, "c": causa or ""}
        if valor is not None:
            ev["val"] = valor
        self._escribir(ev)

    def auto(self, rid: str, nombre: str, motivo: str, si: bool, ts: float | None = None) -> None:
        self._escribir({"t": round(ts or time.time(), 1), "k": "auto", "r": rid, "n": nombre, "m": motivo, "si": si})

    # --- leer
    def leer(self, desde: float, hasta: float | None = None, eids: set[str] | None = None, tipos: set[str] | None = None):
        """Los sucesos entre dos momentos, en orden."""
        hasta = hasta or time.time() + 1
        d, fin = datetime.fromtimestamp(desde).date(), datetime.fromtimestamp(hasta).date()
        # La mayoría de las líneas son de otra clase o de otro aparato: se descartan por su texto, sin descifrarlas.
        de_tipo = tuple(f'"k":{json.dumps(k)}' for k in tipos) if tipos else ()
        de_eid = tuple(json.dumps(e, ensure_ascii=False) for e in eids) if eids and len(eids) <= 12 else ()
        while d <= fin:
            try:
                with open(self.dir / f"{d.isoformat()}.jsonl", encoding="utf-8") as f:
                    for linea in f:
                        if de_tipo and not any(m in linea for m in de_tipo):
                            continue
                        if de_eid and not any(m in linea for m in de_eid):
                            continue
                        try:
                            ev = json.loads(linea)
                        except ValueError:
                            continue
                        if not desde <= ev.get("t", 0) <= hasta:
                            continue
                        if tipos and ev.get("k") not in tipos:
                            continue
                        if eids and ev.get("e") not in eids:
                            continue
                        yield ev
            except OSError:
                pass
            d += timedelta(days=1)

    def leer_atras(self, hasta: float | None = None, desde: float = 0.0):
        """Los sucesos del más nuevo al más viejo, sin leer más disco del que hace falta:
        quien pide «los últimos» corta en cuanto tiene bastantes."""
        hasta = hasta or time.time() + 1
        d, fin = datetime.fromtimestamp(hasta).date(), datetime.fromtimestamp(max(desde, 0)).date()
        fin = max(fin, d - timedelta(days=DIAS))
        while d >= fin:
            for linea in self._lineas_atras(self.dir / f"{d.isoformat()}.jsonl"):
                try:
                    ev = json.loads(linea)
                except ValueError:
                    continue
                t = ev.get("t", 0)
                if t > hasta:
                    continue
                if t < desde:
                    return
                yield ev
            d -= timedelta(days=1)

    @staticmethod
    def _lineas_atras(ruta, trozo: int = 262144):
        """Las líneas de un fichero empezando por la última."""
        try:
            f = open(ruta, "rb")
        except OSError:
            return
        with f:
            f.seek(0, 2)
            pos, resto = f.tell(), b""
            while pos > 0:
                paso = min(trozo, pos)
                pos -= paso
                f.seek(pos)
                partes = (f.read(paso) + resto).split(b"\n")
                resto = partes[0]
                for linea in reversed(partes[1:]):
                    if linea.strip():
                        yield linea.decode("utf-8", "replace")
            if resto.strip():
                yield resto.decode("utf-8", "replace")

    def numeros(self, eid: str, desde: float) -> list[tuple[float, float]]:
        """Los valores con número que tuvo un sensor desde un momento: para su gráfica, también tras reiniciar."""
        marca, sal = json.dumps(eid, ensure_ascii=False), []
        d, fin = datetime.fromtimestamp(desde).date(), date.today()
        while d <= fin:
            try:
                with open(self.dir / f"{d.isoformat()}.jsonl", encoding="utf-8") as f:
                    for linea in f:
                        if marca not in linea:               # la mayoría de líneas son de otros: ni se descifran
                            continue
                        try:
                            ev = json.loads(linea)
                            if ev.get("k") == "c" and ev.get("e") == eid and ev["t"] >= desde:
                                sal.append((ev["t"], float(ev["v"])))
                        except (ValueError, TypeError, KeyError):
                            continue
            except OSError:
                pass
            d += timedelta(days=1)
        return sal

    def dias_con_datos(self) -> list[str]:
        return sorted(f.stem for f in self.dir.glob("*.jsonl")) if self.dir.is_dir() else []
