"""Modbus para leer inversores y baterías. SOLO LEE (funciones 3 y 4): nunca escribe en el aparato.

Escrito por IALABHOME a partir de documentación pública:
- Modbus TCP y RTU: la especificación de modbus.org.
- Solarman V5 (el palito WiFi/LAN de Deye, Sofar, Solis, Afore…): el formato de trama público,
  tal como lo documenta pysolarmanv5 (licencia MIT, © Jonathan McCrohan).

Tres formas de llegar al inversor:
- ModbusTCP: por la red, puerto 502 (Huawei con SDongle, Victron GX, SMA, Fronius, pasarelas RS485-TCP).
- SolarmanV5: por el palito Solarman, puerto 8899; necesita el número de serie del palito
  (si se pone 0, se aprende de la primera respuesta).
- ModbusRTU: por cable RS485 con un adaptador USB (necesita pyserial).
"""
from __future__ import annotations

import random
import socket
import struct
import threading
import time

MAX_REGISTROS = 125          # lo máximo que deja pedir Modbus de una vez


class ErrorModbus(Exception):
    pass


def crc16(datos: bytes) -> int:
    crc = 0xFFFF
    for b in datos:
        crc ^= b
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return crc


def _pdu_lectura(funcion: int, inicio: int, cantidad: int) -> bytes:
    if funcion not in (3, 4):
        raise ValueError("solo se leen registros (funciones 3 y 4)")
    return struct.pack(">BHH", funcion, inicio, cantidad)


def rtu_peticion(unidad: int, funcion: int, inicio: int, cantidad: int) -> bytes:
    trama = struct.pack(">B", unidad) + _pdu_lectura(funcion, inicio, cantidad)
    return trama + struct.pack("<H", crc16(trama))


def rtu_escribir(unidad: int, registro: int, valor: int) -> bytes:
    """FC06, un solo registro. Solo lo usan los ajustes que un mapa declara en «escribir:» (p. ej. las prioridades)."""
    trama = struct.pack(">BBHH", unidad, 6, registro, valor & 0xFFFF)
    return trama + struct.pack("<H", crc16(trama))


def _valores(pdu: bytes, funcion: int, cantidad: int) -> list[int]:
    if not pdu:
        raise ErrorModbus("respuesta vacía")
    if pdu[0] == funcion | 0x80:
        codigo = pdu[1] if len(pdu) > 1 else 0
        raise ErrorModbus({1: "función no admitida", 2: "registro que no existe", 3: "valor no admitido",
                           4: "fallo del aparato", 6: "aparato ocupado"}.get(codigo, f"error {codigo}"))
    if pdu[0] != funcion or len(pdu) < 2 or pdu[1] != 2 * cantidad or len(pdu) < 2 + 2 * cantidad:
        raise ErrorModbus("respuesta que no cuadra con lo pedido")
    return list(struct.unpack(f">{cantidad}H", pdu[2:2 + 2 * cantidad]))


def rtu_respuesta(trama: bytes, unidad: int, funcion: int, cantidad: int) -> list[int]:
    if len(trama) < 5:
        raise ErrorModbus("respuesta corta")
    if crc16(trama[:-2]) != struct.unpack("<H", trama[-2:])[0]:
        raise ErrorModbus("respuesta con el CRC mal")
    if trama[0] != unidad:
        raise ErrorModbus("contesta otro aparato")
    return _valores(trama[1:-2], funcion, cantidad)


class Conexion:
    """Base: una petición a la vez, reconecta una vez si falla, trocea lo que pase de 125 registros."""

    def __init__(self, unidad: int = 1, espera: float = 5.0) -> None:
        self.unidad, self.espera = int(unidad), float(espera)
        self.reintentar = True      # en la búsqueda se pone a False: si no contesta, no se insiste
        self._cerrojo = threading.Lock()

    def leer(self, funcion: int, inicio: int, cantidad: int) -> list[int]:
        salida: list[int] = []
        with self._cerrojo:
            while cantidad > 0:
                n = min(cantidad, MAX_REGISTROS)
                try:
                    salida += self._pedir(funcion, inicio, n)
                except (OSError, ErrorModbus) as e:
                    if (isinstance(e, ErrorModbus) and "registro" in str(e)) or not self.reintentar:
                        raise
                    self.cerrar()
                    salida += self._pedir(funcion, inicio, n)
                inicio, cantidad = inicio + n, cantidad - n
        return salida

    def _pedir(self, funcion: int, inicio: int, cantidad: int) -> list[int]:
        raise NotImplementedError

    def cerrar(self) -> None:
        pass


class _PorRed(Conexion):
    def __init__(self, host: str, puerto: int, unidad: int = 1, espera: float = 5.0, pausa: float = 0.0) -> None:
        super().__init__(unidad, espera)
        self.host, self.puerto, self.pausa = host, int(puerto), float(pausa)
        self._s: socket.socket | None = None

    def _sock(self) -> socket.socket:
        if self._s is None:
            self._s = socket.create_connection((self.host, self.puerto), timeout=self.espera)
            self._s.settimeout(self.espera)
            if self.pausa:            # Huawei: hay que esperar un poco tras conectar
                time.sleep(self.pausa)
        return self._s

    def _recibir(self, n: int) -> bytes:
        datos = b""
        while len(datos) < n:
            trozo = self._sock().recv(n - len(datos))
            if not trozo:
                raise ConnectionError("el aparato cerró la conexión")
            datos += trozo
        return datos

    def cerrar(self) -> None:
        if self._s is not None:
            try:
                self._s.close()
            except OSError:
                pass
            self._s = None


class ModbusTCP(_PorRed):
    def __init__(self, host: str, puerto: int = 502, unidad: int = 1, espera: float = 5.0, pausa: float = 0.0) -> None:
        super().__init__(host, puerto, unidad, espera, pausa)
        self._tid = random.randrange(1, 0xFFFF)

    def _pedir(self, funcion: int, inicio: int, cantidad: int) -> list[int]:
        self._tid = (self._tid + 1) & 0xFFFF
        pdu = _pdu_lectura(funcion, inicio, cantidad)
        self._sock().sendall(struct.pack(">HHHB", self._tid, 0, len(pdu) + 1, self.unidad) + pdu)
        while True:
            tid, proto, largo, _unidad = struct.unpack(">HHHB", self._recibir(7))
            resto = self._recibir(largo - 1)
            if proto == 0 and tid == self._tid:
                return _valores(resto, funcion, cantidad)
            # respuesta vieja de una petición anterior: se tira y se sigue esperando


class SolarmanV5(_PorRed):
    """Trama V5: A5 | largo | 10 45 | secuencia | serie del palito | 02 0000 0…0 | Modbus RTU | suma | 15"""

    def __init__(self, host: str, serie: int = 0, puerto: int = 8899, unidad: int = 1, espera: float = 8.0) -> None:
        super().__init__(host, puerto, unidad, espera)
        self.serie = int(serie or 0)
        self._sec = random.randrange(1, 0xFF)

    @staticmethod
    def suma(trama: bytes) -> int:
        return sum(trama) & 0xFF

    def trama(self, rtu: bytes, sec: int) -> bytes:
        cab = b"\xA5" + struct.pack("<H", 15 + len(rtu)) + b"\x10\x45" + struct.pack("<H", sec) + \
            struct.pack("<I", self.serie & 0xFFFFFFFF)
        t = cab + b"\x02" + b"\x00" * 14 + rtu
        return t + bytes([self.suma(t[1:]), 0x15])

    def _trama_recibida(self) -> bytes:
        cab = self._recibir(3)
        while cab[0] != 0xA5:                       # basura delante: se busca el principio
            cab = cab[1:] + self._recibir(1)
        largo = struct.unpack("<H", cab[1:3])[0]
        return cab + self._recibir(8 + largo + 2)

    def _pedir(self, funcion: int, inicio: int, cantidad: int) -> list[int]:
        rtu = rtu_peticion(self.unidad, funcion, inicio, cantidad)
        for _intento in range(2):
            self._sec = (self._sec + 1) & 0xFF
            self._sock().sendall(self.trama(rtu, self._sec))
            limite = time.monotonic() + self.espera
            while time.monotonic() < limite:
                t = self._trama_recibida()
                if len(t) < 27 or t[-1] != 0x15 or t[4] != 0x15:
                    continue                        # latido u otra cosa del palito: no es la respuesta
                if t[-2] != self.suma(t[1:-2]):
                    raise ErrorModbus("trama del palito con la suma mal")
                if self.serie == 0:                 # se aprende el número de serie y se repite
                    self.serie = struct.unpack("<I", t[7:11])[0]
                    break
                if t[5] != self._sec:
                    continue
                carga = t[25:-2]
                if len(carga) < 5:
                    raise ErrorModbus("el palito no recibe respuesta del inversor (¿unidad Modbus o cable?)")
                # algunos palitos añaden dos ceros al final ("doble CRC")
                if carga.endswith(b"\x00\x00") and crc16(carga[:-4]) == struct.unpack("<H", carga[-4:-2])[0]:
                    carga = carga[:-2]
                return rtu_respuesta(carga, self.unidad, funcion, cantidad)
            else:
                raise TimeoutError("el palito no contesta")
        raise ErrorModbus("el palito no da su número de serie")


class ModbusRTU(Conexion):
    """Por cable RS485 con un adaptador USB."""

    def __init__(self, puerto: str, baudios: int = 9600, unidad: int = 1, espera: float = 2.0) -> None:
        super().__init__(unidad, espera)
        self.puerto, self.baudios = puerto, int(baudios)
        self._p = None

    def _serie(self):
        if self._p is None:
            try:
                import serial  # pyserial
            except ImportError as e:
                raise ErrorModbus("falta pyserial para leer por cable") from e
            self._p = serial.Serial(self.puerto, self.baudios, timeout=self.espera)
        return self._p

    def _pedir(self, funcion: int, inicio: int, cantidad: int) -> list[int]:
        p = self._serie()
        p.reset_input_buffer()
        p.write(rtu_peticion(self.unidad, funcion, inicio, cantidad))
        cab = p.read(3)
        if len(cab) < 3:
            raise TimeoutError("el inversor no contesta por el cable")
        resto = p.read(2 if cab[1] & 0x80 else cab[2] + 2)
        return rtu_respuesta(cab + resto, self.unidad, funcion, cantidad)

    def escribir(self, registro: int, valor: int) -> None:
        """Un registro (FC06). El aparato contesta con la misma trama si lo acepta."""
        with self._cerrojo:
            p = self._serie()
            p.reset_input_buffer()
            t = rtu_escribir(self.unidad, registro, valor)
            p.write(t)
            r = p.read(8)
            if len(r) >= 5 and r[1] == 0x86:
                raise ErrorModbus(f"el aparato no lo acepta (error {r[2]})")
            if r != t:
                raise ErrorModbus("el aparato no confirma el cambio")

    def cerrar(self) -> None:
        if self._p is not None:
            try:
                self._p.close()
            except OSError:
                pass
            self._p = None


def conexion(cfg: dict) -> Conexion:
    """cfg: {conexion: tcp|solarman|rtu, ip, puerto, serie, unidad, cable, baudios, pausa}"""
    tipo = (cfg.get("conexion") or "tcp").lower()
    unidad = int(cfg.get("unidad") if cfg.get("unidad") not in (None, "") else 1)
    if tipo == "solarman":
        return SolarmanV5(cfg["ip"], int(cfg.get("serie") or 0), int(cfg.get("puerto") or 8899), unidad)
    if tipo == "rtu":
        return ModbusRTU(cfg.get("cable") or "/dev/ttyUSB0", int(cfg.get("baudios") or 9600), unidad)
    return ModbusTCP(cfg["ip"], int(cfg.get("puerto") or 502), unidad, pausa=float(cfg.get("pausa") or 0))
