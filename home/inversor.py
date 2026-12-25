"""Inversores solares y baterías: leerlos, buscarlos en la red y reconocer cuál es.

- Leer: un hilo por inversor (como el resto de lectores) con la conexión de modbus.py y el mapa de
  mapas_inversor.py, o SunSpec (el estándar abierto que hablan SMA, Fronius, SolarEdge, Kostal…).
- Buscar: palitos Solarman por su aviso UDP (puerto 48899) y aparatos con Modbus TCP abierto (502).
- Reconocer: se prueban los mapas que tiene IALABHOME y se puntúa lo leído (¿tensiones de 230 V,
  50 Hz, porcentajes de 0 a 100?). IALABHOME PROPONE; la persona lo añade si le cuadra.
SOLO LEE: no se escribe nada en el inversor.
"""
from __future__ import annotations

import concurrent.futures as cf
import ipaddress
import re
import socket
import time

from . import mapas_inversor, modbus
from .directos import Lector

# Deye y sus clones: el registro 0 dice qué tipo de aparato es (sacado de ha-solarman, MIT)
DEYE_TIPO = {
    (0x0002, 0x0200): "deye_string", (0x0003, 0x0300, 0x0103, 0x0104): "deye_hybrid",
    (0x0004, 0x0400): "deye_micro", (0x0005, 0x0500): "deye_p3", (0x0006, 0x0007, 0x0600, 0x0008, 0x0601): "deye_p3",
}
AVISO_PALITO = (b"WIFIKIT-214028-READ", b"HF-A11ASSISTHREAD")
MINIMO = 4.0        # puntos para proponer un mapa: menos que esto son ceros y casualidades


def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", (t or "").lower()).strip("_") or "inversor"


# ------------------------------------------------------------------ SunSpec
class SunSpec:
    """Lee el modelo común (1) y el del inversor (101/102/103) del estándar SunSpec."""

    id = "sunspec"
    cada = 10.0
    BASES = (40000, 0, 50000)

    @staticmethod
    def _sf(x: int) -> int:
        return x - 0x10000 if x >= 0x8000 else x

    @staticmethod
    def _texto(regs: list[int]) -> str:
        return "".join(chr(r >> 8) + chr(r & 0xFF) for r in regs).replace("\x00", "").strip()

    def base(self, con) -> int | None:
        for b in self.BASES:
            try:
                if con.leer(3, b, 2) == [0x5375, 0x6E53]:      # «SunS»
                    return b
            except OSError:
                return None         # no contesta: no hace falta probar las otras direcciones
            except Exception:
                continue
        return None

    def leer(self, con) -> dict[str, dict]:
        b = self.base(con)
        if b is None:
            raise LookupError("no habla SunSpec")
        dir_, salida = b + 2, {}

        def poner(clave, nombre, valor, unidad="", clase=""):
            salida[clave] = {"valor": valor, "nombre": nombre, "unidad": unidad, "clase": clase, "grupo": ""}

        for _ in range(40):
            mid, largo = con.leer(3, dir_, 2)
            if mid == 0xFFFF or largo == 0:
                break
            if mid == 1:
                c = con.leer(3, dir_ + 2, min(largo, 66))
                poner("fabricante", "Manufacturer", self._texto(c[0:16]))
                poner("modelo", "Model", self._texto(c[16:32]))
                if len(c) >= 64:
                    poner("serie", "Serial Number", self._texto(c[48:64]))
            elif mid in (101, 102, 103) and largo >= 37:
                m = con.leer(3, dir_ + 2, largo)
                s = self._sf

                def esc(v, sf, nulo=0x8000, con_signo=True):
                    if v == nulo or sf == 0x8000:
                        return None
                    v = s(v) if con_signo else v
                    return round(v * 10 ** s(sf), 3)

                w = esc(m[12], m[13])
                dcw = esc(m[29], m[30])
                wh = None if (m[22] << 16 | m[23]) == 0 or m[24] == 0x8000 else (m[22] << 16 | m[23]) * 10 ** s(m[24])
                if w is not None:
                    poner("output_power", "Output Power", w, "W", "power")
                poner("pv_power", "PV Power", dcw if dcw is not None else w, "W", "power")
                for clave, nombre, v, u, cl in (("grid_voltage", "Grid Voltage", esc(m[8], m[11], 0xFFFF, False), "V", "voltage"),
                                                ("grid_frequency", "Grid Frequency", esc(m[14], m[15], 0xFFFF, False), "Hz", "frequency"),
                                                ("temperature", "Temperature", esc(m[31], m[35]), "°C", "temperature")):
                    if v is not None:
                        poner(clave, nombre, v, u, cl)
                if wh is not None:
                    poner("total_production", "Total Production", round(wh / 1000, 3), "kWh", "energy")
                st = {1: "Apagado", 2: "Durmiendo", 3: "Arrancando", 4: "Produciendo", 5: "Limitado",
                      6: "Apagándose", 7: "Avería", 8: "En espera"}.get(m[36])
                if st:
                    poner("state", "State", st)
            dir_ += 2 + largo
        if "pv_power" not in salida:
            raise LookupError("SunSpec sin datos de inversor")
        return salida


# ------------------------------------------------------------------ configuración
def completar(cfg: dict) -> dict:
    """Lo que falte de la conexión se toma del mapa (bloque ialabhome:) o de lo normal del palito."""
    c = dict(cfg)
    if c.get("mapa") == "sunspec":
        c.setdefault("conexion", "tcp")
        c.setdefault("puerto", 502)
        return c
    try:
        ia = mapas_inversor.Mapa(c["mapa"]).ia
    except Exception:
        ia = {}
    for k, defecto in (("conexion", "solarman"), ("unidad", 1), ("pausa", 0), ("baudios", 9600)):
        if c.get(k) in (None, ""):
            c[k] = ia.get(k, defecto)
    if c.get("puerto") in (None, ""):
        c["puerto"] = ia.get("puerto") or (8899 if c["conexion"] == "solarman" else 502)
    return c


def mapa_de(cfg: dict):
    if cfg.get("mapa") == "sunspec":
        return SunSpec()
    return mapas_inversor.Mapa(cfg["mapa"], int(cfg.get("mppt") or 4), int(cfg.get("fases") or 3),
                               int(cfg.get("mod") or 0))


class Inversor(Lector):
    def __init__(self, cfg: dict, poner, log, asignar=None, nombres: dict | None = None) -> None:
        super().__init__(poner, log)
        self.cfg = completar(cfg)
        self.titulo = self.cfg.get("nombre") or self.cfg["mapa"]
        self.prefijo = _slug(self.titulo)
        self.nombre = f"inversor {self.titulo}"
        self.con = modbus.conexion(self.cfg)
        self.mapa = mapa_de(self.cfg)
        self.cada = float(self.cfg.get("cada") or getattr(self.mapa, "cada", 10) or 10)
        self.asignar, self.nombres = asignar, nombres if nombres is not None else {}
        self.ids: dict[str, str] = {}

    def eid(self, clave: str) -> str:
        if clave not in self.ids:
            propuesto = f"sensor.{self.prefijo}_{clave}"
            self.ids[clave] = self.asignar("inversor", f"{self.prefijo}_{clave}", propuesto) if self.asignar else propuesto
        return self.ids[clave]

    def leer(self) -> dict[str, dict]:
        salida = {}
        for clave, d in self.mapa.leer(self.con).items():
            eid = self.eid(clave)
            self.nombres.setdefault(eid, f"{self.titulo} {d['nombre']}")
            attrs = {"friendly_name": f"{self.titulo} {d['nombre']}"}
            if d["unidad"]:
                attrs["unit_of_measurement"] = d["unidad"]
            if d["clase"]:
                attrs["device_class"] = d["clase"]
            salida[eid] = {"state": str(d["valor"]), "attributes": attrs}
        salida.update(self.ajustes())
        return salida

    def para_solar(self) -> dict[str, str]:
        return mapas_inversor.para_solar(dict(self.ids))

    # --- ajustes que el mapa deja cambiar (bloque ialabhome: escribir:), solo por cable
    def _escribibles(self) -> dict:
        if not hasattr(self.con, "escribir"):
            return {}
        return (getattr(self.mapa, "ia", {}) or {}).get("escribir") or {}

    def ajustes(self) -> dict[str, dict]:
        """Las prioridades como desplegables; su valor sale del registro leído."""
        salida = {}
        for clave, d in self._escribibles().items():
            try:
                crudo = self.con.leer(3, int(d["registro"]), 1)[0]
            except Exception:
                continue
            opciones = d["opciones"]
            actual = next((k for k, v in opciones.items() if v == crudo), str(crudo))
            eid = self.eid(clave).replace("sensor.", "select.", 1)
            self.ids[clave] = eid
            nombre = f"{self.titulo} {clave.replace('_', ' ').capitalize()}"
            self.nombres.setdefault(eid, nombre)
            salida[eid] = {"state": actual, "attributes": {"friendly_name": nombre, "options": list(opciones)}}
        return salida

    def tiene(self, eid: str) -> bool:
        return any(self.ids.get(c) == eid for c in self._escribibles())

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        clave = next(c for c in self._escribibles() if self.ids.get(c) == eid)
        d = self._escribibles()[clave]
        if accion != "select_option" or valor not in d["opciones"]:
            raise ValueError(f"opción {valor!r} no existe")
        self.con.escribir(int(d["registro"]), int(d["opciones"][valor]))
        self.poner(eid, {"state": valor, "attributes": {"friendly_name": self.nombres.get(eid, eid), "options": list(d["opciones"])}}, self.nombre)
        return f"cable {self.cfg.get('cable')}: registro {hex(int(d['registro']))} = {d['opciones'][valor]}"


def probar(cfg: dict) -> dict:
    """Una lectura de prueba, sin guardar nada."""
    c = completar(cfg)
    con = modbus.conexion(c)
    try:
        vals = mapa_de(c).leer(con)
    finally:
        con.cerrar()
    return {"puntos": mapas_inversor.puntuar(vals), "valores": _muestra(vals, 40), "n": len(vals)}


def _muestra(vals: dict, n: int = 8) -> list[str]:
    primero = ("pv_power", "load_power", "grid_power", "battery", "battery_power", "output_power", "grid_voltage",
               "grid_frequency", "temperature", "today_production", "model", "modelo", "device")
    orden = [k for k in primero if k in vals] + [k for k in vals if k not in primero]
    return [f"{vals[k]['nombre']}: {vals[k]['valor']} {vals[k]['unidad']}".strip() for k in orden[:n]]


# ------------------------------------------------------------------ buscar en la red
def ips_propias() -> list[str]:
    ips = set()
    try:
        for x in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(x[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))           # no manda nada: solo para saber la IP de salida
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    return sorted(i for i in ips if ipaddress.ip_address(i).is_private and not i.startswith("127."))


def _abierto(ip: str, puerto: int, espera: float) -> bool:
    try:
        with socket.create_connection((ip, puerto), timeout=espera):
            return True
    except OSError:
        return False


def palitos_udp(espera: float = 1.5, destinos: list[str] | None = None, puerto: int = 48899) -> dict[str, int]:
    """Los palitos Solarman contestan «ip,mac,serie» a un aviso por UDP."""
    if destinos is None:
        destinos = ["255.255.255.255"] + [str(ipaddress.ip_network(f"{i}/24", strict=False).broadcast_address)
                                           for i in ips_propias()]
    vistos: dict[str, int] = {}
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        s.settimeout(0.3)
        for d in destinos:
            for m in AVISO_PALITO:
                try:
                    s.sendto(m, (d, puerto))
                except OSError:
                    pass
        fin = time.monotonic() + espera
        while time.monotonic() < fin:
            try:
                datos, _ = s.recvfrom(512)
            except (socket.timeout, OSError):
                continue
            partes = datos.decode(errors="ignore").strip().split(",")
            if len(partes) == 3 and partes[2].strip().isdigit():
                vistos[partes[0].strip()] = int(partes[2].strip())
    finally:
        s.close()
    return vistos


class _Memo:
    """Durante el reconocimiento muchos mapas piden lo mismo: se pregunta una sola vez."""

    def __init__(self, con) -> None:
        self.con, self.visto = con, {}

    def leer(self, cod, inicio, n):
        k = (cod, inicio, n)
        if k not in self.visto:
            try:
                self.visto[k] = self.con.leer(cod, inicio, n)
            except Exception as e:
                self.visto[k] = e
        v = self.visto[k]
        if isinstance(v, Exception):
            raise v
        return v


def _seña(con, ia: dict) -> float:
    """Si el mapa dice cómo reconocer el aparato (un texto o un rango en un registro), se comprueba."""
    idf = ia.get("identificar") or {}
    if not idf:
        return 0
    try:
        regs = con.leer(int(idf.get("codigo", 3)), int(idf["registro"]), int(idf.get("cantidad", 1)))
    except Exception:
        return -5
    if idf.get("texto"):
        texto = "".join(chr(r >> 8) + chr(r & 0xFF) for r in regs)
        return 20 if idf["texto"].lower() in texto.lower() else -5
    a, b = (idf.get("entre") or [None, None])[:2]
    return 2 if a is not None and a <= regs[0] <= b else -2


def _probar_mapas(con, ids: list[str], limite: float) -> list[dict]:
    salida, fin, mudo = [], time.monotonic() + limite, 0
    for i in ids:
        if time.monotonic() > fin or mudo >= 2:
            break           # o se acabó el tiempo, o el aparato no contesta a nada: no se sigue probando
        try:
            mapa = SunSpec() if i == "sunspec" else mapas_inversor.Mapa(i)
            vals = mapa.leer(con)
            mudo = 0
        except OSError:
            mudo += 1
            continue
        except Exception:
            mudo = 0
            continue
        puntos = mapas_inversor.puntuar(vals) + (20 if i == "sunspec" else _seña(con, getattr(mapa, "ia", {})))
        salida.append({"mapa": i, "puntos": puntos, "muestra": _muestra(vals), "n": len(vals)})
    return sorted(salida, key=lambda x: -x["puntos"])


BAUDIOS = (9600, 2400, 19200, 4800, 38400, 115200)


def explorar(con, hasta: int = 0x300) -> list[str]:
    """Aparato que contesta Modbus pero ningún mapa encaja: se leen sus registros y se señala lo que tiene pinta
    de algo (una tensión de red, una frecuencia, un porcentaje). Es una pista para la persona, no un mapa."""
    pistas = []
    for inicio in range(0, hasta, 50):
        try:
            regs = con.leer(3, inicio, 50)
        except Exception:
            continue
        for i, r in enumerate(regs):
            a = inicio + i
            if 2000 <= r <= 2550:
                pistas.append(f"registro {a} ({hex(a)}) = {r}: ¿tensión {r / 10:g} V?")
            elif 4950 <= r <= 5050 or 5950 <= r <= 6050:        # 50 o 60 Hz, que la red no se aparta más
                pistas.append(f"registro {a} ({hex(a)}) = {r}: ¿frecuencia {r / 100:g} Hz?")
            elif 4400 <= r <= 5900 and a > 0x70:
                pistas.append(f"registro {a} ({hex(a)}) = {r}: ¿batería {r / 100:g} V?")
        if len(pistas) > 12:
            break
    return pistas[:12]


def reconocer_cable(ruta: str, limite: float = 90.0) -> list[dict]:
    """Un cable RS485 sin saber qué hay detrás: se prueba cada velocidad y, en la que contesta, todos los mapas
    (primero los de cable, luego los del palito, que son el mismo Modbus). Solo lee."""
    mapas = mapas_inversor.listar()
    orden = ([m["id"] for m in mapas if m["conexion"] == "rtu"] + [m["id"] for m in mapas if m["conexion"] == "solarman"]
             + [m["id"] for m in mapas if m["conexion"] == "tcp"])
    for baud in BAUDIOS:
        con = modbus.ModbusRTU(ruta, baud, 1, espera=0.8)
        con.reintentar = False
        try:
            vivo = False
            for reg in (0, 0x80, 0x100):
                try:
                    con.leer(3, reg, 1)
                    vivo = True
                    break
                except modbus.ErrorModbus:
                    vivo = True             # contesta «ese registro no existe»: está vivo y a esta velocidad
                    break
                except Exception:
                    continue
            if not vivo:
                continue
            props = [{**r, "conexion": "rtu", "cable": ruta, "baudios": baud, "unidad": 1}
                     for r in _probar_mapas(_Memo(con), orden, limite)]
            buenas = [p for p in props if p["puntos"] >= MINIMO]
            if buenas:
                return buenas
            return [{"mapa": "", "puntos": 0, "n": 0, "conexion": "rtu", "cable": ruta, "baudios": baud,
                     "muestra": [], "pistas": explorar(con)}]
        finally:
            con.cerrar()
    return []


def reconocer(ip: str, puerto: int, serie: int | None = None, limite: float = 90.0) -> list[dict]:
    """Prueba los mapas que encajan con lo encontrado y devuelve propuestas, la mejor primero."""
    mapas = mapas_inversor.listar()
    propuestas: list[dict] = []
    if puerto == 8899 or serie:
        con = modbus.SolarmanV5(ip, serie or 0, puerto)
        memo = _Memo(con)
        try:
            ids = [m["id"] for m in mapas if m["conexion"] == "solarman"]
            try:
                tipo = memo.leer(3, 0, 1)[0]
                deye = next((f for claves, f in DEYE_TIPO.items() if tipo in claves), None)
                if deye:
                    ids = [deye] + [i for i in ids if i != deye]
            except Exception:
                pass
            for r in _probar_mapas(memo, ids, limite):
                propuestas.append({**r, "conexion": "solarman", "ip": ip, "puerto": puerto, "serie": con.serie, "unidad": 1})
        finally:
            con.cerrar()
        return propuestas
    # Modbus TCP: primero los que se reconocen seguro (SunSpec, Huawei, Victron), luego los demás mapas
    for m in [{"id": "sunspec", "unidad": u} for u in (1, 126, 2)] + [m for m in mapas if m["conexion"] == "tcp"]:
        con = modbus.ModbusTCP(ip, puerto, int(m.get("unidad", 1)), espera=2.0, pausa=1.5 if "huawei" in m["id"] else 0)
        con.reintentar = False
        try:
            for r in _probar_mapas(_Memo(con), [m["id"]], limite):
                propuestas.append({**r, "conexion": "tcp", "ip": ip, "puerto": puerto, "unidad": int(m.get("unidad", 1))})
        finally:
            con.cerrar()
        if propuestas and propuestas[-1]["mapa"] == "sunspec":
            break
    if not propuestas:      # una pasarela RS485→TCP con un inversor de los del palito detrás
        con = modbus.ModbusTCP(ip, puerto, 1, espera=2.0)
        con.reintentar = False
        try:
            for r in _probar_mapas(_Memo(con), [m["id"] for m in mapas if m["conexion"] == "solarman"], limite):
                propuestas.append({**r, "conexion": "tcp", "ip": ip, "puerto": puerto, "unidad": 1})
        finally:
            con.cerrar()
    return sorted(propuestas, key=lambda x: -x["puntos"])


def buscar(ips: list[str] | None = None, puertos: tuple[int, ...] = (502, 8899), espera: float = 0.4,
           udp: bool = True, limite: float = 90.0) -> list[dict]:
    """La búsqueda entera: quién tiene puertos de inversor abiertos y qué parece cada uno."""
    palitos = palitos_udp() if udp else {}
    if ips is None:
        ips = sorted({str(h) for i in ips_propias() for h in ipaddress.ip_network(f"{i}/24", strict=False).hosts()})
    candidatos = [(ip, 8899) for ip in palitos]
    with cf.ThreadPoolExecutor(64) as ex:
        pruebas = {ex.submit(_abierto, ip, p, espera): (ip, p) for ip in ips for p in puertos if (ip, p) not in candidatos}
        candidatos += [pruebas[f] for f in cf.as_completed(pruebas) if f.result()]
    encontrados = []
    for ip, p in sorted(set(candidatos)):
        props = reconocer(ip, p, palitos.get(ip), limite)
        buenas = [x for x in props if x["puntos"] >= MINIMO]
        flojas = [x for x in props if x["puntos"] < MINIMO]
        encontrados.append({"ip": ip, "puerto": p, "serie": palitos.get(ip),
                            "propuestas": buenas[:3],
                            "nota": "" if buenas else
                            ("Contesta, pero lo que lee ningún mapa lo hace creíble (casi todo ceros). "
                             "Si es un inversor apagado (de noche), prueba de día." if flojas else
                             "Tiene el puerto abierto pero no contesta como un inversor.")})
    return encontrados
