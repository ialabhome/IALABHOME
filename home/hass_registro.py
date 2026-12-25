"""Lo que HASS sabía de cada dispositivo y entidad (copiado de su registro, solo leído):
nombre del dispositivo, fabricante, modelo, vía, área, nombre e icono de cada entidad y su categoría.
IALABHOME lo usa de base; lo que se cambia en IALABHOME manda."""
from __future__ import annotations

import json

from . import config

_cache: dict = {"mtime": None, "datos": {"aparatos": {}, "entidades": {}}, "por_unico": {}}


def _datos() -> dict:
    f = config.DATOS / "hass_registro.json"
    try:
        m = f.stat().st_mtime
    except OSError:
        return _cache["datos"]
    if m != _cache["mtime"]:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
            _cache.update(mtime=m, datos=d, por_unico={(v.get("plataforma"), v.get("unico")): k
                                                       for k, v in d.get("entidades", {}).items()})
        except (OSError, ValueError):
            pass
    return _cache["datos"]


def entidad(eid: str, unico: tuple[str, str] | None = None) -> dict | None:
    d = _datos()
    r = d.get("entidades", {}).get(eid)
    if r is None and unico:
        otro = _cache["por_unico"].get(unico)
        r = d.get("entidades", {}).get(otro) if otro else None
    return r


def aparato(dev_id: str) -> dict | None:
    return _datos().get("aparatos", {}).get(dev_id)


def nombre_corto(r: dict) -> str:
    return r.get("nombre") or r.get("original") or ""


# Cosas que solo existían dentro del HASS viejo (sus actualizaciones, sus add-ons, su asistente…):
# en IALABHOME no hacen nada y no se enseñan.
_SOLO_DE_HASS = ("update.", "conversation.", "tts.", "zone.", "todo.", "event.", "infrared.", "radio_frequency.",
                 "person.",
                 "stt.", "wake_word.", "assist_satellite.", "ai_task.")
_FABRICANTES_HASS = ("home assistant", "official apps", "community apps")


def es_resto_de_hass(eid: str) -> bool:
    if eid.startswith(_SOLO_DE_HASS):
        return True
    r = entidad(eid)
    if not r:
        return False
    if (r.get("plataforma") or "") in ("hassio", "backup", "homeassistant", "hacs"):
        return True
    a = aparato(r.get("aparato") or "") or {}
    texto = f"{a.get('fabricante') or ''} {a.get('modelo') or ''}".lower()
    return any(f in texto for f in _FABRICANTES_HASS)
