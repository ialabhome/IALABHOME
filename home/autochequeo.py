"""IALABHOME se revisa a sí misma: su programa, su web, sus ficheros y, tras una actualización, lo que ha cambiado.

  huella()    la «versión» de lo instalado: sale del propio programa, así que cambia sola al actualizar
  foto()      lo que la casa tiene ahora: cuántas cosas da cada integración, autos, pestañas y tarjetas
  revisar()   el repaso entero; si el programa ya no es el de la última foto, compara con ella
Nada se arregla solo: dice qué pasa y qué hacer.
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
from pathlib import Path

from . import config

FICHERO = "autochequeo.json"
_DIAS_COMPARANDO = 7          # tras actualizar, cuánto tiempo sigue comparando con lo de antes
_DISCO_MINIMO_MB = 1024
_ENLACE = re.compile(r"""(?:src|href)=["'](/[^"'?#]+)""")


def _fuentes() -> list[Path]:
    r = config.RAIZ
    return sorted([p for p in r.glob("*.py")] + [p for p in (r / "home").rglob("*.py") if "__pycache__" not in p.parts])


def _de_web() -> list[Path]:
    return sorted(p for p in config.WEB.glob("*") if p.suffix in (".html", ".js", ".css"))


def huella() -> str:
    h = hashlib.sha1()
    for p in _fuentes() + _de_web():
        try:
            h.update(p.relative_to(config.RAIZ).as_posix().encode() + b"\0" + p.read_bytes().replace(b"\r\n", b"\n") + b"\0")
        except OSError:
            pass
    return h.hexdigest()[:12]


def _punto(nivel: str, titulo: str, detalle: str = "", arreglo: str = "") -> dict:
    return {"nivel": nivel, "titulo": titulo, "detalle": detalle, "arreglo": arreglo}


def _programa() -> list[dict]:
    """Cada pieza del programa tiene que poder leerse: una a medio copiar o rota no arranca."""
    puntos = []
    for p in _fuentes():
        nombre = p.relative_to(config.RAIZ).as_posix()
        try:
            compile(p.read_text(encoding="utf-8"), nombre, "exec")
        except (OSError, UnicodeDecodeError, ValueError, SyntaxError) as exc:
            puntos.append(_punto("grave", f"Una pieza del programa está rota: {nombre}", str(exc)[:200],
                                 "Vuelve a instalar la actualización, o vuelve a la versión anterior."))
    return puntos


def _web() -> list[dict]:
    """Lo que cada página pide (hojas, programas, dibujos) tiene que estar y no estar vacío."""
    puntos = []
    for pagina in sorted(config.WEB.glob("*.html")):
        try:
            texto = pagina.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            puntos.append(_punto("grave", f"No puedo leer la página {pagina.name}", str(exc)[:200], "Vuelve a instalar la actualización."))
            continue
        for ruta in sorted(set(_ENLACE.findall(texto))):
            f = config.WEB / ruta.lstrip("/")
            if not f.suffix or f.suffix == ".html" or ruta.startswith("/api/"):
                continue                                   # enlaces a otras páginas o a la casa, no a ficheros
            try:
                vacio = f.stat().st_size == 0
            except OSError:
                vacio = True
            if vacio:
                puntos.append(_punto("grave", f"A la página {pagina.name} le falta {ruta}", "",
                                     "Vuelve a instalar la actualización: se quedó a medias."))
    return puntos


def _datos() -> list[dict]:
    """Los ficheros donde la casa guarda lo suyo tienen que poder leerse."""
    puntos = []
    for f in sorted(config.DATOS.glob("*.json")):
        try:
            json.loads(f.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            puntos.append(_punto("grave", f"El fichero {f.name} está estropeado", str(exc)[:160],
                                 "Ajustes → Copias de seguridad: vuelve a la última copia buena."))
    try:
        libre = shutil.disk_usage(config.DATOS).free // (1024 * 1024)
        if libre < _DISCO_MINIMO_MB:
            puntos.append(_punto("aviso", f"Queda poco sitio en el disco: {libre} MB", "",
                                 "Borra copias de seguridad viejas o grabaciones de las cámaras."))
    except OSError:
        pass
    return puntos


def foto(casa, panel: dict | None, autos: int) -> dict:
    """Cuántas cosas da cada integración (y cuántas contestan), autos, pestañas y tarjetas."""
    fuentes: dict[str, list[int]] = {}
    for v in casa.todo().values():
        par = fuentes.setdefault(str(v.get("fuente") or "sin integración"), [0, 0])
        par[0] += 1
        par[1] += v.get("estado") not in (None, "unavailable", "unknown")
    vistas = (panel or {}).get("views") or []
    tarjetas = sum(len(v.get("cards") or []) + sum(len(s.get("cards") or []) for s in v.get("sections") or []) for v in vistas)
    return {"fuentes": fuentes, "autos": int(autos), "pestanas": len(vistas), "tarjetas": tarjetas}


def comparar(antes: dict, ahora: dict) -> list[dict]:
    """Lo que había antes de actualizar y ya no está."""
    puntos = []
    for fuente, (total, vivas) in sorted((antes.get("fuentes") or {}).items()):
        t, v = (ahora.get("fuentes") or {}).get(fuente, [0, 0])
        if total and not t:
            puntos.append(_punto("grave", f"«{fuente}» daba {total} cosas y ahora no da ninguna", "",
                                 "Mira esa integración en Ajustes; si no vuelve, vuelve a la versión anterior."))
        elif vivas - v >= 3 and v < vivas * 0.7:
            puntos.append(_punto("aviso", f"«{fuente}»: contestaban {vivas} y ahora {v}", "",
                                 "Puede estar arrancando aún; si sigue así en un rato, mira esa integración en Ajustes."))
    for clave, nombre in (("autos", "autos"), ("pestanas", "pestañas"), ("tarjetas", "tarjetas del panel")):
        if int(ahora.get(clave) or 0) < int(antes.get(clave) or 0):
            puntos.append(_punto("aviso", f"Había {antes[clave]} {nombre} y ahora hay {ahora.get(clave) or 0}", "", ""))
    return puntos


def informe(f: dict, puntos: list[dict]) -> list[dict]:
    """Lo que se ha mirado, línea a línea, para enseñarlo aunque esté todo bien."""
    def mal(trozo: str) -> int:
        return sum(1 for p in puntos if trozo in p["titulo"])

    def fila(que: str, dato: str, fallos: int = 0) -> dict:
        return {"que": que, "dato": dato, "bien": not fallos}

    rotas, cojas, datos_mal = mal("pieza del programa"), mal("página"), mal("estropeado")
    filas = [fila("Piezas del programa", f"{len(_fuentes())} revisadas" + (f", {rotas} rotas" if rotas else ", todas enteras"), rotas),
             fila("Páginas de la web", f"{len(list(config.WEB.glob('*.html')))} páginas" + (f", {cojas} fallos" if cojas else ", no les falta nada"), cojas),
             fila("Ficheros de la casa", f"{len(list(config.DATOS.glob('*.json')))} ficheros" + (f", {datos_mal} estropeados" if datos_mal else ", se leen todos"), datos_mal)]
    try:
        libre = shutil.disk_usage(config.DATOS).free / (1024 ** 3)
        filas.append(fila("Sitio en el disco", f"{libre:.1f} GB libres", libre * 1024 < _DISCO_MINIMO_MB))
    except OSError:
        pass
    filas.append(fila("Panel y autos", f"{f['pestanas']} pestañas, {f['tarjetas']} tarjetas, {f['autos']} autos",
                      mal("pestañas") + mal("tarjetas") + mal("autos")))
    for fuente, (total, vivas) in sorted(f["fuentes"].items(), key=lambda x: -x[1][0]):
        filas.append(fila(fuente, f"{total} cosas, contestan {vivas}", mal(f"«{fuente}»")))
    return filas


def _leer() -> dict:
    try:
        d = json.loads((config.DATOS / FICHERO).read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def revisar(casa, panel: dict | None, autos: int, guardar: bool = True, ahora: float | None = None) -> dict:
    ahora = ahora or time.time()
    est, h = _leer(), huella()
    f = foto(casa, panel, autos)
    if est.get("huella") and est["huella"] != h and est.get("foto"):       # programa nuevo: lo de antes queda de vara de medir
        est["antes"] = {"huella": est["huella"], "foto": est["foto"], "cuando": ahora}
    antes = est.get("antes") if ahora - float((est.get("antes") or {}).get("cuando") or 0) < _DIAS_COMPARANDO * 86400 else None
    puntos = _programa() + _web() + _datos() + (comparar(antes["foto"], f) if antes else [])
    r = {"huella": h, "revisado": ahora, "puntos": puntos, "informe": informe(f, puntos), "ok": not any(p["nivel"] == "grave" for p in puntos),
         "actualizada": {"de": antes["huella"], "cuando": antes["cuando"]} if antes else None}
    if guardar:
        est["huella"] = h
        # La foto es SIEMPRE lo último que se vio. La vara de medir de esta versión es «antes», que
        # sigue igual sus días: lo que falte se sigue avisando. Antes la foto solo se renovaba si no
        # faltaba nada, y una auto borrada a propósito se volvía a avisar en CADA actualización, para
        # siempre (de 70 a 69 desde el 20-12).
        est["foto"] = f
        if not antes:
            est.pop("antes", None)
        try:
            (config.DATOS / FICHERO).write_text(json.dumps(est, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass
    return r


def texto(r: dict, nombre_casa: str = "") -> str:
    """El repaso en dos líneas, para el registro y el aviso."""
    cab = (f"{nombre_casa}: " if nombre_casa else "") + ("programa actualizado" if r.get("actualizada") else "programa revisado")
    if not r["puntos"]:
        return cab + " · todo en su sitio"
    return cab + f" · {len(r['puntos'])} cosas que mirar:\n" + "\n".join("- " + p["titulo"] for p in r["puntos"][:8])
