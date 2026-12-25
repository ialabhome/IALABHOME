"""«Enséñale el dispositivo»: lo que IALABHOME deduce de lo que pasa por la pasarela mientras lo enseñas.

Todo local. Cuatro piezas, sin red ni estado (se prueban solas):
1. plantilla(): una orden con valor (temperatura, %, posición). Le enseñas dos valores distintos
   (p. ej. 22 y 25 °C) y busca el trozo de la petición que cambia con el valor → «{valor}».
2. buscar_dato(): un dato (potencia, tensión, estado). Le dices lo que ves en la página
   («230,4» o «Normal») y lo busca en las RESPUESTAS del aparato: de qué petición y de qué sitio sale.
3. extraer(): sacar ese dato de una respuesta nueva, con lo aprendido en 2.
4. Protección: los equipos de red (router, puntos de acceso, NAS…) solo se leen; y nunca se guarda
   ni se repite una petición de reiniciar, firmware, borrar o contraseñas en ningún aparato.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import xml.etree.ElementTree as ET

# --- protección -----------------------------------------------------------------------------------

# Nunca, en ningún aparato: estas peticiones no se aprenden ni se repiten.
PROHIBIDO = re.compile(r"firmware|upgrade|fw_?update|flash|factory|reset|reboot|restart|format|passw|contrase|"
                       r"delete|remove|restore|backup|wipe", re.I)
# Equipos de red: por su página (título, servidor) o por ser la puerta de enlace.
EQUIPO_RED = re.compile(r"router|gateway|asuswrt|\basus\b|tp-?link|deco\b|netgear|ubiquiti|unifi|mikrotik|routeros|"
                        r"openwrt|dd-wrt|fritz|livebox|movistar|vodafone|orange|digi\b|sagemcom|zte|huawei hg|"
                        r"access point|punto de acceso|omada|pfsense|opnsense|synology|diskstation|qnap|\bnas\b|"
                        r"switch|managed switch|printer|impresora|home assistant|ialabhome", re.I)
# En un equipo de red se deja entrar (para leer) pero no mandar nada salvo entrar con su usuario.
LOGIN = re.compile(r"login|logon|signin|sign_in|auth|session|token|challenge", re.I)


def puertas_de_enlace() -> set[str]:
    """La IP del router (Linux: /proc/net/route; si no, la .1 de cada red propia)."""
    gws: set[str] = set()
    try:
        with open("/proc/net/route", encoding="ascii") as f:
            for linea in f.read().splitlines()[1:]:
                c = linea.split()
                if len(c) > 2 and c[1] == "00000000" and c[2] != "00000000":
                    h = c[2]
                    gws.add(".".join(str(int(h[i:i + 2], 16)) for i in (6, 4, 2, 0)))
    except OSError:
        pass
    if not gws:
        try:
            from .inversor import ips_propias
            gws = {ip.rsplit(".", 1)[0] + ".1" for ip in ips_propias()}
        except Exception:  # noqa: BLE001 - sin red propia conocida
            pass
    return gws


def equipo_de_red(ip: str, titulo: str = "", servidor: str = "", extra: set[str] | None = None,
                  puertas: set[str] | None = None) -> str | None:
    """Por qué ese aparato es un equipo de red (solo lectura), o None si no lo es."""
    host = ip.split(":")[0]
    if host in (puertas if puertas is not None else puertas_de_enlace()):
        return "es el router (la puerta de enlace de la red)"
    if extra and host in extra:
        return "está en la lista de equipos protegidos"
    m = EQUIPO_RED.search(f"{titulo} {servidor}")
    if m:
        return f"su página dice «{m.group(0)}»: parece un equipo de red"
    return None


def motivo_prohibido(p: dict) -> str | None:
    """Si la petición es de las que nunca se repiten (reiniciar, firmware, contraseñas, borrar…)."""
    m = PROHIBIDO.search(f"{p.get('ruta', '')} {p.get('cuerpo', '')}")
    return f"esa petición toca «{m.group(0)}»: IALABHOME nunca la repite" if m else None


def permitido_en_equipo_red(metodo: str, ruta: str, cuerpo: str = "") -> bool:
    """Lo que la pasarela deja pasar a un equipo de red: leer y entrar con su usuario, nada más."""
    if PROHIBIDO.search(f"{ruta} {cuerpo}"):
        return False
    if metodo.upper() in ("GET", "HEAD"):
        u = urllib.parse.urlsplit(ruta)
        if not u.query:
            return True              # ver una página no cambia nada
        return not re.search(r"apply|save|set|commit|write|change|update|enable|disable|toggle|action|cmd|exec|reboot|start|stop",
                             f"{u.path}?{u.query}", re.I)
    return bool(LOGIN.search(ruta))


# --- órdenes con valor ----------------------------------------------------------------------------

ESCALAS = (1, 10, 100, 1000, 0.1, 0.01, 0.001)


def _num(v) -> float | None:
    try:
        return float(str(v).strip().replace(",", "."))
    except (TypeError, ValueError):
        return None


def formato(x: float) -> str:
    return str(int(round(x))) if abs(x - round(x)) < 1e-9 else f"{x:.6f}".rstrip("0").rstrip(".")


def _texto(p: dict) -> str:
    return f"{p.get('ruta', '')}\n{p.get('cuerpo') or ''}"


def _partir(t: str) -> tuple[str, str]:
    ruta, _, cuerpo = t.partition("\n")
    return ruta, cuerpo


def plantilla(p1: dict, v1, p2: dict, v2) -> dict | None:
    """Con la petición del valor v1 y la del v2 (misma orden, valores distintos), la plantilla con «{valor}».

    Prueba escalas (22 °C puede ir como 22, 220 o 2200) y exige que, rellenando la plantilla con v2,
    salga exactamente la segunda petición: así no se confunde con un número que cambia por otra cosa."""
    if p1.get("metodo") != p2.get("metodo") or urllib.parse.urlsplit(p1.get("ruta", "")).path != urllib.parse.urlsplit(p2.get("ruta", "")).path:
        return None
    t1, t2 = _texto(p1), _texto(p2)
    n1, n2 = _num(v1), _num(v2)
    if n1 is not None and n2 is not None and n1 != n2:
        pares = [(e, formato(n1 * e), formato(n2 * e)) for e in ESCALAS]
    elif str(v1) != str(v2):
        pares = [(None, str(v1), str(v2))]
        pares += [(None, urllib.parse.quote(str(v1)), urllib.parse.quote(str(v2)))]
    else:
        return None
    for escala, a, b in pares:
        for m in re.finditer(re.escape(a), t1):
            i, j = m.start(), m.end()
            if escala is not None and ((i > 0 and (t1[i - 1].isdigit() or t1[i - 1] == ".")) or (j < len(t1) and (t1[j].isdigit() or t1[j] == "."))):
                continue
            molde = t1[:i] + "{valor}" + t1[j:]
            if molde.replace("{valor}", b) == t2 and molde.count("{valor}") == 1:
                ruta, cuerpo = _partir(molde)
                return {**{k: p1.get(k) for k in ("ip", "puerto", "metodo", "cabeceras")}, "ruta": ruta, "cuerpo": cuerpo,
                        "escala": escala}
    return None


def plantilla_de_candidatas(c1: list[dict], v1, c2: list[dict], v2) -> dict | None:
    for a in c1:
        for b in c2:
            t = plantilla(a, v1, b, v2)
            if t:
                return t
    return None


def rellenar(t: dict, valor) -> dict:
    """La petición de la plantilla con ese valor."""
    if t.get("escala") is not None:
        n = _num(valor)
        if n is None:
            raise ValueError(f"«{valor}» no es un número")
        txt = formato(n * float(t["escala"]))
    else:
        txt = str(valor)
    p = dict(t)
    p["ruta"] = t["ruta"].replace("{valor}", urllib.parse.quote(txt, safe=".-") if "?" in t["ruta"] else txt)
    p["cuerpo"] = (t.get("cuerpo") or "").replace("{valor}", txt)
    p.pop("escala", None)
    return p


# --- datos de las respuestas ------------------------------------------------------------------------

def _hojas(o, camino=()):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from _hojas(v, camino + (k,))
    elif isinstance(o, list):
        for i, v in enumerate(o):
            yield from _hojas(v, camino + (i,))
    else:
        yield camino, o


def _como(texto: str):
    """La respuesta como JSON, XML o texto."""
    t = texto.strip()
    if t[:1] in "{[":
        try:
            return "json", json.loads(t)
        except ValueError:
            pass
    if t.startswith("<") and not re.match(r"<!doctype html|<html", t, re.I):
        try:
            return "xml", ET.fromstring(t)
        except ET.ParseError:
            pass
    return "texto", t


def _hojas_xml(nodo, camino=(), nombre=None):
    """Hojas de un XML: («a/b/c», texto) y («a/b@atributo», valor); repetidos como «c#1», «c#2»…"""
    c = camino + (nombre or nodo.tag.rsplit("}", 1)[-1],)
    hijos = list(nodo)
    if not hijos and nodo.text and nodo.text.strip():
        yield "/".join(c), nodo.text.strip()
    for k, v in nodo.attrib.items():
        yield "/".join(c) + "@" + k, v
    cuenta: dict[str, int] = {}
    for h in hijos:
        n = h.tag.rsplit("}", 1)[-1]
        i = cuenta.get(n, 0)
        cuenta[n] = i + 1
        yield from _hojas_xml(h, c, n if i == 0 else f"{n}#{i}")


def _coincide(valor, visto) -> float | None:
    """La escala con la que «valor» de la respuesta es lo que se ve en la página (None si no es)."""
    nv, ns = _num(valor), _num(visto)
    if ns is None or nv is None:
        if str(valor).strip().lower() == str(visto).strip().lower() and str(visto).strip():
            return 1.0
        return None
    txt = str(visto).strip().replace(",", ".")
    dec = len(txt.split(".", 1)[1]) if "." in txt else 0
    tol = 0.5 * 10 ** -dec + 1e-9 + abs(ns) * 0.002        # lo que redondea la página, y un poco de margen
    for e in (1, 0.1, 0.01, 0.001, 10, 1000):
        if abs(nv * e - ns) <= tol:
            return e
    return None


def buscar_dato(respuestas: list[dict], visto) -> list[dict]:
    """Dónde sale «visto» en las respuestas apuntadas. Cada respuesta: {metodo, ruta, cuerpo, ip, puerto, texto}.

    Devuelve fuentes: {ip, puerto, metodo, ruta, cuerpo, forma (json/xml/texto), camino, escala, ahora}."""
    sal, vistos = [], set()
    for r in reversed(respuestas):                       # lo más reciente primero
        forma, obj = _como(r.get("texto") or "")
        hojas = []
        if forma == "json":
            hojas = [(list(c), v) for c, v in _hojas(obj) if not isinstance(v, bool)]
        elif forma == "xml":
            hojas = list(_hojas_xml(obj))
        else:
            for m in re.finditer(r"-?\d+(?:[.,]\d+)?", obj if _num(visto) is not None else ""):
                antes = obj[max(0, m.start() - 24):m.start()]
                antes = antes.split("\n")[-1]
                if len(antes.strip()) < 2:
                    continue
                hojas.append((antes, m.group(0)))
        for camino, v in hojas:
            e = _coincide(v, visto)
            if e is None:
                continue
            clave = (r.get("ruta"), json.dumps(camino))
            if clave in vistos:
                continue
            fuente = {**{k: r.get(k) for k in ("ip", "puerto", "metodo", "ruta", "cuerpo", "cabeceras")},
                      "forma": forma, "camino": camino, "escala": e}
            if extraer(r.get("texto") or "", fuente) is None:       # que se pueda volver a sacar igual
                continue
            vistos.add(clave)
            sal.append({**fuente, "ahora": v})
    orden = {"json": 0, "xml": 1, "texto": 2}
    sal.sort(key=lambda f: (f["escala"] != 1, orden[f["forma"]]))
    return sal[:8]


def extraer(texto: str, fuente: dict):
    """El dato de una respuesta nueva, con lo aprendido (número ya escalado, o texto)."""
    forma, obj = _como(texto)
    camino = fuente.get("camino")
    v = None
    if fuente.get("forma") == "json" and forma == "json":
        try:
            for k in camino:
                obj = obj[k]
            v = obj
        except (KeyError, IndexError, TypeError):
            return None
    elif fuente.get("forma") == "xml" and forma == "xml":
        v = dict(_hojas_xml(obj)).get(camino)
    elif fuente.get("forma") == "texto" and forma == "texto":
        m = re.search(re.escape(camino) + r"(-?\d+(?:[.,]\d+)?)", obj)
        v = m.group(1) if m else None
    if v is None or isinstance(v, (dict, list)):
        return None
    n = _num(v)
    if n is None:
        return str(v)
    x = n * float(fuente.get("escala") or 1)
    return round(x, 3)
