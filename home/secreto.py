from __future__ import annotations

import ctypes
import json
import os
import threading
try:  # solo se usa en Windows; en algunos Python de Linux ni se puede importar
    from ctypes import wintypes
except (ImportError, ValueError):  # pragma: no cover
    wintypes = None
from pathlib import Path

from .config import DATOS


class SecureSecretStore:
    """Almacén de secretos: en Windows cifrado con DPAPI; en Linux (el PC de la casa) un
    fichero que solo puede leer el usuario de IALABHOME (permisos 600, carpeta 700),
    como hacen los servicios de Linux con sus claves."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path or (DATOS / ("secretos.dpapi" if os.name == "nt" else "secretos.json"))
        self._session: dict[str, str] = {}
        self._lock = threading.RLock()

    @property
    def persistent_supported(self) -> bool:
        return True

    def set(self, name: str, secret: str, *, persist: bool = True) -> None:
        key = _clean_name(name)
        value = secret.strip()
        if not value:
            raise ValueError("El secreto está vacío.")
        with self._lock:
            self._session[key] = value
            if persist and self.persistent_supported:
                data = self._read_all_persistent()
                data[key] = value
                self._write_all_persistent(data)

    def get(self, name: str) -> str | None:
        key = _clean_name(name)
        with self._lock:
            if key in self._session:
                return self._session[key]
            if not self.persistent_supported:
                return None
            data = self._read_all_persistent()
            value = data.get(key)
            if value:
                self._session[key] = value
            return value

    def delete(self, name: str) -> bool:
        key = _clean_name(name)
        removed = False
        with self._lock:
            removed = self._session.pop(key, None) is not None
            if self.persistent_supported:
                data = self._read_all_persistent()
                if key in data:
                    del data[key]
                    self._write_all_persistent(data)
                    removed = True
        return removed

    def _read_all_persistent(self) -> dict[str, str]:
        if not self.path.exists():
            return {}
        try:
            decrypted = _dpapi_unprotect(self.path.read_bytes()) if os.name == "nt" else self.path.read_bytes()
            payload = json.loads(decrypted.decode("utf-8"))
            if not isinstance(payload, dict):
                return {}
            return {str(k): str(v) for k, v in payload.items() if str(v)}
        except Exception:
            return {}

    def _write_all_persistent(self, data: dict[str, str]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if os.name != "nt":
            _escribir_privado(self.path, json.dumps(data, ensure_ascii=False, sort_keys=True, indent=1).encode("utf-8"))
            return
        if self.path.exists():
            try:
                _dpapi_unprotect(self.path.read_bytes())
            except Exception:
                # No se puede leer (p. ej. cifrado en otro PC): se aparta, nunca se pisa.
                # Guardar el token de HASS sobrescribió los del PC viejo.
                import time
                self.path.replace(self.path.with_name(self.path.name + time.strftime(".ilegible_%Y%m%d_%H%M%S")))
        raw = json.dumps(data, ensure_ascii=False, sort_keys=True).encode("utf-8")
        encrypted = _dpapi_protect(raw)
        temp = self.path.with_suffix(".tmp")
        temp.write_bytes(encrypted)
        temp.replace(self.path)


def _escribir_privado(path: Path, raw: bytes) -> None:
    """Escribe sin que nadie más que este usuario pueda leerlo, ni un instante."""
    os.chmod(path.parent, 0o700)
    temp = path.with_suffix(".tmp")
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as f:
        f.write(raw)
    os.chmod(temp, 0o600)
    os.replace(temp, path)


class _DataBlob(ctypes.Structure):
    _fields_ = [("cbData", ctypes.c_uint32), ("pbData", ctypes.POINTER(ctypes.c_byte))]


def _blob(data: bytes) -> tuple[_DataBlob, ctypes.Array[ctypes.c_char]]:
    buffer = ctypes.create_string_buffer(data)
    blob = _DataBlob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_byte)))
    return blob, buffer


def _dpapi_protect(data: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("DPAPI solo está disponible en Windows.")
    in_blob, _buffer = _blob(data)
    out_blob = _DataBlob()
    crypt32, kernel32 = _dpapi_libraries()
    ok = crypt32.CryptProtectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0x1,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_unprotect(data: bytes) -> bytes:
    if os.name != "nt":
        raise RuntimeError("DPAPI solo está disponible en Windows.")
    in_blob, _buffer = _blob(data)
    out_blob = _DataBlob()
    crypt32, kernel32 = _dpapi_libraries()
    ok = crypt32.CryptUnprotectData(
        ctypes.byref(in_blob),
        None,
        None,
        None,
        None,
        0,
        ctypes.byref(out_blob),
    )
    if not ok:
        raise ctypes.WinError()
    try:
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        kernel32.LocalFree(out_blob.pbData)


def _dpapi_libraries() -> tuple[object, object]:
    crypt32 = ctypes.windll.crypt32
    kernel32 = ctypes.windll.kernel32
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob),
        ctypes.POINTER(wintypes.LPWSTR),
        ctypes.POINTER(_DataBlob),
        ctypes.c_void_p,
        ctypes.c_void_p,
        wintypes.DWORD,
        ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    return crypt32, kernel32


def _clean_name(name: str) -> str:
    value = " ".join(name.split()).strip().casefold()
    if not value or len(value) > 100:
        raise ValueError("Nombre de secreto inválido.")
    return value
