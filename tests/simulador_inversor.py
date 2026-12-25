"""Inversores de mentira para las pruebas: un servidor Modbus TCP, un palito Solarman V5 y su aviso UDP."""
from __future__ import annotations

import socket
import struct
import threading

from home.modbus import crc16


def _responder_pdu(regs: dict, funcion: int, inicio: int, n: int) -> bytes:
    vals = [regs.get((funcion, inicio + i)) for i in range(n)]
    if funcion not in (3, 4):
        return bytes([funcion | 0x80, 1])
    if any(v is None for v in vals):
        return bytes([funcion | 0x80, 2])                 # registro que no existe
    return bytes([funcion, 2 * n]) + struct.pack(f">{n}H", *vals)


class _Servidor:
    def __init__(self) -> None:
        self.s = socket.socket()
        self.s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.s.bind(("127.0.0.1", 0))
        self.s.listen(8)
        self.puerto = self.s.getsockname()[1]
        self.peticiones = 0
        threading.Thread(target=self._aceptar, daemon=True).start()

    def _aceptar(self) -> None:
        while True:
            try:
                c, _ = self.s.accept()
            except OSError:
                return
            threading.Thread(target=self._atender, args=(c,), daemon=True).start()

    @staticmethod
    def _recibir(c, n):
        d = b""
        while len(d) < n:
            t = c.recv(n - len(d))
            if not t:
                raise ConnectionError
            d += t
        return d

    def cerrar(self) -> None:
        self.s.close()


class ModbusTCPFalso(_Servidor):
    """registros: unidad → {(función, registro): valor}"""

    def __init__(self, registros: dict[int, dict]) -> None:
        self.registros = registros
        super().__init__()

    def _atender(self, c) -> None:
        try:
            while True:
                tid, _p, largo, unidad = struct.unpack(">HHHB", self._recibir(c, 7))
                pdu = self._recibir(c, largo - 1)
                self.peticiones += 1
                if unidad not in self.registros:
                    continue                                   # nadie contesta en esa unidad
                f, inicio, n = struct.unpack(">BHH", pdu[:5])
                r = _responder_pdu(self.registros[unidad], f, inicio, n)
                c.sendall(struct.pack(">HHHB", tid, 0, len(r) + 1, unidad) + r)
        except (ConnectionError, OSError):
            c.close()


class PalitoFalso(_Servidor):
    """Palito Solarman V5 con un inversor detrás (unidad 1). Manda un latido antes de cada respuesta y,
    si doble_crc, añade los dos ceros de más que meten algunos palitos."""

    def __init__(self, serie: int, registros: dict, doble_crc: bool = False) -> None:
        self.serie, self.registros, self.doble_crc = serie, registros, doble_crc
        super().__init__()

    def _trama(self, control: int, sec: int, carga: bytes) -> bytes:
        cab = b"\xA5" + struct.pack("<H", len(carga)) + bytes([0x10, control]) + struct.pack("<H", sec) + struct.pack("<I", self.serie)
        t = cab + carga
        return t + bytes([sum(t[1:]) & 0xFF, 0x15])

    def _atender(self, c) -> None:
        try:
            while True:
                cab = self._recibir(c, 11)
                largo = struct.unpack("<H", cab[1:3])[0]
                resto = self._recibir(c, largo + 2)
                t = cab + resto
                assert t[0] == 0xA5 and t[-1] == 0x15 and t[-2] == sum(t[1:-2]) & 0xFF
                self.peticiones += 1
                sec = struct.unpack("<H", t[5:7])[0]
                serie = struct.unpack("<I", t[7:11])[0]
                rtu = t[26:-2]
                assert crc16(rtu[:-2]) == struct.unpack("<H", rtu[-2:])[0]
                unidad, f, inicio, n = struct.unpack(">BBHH", rtu[:6])
                c.sendall(self._trama(0x47, 1, b"\x00" * 10))           # latido: hay que saltarlo
                if serie != self.serie:
                    resp = b""                                         # serie mal: el inversor no recibe nada
                else:
                    pdu = _responder_pdu(self.registros, f, inicio, n)
                    resp = bytes([unidad]) + pdu
                    resp += struct.pack("<H", crc16(resp))
                    if self.doble_crc:
                        resp += b"\x00\x00"
                carga = b"\x02\x01" + b"\x00" * 12 + resp
                c.sendall(self._trama(0x15, sec & 0xFF, carga))
        except (ConnectionError, OSError, AssertionError):
            c.close()


class AvisoUDPFalso:
    """Contesta al aviso de búsqueda de los palitos como lo hacen ellos: «ip,mac,serie»."""

    def __init__(self, ip: str, serie: int) -> None:
        self.s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.s.bind(("127.0.0.1", 0))
        self.puerto = self.s.getsockname()[1]
        self.ip, self.serie = ip, serie
        threading.Thread(target=self._bucle, daemon=True).start()

    def _bucle(self) -> None:
        while True:
            try:
                d, quien = self.s.recvfrom(256)
            except OSError:
                return
            if d.startswith(b"WIFIKIT") or d.startswith(b"HF-A11"):
                self.s.sendto(f"{self.ip},AABBCCDDEEFF,{self.serie}".encode(), quien)

    def cerrar(self) -> None:
        self.s.close()
