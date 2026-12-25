"""Idioma de la casa para lo que IALABHOME dice fuera de la pantalla (Telegram, bot, voz).

Usa los mismos diccionarios que la pantalla (web/idiomas/<idioma>.json) y la misma forma de
traducir que web/idioma.js: exacta, sin mayúsculas, plantillas con huecos {}, número + texto y
textos hechos de trozos (líneas, « · », « — »)."""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

IDIOMAS = ("es", "en", "pt-BR")
DIR = Path(__file__).resolve().parent.parent / "web" / "idiomas"


def de_la_casa() -> str:
    try:
        from . import config
        i = config.leer().get("idioma") or "es"
    except Exception:  # noqa: BLE001
        i = "es"
    return i if i in IDIOMAS else "es"


def _limpio(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


@lru_cache(maxsize=4)
def _dic(idioma: str):
    exactas, minus, plantillas = {}, {}, []
    try:
        d = json.loads((DIR / f"{idioma}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        d = {}
    for k, v in d.items():
        if not v or k.startswith("_"):
            continue
        kk = _limpio(k)
        if "{}" not in kk:
            exactas[kk] = v
            minus.setdefault(kk.lower(), v)
            continue
        trozos = kk.split("{}")
        ancla = max((x.strip() for x in trozos), key=len)
        fijo = len("".join(trozos).strip())
        if len(ancla) < 2:
            continue
        patron = "(.*?)".join(re.escape(x).replace(r"\ ", r"\s+").replace(" ", r"\s+") for x in trozos)
        patron = re.sub(r"(\\s\+)+$", r"\\s*", patron)
        # los huecos entre «» son nombres de cada uno: no se traducen
        nombres = [trozos[i].rstrip().endswith(("«", "“")) for i in range(len(trozos) - 1)]
        plantillas.append((ancla, fijo, re.compile("^" + patron + "$", re.S), v, nombres))
    plantillas.sort(key=lambda p: -p[1])      # la que más texto fijo tiene, primero
    return exactas, minus, plantillas


def _propios() -> set:
    """Nombres que pone cada uno y no se traducen (el de la casa)."""
    try:
        from . import config
        n = str(config.leer().get("nombre_casa") or "").strip()
    except Exception:  # noqa: BLE001
        n = ""
    return {n} if n else set()


def _una(k: str, idioma: str, hondo: int = 0) -> str | None:
    """Una frase (una línea) entera, o None: nunca medio traducida."""
    exactas, minus, plantillas = _dic(idioma)
    varias = "\n" in k.strip()          # varias líneas: solo si el diccionario las tiene enteras
    k = _limpio(k)
    if not k or not re.search(r"[A-Za-zÀ-ÿ]", k):
        return None
    r = exactas.get(k)
    if r is None and re.search(r"[A-Za-zÀ-ÿ]{2}", k):
        m = minus.get(k.lower())
        if m is not None:
            r = m.upper() if k == k.upper() else (m[:1].upper() + m[1:] if k[:1].isupper() else m)
    if r is not None or hondo > 3:
        return r
    if "; " in k and not varias:            # varias órdenes seguidas: cada una entera
        partes = k.split("; ")
        hechas = [_una(x, idioma, hondo + 1) for x in partes]
        if all(h is not None for h in hechas):
            return "; ".join(hechas)
    if varias:
        for ancla, fijo, rx, destino, _n in plantillas:
            if ancla in k and fijo >= 0.6 * len(k) and rx.match(k):  # noqa: B007
                grupos = iter(rx.match(k).groups())
                return re.sub(r"\{\}", lambda _: (next(grupos, "") or "").strip(), destino)
        return None
    for ancla, fijo, rx, destino, nombres in plantillas:
        if ancla not in k or fijo < 0.15 * len(k):
            continue
        m = rx.match(k)
        if not m:
            continue
        grupos = iter(zip(m.groups(), nombres))

        def hueco(_):
            g, es_nombre = next(grupos, ("", True))
            g = (g or "").strip()
            if es_nombre or g in _propios():
                return g
            return _una(g, idioma, hondo + 1) or g
        return re.sub(r"\{\}", hueco, destino)
    m = re.match(r"^([-+]?\d+(?:[.,]\d+)?)\s+(.+)$", k)
    if m:
        y = exactas.get(m.group(2)) or minus.get(m.group(2).lower())
        if y is not None:
            return f"{m.group(1)} {y}"
    # «- …», «• …» o un emoji delante («🔋 …»): se traduce lo de detrás
    m = re.match(r"^([-•·*]\s+|[^\w\s«“(¿¡]{1,3}\s*)(.+)$", k)
    if m:
        y = _una(m.group(2), idioma, hondo + 1)
        if y is not None:
            return m.group(1) + y
    # «Nombre: lo que le pasa»: el nombre se queda como es
    m = re.match(r"^([^:]{1,40}): (.+)$", k)
    if m:
        y = _una(m.group(2), idioma, hondo + 1)
        if y is not None:
            cab = m.group(1)
            if cab not in _propios():         # «Hecho: …» se traduce; un nombre se queda como es
                if cab in exactas:
                    cab = exactas[cab]
                elif cab + ":" in exactas:
                    cab = exactas[cab + ":"].rstrip(":")
            return f"{cab}: {y}"
    for sep in (" · ", " — ", "; "):
        if sep in k:
            partes = k.split(sep)
            hechas = [_una(x, idioma, hondo + 1) for x in partes]
            if all(h is not None or not re.search(r"[A-Za-zÀ-ÿ]{3}", x) for h, x in zip(hechas, partes)):
                return sep.join(h if h is not None else x for h, x in zip(hechas, partes))
    return None


def _traducir(s: str, idioma: str) -> str | None:
    """Un aviso entero: de una vez, o por bloques de líneas (cada bloque, entero o como está)."""
    r = _una(s, idioma)
    if r is not None or "\n" not in s:
        return r
    lineas = s.split("\n")
    salida, i, alguna = [], 0, False
    while i < len(lineas):
        for j in range(len(lineas), i, -1):          # el bloque más largo que tenga traducción
            y = _una("\n".join(lineas[i:j]), idioma) if j - i > 1 else _una(lineas[i], idioma)
            if y is not None:
                if j - i > 1:
                    y = re.sub(r"\s+([•\-] )", r"\n\1", y)
                salida.append(y); i = j; alguna = True
                break
        else:
            salida.append(lineas[i]); i += 1
    return "\n".join(salida) if alguna else None


def tr(texto: str, idioma: str | None = None) -> str:
    """El texto en el idioma pedido (o el de la casa). Lo que no está en el diccionario queda igual."""
    idioma = idioma or de_la_casa()
    if idioma == "es" or not isinstance(texto, str) or not texto:
        return texto
    r = _traducir(texto, idioma) or texto
    if "\n" in texto and "\n" not in r:      # el diccionario guarda las listas en una línea: vuelven los saltos
        r = re.sub(r"\s+([•\-] )", r"\n\1", r)
    return r


def detectar(texto: str) -> str | None:
    """Idioma de una pregunta corta (para contestar en el mismo). None si no se sabe."""
    t = f" {texto.lower()} "
    en = len(re.findall(r"\b(why|who|what|the|did|turn|turned|battery|batteries|sun|help|hello|hi|presence|yesterday|yes)\b", t))
    pt = len(re.findall(r"\b(quem|ligou|desligou|acendeu|apagou|pilhas|ajuda|olá|ola|oi|presença|presenca|você|voce|ontem|às|sim|não|nao|da|do)\b", t))
    es = len(re.findall(r"\b(quién|quien|qué|encendió|encendio|apagó|apago|pilas|ayuda|hola|presencia|ayer|sí|del|la|el|se)\b", t))
    mejor = max((("es", es), ("en", en), ("pt-BR", pt)), key=lambda x: x[1])   # empate: español
    return mejor[0] if mejor[1] else None
