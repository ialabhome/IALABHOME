"""Encuentra los Floorplan de un panel (aparte de plano3d para no necesitar sus librerías)."""
from __future__ import annotations


def tarjetas(panel) -> list[dict]:
    """Todos los Floorplan (picture-elements) del panel, estén donde estén."""
    out: list[dict] = []

    def mira(o):
        if isinstance(o, dict):
            if o.get("type") == "picture-elements":
                out.append(o)
                return
            for v in o.values():
                mira(v)
        elif isinstance(o, list):
            for v in o:
                mira(v)
    mira(panel)
    return out
