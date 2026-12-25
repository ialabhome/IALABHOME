"""La app del móvil: emparejar, buzón de avisos y descarga del APK.

- Emparejar: desde casa (o con sesión) el móvil pide un testigo de sesión largo (1 año). Es una
  sesión normal de IALABHOME (la misma cookie que la web), así la app la mete en su navegador y
  la usa para leer avisos. Cada móvil queda apuntado con su nombre y se puede quitar.
- Buzón: todo aviso que IALABHOME manda (Telegram, notify.*, diagnóstico, pilas, sol…) se guarda
  también aquí; la app lo recoge y lo enseña como notificación del móvil. Sin Telegram también va.
- El APK: si está en movil/IALABHOME.apk, se baja desde /app/IALABHOME.apk.
"""
from __future__ import annotations

import hashlib
import json
import secrets
import threading
import time

from . import acceso, config

MAX_AVISOS = 200
DURA_MOVIL = 365 * 24 * 3600
_cerrojo = threading.Lock()


def _f_moviles():
    return config.DATOS / "moviles.json"


def _f_avisos():
    return config.DATOS / "avisos_movil.json"


def apk():
    return config.RAIZ / "movil" / "IALABHOME.apk"


def _leer(f, defecto):
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


# --- móviles emparejados ---------------------------------------------------------------------

def emparejar(nombre: str) -> str:
    nombre = (nombre or "").strip()[:40] or "Móvil"
    testigo = secrets.token_urlsafe(32)
    huella = hashlib.sha256(testigo.encode()).hexdigest()
    with acceso._cerrojo:                                   # noqa: SLF001  (misma lista de sesiones que la web)
        ses = acceso._sesiones()                            # noqa: SLF001
        ses[huella] = time.time() + DURA_MOVIL
        acceso._guardar(ses)                                # noqa: SLF001
    with _cerrojo:
        m = _leer(_f_moviles(), {})
        m[huella[:16]] = {"nombre": nombre, "alta": int(time.time()), "huella": huella}
        _f_moviles().write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    return testigo


def moviles() -> list[dict]:
    vivas = acceso._sesiones()                              # noqa: SLF001
    return [{"id": k, "nombre": v["nombre"], "alta": v["alta"]}
            for k, v in _leer(_f_moviles(), {}).items() if v.get("huella") in vivas]


def quitar(ident: str) -> bool:
    with _cerrojo:
        m = _leer(_f_moviles(), {})
        v = m.pop(ident, None)
        if not v:
            return False
        _f_moviles().write_text(json.dumps(m, ensure_ascii=False), encoding="utf-8")
    with acceso._cerrojo:                                   # noqa: SLF001
        ses = acceso._sesiones()                            # noqa: SLF001
        ses.pop(v["huella"], None)
        acceso._guardar(ses)                                # noqa: SLF001
    return True


# --- buzón de avisos -------------------------------------------------------------------------

def guardar_aviso(texto: str, titulo: str = "") -> int:
    texto = str(texto or "").strip()
    if not texto:
        return 0
    with _cerrojo:
        d = _leer(_f_avisos(), {"ultimo": 0, "avisos": []})
        d["ultimo"] += 1
        d["avisos"] = (d["avisos"] + [{"id": d["ultimo"], "ts": time.time(), "titulo": str(titulo or ""),
                                       "texto": texto}])[-MAX_AVISOS:]
        _f_avisos().write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        return d["ultimo"]


def avisos(desde: int = 0) -> dict:
    d = _leer(_f_avisos(), {"ultimo": 0, "avisos": []})
    return {"ultimo": d["ultimo"], "avisos": [a for a in d["avisos"] if a["id"] > desde]}


def con_buzon(mandar=None):
    """Servicio de aviso que guarda en el buzón del móvil y, si hay Telegram, lo manda también."""
    def servicio(datos: dict):
        guardar_aviso(datos.get("message", ""), datos.get("title", ""))
        if mandar:
            return mandar(datos)
        return 1
    return servicio
