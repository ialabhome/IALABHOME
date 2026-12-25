"""Lo justo de las plantillas que publica Zigbee2MQTT, sin meter Jinja.

Zigbee2MQTT describe cada entidad con plantillas como
    {% if "state_l1" in value_json %}{{ value_json["state_l1"] }}{% endif %}
Aquí solo se aceptan las formas que significan «coge esta clave del JSON».
Si una plantilla hace otra cosa, se devuelve None y esa entidad no va directa
(sigue por el puente) en vez de inventar un valor.
"""
from __future__ import annotations

import json
import re

_CLAVE = r"""value_json(?:\[\s*["']([^"']+)["']\s*\]|\.([A-Za-z_][A-Za-z0-9_]*))"""
_SOLO_CLAVE = re.compile(r"^\s*\{\{\s*" + _CLAVE + r"\s*\}\}\s*$")
_SI_ESTA = re.compile(
    r"""^\s*\{%\s*if\s+["']([^"']+)["']\s+in\s+value_json\s*%\}\s*\{\{\s*""" + _CLAVE + r"""\s*\}\}\s*\{%\s*endif\s*%\}\s*$"""
)


def clave_de(plantilla: str | None) -> str | None:
    """La clave del JSON que lee la plantilla, o None si no es de las simples."""
    if not plantilla:
        return None
    m = _SI_ESTA.match(plantilla)
    if m:
        clave = m.group(2) or m.group(3)
        return clave if clave == m.group(1) else None
    m = _SOLO_CLAVE.match(plantilla)
    if m:
        return m.group(1) or m.group(2)
    return None


_CRUDO = re.compile(
    r"^\s*\{\{\s*value\s*(?:\|\s*(float|int|round|string)\s*(?:\(\s*([-0-9.]*)\s*\))?\s*)?\}\}\s*$")


def crudo_de(plantilla: str | None):
    """Para estados que no son JSON: sin plantilla, {{ value }}, {{ value | float(0) }},
    {{ value | int }} o {{ value | round(1) }}. Devuelve la función que convierte el texto,
    o None si la plantilla es otra cosa."""
    if not plantilla:
        return lambda t: t
    m = _CRUDO.match(plantilla)
    if not m:
        return None
    filtro, arg = m.group(1), m.group(2)

    def num(t: str):
        try:
            return float(t)
        except (TypeError, ValueError):
            if arg not in (None, "") and filtro in ("float", "int"):
                return float(arg)
            raise

    if filtro == "float":
        return lambda t: str(num(t))
    if filtro == "int":
        return lambda t: str(int(num(t)))
    if filtro == "round":
        n = int(arg or 0)
        return lambda t: str(round(num(t), n) if n else int(round(num(t))))
    return lambda t: t


_VALOR = re.compile(r"\{\{\s*(?:value|position)(?:\s*\|\s*(int|float|string))?\s*\}\}")


def rellenar(plantilla: str | None, valor) -> str:
    """Pone el valor en una command_template de las simples ('{"state": "{{ value }}"}')."""
    if not plantilla:
        return valor if isinstance(valor, str) else json.dumps(valor)

    def cambio(m: re.Match) -> str:
        filtro = m.group(1)
        if filtro == "int":
            return str(int(float(valor)))
        if filtro == "float":
            return str(float(valor))
        return str(valor)

    if "{%" in plantilla or "value_json" in plantilla:
        raise ValueError("plantilla de orden no soportada")
    return _VALOR.sub(cambio, plantilla)
