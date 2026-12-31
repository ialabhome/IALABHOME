"""El Floorplan (dibujo de la casa con aparatos encima) pasado a 3D, solo y sin inventar.

  crear(tarjeta)  → lee el dibujo y los aparatos de la tarjeta y deja la casa en datos/local/plano3d/<id>.json;
                    devuelve {"ok", "url", "avisos"} o {"ok": False, "error"}.
Puede fallar: depende de que en el dibujo se distingan las paredes. Si no se ven claras, lo dice y no pone nada.
La tarjeta original no se toca: el 3D es solo la clave «ver3d», y quitándola vuelve el dibujo de siempre.
La colocación de los muebles (furnish) y el visor son del motor 3dcodex.
"""
from __future__ import annotations

import base64
import hashlib
import json
import math
import re
import unicodedata
from collections import Counter
from urllib.parse import unquote

import cv2
import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import split, unary_union

from . import config

AVISO = "Puede fallar: depende de cómo esté hecho el dibujo. Tu Floorplan original no se toca."

uno = lambda n: np.ones((n, n), np.uint8)


def _candidatos(img, n=16):
    f = img.astype(np.float32); m = cv2.blur(f, (3, 3)); v = np.sqrt(np.maximum(cv2.blur(f * f, (3, 3)) - m * m, 0)).max(2)
    q = np.round(m[v < 1.6] / 3).astype(np.int64)
    if not len(q):
        return []
    c, k = np.unique(q[:, 0] * 10000 + q[:, 1] * 100 + q[:, 2], return_counts=True); fuera = []
    for i in np.argsort(-k)[:4000]:
        if k[i] < img.shape[0] * img.shape[1] * .0004 or len(fuera) == n * 2:
            break
        col = np.array([c[i] // 10000, c[i] // 100 % 100, c[i] % 100]) * 3
        if all(np.abs(col - o).max() > 5 for o in fuera):
            fuera.append(col)
    return fuera


def _linea(largo, ang):
    """Trazo de 1 px con ese largo y ángulo, para abrir y cerrar en esa dirección."""
    r = int(largo // 2); k = np.zeros((2 * r + 1, 2 * r + 1), np.uint8); dx, dy = r * math.cos(ang), r * math.sin(ang)
    cv2.line(k, (round(r - dx), round(r - dy)), (round(r + dx), round(r + dy)), 1); ys, xs = np.where(k)
    return k[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def _angulos(mask, lado):
    """Direcciones en que van las paredes (la principal, su perpendicular y otras que se repitan mucho)."""
    s = cv2.HoughLinesP(mask * 255, 1, np.pi / 360, int(lado * .05), minLineLength=lado * .09, maxLineGap=2)
    if s is None:
        return []
    h = np.zeros(180)
    for x0, y0, x1, y1 in np.array(s).reshape(-1, 4):
        h[round(math.degrees(math.atan2(y1 - y0, x1 - x0))) % 180] += math.hypot(x1 - x0, y1 - y0)
    h = h + np.roll(h, 1) + np.roll(h, -1); a = int(h.argmax()); return [math.radians(a), math.radians((a + 90) % 180)]


def _sin_manchas(mask, lado):
    """Quita trozos sueltos y pequeños que no son rectos (sombras o muebles del color de la pared)."""
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask); out = mask.copy()
    for i in range(1, n):
        x, y, a, b, area = st[i]
        if max(a, b) < lado * .15:
            c = max(cv2.findContours((lab[y:y + b, x:x + a] == i).astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], key=len)
            if area < lado * lado * .00004 or len(cv2.approxPolyDP(c, max(1.5, lado * .003), True)) > 8:   # una esquina tiene 6 lados; una mancha, muchos más
                out[y:y + b, x:x + a][lab[y:y + b, x:x + a] == i] = 0
    return out


def _puntas(red, lado):
    """Une dos puntas de pared que se quedan cerca sin tocarse (esquinas cortadas en diagonal)."""
    g = max(3., float(np.percentile(cv2.distanceTransform(red, cv2.DIST_L2, 3)[red > 0], 90)) * 2); r = g * 2; h, w = red.shape; pts = []
    ang = np.linspace(0, 2 * math.pi, 72, endpoint=False); cx, cy = np.cos(ang) * r, np.sin(ang) * r
    for c in cv2.findContours(red, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE)[0]:
        for x, y in c[::3, 0]:
            v = red[np.clip((y + cy).round().astype(int), 0, h - 1), np.clip((x + cx).round().astype(int), 0, w - 1)]
            if 0 < v.sum() < 16 and (v != np.roll(v, 1)).sum() == 2 and all(math.dist((x, y), p) > g * 2 for p in pts):
                pts.append((int(x), int(y)))
    out = red.copy()
    cerca = lambda p: min((q for q in pts if q is not p), key=lambda q: math.dist(p, q), default=None)
    for p in pts:                                               # solo si cada una es la más cercana de la otra
        q = cerca(p)
        if q and cerca(q) is p and math.dist(p, q) < max(lado * .06, g * 3):
            cv2.line(out, p, q, 1, max(2, int(g)))
    return out


def _red(mask, w, h, hueco=.19):
    """Une cada pared con su continuación. Devuelve (paredes unidas, huecos) o None."""
    lado = min(w, h); ang = _angulos(mask, lado)
    if not ang:
        return None
    unida = mask.copy()
    for a in ang:
        tr = cv2.morphologyEx(mask, cv2.MORPH_OPEN, _linea(lado * .035, a)); cz = _linea(lado * hueco, a); p = max(cz.shape)
        cierra = lambda m, k: cv2.morphologyEx(cv2.copyMakeBorder(m, p, p, p, p, cv2.BORDER_CONSTANT, value=0), cv2.MORPH_CLOSE, k)[p:-p, p:-p]
        unida |= cierra(tr, cz)
        corto = _linea(lado * .12, a); unida |= cierra(tr | (cv2.dilate(tr, corto) & mask), _linea(lado * .06, a))   # la punta de una pared que casi toca otra
    unida = cv2.morphologyEx(unida, cv2.MORPH_CLOSE, uno(max(3, round(lado / 300)) | 1))
    n, lab, st, _ = cv2.connectedComponentsWithStats(unida)
    if n < 2:
        return None
    i = 1 + int(np.argmax(st[1:, 2].astype(float) * st[1:, 3])); return (lab == i).astype(np.uint8), st[i]


def _nota(red, caja, propias, w, h):
    """Unas paredes son una red fina que encierra varios cuartos. 0 si no lo parece."""
    x, y, a, b, area = caja; lado = min(w, h)
    if a < w * .25 or b < h * .15 or (a > w * .985 and b > h * .985):
        return 0
    cs, _ = cv2.findContours(red, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); lleno = np.zeros_like(red); cv2.drawContours(lleno, cs, -1, 1, -1); total = int(lleno.sum())
    if total < w * h * .05 or area > total * .45 or cv2.distanceTransform(red, cv2.DIST_L2, 3).max() > min(a, b) * .1:
        return 0
    k = max(3, round(lado / 130)) | 1; suelo = cv2.erode(lleno & (1 - red), uno(k)); n, _, st, _ = cv2.connectedComponentsWithStats(suelo)
    cuartos = [s[4] for s in st[1:] if s[4] > total * .008 and min(s[2], s[3]) > lado * .03]
    if len(cuartos) < 3 or sum(cuartos) < total * .4:
        return 0
    borde = cv2.dilate(lleno, uno(3)) - cv2.erode(lleno, uno(5)); visto = (borde & cv2.dilate(propias, uno(5))).sum() / max(1, borde.sum())
    rectos = cv2.approxPolyDP(max(cs, key=cv2.contourArea), lado * .008, True)
    if visto < .45 or len(rectos) > 40:                      # el contorno tiene que ser pared de verdad, y de líneas rectas
        return 0
    return min(len(cuartos), 12) ** .35 * visto * (sum(cuartos) / total) * (total / (w * h)) ** .25


def paredes(img, ancho=.28):
    """(paredes unidas, huecos, info) sobre el dibujo; (None, None, motivo) si no se distinguen."""
    H, W = img.shape[:2]; f = min(1, 1500 / max(H, W)); p = cv2.resize(img, None, fx=f, fy=f, interpolation=cv2.INTER_AREA) if f < 1 else img
    h, w = p.shape[:2]; ent = p.astype(int); mejor = (0,)
    e = min(1, 760 / max(h, w)); hp, wp = round(h * e), round(w * e); limpias = []

    def limpia(base, g, lado):
        g = max(3, round(lado / 220)) | 1 if g else 0           # tal cual, o sin las rayas finas de los muebles
        return _sin_manchas(cv2.morphologyEx(base, cv2.MORPH_OPEN, uno(g)) if g else base, lado)

    def prueba(m, hueco, mejor, extra, w, h):
        r = _red(m, w, h, hueco); nota = _nota(r[0], r[1], m, w, h) * extra[-1] if r else 0
        return (nota, r[0], m & r[0], *extra) if nota > mejor[0] * (1.1 if hueco > .19 else 1) else mejor
    # formas de ver la pared: su color exacto, ese color con sombras, lo más oscuro del dibujo y el trazo de tinta (planos de líneas)
    gris = cv2.cvtColor(p, cv2.COLOR_BGR2GRAY); tinta = cv2.subtract(cv2.medianBlur(gris, max(3, round(min(h, w) * .045)) | 1), gris) > 28
    formas = [(gris < g, np.array([g // 2] * 3), 1., (0, 1)) for g in (60, 95, 140)] + [(tinta, np.array([0, 0, 0]), .8, (0,)), (cv2.dilate(tinta.astype(np.uint8), uno(3)) > 0, np.array([0, 0, 0]), .75, (0,))]; vistos = []
    for col in _candidatos(p):
        d = np.abs(ent - col).max(2); formas.append((d <= 7, col, 1., (0, 1)))
        if len(vistos) < 8 and all(np.abs(col - o).max() > 18 for o in vistos):
            vistos.append(col); formas.append((d <= 24, col, .95, (0, 1)))
    # primero en pequeño, para saber cuál es la pared; luego en grande solo con esa
    for base, col, vale, gruesos in formas:
        base = base.astype(np.uint8); ys = np.where(base.any(1))[0]; xs = np.where(base.any(0))[0]
        if len(ys) < 2 or np.ptp(ys) < h * .15 or np.ptp(xs) < w * .25 or base.mean() > .6:
            continue
        for g in gruesos:
            m = limpia(base, g, min(w, h))
            if .002 < m.mean() < .5:
                limpias.append(((cv2.resize(m * 255, (wp, hp), interpolation=cv2.INTER_AREA) > (90 if g else 45)).astype(np.uint8), m, col, base, vale))
    for q, *extra in sorted(limpias, key=lambda x: -x[-1]):
        mejor = prueba(q, .19, mejor, extra, wp, hp)
    # con ventanas o pasos muy anchos la casa queda abierta: se admite un hueco mayor si así encierra más cuartos
    for q, *extra in [x for x in limpias if mejor[0] < .42 or x[2] is mejor[4]]:
        mejor = prueba(q, ancho, mejor, extra, wp, hp)
    if mejor[0] >= .3:
        chica = mejor; _, _, _, m, col, base, vale = mejor; mejor = (0,)
        for hueco in (.19, .28) if ancho < .3 else (ancho,):
            mejor = prueba(m, hueco, mejor, (col, base, vale), w, h)
        if mejor[0] < .42 <= chica[0]:                          # en grande se le ven los dientes a las líneas finas: vale la lectura en pequeño
            mejor = (chica[0], *[cv2.resize(x, (w, h), interpolation=cv2.INTER_NEAREST) for x in chica[1:3]], *chica[4:])
    if mejor[0] < .42:
        return None, None, "no se distinguen las paredes en este dibujo"
    nota, red, propias, col, base, vale = mejor; cerrada = _puntas(red, min(w, h)) if vale >= .9 else red; propias = propias | (cerrada & (1 - red)); red = cerrada; hueco = cv2.morphologyEx(red & (1 - cv2.dilate(propias | base, uno(3))), cv2.MORPH_OPEN, uno(3))
    hueco = cv2.morphologyEx(hueco, cv2.MORPH_CLOSE, uno(max(5, round(min(w, h) / 90)) | 1)) & red          # la raya del cristal no parte la ventana en dos
    gr = lambda m: cv2.resize(m, (W, H), interpolation=cv2.INTER_NEAREST) if f < 1 else m
    return gr(red), gr(hueco), dict(color_pared=gr(base), nota=round(float(nota), 2), color=[int(c) for c in col[::-1]])


TIPOS = [("cocina", "cocina|kitchen|cozinha|cuina"), ("bano", r"bano|lavabo|aseo|wc|bath|toilet|banheiro|ducha"), ("lavadero", "lavader|laundry|lavanderia|galeria"),
         ("despacho", "despacho|oficina|estudio|office|study|escritorio"), ("dormitorio", "dormitorio|habitacion|cuarto|visita|matrimonio|invitados|bed|quarto|nino|nina"),
         ("comedor", "comedor|mesa|dining|jantar"), ("salon", "salon|sala|sofa|living|estar|tele"), ("pasillo", "pasillo|hall|corredor|distribuidor|recibidor|entrada|escalera"),
         ("terraza", "terraza|balcon|terrace|balcony|varanda|sacada|porche|porch"),
         ("garaje", "garaje|garage|garagem|cochera"), ("piscina", "piscina|pool"), ("invernadero", "invernadero|greenhouse|estufa de plantas"), ("jardin", "jardin|jardim|garden"), ("patio", "patio|quintal|yard"),
         ("bodega", "bodega|cellar|adega"), ("sotano", "sotano|basement|porao"), ("desvan", "desvan|buhardilla|attic|sotao"), ("vestidor", "vestidor|closet|dressing|trastero")]
SOBRA = set("luz luces lampara light lights lamp switch interruptor enchufe sensor temperatura temperature temp humedad humidity pir movimiento motion occupancy presencia contacto contact persiana "
            "cortina ventana window puerta porta door cover estado state de del la el en l1 l2 l3 techo principal on off battery bateria".split())
llano = lambda s: "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if unicodedata.category(c) != "Mn")


def tipo_de(nombre):
    n = llano(nombre)
    return next((t for t, r in TIPOS if re.search(r"(^|[\s_\-])(%s)" % r, n)), None)


def _cuarto(ap):
    """Nombre del cuarto de un aparato: su zona de HASS o, si no tiene, lo que dice su propio nombre."""
    if ap.get("zona"):
        return ap["zona"]
    for t in (ap.get("nombre"), ap["id"].split(".")[-1]):
        quedan = [p for p in re.split(r"[\s_\-.]+", str(t or "")) if p and llano(p) not in SOBRA and not p.isdigit()]
        if quedan and tipo_de(" ".join(quedan)):
            return " ".join(p for p in quedan if tipo_de(p)) or " ".join(quedan)
    return ""


def clase(ap):
    d, dc, u = ap["id"].split(".")[0], ap.get("clase") or "", ap.get("unidad") or ""
    if d in ("light", "switch", "fan", "input_boolean"):
        return "luz"
    if d == "binary_sensor":
        return {"motion": "pir", "occupancy": "pir", "presence": "pir", "door": "contacto", "window": "contacto", "opening": "contacto", "garage_door": "contacto"}.get(dc, "otro")
    if d == "cover":
        return "contacto"
    return "temp" if dc == "temperature" or "°" in u else "otro"


def _anillo(c, eps):
    c = cv2.approxPolyDP(c, eps, True)[:, 0, :].astype(float)
    return c if len(c) >= 3 else None


def _poligonos(mask, eps, minimo):
    cs, hs = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_NONE); out = []
    for i, c in enumerate(cs):
        if hs[0][i][3] >= 0 or cv2.contourArea(c) < minimo:
            continue
        a = _anillo(c, eps)
        if a is None:
            continue
        h = [_anillo(cs[j], eps) for j in range(len(cs)) if hs[0][j][3] == i and cv2.contourArea(cs[j]) > minimo]
        p = Polygon(a, [x for x in h if x is not None]).buffer(0)
        out += [g for g in getattr(p, "geoms", [p]) if g.area > minimo]
    return out


def _corte(zona, a, b, de_a=(), de_b=()):
    """El paso más corto que separa dos puntos de una misma zona (de esquina a la pared de enfrente)."""
    giro = lambda p, q: p[0] * q[1] - p[1] * q[0]
    pts = np.array(zona.exterior.coords)[:-1]; n = len(pts); s = np.sign(Polygon(pts).exterior.is_ccw - .5); mejor = None
    esquinas = [pts[i] for i in range(n) if s * giro(pts[i] - pts[i - 1], pts[(i + 1) % n] - pts[i]) < -20]
    minx, miny, maxx, maxy = zona.bounds; largo = maxx - minx + maxy - miny; dentro = zona.buffer(.6)
    for e in esquinas:
        rayos = [np.array(v, float) for v in ((1, 0), (-1, 0), (0, 1), (0, -1))] + [(q - e) / max(np.hypot(*(q - e)), 1e-6) for q in esquinas if np.hypot(*(q - e)) > 8]
        for v in rayos:
            if not zona.contains(Point(e + v * 3)):
                continue
            tramo = LineString([e + v * 1.2, e + v * largo]).intersection(zona)
            t = min(getattr(tramo, "geoms", [tramo]), key=lambda g: g.distance(Point(e)))
            if t.length < 8 or not dentro.contains(t):
                continue
            q = np.array(t.coords[-1]); partes = [g for g in split(zona, LineString([e - v * 2, q + v * 2])).geoms if g.area > 50]
            de = lambda p: next((i for i, g in enumerate(partes) if g.buffer(1).contains(p)), None)
            if len(partes) > 1 and de(a) != de(b):
                mal = sum(de(p) == de(b) for p in de_a) + sum(de(p) == de(a) for p in de_b); nota = (mal, round(t.length))
                if mejor is None or nota < mejor[0]:
                    mejor = (nota, partes)
    return mejor[1] if mejor else None


def _hojas(mask, red, u):
    """Puertas abiertas: rayas finas y cortas en diagonal respecto a las paredes. Devuelve [(bisagra, punta)] y la máscara sin ellas."""
    gordo = cv2.morphologyEx(mask, cv2.MORPH_OPEN, np.ones((max(3, int(7 * u)) | 1,) * 2, np.uint8)); fino = mask & (1 - cv2.dilate(gordo, np.ones((3, 3), np.uint8)))
    todas = cv2.HoughLinesP(fino * 255, 1, np.pi / 180, int(18 * u), minLineLength=34 * u, maxLineGap=5 * u)
    if todas is None:
        return [], mask
    seg = [np.array(s, float).reshape(-1)[:4] for s in todas]; largo = lambda s: math.hypot(s[2] - s[0], s[3] - s[1]); ang = lambda s: math.degrees(math.atan2(s[3] - s[1], s[2] - s[0])) % 180
    g = cv2.findContours(red, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]; c = cv2.approxPolyDP(max(g, key=cv2.contourArea), 3 * u, True)[:, 0, :].astype(float)
    rectas = [ang((*c[i - 1], *c[i])) for i in range(len(c)) if math.dist(c[i - 1], c[i]) > 60 * u] + [ang(s) for s in seg if largo(s) > 130 * u]
    dif = lambda a, b: min(abs(a - b), 180 - abs(a - b)); hojas = []; limpia = mask.copy()
    for s in sorted(seg, key=largo, reverse=True):
        if largo(s) > 120 * u or any(dif(ang(s), q) < 12 for q in rectas):
            continue
        cv2.line(limpia, tuple(int(v) for v in s[:2]), tuple(int(v) for v in s[2:]), 0, max(5, int(9 * u)))
        if all(min(math.dist(s[:2], h[0]), math.dist(s[:2], h[1])) > 30 * u for h in hojas):
            hojas.append((s[:2], s[2:]))
    return hojas, limpia


def _simple(o):
    """Números normales, para poder guardarlo como JSON."""
    if isinstance(o, dict):
        return {k: _simple(v) for k, v in o.items()}
    if isinstance(o, (list, tuple, np.ndarray)):
        return [_simple(v) for v in o]
    return o.item() if isinstance(o, np.generic) else o


def casa3d(img, aparatos, ancho=.28):
    """aparatos: [{id, x, y (0..1 sobre el dibujo), nombre, zona, clase, unidad}] → (plano, informe). plano None si no se ve claro."""
    H, W = img.shape[:2]; mask, corte, info = paredes(img, ancho)
    if mask is None:
        return None, dict(ok=False, motivo=info)
    u = min(W, H) / 1080; k = lambda v: max(3, int(round(v * u))) | 1
    hojas, _ = _hojas(info.pop("color_pared"), mask, u)
    # trozos sueltos que no llegan a tocar otra pared (hojas de puerta, manchas): fuera
    n, lab, st, _ = cv2.connectedComponentsWithStats(mask); g = 1 + int(np.argmax(st[1:, 4])); red = (lab == g).astype(np.uint8)
    cerca = cv2.dilate(red, np.ones((k(21), k(21)), np.uint8))
    for i in range(1, n):
        if i != g and (cerca & (lab == i)).sum() > 0 and cv2.minAreaRect(cv2.findNonZero((lab == i).astype(np.uint8)))[2] % 90 in (0, 90):
            red[lab == i] = 1
    gordo = cv2.morphologyEx(red, cv2.MORPH_OPEN, np.ones((k(7), k(7)), np.uint8)); fino = red & (1 - cv2.dilate(gordo, np.ones((3, 3), np.uint8)))
    muro = gordo | cv2.dilate(fino, np.ones((k(8), k(8)), np.uint8)) | red
    muro = cv2.morphologyEx(muro, cv2.MORPH_CLOSE, np.ones((k(15), k(15)), np.uint8))
    cs, _ = cv2.findContours(muro, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE); c = max(cs, key=cv2.contourArea); casa = np.zeros_like(muro); cv2.drawContours(casa, [c], -1, 1, -1)
    muro &= casa; x0, y0, a, b = cv2.boundingRect(c)
    # tamaño de verdad: una puerta de dentro mide unos 80 cm; si no se ven, por lo que suele medir un cuarto (60 unidades = 1 m)
    lejos = cv2.distanceTransform(casa, cv2.DIST_L2, 3); pasos = []
    for h_ in cv2.findContours(corte & casa, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0]:
        (cx, cy), l_, _ = cv2.minAreaRect(h_)
        if max(l_) > 22 * u and lejos[min(H - 1, int(cy)), min(W - 1, int(cx))] > 34 * u:
            pasos.append(max(l_))
    n_, _, sal_, _ = cv2.connectedComponentsWithStats(cv2.erode(casa & (1 - muro), np.ones((k(9), k(9)), np.uint8)))
    lados = [math.sqrt(s[4]) for s in sal_[1:] if s[4] > a * b * .008]
    if not lados:
        return None, dict(ok=False, motivo="se ven las paredes, pero no encierran cuartos")
    E = 49 / float(np.median(pasos)) if len(pasos) > 1 else 165 / float(np.median(lados)); E = min(max(E, 480 / a), 1700 / max(a, b))
    P = lambda x, y: ((x - x0) * E, (y - y0) * E)
    esc = lambda pol: Polygon([P(*q) for q in pol.exterior.coords], [[P(*q) for q in h.coords] for h in pol.interiors]).buffer(0)
    lista = lambda r: [[round(x, 1), round(y, 1)] for x, y in list(r.coords)[:-1]]
    muros = [esc(p) for p in _poligonos(muro, 2.2 * u, 40)]; per = esc(Polygon(_anillo(c, 2.2 * u)).buffer(0))
    libre = cv2.morphologyEx(casa & (1 - muro), cv2.MORPH_OPEN, np.ones((k(9), k(9)), np.uint8))
    zonas = [Polygon(esc(p).exterior) for p in _poligonos(libre, 2.2 * u, a * b * .004)]
    if not zonas:
        return None, dict(ok=False, motivo="se ven las paredes, pero no encierran cuartos")
    aps = []
    for q in aparatos:
        x, y = P(q["x"] * W, q["y"] * H); p = Point(x, y)
        if per.distance(p) > 40:
            continue
        aps.append(dict(q, x=x, y=y, k=clase(q), cuarto=_cuarto(q)))
    vistos = [[P(*q) for q in cv2.boxPoints(cv2.minAreaRect(c))] for c in cv2.findContours(corte & casa, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0] if cv2.contourArea(c) > 20 * u * u]
    avisos, unidos = [], []
    # si en una zona hay cuartos con nombres distintos (salón y pasillo sin puerta), se parte por el paso más estrecho
    for _ in range(12):
        hecho = False
        for z in zonas:
            luces = [q for q in aps if q["k"] == "luz" and z.buffer(2).contains(Point(q["x"], q["y"])) and q["cuarto"]]
            par = next(((p, q) for i, p in enumerate(luces) for q in luces[i + 1:] if llano(p["cuarto"]) != llano(q["cuarto"]) and {tipo_de(p["cuarto"]), tipo_de(q["cuarto"])} != {"salon", "comedor"}), None)
            partes = par and _corte(z, Point(par[0]["x"], par[0]["y"]), Point(par[1]["x"], par[1]["y"]), *[[Point(q["x"], q["y"]) for q in aps if q["cuarto"] and llano(q["cuarto"]) == llano(p["cuarto"]) and z.contains(Point(q["x"], q["y"]))] for p in par])
            if partes:
                zonas.remove(z); zonas += partes; hecho = True; break
        if not hecho:
            break
    # un trozo sin nombre que sigue a otro cuarto por un paso tan ancho como él mismo es el mismo cuarto (un pasillo que continúa)
    suelto = lambda z: not any(q["cuarto"] and z.buffer(2).contains(Point(q["x"], q["y"])) for q in aps)
    for z in [z for z in zonas if suelto(z)]:
        for v in vistos:
            paso = Polygon(v).buffer(8); l = sorted(math.dist(v[i], v[i + 1]) for i in (0, 1)); rec = [math.dist(p, q) for p, q in zip(z.minimum_rotated_rectangle.exterior.coords, list(z.minimum_rotated_rectangle.exterior.coords)[1:3])]
            otra = max((o for o in zonas if o is not z and o.intersects(paso)), key=lambda o: o.intersection(paso).area, default=None)
            if otra is not None and z.intersects(paso) and l[1] > min(rec) * .8:
                j = unary_union([z, otra, Polygon(v).buffer(8, join_style="mitre")]).buffer(0)
                if j.geom_type == "Polygon":
                    zonas = [o for o in zonas if o is not z and o is not otra] + [Polygon(j.exterior)]; unidos.append(v); break
    dentro = per.buffer(-14)                                    # los focos de la fachada y del porche no son de ningún cuarto
    fuera_ = [q for q in aps if q["k"] == "luz" and dentro.contains(Point(q["x"], q["y"])) and min(o.distance(Point(q["x"], q["y"])) for o in zonas) > 30]
    luces_ = [q for q in aparatos if clase(q) == "luz" and .04 < q["x"] < .96 and .04 < q["y"] < .96]; dentro_ = [q for q in aps if q["k"] == "luz" and q not in fuera_ and min(o.distance(Point(q["x"], q["y"])) for o in zonas) <= 30]
    if len(fuera_) > max(1, .2 * sum(q["k"] == "luz" for q in aps)) or len(dentro_) < .5 * len(luces_):
        if ancho < .3:                                          # puede faltar por cerrar un garaje o un paso muy ancho
            return casa3d(img, aparatos, .45)
        return None, dict(ok=False, motivo="hay cuartos con luces que no se ven cerrados en el dibujo")
    avisos += [f"No veo cerrado el cuarto de «{q.get('nombre') or q['id']}»." for q in fuera_]
    zonas.sort(key=lambda z: (z.centroid.x, z.centroid.y)); salas = []
    for q in aps:
        q["sala"] = min(range(len(zonas)), key=lambda i: zonas[i].distance(Point(q["x"], q["y"])))
    for i, z in enumerate(zonas):
        v = Counter()
        for q in aps:
            if q["sala"] == i and q["cuarto"] and z.distance(Point(q["x"], q["y"])) < 22:
                v[q["cuarto"]] += 3 if q["k"] == "luz" else 1
        noms = [n for n, _ in v.most_common()]; tipos = {tipo_de(n) for n in noms}; nombre = noms[0] if noms else ""
        if {"salon", "comedor"} <= tipos:
            nombre, t = "Salón-comedor", "salon"
        else:
            t = tipo_de(nombre) or "otra_estancia"
        if not nombre:
            avisos.append(f"Hay un cuarto sin nombre ({len(salas) + 1}): ponle el suyo.")
        salas.append(dict(grupo="estancias", tipo=t, nombre=(nombre[:1].upper() + nombre[1:]) or f"Cuarto {len(salas) + 1}", id=f"estancia_{i}", contorno=lista(z.exterior), huecos=[], **({"tiles": [lista(z.exterior)]} if t in ("cocina", "bano", "lavadero") else {})))
    # ventanas y puertas: donde HASS tiene un sensor pegado a la pared de fuera
    borde = per.exterior; tramos = [LineString(borde.coords[i:i + 2]) for i in range(len(borde.coords) - 1)]; aber, huecos = [], []
    dibujados = []
    for v in vistos:
        v = np.array(v); a0, b0 = v[1] - v[0], v[2] - v[1]; l, g = (a0, b0) if np.hypot(*a0) > np.hypot(*b0) else (b0, a0); largo, c0 = float(np.hypot(*l)), v.mean(0)
        ang = math.atan2(l[1], l[0]); ang = (ang + math.pi / 2) % math.pi - math.pi / 2; d = np.array([math.cos(ang), math.sin(ang)]) * largo / 2
        dibujados.append(dict(c=c0, largo=largo, ang=ang, d=d, fuera=per.exterior.distance(Point(c0)) < 16, puerta=False))
        if largo > 260 or largo < (36 if dibujados[-1]["fuera"] else 22):
            dibujados.pop()
    for q in [q for q in aps if q["k"] == "contacto"]:
        cerca_ = min((v for v in dibujados if v["fuera"]), key=lambda v: math.dist(v["c"], (q["x"], q["y"])), default=None)
        if cerca_ and math.dist(cerca_["c"], (q["x"], q["y"])) < cerca_["largo"] / 2 + 45:
            es = llano(q.get("nombre")); cerca_["puerta"] = q["puerta"] = bool(re.search("puerta|door|porta", es)) and not re.search("persiana|ventana|window", es); q["x"], q["y"] = cerca_["c"]; q["ya"] = True
    for v in dibujados:
        linea = LineString([v["c"] - v["d"], v["c"] + v["d"]]); huecos.append(linea.buffer(11, cap_style="flat")); x, y = v["c"]
        if any(math.dist(v["c"], np.mean(w_, 0)) < 3 for w_ in unidos):
            continue
        if v["fuera"] and not v["puerta"]:
            aber.append(dict(grupo="aberturas", tipo="ventana", contorno=lista(linea.buffer(5, cap_style="flat").exterior), huecos=[], rect=[x, y, v["largo"], 10, math.degrees(v["ang"])]))
        elif v["largo"] < 75:
            p0, p1 = v["c"] - v["d"], v["c"] + v["d"]
            aber.append(dict(grupo="aberturas", tipo="puerta", marco=True, apertura=0 if v["fuera"] else 45, contorno=[list(p0), list(p1), list(p1), list(p0)], huecos=[], rect=[x, y, v["largo"], 6, math.degrees(v["ang"])]))
    for q in [q for q in aps if q["k"] == "contacto" and not q.get("ya")]:
        p = Point(q["x"], q["y"]); t = min((t for t in tramos if t.length > 45), key=lambda t: t.distance(p), default=None)
        if t is None or t.distance(p) > 55:
            avisos.append(f"No sé en qué pared va «{q.get('nombre') or q['id']}»."); continue
        (ax, ay), (bx, by) = t.coords; ang = math.atan2(by - ay, bx - ax); puerta = bool(re.search(r"puerta|door|entrada|porta", llano(q.get("nombre")))) and not re.search("persiana|ventana|window", llano(q.get("nombre")))
        largo = min(54 if puerta else 86, t.length - 16); s = min(max(t.project(p), largo / 2 + 8), t.length - largo / 2 - 8); m = t.interpolate(s)
        cen = 5                                                         # el eje de la pared
        for sg in (1, -1):                                              # hacia dentro de la casa
            c0 = Point(m.x - math.sin(ang) * cen * sg, m.y + math.cos(ang) * cen * sg)
            if per.contains(c0):
                break
        dx, dy = math.cos(ang) * largo / 2, math.sin(ang) * largo / 2; linea = LineString([(c0.x - dx, c0.y - dy), (c0.x + dx, c0.y + dy)])
        huecos.append(linea.buffer(11, cap_style="flat")); caja = linea.buffer(5 if not puerta else .1, cap_style="flat"); grados = math.degrees(ang)
        if grados > 90 or grados <= -90:
            grados -= math.copysign(180, grados)
        aber.append(dict(grupo="aberturas", tipo="puerta" if puerta else "ventana", contorno=lista(caja.exterior), huecos=[], rect=[c0.x, c0.y, largo, 6 if puerta else 10, grados], **({"marco": True, "apertura": 0} if puerta else {})))
        q["x"], q["y"], q["puerta"] = c0.x, c0.y, puerta
    # puertas de dentro: donde el dibujo enseña una hoja abierta
    for h0, h1 in hojas:
        a0, a1 = np.array(P(*h0)), np.array(P(*h1)); mejor = None
        for z in zonas:
            cc = np.array(z.exterior.coords)
            for i in range(len(cc) - 1):
                l = LineString(cc[i:i + 2])
                if l.length > 45:
                    for bis, pun in ((a0, a1), (a1, a0)):
                        d = l.distance(Point(bis))
                        if d < 34 and l.distance(Point(pun)) > d + 8 and (mejor is None or d < mejor[0]):
                            mejor = (d, l, bis, pun)
        if mejor is None or per.exterior.distance(mejor[1].interpolate(mejor[1].project(Point(mejor[2])))) < 14:
            continue
        d, l, bis, pun = mejor; (ax, ay), (bx, by) = l.coords; v = np.array([bx - ax, by - ay]) / l.length; s0 = l.project(Point(bis)); sg = 1 if np.dot(pun - bis, v) > 0 else -1
        ancho = min(max(float(np.hypot(*(pun - bis))) * 1.05, 40), 54); s0 = min(max(s0, 5 if sg > 0 else ancho + 5), l.length - (ancho + 5 if sg > 0 else 5))
        nor = np.array([-v[1], v[0]]); nor = nor if not Point(l.interpolate(s0).x + nor[0] * 6, l.interpolate(s0).y + nor[1] * 6).within(unary_union(zonas)) else -nor
        q0 = np.array(l.interpolate(s0).coords[0]) + nor * 3.2; q1 = q0 + v * sg * ancho; linea = LineString([q0, q1]); huecos.append(linea.buffer(9, cap_style="flat"))
        giro = 45
        lado = (v[0] * sg) * (pun - bis)[1] - (v[1] * sg) * (pun - bis)[0]
        aber.append(dict(grupo="aberturas", tipo="puerta", marco=True, apertura=giro if lado > 0 else -giro, huecos=[], contorno=[list(q0), list(q1), list(q1), list(q0)],
                         rect=[float((q0[0] + q1[0]) / 2), float((q0[1] + q1[1]) / 2), ancho, 6, math.degrees(math.atan2(q0[1] - q1[1], q0[0] - q1[0]))]))
    pared = unary_union(muros).difference(unary_union(huecos)) if huecos else unary_union(muros)
    walls = [[lista(g.exterior), *map(lista, g.interiors)] for g in getattr(pared, "geoms", [pared]) if g.area > 12]
    if not any(q["k"] == "luz" for q in aps):
        avisos.append("El Floorplan no tiene luces colocadas.")
    # paredes de fuera altas al fondo (las que tapan se quitan solas al girar)
    altas = []
    for t in tramos:
        (ax, ay), (bx, by) = t.coords; nx, ny = (by - ay) / t.length, -(bx - ax) / t.length
        if per.contains(Point(t.centroid.x + nx * 3, t.centroid.y + ny * 3)):
            nx, ny = -nx, -ny
        g = t.buffer(10, cap_style="square").intersection(per).difference(unary_union(huecos))
        altas += [dict(rings=[lista(h.exterior)], fuera=[round(nx, 3), round(ny, 3)]) for h in getattr(g, "geoms", [g]) if h.area > 12]
    base = [lista(per.exterior)]; alto = int(max(y for _, y in base[0])) + 20
    plano = dict(ancho=int(max(x for x, _ in base[0])) + 20, alto=alto, unidad="px", metodo="floorplan_hass", perimetro=base[0], base=base, altas=altas, walls3d=walls, avisos=avisos,
                 elementos=salas + [dict(grupo="estructura", tipo="muro", contorno=w[0], huecos=w[1:], rings=w) for w in walls] + aber,
                 luces_propuestas=[dict(id=q["id"], entidad=q["id"], estancia=q["sala"], estanciaId=f"estancia_{q['sala']}", x=round(q["x"], 1), y=round(q["y"], 1), on=False) for q in aps if q["k"] == "luz"],
                 etiquetas=[dict(id=q["id"], clase=q["k"], x=round(q["x"], 1), y=round(q["y"], 1), sala=q["sala"], puerta=bool(q.get("puerta"))) for q in aps if q["k"] in ("temp", "pir", "contacto")])
    return _simple(plano), dict(ok=True, nota=info["nota"], cuartos=[(s["nombre"], s["tipo"]) for s in salas], ventanas=sum(e["tipo"] == "ventana" for e in aber), puertas=sum(e["tipo"] == "puerta" for e in aber), avisos=avisos)


def furnish(plan,only=None,layout=None,fixed=()):
    """Fit each footprint inside its own free area, reserving room for circulation."""
    furniture,lights=[],[]
    height,width=plan["alto"],plan["ancho"]
    pieces={
        "dormitorio":[("cama",121,70),("armario",75,44)],
        "salon":[("sofa",99,66),("mesa",83,54),("planta",23,16)],
        "comedor":[("mesa",104,60)],
        "cocina":[("encimera",98,55),("placa",33,20)],
        "lavadero":[("lavadora",32,20),("armario",64,30)],
        "bano":[("lavabo",38,20),("inodoro",31,18)],
        "despacho":[("mesa",78,48)],
        "terraza":[("planta",38,15)],
        "jardin":[("planta",45,22),("invernadero",85,48)],"patio":[("planta",38,18)],
        "piscina":[("piscina",110,55)],"garaje":[("coche",110,65)],"invernadero":[("invernadero",92,54)],"garaje":[("coche",110,65)],"jardin":[("planta",45,22),("invernadero",85,48)],
        "bodega":[("armario",75,40)],"sotano":[("mesa",83,45)],
        "desvan":[("armario",75,40)],"vestidor":[("armario",75,40)]
    }
    flat={"televisor":.28,"coche":.54,"piscina":.68,"armario":.26,"encimera":.24,"lavabo":.58}
    solids=np.zeros((height,width),np.uint8)
    for s in plan["elementos"]:
        if s["grupo"]=="estructura":
            cv2.fillPoly(solids,[np.int32(s["contorno"])],1)
            for hole in s["huecos"]:
                cv2.fillPoly(solids,[np.int32(hole)],0)
    near_wall=cv2.dilate(solids,np.ones((9,9),np.uint8))
    for idx,room in enumerate(plan["elementos"]):
        if room["grupo"]!="estancias" or (only is not None and idx!=only):
            continue
        free=np.zeros((height,width),np.uint8)
        cv2.fillPoly(free,[np.int32(room["contorno"])],1)
        edge=free-cv2.erode(free,np.ones((3,3),np.uint8))
        passages=edge & (1-near_wall)
        free[cv2.dilate(passages,np.ones((39,39),np.uint8))>0]=0
        free=cv2.erode(free,np.ones((7,7),np.uint8),borderValue=0)
        x0,y0,w,h=cv2.boundingRect(np.int32(room["contorno"]))
        for piece in fixed:
            a=np.radians(piece["angle"])
            center=np.array([piece["x"],piece["y"]],float)
            side=piece["lado"]
            depth=side*.17 if piece.get("conjuntoTV") else side*.9
            if piece.get("conjuntoTV"):
                center+=np.array([-np.sin(a),np.cos(a)])*depth/2
            rect=(tuple(map(float,center)),(side+10,depth+10),piece["angle"])
            cv2.fillPoly(free,[np.int32(cv2.boxPoints(rect))],0)
        if len(fixed)>1:
            cv2.line(free,(fixed[0]["x"],fixed[0]["y"]),(fixed[1]["x"],fixed[1]["y"]),0,66)
        local=free[y0:y0+h,x0:x0+w]
        room_area=int(free.sum())
        for kind,desired,minimum in (layout if layout is not None else pieces.get(room["tipo"],[])):
            if kind=="coche" and room_area<11500: 
                continue
            if kind=="piscina" and room_area<8500:
                continue
            if kind=="invernadero" and room_area<5000:
                continue
            ratio=flat.get(kind,1)
            for size in range(desired,minimum-1,-4):
                thick=round(size*ratio)
                options=[]
                for turn in ([0,90] if ratio<1 else [0]):
                    a,b=(size,thick) if not turn else (thick,size)
                    fit=cv2.erode(local,np.ones((b+3,a+3),np.uint8),borderValue=0)
                    ys,xs=np.where(fit)
                    if len(xs)==0:
                        continue
                    if kind=="sofa":
                        cost=(w-xs)+.4*abs(ys-h*.72)
                    elif kind=="cama":
                        cost=xs+.65*abs(ys-h*.51)
                    elif kind=="mesa":
                        cost=ys+.4*abs(xs-w*.30)
                    elif kind in ("armario","inodoro"):
                        cost=(w-xs)+.4*ys
                    else:
                        cost=ys+.3*xs
                    if kind in ("encimera","lavabo","armario","placa","lavadora","inodoro"):
                        # Prefer broad contact along a solid wall, away from openings.
                        edges=cv2.dilate(solids,np.ones((15,15),np.uint8))
                        values=edges[y0:y0+h,x0:x0+w]
                        along_x=cv2.boxFilter(values.astype("float32"),-1,(a,1))
                        along_y=cv2.boxFilter(values.astype("float32"),-1,(1,b))
                        horizontal=np.maximum(along_x[ys-b//2,xs],along_x[ys+b//2,xs])
                        vertical=np.maximum(along_y[ys,xs-a//2],along_y[ys,xs+a//2])
                        contact=np.maximum(horizontal*a,vertical*b)/max(a,b)
                        cost=cost+250*(1-contact)
                    n=cost.argmin()
                    options.append((cost[n],int(xs[n]),int(ys[n]),a,b,turn))
                if not options:
                    continue
                _,x,y,a,b,turn=min(options)
                angle={"cama":-90,"sofa":90}.get(kind,turn)
                furniture.append(dict(tipo=kind,x=x+x0,y=y+y0,lado=size,angle=angle,estancia=idx))
                cv2.rectangle(local,(x-a//2-5,y-b//2-5),(x+a//2+5,y+b//2+5),0,-1)
                break
        _,radius,_,(x,y)=cv2.minMaxLoc(cv2.distanceTransform(free,cv2.DIST_L2,5))
        if radius<4:
            cv2.fillPoly(free,[np.int32(room["contorno"])],1)
            _,_,_,(x,y)=cv2.minMaxLoc(cv2.distanceTransform(free,cv2.DIST_L2,5))
        lights.append(dict(id=f"luz_{idx}",estancia=idx,x=x,y=y,entidad=None,nombre=room.get("nombre",""),estanciaId=room["id"],on=True))
    plan.update(luces_propuestas=lights,muebles_propuestos=furniture)


# ------------------------------------------------------------------ la tarjeta del panel

def _dibujo(url: str):
    base = (config.DATOS / "local").resolve()
    if not str(url or "").startswith("/local/"):
        raise ValueError("el dibujo del Floorplan no está guardado en la casa")
    f = (base / unquote(url[len("/local/"):].split("?")[0])).resolve()
    if base not in f.parents or not f.is_file():
        raise ValueError(f"falta el dibujo del Floorplan ({f.name})")
    datos = f.read_bytes()
    if f.suffix.lower() == ".svg":
        try:
            import cairosvg

            datos = cairosvg.svg2png(bytestring=datos, url=str(f), output_width=1920)
        except (ImportError, OSError):                               # sin Cairo (Windows): la foto que lleva dentro el SVG
            fotos = re.findall(rb"data:image/(?:png|jpe?g|webp);base64,([A-Za-z0-9+/=\s]+)", datos)
            if not fotos:
                raise ValueError("este equipo no puede abrir dibujos SVG") from None
            datos = base64.b64decode(max(fotos, key=len))
    img = cv2.imdecode(np.frombuffer(datos, np.uint8), cv2.IMREAD_UNCHANGED)
    if img is None:
        raise ValueError("no puedo abrir el dibujo del Floorplan")
    if img.ndim == 2:
        img = cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)
    if img.dtype != np.uint8:
        img = (img / 257).astype(np.uint8)
    if img.shape[2] == 4:                                            # lo transparente, como fondo liso
        t = img[:, :, 3:].astype(np.float32) / 255
        visto = img[:, :, :3][img[:, :, 3] > 128]; claro = len(visto) and np.median(visto) > 200 and np.percentile(visto, 8) > 110      # líneas claras: sobre oscuro
        img = (img[:, :, :3] * t + (45 if claro else 255) * (1 - t)).astype(np.uint8)
    if max(img.shape[:2]) > 2400:
        e = 2400 / max(img.shape[:2])
        img = cv2.resize(img, None, fx=e, fy=e, interpolation=cv2.INTER_AREA)
    return img


def _anterior(nombre):
    try:
        return json.loads((config.DATOS / "anterior" / nombre).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []


def _aparatos(tarjeta: dict, estados: dict | None = None) -> list[dict]:
    ents = {e.get("entity_id"): e for e in _anterior("entidades.json") if isinstance(e, dict)}
    aps = {d.get("id"): d for d in _anterior("aparatos.json") if isinstance(d, dict)}
    zonas = {z.get("id") or z.get("area_id"): z.get("name") for z in _anterior("zonas.json") if isinstance(z, dict)}
    sabe = {s.get("entity_id"): (s.get("attributes") or {}) for s in _anterior("estados.json") if isinstance(s, dict)}
    vistos, out = set(), []

    def tanto(v):
        m = re.fullmatch(r"\s*(-?[\d.]+)\s*%\s*", str(v or ""))
        return float(m[1]) / 100 if m else None

    def mira(els):
        for e in els or []:
            if not isinstance(e, dict):
                continue
            if e.get("type") == "conditional":
                mira(e.get("elements"))
                continue
            i, st = e.get("entity"), e.get("style") if isinstance(e.get("style"), dict) else {}
            x, y = tanto(st.get("left")), tanto(st.get("top"))
            if not isinstance(i, str) or "." not in i or i in vistos or x is None or y is None:
                continue
            if e.get("type") == "image" and (tanto(st.get("width")) or 1) > .25:        # capas de luz a tamaño de la casa
                continue
            vistos.add(i)
            r, a, vivo = ents.get(i) or {}, sabe.get(i) or {}, (estados or {}).get(i) or {}
            va, ap = vivo.get("attrs") or {}, aps.get(r.get("device_id")) or {}
            out.append(dict(id=i, x=x, y=y, nombre=vivo.get("nombre") or r.get("name") or a.get("friendly_name") or r.get("original_name") or e.get("title") or "",
                            zona=zonas.get(r.get("area_id") or ap.get("area_id")) or "",
                            clase=va.get("device_class") or a.get("device_class") or r.get("device_class") or r.get("original_device_class"),
                            unidad=va.get("unit_of_measurement") or a.get("unit_of_measurement") or r.get("unit_of_measurement")))
    mira(tarjeta.get("elements"))
    # una zona general («Casa», «Planta baja»): sus aparatos nombran cuartos distintos, así que no es el nombre de ninguno
    for z in {o["zona"] for o in out if o["zona"]}:
        suyos = [o for o in out if o["zona"] == z]
        if not tipo_de(z) and len({tipo_de(_cuarto({**o, "zona": ""})) for o in suyos} - {None}) > 1:
            for o in suyos:
                o["zona"] = ""
    return out


def crear(tarjeta: dict, estados: dict | None = None) -> dict:
    """Pasa un Floorplan a 3D. No cambia la tarjeta: quien llama le pone la «url» en ver3d si quiere."""
    try:
        plano, info = casa3d(_dibujo(tarjeta.get("image")), _aparatos(tarjeta, estados))
    except ValueError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - un dibujo raro no puede tumbar la importación
        return {"ok": False, "error": f"no he podido con este dibujo ({type(exc).__name__})"}
    if plano is None:
        return {"ok": False, "error": info["motivo"]}
    luces = plano["luces_propuestas"]
    furnish(plano)
    plano["luces_propuestas"] = luces
    despachos = {i for i, s in enumerate(plano["elementos"]) if s["tipo"] == "despacho"}
    for m in plano["muebles_propuestos"]:
        if m["tipo"] == "mesa" and m["estancia"] in despachos:
            m.update(tipo="escritorio", color="#8a5a35")
    texto = json.dumps(_simple(plano), ensure_ascii=False, separators=(",", ":"))
    nombre = hashlib.sha1(texto.encode()).hexdigest()[:12]
    d = config.DATOS / "local" / "plano3d"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{nombre}.json").write_text(texto, encoding="utf-8")
    return {"ok": True, "url": f"/plano3d.html?p={nombre}", "avisos": info["avisos"], "cuartos": len(info["cuartos"])}
