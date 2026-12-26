"""Registro de aparatos: cada aparato tiene un id que no cambia aunque cambie su nombre.

Cada integración da sus aparatos a su manera. En Zigbee2MQTT, por ejemplo, el id sale del nombre,
que también es su tema MQTT. Aquí se apunta cada aparato con lo que lo identifica de verdad
(dirección IEEE, id de Tuya, MAC, el id que traía de la casa anterior) y se le da un id fijo
la primera vez que aparece. Si después cambia de nombre, se le reconoce por esas señas y conserva
su id: con él, su nombre puesto a mano y todo lo que cuelgue del aparato.

datos/aparatos.json: {id_fijo: {"integracion", "senas": [...], "claves": [...], "entidades": [...], "nombre"}}
"""
from __future__ import annotations

import json
import threading
import time

from . import config

_cerrojo = threading.RLock()
_cache: dict = {"mtime": None, "datos": {}}


def _fichero():
    return config.DATOS / "aparatos.json"


def leer() -> dict[str, dict]:
    f = _fichero()
    try:
        mt = f.stat().st_mtime
    except OSError:
        return {}
    if _cache["mtime"] != mt or _cache.get("ruta") != str(f):
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            _cache["datos"] = {k: v for k, v in d.items() if isinstance(v, dict)} if isinstance(d, dict) else {}
        except (OSError, ValueError):
            _cache["datos"] = {}
        _cache["mtime"], _cache["ruta"] = mt, str(f)
    return {k: dict(v) for k, v in _cache["datos"].items()}


def _escribir(d: dict) -> None:
    config.DATOS.mkdir(parents=True, exist_ok=True)
    tmp = _fichero().with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(_fichero())


def senas(a: dict) -> set[str]:
    """Lo que identifica al aparato de verdad (nunca su nombre)."""
    s = set()
    if a.get("ieee"):
        s.add("ieee:" + str(a["ieee"]).lower())
    if a.get("mac"):
        s.add("mac:" + str(a["mac"]).lower().replace("-", ":"))
    for k in ("id", "id_origen"):
        v = str(a.get(k) or "")
        if v.startswith(("ap:", "tuya:")):
            s.add(v)
    return s


def fijar(aps: list[dict]) -> None:
    """Pone en cada aparato su id fijo (a["id"]); apunta los nuevos y lo que haya cambiado."""
    with _cerrojo:
        reg = leer()
        antes = json.dumps(reg, sort_keys=True)
        usados: set[str] = set()
        for a in aps:
            mias, clave = senas(a), str(a.get("id") or a.get("nombre") or "")
            ids = set(a.get("ids") or [])
            integ = str(a.get("integracion") or "")

            def compatible(r: dict) -> bool:          # un registro con otras señas es OTRO aparato
                return not r.get("senas") or not mias or bool(set(r["senas"]) & mias)

            libres = [(k, r) for k, r in reg.items() if k not in usados]
            fijo = next((k for k, r in libres if mias & set(r.get("senas") or [])), None) \
                or next((k for k, r in libres if clave in (r.get("claves") or []) and compatible(r)), None) \
                or next((k for k, r in libres if r.get("integracion") == integ and ids & set(r.get("entidades") or [])
                         and compatible(r)), None)
            if not fijo:
                fijo, n = clave or "aparato", 2
                while fijo in reg or fijo in usados:
                    fijo, n = f"{clave}~{n}", n + 1
            r = reg.setdefault(fijo, {})
            r["integracion"] = integ
            r["senas"] = sorted(set(r.get("senas") or []) | mias)
            r["claves"] = sorted(set(r.get("claves") or []) | {clave})
            r["entidades"] = sorted(ids)
            r["nombre"] = str(a.get("nombre") or "")
            r.setdefault("alta", int(time.time()))
            usados.add(fijo)
            if fijo != clave:
                a["id_integracion"] = clave
            a["id"] = fijo
        if json.dumps(reg, sort_keys=True) != antes:
            _escribir(reg)
            _cache["mtime"] = None
