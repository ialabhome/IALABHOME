"""Ajustes del Floorplan en 3D: guardar lo que se cambia y hacer obra (paredes, puertas, ventanas y cuartos).

  guardar(id, plano)  → deja el plano en datos/local/plano3d/<id>.json; la primera vez guarda aparte cómo salió.
  volver(id, cual)    → «original» (como salió) o «anterior» (lo guardado antes de la última vez).
  obra(plano, op)     → devuelve el plano con esa obra hecha. No guarda nada: guarda quien lo pide.
"""
from __future__ import annotations

import copy
import json
import math
import re

import numpy as np
from shapely.geometry import LineString, Point, Polygon
from shapely.ops import unary_union

from . import config

HUECOS = {"puerta", "ventana"}


class NoSePuede(ValueError):
    pass


def _ruta(id_: str, cual: str = ""):
    if not re.fullmatch(r"[a-f0-9]{6,40}", str(id_ or "")):
        raise NoSePuede("ese 3D no existe")
    return config.DATOS / "local" / "plano3d" / (id_ + cual + ".json")


def _revisa(o, hondo=0):
    """Solo datos normales: números de verdad, textos cortos y nada desmesurado."""
    if hondo > 12:
        raise NoSePuede("el plano no es válido")
    if isinstance(o, dict):
        for k, v in o.items():
            _revisa(k, hondo + 1), _revisa(v, hondo + 1)
    elif isinstance(o, list):
        if len(o) > 6000:
            raise NoSePuede("el plano es demasiado grande")
        for v in o:
            _revisa(v, hondo + 1)
    elif isinstance(o, float) and not math.isfinite(o) or isinstance(o, str) and len(o) > 400:
        raise NoSePuede("el plano no es válido")


def _valido(plano):
    if not isinstance(plano, dict) or not all(isinstance(plano.get(k), list) for k in ("elementos", "walls3d", "luces_propuestas", "etiquetas", "muebles_propuestos", "perimetro")):
        raise NoSePuede("el plano no es válido")
    _revisa(plano)
    n = sum(e.get("grupo") == "estancias" for e in plano["elementos"])
    if not n or any(e.get("grupo") != "estancias" for e in plano["elementos"][:n]):
        raise NoSePuede("el plano se queda sin cuartos")
    ids = [q["id"] for q in plano["luces_propuestas"] + plano["etiquetas"]]
    if len(ids) != len(set(ids)):
        raise NoSePuede("hay un aparato puesto dos veces")
    if any(not 0 <= int(q[k]) < n for l, k in (("luces_propuestas", "estancia"), ("etiquetas", "sala"), ("muebles_propuestos", "estancia")) for q in plano[l]):
        raise NoSePuede("hay algo colocado en un cuarto que ya no existe")
    return plano


def _escribe(f, texto):
    t = f.with_suffix(".nuevo")
    t.write_text(texto, encoding="utf-8")
    t.replace(f)


def guardar(id_: str, plano: dict) -> dict:
    f = _ruta(id_)
    if not f.is_file():
        raise NoSePuede("ese 3D no existe")
    texto, antes = json.dumps(_valido(plano), ensure_ascii=False, separators=(",", ":")), f.read_text(encoding="utf-8")
    if not _ruta(id_, ".original").is_file():
        _escribe(_ruta(id_, ".original"), antes)
    if antes != texto:
        _escribe(_ruta(id_, ".anterior"), antes)
        _escribe(f, texto)
    return {"ok": True}


def volver(id_: str, cual: str) -> dict:
    if cual not in ("original", "anterior"):
        raise NoSePuede("no sé a cuál volver")
    f = _ruta(id_, "." + cual)
    if not f.is_file():
        raise NoSePuede("todavía no has cambiado nada")
    plano = json.loads(f.read_text(encoding="utf-8"))
    guardar(id_, plano)
    return {"ok": True, "plano": plano}


# ---------------------------------------------------------------- la obra
def _anillo(r):
    return [[round(x, 1), round(y, 1)] for x, y in list(r.coords)[:-1]]


def _partes(g, minimo=0.0):
    return [p for p in getattr(g, "geoms", [g]) if p.geom_type == "Polygon" and p.area > minimo]


def _pol(e):
    return Polygon(e["contorno"], e.get("huecos") or []).buffer(0)


def _caja(rect, gordo, mas=0.0):
    x, y, largo, _, ang = rect
    dx, dy = math.cos(math.radians(ang)) * (largo / 2 + mas), math.sin(math.radians(ang)) * (largo / 2 + mas)
    return LineString([(x - dx, y - dy), (x + dx, y + dy)]).buffer(gordo / 2, cap_style="flat")


class _Casa:
    def __init__(self, plano):
        self.p = copy.deepcopy(plano)
        e = self.p["elementos"]
        self.salas = [x for x in e if x.get("grupo") == "estancias"]
        self.huecos = [x for x in e if x.get("grupo") == "aberturas"]
        self.otros = [x for x in e if x.get("grupo") not in ("estancias", "aberturas", "estructura")]
        self.muro = unary_union([Polygon(w[0], w[1:]).buffer(0) for w in self.p["walls3d"]])
        self.per = Polygon(self.p["perimetro"]).buffer(0)
        self.rehacer = False                                    # las paredes altas del fondo

    # ---- cosas pequeñas
    def nueva(self, pol, tipo="otra_estancia"):
        usados = {s.get("nombre") for s in self.salas}
        n = next(i for i in range(1, 999) if f"Cuarto {i}" not in usados)
        ids = {s.get("id") for s in self.salas}
        self.salas.append(dict(grupo="estancias", tipo=tipo, nombre=f"Cuarto {n}", id=next(f"estancia_{i}" for i in range(999) if f"estancia_{i}" not in ids), contorno=_anillo(pol.exterior), huecos=[]))

    def forma(self, s, pol):
        s["contorno"], s["huecos"] = _anillo(pol.exterior), []
        if s.get("tiles"):
            s["tiles"] = [s["contorno"]]
        s.pop("vistaInterior", None)

    def grosor(self, x, y, nor):
        """(centro, grueso) de la pared que cruza por ahí."""
        corte = LineString([(x - nor[0] * 30, y - nor[1] * 30), (x + nor[0] * 30, y + nor[1] * 30)]).intersection(self.muro)
        t = [g for g in getattr(corte, "geoms", [corte]) if g.geom_type == "LineString" and g.length > .5]
        t = min(t, key=lambda g: g.distance(Point(x, y)), default=None)
        if t is None or t.distance(Point(x, y)) > 3:
            return None
        if t.length > 26:                                       # en una esquina: a lo largo de la otra pared
            return (x + nor[0] * 4, y + nor[1] * 4), 8.0
        return t.interpolate(.5, normalized=True).coords[0], t.length

    # ---- lo que se puede hacer
    def pared(self, a, b, grosor=6.0, **_):
        a, b = [np.array(q, float) for q in (a, b)]; grosor = min(max(float(grosor), 3), 24)
        if math.dist(a, b) < 10:
            raise NoSePuede("esa pared es demasiado corta")
        ptos = []
        for q, o in ((a, b), (b, a)):                           # si casi toca otra pared, llega hasta ella
            d = self.muro.distance(Point(q))
            if 0 < d < 16:
                v = (q - o) / math.dist(q, o); q = q + v * (d + 3)
            ptos.append(q)
        linea = LineString(ptos).buffer(grosor / 2, cap_style="square"); antes = self.per
        self.muro = unary_union([self.muro, linea])
        cerrado = unary_union([self.muro, *[_caja(h["rect"], 9, 1) for h in self.huecos]]).buffer(.6, join_style="mitre")
        lleno = unary_union([antes, *[Polygon(g.exterior) for g in _partes(cerrado) if g.distance(antes) < 1]]).buffer(0)
        lleno = max(_partes(lleno), key=lambda g: g.area)
        if lleno.area > antes.area + 60:
            self.per, self.rehacer = Polygon(lleno.exterior), True
            for g in _partes(self.per.difference(antes.buffer(1)).difference(self.muro).buffer(-2).buffer(2), 500):
                self.nueva(g.simplify(.6))
        for s in list(self.salas):
            pol = _pol(s)
            if not pol.intersects(linea):
                continue
            t = sorted(_partes(pol.difference(linea.buffer(.3)), 260), key=lambda g: -g.area)
            if len(t) > 1:
                self.forma(s, t[0].simplify(.4))
                for g in t[1:]:
                    self.nueva(g.simplify(.4), s["tipo"] if s["tipo"] in ("pasillo",) else "otra_estancia")

    def borra(self, a, b, **_):
        a, b = [np.array(q, float) for q in (a, b)]
        if math.dist(a, b) < 4:
            raise NoSePuede("pasa por encima de la pared que quieres quitar")
        zona = LineString([a, b]).buffer(9, cap_style="flat"); fuera = self.muro.intersection(zona)
        if fuera.is_empty or fuera.area < 12:
            raise NoSePuede("ahí no hay pared")
        self.muro = self.muro.difference(zona)
        self.huecos = [h for h in self.huecos if not zona.contains(Point(h["rect"][:2]))]
        suelo = fuera.buffer(1.2).intersection(self.per)
        s = max(self.salas, key=lambda s: _pol(s).buffer(1.5).intersection(suelo).area)
        j = unary_union([_pol(s), suelo]).buffer(1, join_style="mitre").buffer(-1, join_style="mitre")
        self.forma(s, max(_partes(j), key=lambda g: g.area))
        self.p["altas"] = [dict(q, rings=[_anillo(g.exterior)]) for q in self.p.get("altas") or [] for g in _partes(Polygon(q["rings"][0]).buffer(0).difference(zona), 12)]

    def hueco(self, tipo="puerta", x=0, y=0, ancho=0, apertura=None, color=None, **_):
        if tipo not in HUECOS:
            raise NoSePuede("eso no es una puerta ni una ventana")
        p = Point(float(x), float(y)); ancho = min(max(float(ancho or (48 if tipo == "puerta" else 80)), 20), 320); mejor = None
        for g in _partes(self.muro):
            for r in (g.exterior, *g.interiors):
                c = list(r.coords)
                for i in range(len(c) - 1):
                    l = LineString(c[i:i + 2])
                    if l.length > 11:
                        d = l.distance(p) - min(l.length, 60) * .01
                        if mejor is None or d < mejor[0]:
                            mejor = (d, l)
        if mejor is None or mejor[1].distance(p) > 26:
            raise NoSePuede("pincha encima de una pared")
        (ax, ay), (bx, by) = mejor[1].coords; v = np.array([bx - ax, by - ay]) / mejor[1].length; nor = np.array([-v[1], v[0]])
        m = mejor[1].interpolate(mejor[1].project(p)); g = self.grosor(m.x, m.y, nor)
        if g is None:
            raise NoSePuede("pincha encima de una pared")
        (cx, cy), gordo = g; ang = (math.degrees(math.atan2(v[1], v[0])) + 90) % 180 - 90
        rect = [round(cx, 1), round(cy, 1), round(ancho, 1), 6 if tipo == "puerta" else 10, round(ang, 1)]; caja = _caja(rect, gordo + 2)
        if any(_caja(h["rect"], 8).intersects(_caja(rect, 8)) for h in self.huecos):
            raise NoSePuede("ahí ya hay una puerta o una ventana")
        if caja.intersection(self.muro).area < .72 * ancho * gordo or LineString([(cx - v[0] * (ancho / 2 + 2), cy - v[1] * (ancho / 2 + 2)), (cx + v[0] * (ancho / 2 + 2), cy + v[1] * (ancho / 2 + 2))]).difference(self.muro.buffer(1)).length > 3:
            raise NoSePuede("no cabe en esa pared: hazla más estrecha")
        self.muro = self.muro.difference(caja); fuera = self.per.exterior.distance(Point(cx, cy)) < 14
        dx, dy = math.cos(math.radians(ang)) * ancho / 2, math.sin(math.radians(ang)) * ancho / 2
        if tipo == "puerta":
            h = dict(grupo="aberturas", tipo="puerta", marco=True, apertura=float(apertura) if apertura is not None else 0 if fuera else 45, huecos=[], contorno=[[cx - dx, cy - dy], [cx + dx, cy + dy], [cx + dx, cy + dy], [cx - dx, cy - dy]])
            if color:
                h["color"] = str(color)[:9]
        else:
            h = dict(grupo="aberturas", tipo="ventana", contorno=_anillo(_caja(rect, 10).exterior), huecos=[])
        self.huecos.append(dict(h, rect=rect)); self.rehacer |= fuera

    def quita_hueco(self, n, **_):
        h = self._hueco(n); x, y, largo, _, ang = h["rect"]; v = np.array([math.cos(math.radians(ang)), math.sin(math.radians(ang))]); nor = (-v[1], v[0]); g = None
        for sg in (1, -1):
            g = g or self.grosor(*(np.array([x, y]) + v * sg * (largo / 2 + 4)), nor)
        self.huecos.remove(h); gordo = g[1] if g else 8
        self.muro = unary_union([self.muro, _caja(h["rect"], gordo, 1.5)]).buffer(.3, join_style="mitre").buffer(-.3, join_style="mitre")
        self.rehacer |= self.per.exterior.distance(Point(x, y)) < 14

    def cambia_hueco(self, n, **q):
        h = self._hueco(n); r = h["rect"]
        q = {**dict(tipo=h["tipo"], x=r[0], y=r[1], ancho=r[2], apertura=h.get("apertura"), color=h.get("color")), **q}
        if h["tipo"] != q["tipo"]:
            q["apertura"] = None
        self.quita_hueco(n); self.hueco(**q); self.huecos.insert(int(n), self.huecos.pop())
        nuevo = self.huecos[int(n)]["rect"]
        if math.cos(math.radians(nuevo[4] - r[4])) < -.05:       # la bisagra sigue en el lado en que estaba
            nuevo[4] = round(nuevo[4] + 180, 1)

    def _hueco(self, n):
        if not 0 <= int(n) < len(self.huecos):
            raise NoSePuede("esa puerta ya no está")
        return self.huecos[int(n)]

    def _sala(self, n):
        if not 0 <= int(n) < len(self.salas):
            raise NoSePuede("ese cuarto ya no está")
        return self.salas[int(n)]

    def une(self, a, b, **_):
        sa, sb = self._sala(a), self._sala(b)
        if sa is sb:
            raise NoSePuede("elige otro cuarto")
        j = _partes(unary_union([_pol(sa), _pol(sb)]).buffer(7, join_style="mitre").buffer(-7, join_style="mitre"))
        if len(j) != 1:
            raise NoSePuede("esos dos cuartos no se tocan")
        self.forma(sa, j[0].simplify(.4)); self.funde = (sb, sa)

    def quita_cuarto(self, n, **_):
        s = self._sala(n)
        if len(self.salas) < 2:
            raise NoSePuede("es el único cuarto que queda")
        resto = unary_union([_pol(o) for o in self.salas if o is not s]).buffer(11, join_style="mitre")
        per = _partes(self.per.difference(_pol(s).buffer(12, join_style="mitre").difference(resto)).buffer(-1.5).buffer(1.5, join_style="mitre"))
        if len(per) != 1 and sorted(g.area for g in per)[-2] > 900:
            raise NoSePuede("si lo quitas, la casa se parte en dos")
        self.per = Polygon(max(per, key=lambda g: g.area).exterior); self.muro = self.muro.intersection(self.per); self.rehacer = True
        self.huecos = [h for h in self.huecos if self.per.buffer(-1).contains(Point(h["rect"][:2]))]
        i = [x is s for x in self.salas].index(True); self.p["muebles_propuestos"] = [m for m in self.p["muebles_propuestos"] if m["estancia"] != i]; self.funde = (s, None)

    def techo(self, n, metros=None, **_):
        """El techo de un cuarto, en metros. Sin metros: el general de la casa."""
        s = self._sala(n); alturas = dict(self.p.get("alturas_estancias") or {})
        if metros is None:
            alturas.pop(s["id"], None)
        else:
            m = float(metros)
            if not 1.8 <= m <= 6:
                raise NoSePuede("el techo tiene que estar entre 1,8 y 6 metros")
            alturas[s["id"]] = round(m, 2)
        self.p["alturas_estancias"] = alturas

    # ---- y se vuelve a montar
    def _muros_cuartos(self):
        """Las paredes, a trozos según los cuartos que tocan: la que comparten dos llega hasta el techo más alto."""
        ids = {s["id"] for s in self.salas}
        alturas = {k: v for k, v in (self.p.get("alturas_estancias") or {}).items() if k in ids}
        self.p["alturas_estancias"] = alturas
        self.p.pop("muros_cuartos", None); self.p.pop("altas_cuartos", None)
        if not alturas:
            return
        gordo = next((g for g in range(4, 27) if self.muro.buffer(-g / 2).area < .02 * self.muro.area), 26) + 3
        zona = lambda l: unary_union([_pol(s) for s in l]).buffer(gordo, join_style="mitre")
        trozos = [(self.muro, [])]
        for s in self.salas:
            if s["id"] in alturas:
                z = zona([s]); trozos = [q for g, c in trozos for q in ((g.intersection(z), c + [s["id"]]), (g.difference(z), c))]
        normal = zona([s for s in self.salas if s["id"] not in alturas]); salen = []
        for g, c in trozos:
            salen += [(g.intersection(normal), c, True), (g.difference(normal), c, not c)]
        self.p["muros_cuartos"] = [dict(rings=[_anillo(q.exterior), *map(_anillo, q.interiors)], cuartos=c, general=n) for g, c, n in salen for q in _partes(g, .5)]
        self.p["altas_cuartos"] = [dict(rings=[_anillo(q.exterior)], fuera=al.get("fuera"), cuartos=c, general=n) for al in self.p.get("altas") or [] for g, c, n in salen for q in _partes(Polygon(al["rings"][0]).buffer(0).intersection(g), .5)]

    def _altas(self):
        dentro = unary_union([_caja(h["rect"], 22) for h in self.huecos]) if self.huecos else Polygon(); c = list(self.per.exterior.coords); out = [q for q in self.p.get("altas") or [] if not q.get("fuera")]
        for i in range(len(c) - 1):
            t = LineString(c[i:i + 2])
            if t.length < 3:
                continue
            (ax, ay), (bx, by) = t.coords; nx, ny = (by - ay) / t.length, -(bx - ax) / t.length
            if self.per.contains(Point(t.centroid.x + nx * 2, t.centroid.y + ny * 2)):
                nx, ny = -nx, -ny
            out += [dict(rings=[_anillo(g.exterior)], fuera=[round(nx, 3), round(ny, 3)]) for g in _partes(t.buffer(10, cap_style="square").intersection(self.per).difference(dentro), 12)]
        return out

    def monta(self):
        p, viejas = self.p, [x["id"] for x in self.p["elementos"] if x.get("grupo") == "estancias"]
        quitada, por = getattr(self, "funde", (None, None))
        if quitada:
            self.salas = [s for s in self.salas if s is not quitada]
        pols = [_pol(s) for s in self.salas]; ids = [s["id"] for s in self.salas]

        def sala(q, k):                                        # cada cosa, en el cuarto donde está
            punto = Point(q["x"], q["y"]); suya = viejas[q[k]] if 0 <= q[k] < len(viejas) else None; suya = por["id"] if quitada and por and suya == quitada["id"] else suya
            if suya in ids and pols[ids.index(suya)].distance(punto) < 12:
                return ids.index(suya)
            return min(range(len(pols)), key=lambda i: pols[i].distance(punto))
        for l, k in (("luces_propuestas", "estancia"), ("etiquetas", "sala"), ("muebles_propuestos", "estancia")):
            for q in p[l]:
                q[k] = sala(q, k)
                if k == "estancia" and "estanciaId" in q:
                    q["estanciaId"] = ids[q[k]]
        p["walls3d"] = [[_anillo(g.exterior), *map(_anillo, g.interiors)] for g in _partes(self.muro.buffer(0), 8)]
        if self.rehacer:
            p["altas"] = self._altas()
        self._muros_cuartos()
        x0, y0, x1, y1 = self.per.bounds; p["perimetro"] = _anillo(self.per.exterior); p["base"] = [p["perimetro"]]
        p["ancho"], p["alto"] = max(p["ancho"], int(x1) + 20), max(p["alto"], int(y1) + 20)
        p["elementos"] = self.salas + [dict(grupo="estructura", tipo="muro", contorno=w[0], huecos=w[1:], rings=w) for w in p["walls3d"]] + self.huecos + self.otros
        return p


OBRAS = {"techo": _Casa.techo, "pared": _Casa.pared, "borra_pared": _Casa.borra, "hueco": _Casa.hueco, "quita_hueco": _Casa.quita_hueco, "cambia_hueco": _Casa.cambia_hueco, "une_cuartos": _Casa.une, "quita_cuarto": _Casa.quita_cuarto}


def obra(plano: dict, op: dict) -> dict:
    _valido(plano)
    if not isinstance(op, dict) or op.get("que") not in OBRAS:
        raise NoSePuede("no sé hacer esa obra")
    try:
        c = _Casa(plano)
        OBRAS[op["que"]](c, **{k: v for k, v in op.items() if k != "que"})
        return {"ok": True, "plano": _valido(json.loads(json.dumps(c.monta(), default=float)))}
    except NoSePuede:
        raise
    except (TypeError, KeyError, ValueError, IndexError) as exc:
        raise NoSePuede("no ha salido bien, prueba en otro sitio") from exc
