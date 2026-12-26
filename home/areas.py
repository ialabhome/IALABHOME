"""Habitaciones de la casa (salón, cocina, garaje…) y qué aparato está en cada una.

Las habitaciones son de IALABHOME: se crean, se renombran y se borran desde la pantalla. El aparato se
apunta por su id fijo (home/aparatos_fijos.py), así que cambiarle el nombre no lo saca de su habitación,
y cambiar el nombre de la habitación no rompe nada: todo va por el id de la habitación.

La primera vez se copian las áreas que traía la casa de antes (datos/zonas.json, al migrar).

datos/areas.json: {"areas": [{"id", "nombre"}], "de": {id_fijo_del_aparato: id_de_la_habitacion}}
"""
from __future__ import annotations

import json
import threading

from . import config
from .registro import limpio

_cerrojo = threading.RLock()


def _fichero():
    return config.DATOS / "areas.json"


def _de_antes() -> list[dict]:
    """Las áreas que traía la casa migrada (registro de áreas de Home Assistant)."""
    try:
        lista = json.loads((config.DATOS / "zonas.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    out = []
    for z in lista if isinstance(lista, list) else []:
        if isinstance(z, dict) and (z.get("id") or z.get("area_id")) and z.get("name"):
            out.append({"id": str(z.get("id") or z.get("area_id")), "nombre": str(z["name"])})
    return out


def leer() -> dict:
    with _cerrojo:
        try:
            d = json.loads(_fichero().read_text(encoding="utf-8"))
            if isinstance(d, dict):
                d.setdefault("areas", [])
                d.setdefault("de", {})
                return d
        except (OSError, ValueError):
            pass
        return {"areas": _de_antes(), "de": {}}


def _escribir(d: dict) -> None:
    config.DATOS.mkdir(parents=True, exist_ok=True)
    tmp = _fichero().with_suffix(".tmp")
    tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1, sort_keys=True), encoding="utf-8")
    tmp.replace(_fichero())


def lista() -> list[dict]:
    return sorted(leer()["areas"], key=lambda a: a["nombre"].lower())


def nombre(area_id: str) -> str:
    return next((a["nombre"] for a in leer()["areas"] if a["id"] == area_id), "")


def _limpio_nombre(n: str) -> str:
    n = " ".join(str(n or "").split())[:40]
    if not n:
        raise ValueError("escribe el nombre de la habitación")
    return n


def crear(n: str) -> str:
    with _cerrojo:
        d = leer()
        n = _limpio_nombre(n)
        if any(a["nombre"].lower() == n.lower() for a in d["areas"]):
            raise ValueError(f"ya hay una habitación «{n}»")
        base, i = limpio(n), 2
        aid = base
        while any(a["id"] == aid for a in d["areas"]):
            aid, i = f"{base}_{i}", i + 1
        d["areas"].append({"id": aid, "nombre": n})
        _escribir(d)
        return aid


def renombrar(aid: str, n: str) -> None:
    with _cerrojo:
        d = leer()
        n = _limpio_nombre(n)
        if any(a["nombre"].lower() == n.lower() and a["id"] != aid for a in d["areas"]):
            raise ValueError(f"ya hay una habitación «{n}»")
        a = next((a for a in d["areas"] if a["id"] == aid), None)
        if not a:
            raise KeyError("esa habitación no existe")
        a["nombre"] = n
        _escribir(d)


def borrar(aid: str) -> None:
    """Quita la habitación; sus aparatos se quedan sin habitación (no se borra ningún aparato)."""
    with _cerrojo:
        d = leer()
        d["areas"] = [a for a in d["areas"] if a["id"] != aid]
        d["de"] = {k: v for k, v in d["de"].items() if v != aid}
        _escribir(d)


def poner(aparato_id: str, aid: str) -> None:
    """Mete el aparato en una habitación ("" = en ninguna)."""
    with _cerrojo:
        d = leer()
        if aid and not any(a["id"] == aid for a in d["areas"]):
            raise KeyError("esa habitación no existe")
        if aid:
            d["de"][aparato_id] = aid
        else:
            d["de"][aparato_id] = ""            # quitada a mano: no vuelve la de la casa de antes
        _escribir(d)


def de_aparato(a: dict, d: dict | None = None) -> str:
    """El id de la habitación del aparato: la puesta en IALABHOME o, si no, la que traía de la casa de antes."""
    d = d or leer()
    if a.get("id") in d["de"]:
        return d["de"][a["id"]]
    antes = str(a.get("area") or "").strip().lower()
    if antes:
        return next((x["id"] for x in d["areas"] if x["nombre"].lower() == antes or x["id"] == antes), "")
    return ""


def de_entidades(casa) -> dict[str, str]:
    """{entity_id: nombre de su habitación} de todo lo que esté en alguna."""
    from . import dispositivos

    out = {}
    for a in dispositivos.todo(casa)["aparatos"]:
        if a.get("area"):
            for e in a["ids"]:
                out[e] = a["area"]
    return out


def con_aparatos(casa) -> dict[str, list[str]]:
    """{id de la habitación: entity_id de sus aparatos}."""
    from . import dispositivos

    out: dict[str, list[str]] = {}
    for a in dispositivos.todo(casa)["aparatos"]:
        if a.get("area_id"):
            out.setdefault(a["area_id"], []).extend(a["ids"])
    return out


def panel(casa) -> list[dict]:
    """Una tarjeta por habitación con lo que se maneja y lo que se mide de sus aparatos (para la pestaña Habitaciones)."""
    from . import dispositivos

    suyas = con_aparatos(casa)
    out = []
    for h in lista():
        mandos, medidas = [], []
        for e in suyas.get(h["id"], []):
            v = casa.vista(e)
            if v.get("oculta") or e not in casa.estados:
                continue
            cat = dispositivos.categoria(e, v.get("nombre") or "", v.get("attrs") or {})
            (mandos if cat == "control" else medidas if cat == "sensor" else []).append(e)
        if mandos or medidas:
            out.append({"id": h["id"], "nombre": h["nombre"], "entidades": mandos + medidas})
    return out
