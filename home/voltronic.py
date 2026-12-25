"""IALABSOLAR · inversores Voltronic y sus clones (Axpert, EASun, MPP Solar, PowMr, MUST, Effekta…).

Hablan el protocolo PI30 (público): una orden en texto + CRC-16/XMODEM + «\\r», y contestan
«(datos CRC\\r». Por el USB del inversor salen como /dev/hidraw* (trozos de 8 bytes); por el RS232
con un adaptador, como /dev/ttyUSB* a 2400 baudios.

Lee: placas, batería, salida (la casa), red y temperatura (QPIGS, QMOD, QPIRI).
Manda solo dos ajustes, los que se cambian a diario y el inversor confirma con «(ACK»:
prioridad de salida (POP) y prioridad de carga (PCP). Nada más se escribe.
"""
from __future__ import annotations

import glob
import os
import re
import select
import threading
import time

from .directos import Lector

MODOS = {"P": "Encendiendo", "S": "En espera", "L": "Red", "B": "Batería", "F": "Avería", "H": "Ahorro", "D": "Apagado"}
SALIDA = {"Red primero": "POP00", "Solar primero": "POP01", "Solar, batería y red (SBU)": "POP02"}
CARGA = {"Red primero": "PCP00", "Solar primero": "PCP01", "Solar y red a la vez": "PCP02", "Solo solar": "PCP03"}
# QPIGS, en orden: (clave, nombre, unidad, clase)
QPIGS = [
    ("grid_voltage", "Tensión de red", "V", "voltage"), ("grid_frequency", "Frecuencia de red", "Hz", "frequency"),
    ("output_voltage", "Tensión de salida", "V", "voltage"), ("output_frequency", "Frecuencia de salida", "Hz", "frequency"),
    ("output_apparent_power", "Potencia aparente de salida", "VA", "apparent_power"),
    ("load_power", "Consumo de la casa", "W", "power"), ("load_percent", "Carga del inversor", "%", None),
    ("bus_voltage", "Tensión del bus", "V", "voltage"), ("battery_voltage", "Tensión de batería", "V", "voltage"),
    ("battery_charge_current", "Corriente de carga", "A", "current"), ("battery", "Batería", "%", "battery"),
    ("temperature", "Temperatura", "°C", "temperature"), ("pv_current", "Corriente de placas", "A", "current"),
    ("pv_voltage", "Tensión de placas", "V", "voltage"), ("scc_voltage", "Tensión del regulador", "V", "voltage"),
    ("battery_discharge_current", "Corriente de descarga", "A", "current"),
]


def crc(datos: bytes) -> bytes:
    """CRC-16/XMODEM con la manía de Voltronic: un byte que saldría «(», «\\r» o «\\n» se sube en uno."""
    c = 0
    for b in datos:
        c ^= b << 8
        for _ in range(8):
            c = ((c << 1) ^ 0x1021) if c & 0x8000 else (c << 1)
            c &= 0xFFFF
    alto, bajo = c >> 8, c & 0xFF
    alto += alto in (0x28, 0x0D, 0x0A)
    bajo += bajo in (0x28, 0x0D, 0x0A)
    return bytes((alto, bajo))


def trama(orden: str) -> bytes:
    d = orden.encode("ascii")
    return d + crc(d) + b"\r"


def respuesta(crudo: bytes) -> str:
    """De «(datos CRC\\r» a «datos». Si el CRC no cuadra, error (mejor no leer que leer mal)."""
    crudo = crudo.split(b"\r")[0]
    if not crudo.startswith(b"(") or len(crudo) < 3:
        raise ValueError(f"respuesta rara: {crudo[:20]!r}")
    cuerpo, suma = crudo[:-2], crudo[-2:]
    if crc(cuerpo) != suma and not crudo.startswith(b"(NAK"):
        raise ValueError("CRC mal: el cable mete ruido")
    return cuerpo[1:].decode("ascii", "replace")


class Cable:
    """El cable del inversor: USB (hidraw) o RS232 por adaptador (ttyUSB/ttyACM)."""

    def __init__(self, ruta: str, baudios: int = 2400, espera: float = 3.0) -> None:
        self.ruta, self.baudios, self.espera = ruta, baudios, espera
        self._fd = None
        self._serie = None
        self._cerrojo = threading.Lock()

    def _abrir(self) -> None:
        if "hidraw" in self.ruta:
            if self._fd is None:
                self._fd = os.open(self.ruta, os.O_RDWR | os.O_NONBLOCK)
        elif self._serie is None:
            import serial  # pyserial

            self._serie = serial.Serial(self.ruta, self.baudios, timeout=0.2)

    def cerrar(self) -> None:
        with self._cerrojo:
            if self._fd is not None:
                os.close(self._fd)
                self._fd = None
            if self._serie is not None:
                self._serie.close()
                self._serie = None

    def preguntar(self, orden: str) -> str:
        with self._cerrojo:
            try:
                self._abrir()
                return respuesta(self._hablar(trama(orden)))
            except Exception:
                # cable que se ha soltado y vuelto: la próxima vez se abre de nuevo
                self._cerrar_sin_cerrojo()
                raise

    def _cerrar_sin_cerrojo(self) -> None:
        try:
            if self._fd is not None:
                os.close(self._fd)
            if self._serie is not None:
                self._serie.close()
        except OSError:
            pass
        self._fd = self._serie = None

    def _hablar(self, t: bytes) -> bytes:
        fin = time.time() + self.espera
        leido = b""
        if self._fd is not None:
            for i in range(0, len(t), 8):                     # el HID del inversor quiere informes de 8 bytes
                os.write(self._fd, t[i:i + 8].ljust(8, b"\0"))
            while b"\r" not in leido and time.time() < fin:
                r, _, _ = select.select([self._fd], [], [], 0.2)
                if r:
                    leido += os.read(self._fd, 64).replace(b"\0", b"")
        else:
            self._serie.reset_input_buffer()
            self._serie.write(t)
            while b"\r" not in leido and time.time() < fin:
                leido += self._serie.read(64)
        if b"\r" not in leido:
            raise TimeoutError("el inversor no contesta por el cable")
        return leido


def _en_uso() -> set[str]:
    """Los cables que ya tiene abiertos algún programa (el pincho Zigbee, un inversor ya puesto…): esos no se tocan."""
    usados = set()
    for fd in glob.glob("/proc/[0-9]*/fd/*"):
        try:
            usados.add(os.path.realpath(os.readlink(fd)))
        except OSError:
            pass
    return usados


def cables() -> list[str]:
    """Lo que puede ser el cable de un inversor en este PC, sin los que ya usa otro (nunca se le habla al pincho Zigbee)."""
    todos = sorted(glob.glob("/dev/hidraw*")) + sorted(glob.glob("/dev/ttyUSB*")) + sorted(glob.glob("/dev/ttyACM*"))
    usados = _en_uso()
    return [c for c in todos if os.path.realpath(c) not in usados]


def reconocer(ruta: str) -> dict | None:
    """¿Hay un Voltronic al otro lado? Se le pregunta su protocolo (QPI) y, si lo dice, su serie y modelo."""
    c = Cable(ruta, espera=1.5)
    try:
        pi = c.preguntar("QPI")
        if not pi.startswith("PI"):
            return None
        info = {"ruta": ruta, "protocolo": pi, "mapa": "voltronic"}
        for orden, clave in (("QID", "serie"), ("QMN", "modelo")):
            try:
                info[clave] = c.preguntar(orden)
            except Exception:
                pass
        return info
    except Exception:
        return None
    finally:
        c.cerrar()


def buscar() -> list[dict]:
    return [x for x in (reconocer(r) for r in cables()) if x]


def _num(t: str):
    try:
        return float(t)
    except ValueError:
        return None


def leer_qpigs(texto: str) -> dict[str, float]:
    partes = texto.split()
    vals = {}
    for (clave, *_), t in zip(QPIGS, partes):
        v = _num(t)
        if v is not None:
            vals[clave] = v
    if len(partes) > 19 and _num(partes[19]) is not None:
        vals["pv_power"] = _num(partes[19])                        # los que lo dicen (PI30 MAX y nuevos)
    elif "pv_voltage" in vals and "pv_current" in vals:
        vals["pv_power"] = round(vals["pv_voltage"] * vals["pv_current"])
    if "battery_voltage" in vals:
        neto = vals.get("battery_charge_current", 0) - vals.get("battery_discharge_current", 0)
        vals["battery_power"] = round(neto * vals["battery_voltage"])   # + carga, − descarga
    return vals


def leer_qpiri(texto: str) -> dict[str, str]:
    p = texto.split()
    salida = {}
    if len(p) > 17:
        salida["prioridad_salida"] = {v[-2:]: k for k, v in SALIDA.items()}.get(f"{int(_num(p[16]) or 0):02d}", "")
        salida["prioridad_carga"] = {v[-2:]: k for k, v in CARGA.items()}.get(f"{int(_num(p[17]) or 0):02d}", "")
    return salida


def _slug(t: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", t.lower()).strip("_") or "inversor"


class Voltronic(Lector):
    """Un Voltronic por cable: lector (cada 10 s) y proveedor de órdenes (las dos prioridades)."""
    cada = 10.0

    def __init__(self, cfg: dict, poner, log, asignar=None, nombres: dict | None = None, cable: Cable | None = None) -> None:
        super().__init__(poner, log)
        self.cfg = dict(cfg)
        self.titulo = self.cfg.get("nombre") or "Inversor"
        self.prefijo = _slug(self.titulo)
        self.nombre = f"inversor {self.titulo}"
        self.cable = cable or Cable(self.cfg.get("cable") or "/dev/hidraw0", int(self.cfg.get("baudios") or 2400))
        self.asignar, self.nombres = asignar, nombres if nombres is not None else {}
        self.ids: dict[str, str] = {}
        self._qpiri_hace = 0.0
        self._ajustes: dict[str, str] = {}

    def eid(self, clave: str, dominio: str = "sensor") -> str:
        if clave not in self.ids:
            propuesto = f"{dominio}.{self.prefijo}_{clave}"
            self.ids[clave] = self.asignar("inversor", f"{self.prefijo}_{clave}", propuesto) if self.asignar else propuesto
        return self.ids[clave]

    def _estado(self, clave, nombre, valor, unidad=None, clase=None, dominio="sensor", opciones=None):
        eid = self.eid(clave, dominio)
        self.nombres.setdefault(eid, f"{self.titulo} {nombre}")
        attrs = {"friendly_name": f"{self.titulo} {nombre}"}
        if unidad:
            attrs["unit_of_measurement"] = unidad
        if clase:
            attrs["device_class"] = clase
        if opciones:
            attrs["options"] = list(opciones)
        return eid, {"state": str(valor), "attributes": attrs}

    def leer(self) -> dict[str, dict]:
        salida = {}
        vals = leer_qpigs(self.cable.preguntar("QPIGS"))
        nombres = {k: (n, u, c) for k, n, u, c in QPIGS}
        nombres["pv_power"] = ("Producción de placas", "W", "power")
        nombres["battery_power"] = ("Potencia de batería", "W", "power")
        for clave, v in vals.items():
            n, u, c = nombres[clave]
            eid, est = self._estado(clave, n, int(v) if float(v).is_integer() else v, u, c)
            salida[eid] = est
        try:
            modo = self.cable.preguntar("QMOD")
            eid, est = self._estado("modo", "Modo", MODOS.get(modo[:1], modo))
            salida[eid] = est
        except Exception:
            pass
        if time.time() - self._qpiri_hace > 60:                    # los ajustes cambian poco: cada minuto
            try:
                self._ajustes = leer_qpiri(self.cable.preguntar("QPIRI"))
                self._qpiri_hace = time.time()
            except Exception:
                pass
        for clave, nombre, tabla in (("prioridad_salida", "Prioridad de salida", SALIDA), ("prioridad_carga", "Prioridad de carga", CARGA)):
            if self._ajustes.get(clave):
                eid, est = self._estado(clave, nombre, self._ajustes[clave], dominio="select", opciones=tabla)
                salida[eid] = est
        return salida

    def para_solar(self) -> dict[str, str]:
        from . import mapas_inversor

        return mapas_inversor.para_solar(dict(self.ids))

    # --- órdenes (la casa se las pasa a los proveedores)
    def tiene(self, eid: str) -> bool:
        return eid in (self.ids.get("prioridad_salida"), self.ids.get("prioridad_carga"))

    def mandar(self, eid: str, accion: str, valor=None) -> str:
        if accion != "select_option":
            raise ValueError(f"{accion} no se puede mandar al inversor")
        clave = "prioridad_salida" if eid == self.ids.get("prioridad_salida") else "prioridad_carga"
        tabla = SALIDA if clave == "prioridad_salida" else CARGA
        if valor not in tabla:
            raise ValueError(f"opción {valor!r} no existe")
        r = self.cable.preguntar(tabla[valor])
        if not r.startswith("ACK"):
            raise RuntimeError(f"el inversor no lo acepta ({r})")
        self._ajustes[clave] = valor
        self.poner(eid, self._estado(clave, "", valor, dominio="select", opciones=tabla)[1] | {
            "attributes": {"friendly_name": self.nombres.get(eid, eid), "options": list(tabla)}}, self.nombre)
        return f"cable {self.cable.ruta}: {tabla[valor]}"
