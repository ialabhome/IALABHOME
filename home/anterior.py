"""Una casa que viene de una instalación anterior.

Cuando una casa pasa a esta IALABHOME desde la de antes, el programa de paso
(herramientas/migrar_anterior.py) deja en datos/anterior/ lo que la otra sabía:
sus aparatos con sus nombres internos, sus autos y scripts (en el mismo YAML),
los ayudantes y sensores escritos a mano, los mandos Broadlink con sus códigos
y los valores que tenía cada cosa. Con eso todo sigue llamándose igual: las
tarjetas, las autos y la tablet no notan el cambio.

Si datos/anterior/ no existe (una casa nueva), nada de esto hace nada.
"""
from __future__ import annotations

import json
from pathlib import Path

from . import config


def carpeta() -> Path:
    return config.DATOS / "anterior"


def hay() -> bool:
    return (carpeta() / "entidades.json").is_file()


def _json(nombre: str, defecto):
    try:
        return json.loads((carpeta() / nombre).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return defecto


def entidades() -> list[dict]:
    return _json("entidades.json", [])


def aparatos() -> list[dict]:
    return _json("aparatos.json", [])


def estados() -> list[dict]:
    return _json("estados.json", [])


def ajustes() -> dict:
    """La configuración general de la otra instalación (ubicación, zona horaria…)."""
    return _json("config.json", {})


def autos_y_scripts() -> dict:
    """{autos: [{entity_id, cfg, estado}], scripts: [{entity_id, cfg}]}, con las reglas que vivían aparte."""
    d = _json("autos_scripts.json", {})
    d = {"autos": list(d.get("autos") or []), "scripts": list(d.get("scripts") or [])}
    d["autos"].extend(_json("autos_extra.json", {}).get("autos") or [])
    return d


def texto_yaml() -> str:
    try:
        return (carpeta() / "ha_configuration.yaml").read_text(encoding="utf-8")
    except OSError:
        return ""


def yaml() -> dict:
    texto = texto_yaml()
    if not texto:
        return {}
    from .broadlink_ir import leer_config_ha

    try:
        return leer_config_ha(texto) or {}
    except Exception:  # noqa: BLE001 - un YAML roto no debe parar la casa
        return {}


def mac_de_remote() -> dict[str, str]:
    """remote.xxx → MAC del Broadlink, para mandar cada código por el mando que toca."""
    aps = {a["id"]: a for a in aparatos() if a.get("id")}
    return {e["entity_id"]: next((c[1] for c in aps.get(e.get("device_id"), {}).get("connections", []) if c[0] == "mac"), "")
            for e in entidades() if e["entity_id"].startswith("remote.")}


def notify_telegram() -> list[str]:
    """Los nombres con que sus autos mandan a Telegram (notify.telegram_bot_xxx)."""
    return sorted({e["entity_id"].split(".", 1)[1] for e in entidades()
                   if e["entity_id"].startswith("notify.telegram_bot")})


def iammeter_prefijos() -> list[str]:
    return sorted({e["entity_id"][len("sensor."):-len("_power")] for e in estados()
                   if e["entity_id"].startswith("sensor.iammeter") and e["entity_id"].endswith("_power")})


def tiempo_entidad() -> str | None:
    for e in estados():
        if e["entity_id"].startswith("weather.") and "met.no" in str((e.get("attributes") or {}).get("attribution", "")).lower():
            return e["entity_id"]
    return None


def _resto_de_hass(eid: str, s: dict) -> bool:
    """Lo que solo existía dentro de la otra instalación (sus actualizaciones, add-ons, copias…): no se trae."""
    from .hass_registro import es_resto_de_hass

    if es_resto_de_hass(eid):
        return True
    a = s.get("attributes") or {}
    texto = f"{a.get('friendly_name') or ''} {a.get('release_url') or ''}".lower()
    return "home assistant" in texto or "home-assistant" in texto or any("home_assistant" in str(k) for k in a)


def sembrar(casa) -> int:
    """Nombres y últimos valores de la otra instalación, para lo que aún no ha dicho nada.
    Se marcan «copia»: valen para que la pantalla no salga vacía, no como dato de ahora."""
    for e in entidades():
        nombre = e.get("name") or e.get("original_name")
        if nombre:
            casa.nombres.setdefault(e["entity_id"], nombre)
    n = 0
    for s in estados():
        eid = s.get("entity_id")
        if not eid or eid in casa.estados or eid in getattr(casa, "borradas", ()) or _resto_de_hass(eid, s):
            continue
        casa.estados[eid] = {"state": s.get("state"), "attributes": s.get("attributes") or {}, "ts": 0.0}
        casa.fuente.setdefault(eid, "copia")
        n += 1
    return n


def graficadas() -> set[str]:
    """Sensores que salen en gráficas del panel: de esos se guarda la historia."""
    try:
        panel = json.loads((config.DATOS / "panel.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    ids: set[str] = set()

    def recorrer(x) -> None:
        if isinstance(x, dict):
            if x.get("type") in ("custom:mini-graph-card", "sensor", "history-graph", "statistics-graph"):
                for e in x.get("entities") or [x.get("entity")]:
                    eid = e if isinstance(e, str) else (e or {}).get("entity")
                    if eid:
                        ids.add(eid)
            for v in x.values():
                recorrer(v)
        elif isinstance(x, list):
            for v in x:
                recorrer(v)

    recorrer(panel)
    return ids
