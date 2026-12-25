"""Registro propio de IALABHOME: qué nombre interno (entity_id) tiene cada aparato.

Cada integración da a sus aparatos un identificador único (el IEEE de Zigbee, el id de Tuya…).
La primera vez que aparece, IALABHOME le da un entity_id («light.luz_cocina») y lo apunta aquí:
así, aunque el aparato cambie de nombre o se reinicie todo, sus autos, tarjetas y nombres
siguen apuntando al mismo sitio.
"""
from __future__ import annotations

import json
import re
import threading

from . import config

_cerrojo = threading.RLock()


def _fichero():
    return config.DATOS / "registro.json"


def leer() -> dict[str, dict[str, str]]:
    """{plataforma: {unico: entity_id}}"""
    try:
        d = json.loads(_fichero().read_text(encoding="utf-8"))
        return {k: dict(v) for k, v in d.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError):
        return {}


def de(plataforma: str) -> dict[str, str]:
    return leer().get(plataforma, {})


def limpio(texto: str) -> str:
    import unicodedata

    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", "_", t).strip("_") or "aparato"


def asignar(plataforma: str, unico: str, propuesto: str) -> str:
    """El entity_id de ese aparato: el que ya tenía, o el propuesto (sin chocar con otro)."""
    with _cerrojo:
        todo = leer()
        mio = todo.setdefault(plataforma, {})
        if unico in mio:
            return mio[unico]
        dominio, _, obj = propuesto.partition(".")
        base = f"{dominio}.{limpio(obj)}"
        usados = {e for p in todo.values() for e in p.values()}
        eid, n = base, 2
        while eid in usados:
            eid, n = f"{base}_{n}", n + 1
        mio[unico] = eid
        config.DATOS.mkdir(parents=True, exist_ok=True)
        tmp = _fichero().with_suffix(".tmp")
        tmp.write_text(json.dumps(todo, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
        tmp.replace(_fichero())
        return eid
