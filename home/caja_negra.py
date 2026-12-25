"""Caja negra de la ITV: cada avería en una ficha, con sus pasos y su hora.

Junta lo que IALABHOME ya ve por separado (una orden que no se cumple, un aparato sin comunicación, un dato
congelado, varios aparatos que caen a la vez, un apagón, un arranque) y lo cuenta como una historia:
qué falló, cuándo, a qué afecta (autos, scripts, panel) y si se ha recuperado de verdad.
"""
from __future__ import annotations

import json
import threading
import time

from . import config

ALTA = ("moisture", "smoke", "gas", "carbon_monoxide", "door", "window", "garage_door", "opening", "safety", "tamper")
MEDIA = ("motion", "occupancy", "presence")
PALABRAS_ALTA = ("fuga", "humo", "gas", "agua", "inunda", "puerta", "cerradura", "alarma")


def gravedad(casa, eids: list[str]) -> str:
    """alta: fugas, humo, gas, puertas y cerraduras · media: lo que se manda y el movimiento · baja: el resto."""
    nivel = "baja"
    for e in eids or []:
        st = (getattr(casa, "estados", {}) or {}).get(e) or {}
        clase = str((st.get("attributes") or {}).get("device_class") or "")
        try:
            nombre = str(casa.vista(e)["nombre"]).lower()
        except Exception:  # noqa: BLE001
            nombre = e
        if e.startswith("lock.") or clase in ALTA or any(p in nombre for p in PALABRAS_ALTA):
            return "alta"
        if e.startswith(("light.", "switch.", "cover.", "climate.", "fan.", "valve.")) or clase in MEDIA:
            nivel = "media"
    return nivel


MAX = 150                 # incidentes guardados (los cerrados más viejos se van)
A_LA_VEZ = 3              # tantos aparatos sin comunicación en la misma media hora = caída conjunta
VENTANA = 30 * 60


class CajaNegra:
    def __init__(self, casa) -> None:
        self.casa = casa
        self._cerrojo = threading.Lock()
        self._fichero = config.DATOS / "caja_negra.json"
        try:
            self.incidentes: list[dict] = json.loads(self._fichero.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.incidentes = []
        self.nueva = not self._fichero.exists()

    # --- guardar
    def _guardar(self) -> None:
        cerrados = [i for i in self.incidentes if i.get("fin")]
        if len(self.incidentes) > MAX and cerrados:
            quitar = {id(i) for i in sorted(cerrados, key=lambda i: i["fin"])[: len(self.incidentes) - MAX]}
            self.incidentes = [i for i in self.incidentes if id(i) not in quitar]
        try:
            config.DATOS.mkdir(parents=True, exist_ok=True)
            tmp = self._fichero.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.incidentes, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self._fichero)
        except OSError:
            pass

    def _abierto(self, clave: str) -> dict | None:
        for i in reversed(self.incidentes):
            if i["clave"] == clave and not i.get("fin"):
                return i
        return None

    # --- lo que usan los demás
    def abrir(self, clave: str, tipo: str, titulo: str, eids: list[str] | None = None, paso: str = "",
              estado: str = "mal", ahora: float | None = None) -> dict:
        """Abre un incidente (o devuelve el que ya está abierto con esa clave) y apunta su primer paso."""
        ahora = ahora or time.time()
        with self._cerrojo:
            i = self._abierto(clave)
            if i is None:
                i = {"id": f"{int(ahora * 1000)}", "clave": clave, "tipo": tipo, "titulo": titulo, "inicio": ahora,
                     "fin": None, "eids": list(eids or []), "pasos": []}
                self.incidentes.append(i)
                if paso:
                    i["pasos"].append({"ts": ahora, "texto": paso, "estado": estado})
                self._guardar()
            return i

    def paso(self, clave: str, texto: str, estado: str = "info", ahora: float | None = None) -> bool:
        with self._cerrojo:
            i = self._abierto(clave)
            if i is None:
                return False
            i["pasos"].append({"ts": ahora or time.time(), "texto": texto, "estado": estado})
            self._guardar()
            return True

    def cerrar(self, clave: str, texto: str, ahora: float | None = None) -> bool:
        ahora = ahora or time.time()
        with self._cerrojo:
            i = self._abierto(clave)
            if i is None:
                return False
            i["pasos"].append({"ts": ahora, "texto": texto, "estado": "bien"})
            i["fin"] = ahora
            self._guardar()
            return True

    def borrado(self, clave: str, ahora: float | None = None) -> bool:
        with self._cerrojo:
            i = self._abierto(clave)
            if i is not None:
                i["retirado"] = True
        return self.cerrar(clave, "Borrado de Zigbee y de IALABHOME (no es una avería)", ahora)

    def abierto(self, clave: str) -> bool:
        with self._cerrojo:
            return self._abierto(clave) is not None

    # --- órdenes que no se cumplen (las llama el motor)
    def orden_fallida(self, eid: str, accion: str, camino: str, causa: str, quedo: str, ts_orden: float) -> None:
        n = self.casa.vista(eid)["nombre"]
        clave = "orden:" + eid
        nuevo = not self.abierto(clave)
        self.abrir(clave, "orden", f"«{n}» no hizo caso a una orden", [eid],
                   f"Se le manda «{accion}» por {camino.lower()}" + (f" ({causa})" if causa else ""), "info", ts_orden)
        self.paso(clave, f"No cambió: siguió «{quedo}»" if nuevo else f"Otra vez: «{accion}» y siguió «{quedo}»", "mal")

    def orden_cumplida(self, eid: str, accion: str) -> None:
        clave = "orden:" + eid
        if self.abierto(clave):
            self.cerrar(clave, f"Se recupera: «{accion}» se cumplió")

    # --- lo que ve la ITV (cada 5 min): abre, junta los que caen a la vez y cierra lo que se arregla
    def itv(self, r: dict, ahora: float | None = None) -> None:
        ahora = ahora or time.time()
        presentes = {p["clave"]: p for p in r.get("puntos", []) + r.get("apartados", [])
                     if p.get("grupo") in ("Comunicación", "Aparatos") and p.get("nivel") in ("mal", "aviso")}
        def eids(p) -> list[str]:
            return list(p.get("eids") or ([p["eid"]] if p.get("eid") else []))

        # lo que ya estaba abierto: se completa con sus aparatos y con cuándo se perdió de verdad
        with self._cerrojo:
            for i in self.incidentes:
                p = presentes.get(i["clave"][4:]) if i["tipo"] == "itv" and not i.get("fin") else None
                if p:
                    i["eids"] = i.get("eids") or eids(p)
                    if p.get("desde_ts"):
                        i["perdido"] = p["desde_ts"]
        if self.nueva:
            # la primera vez solo se apunta lo que ya estaba mal, sin juntarlo como si hubiera caído ahora
            self.nueva = False
            for c, p in presentes.items():
                i = self.abrir("itv:" + c, "itv", p["texto"], eids(p),
                               "Ya estaba así cuando se puso la caja negra", "mal", ahora)
                i["perdido"] = p.get("desde_ts")
            self._guardar()
            return
        nuevos = [p for c, p in presentes.items() if not self.abierto("itv:" + c) and not self._en_grupo(c)]
        caidos = [p for p in nuevos if "sin comunicación" in p["texto"]
                  and p.get("desde_ts") and ahora - p["desde_ts"] < VENTANA]
        if len(caidos) >= A_LA_VEZ:
            clave = f"grupo:{int(ahora)}"
            self.abrir(clave, "grupo", f"{len(caidos)} aparatos sin comunicación a la vez", [],
                       "Caen juntos: suele ser el pincho Zigbee, un corte de luz o un repetidor que se ha apagado", "mal", ahora)
            with self._cerrojo:
                g = self._abierto(clave)
                g["miembros"] = [p["clave"] for p in caidos]
                g["pasos"] += [{"ts": p["desde_ts"], "texto": p["texto"], "estado": "mal"} for p in caidos]
                self._guardar()
            nuevos = [p for p in nuevos if p not in caidos]
        for p in nuevos:
            i = self.abrir("itv:" + p["clave"], "itv", p["texto"], eids(p),
                           p["texto"] + (f". {p['como']}" if p.get("como") else ""), "mal", ahora)
            i["perdido"] = p.get("desde_ts")
        self._guardar()
        # lo que ya no sale: recuperado, o retirado si lo marcó «No revisar»
        from . import itv as _itv

        ignorados = _itv._ignorados()
        with self._cerrojo:
            abiertos = [i for i in self.incidentes if not i.get("fin") and i["tipo"] in ("itv", "grupo")]
        for i in abiertos:
            if i["tipo"] == "itv":
                c = i["clave"][4:]
                if c not in presentes:
                    if c in ignorados:
                        with self._cerrojo:
                            i["retirado"] = True
                        self.cerrar(i["clave"], "Retirado: lo marcaste «No revisar» (no es una avería)", ahora)
                    else:
                        self.cerrar(i["clave"], "Se recupera: ya no sale en la ITV", ahora)
            else:
                faltan = [c for c in i.get("miembros", []) if c in presentes]
                vueltos = [c for c in i.get("miembros", []) if c not in presentes and c not in i.get("vueltos", [])]
                if vueltos:
                    with self._cerrojo:
                        i.setdefault("vueltos", []).extend(vueltos)
                    for c in vueltos:
                        self.paso(i["clave"], f"Vuelve: {c.split(':', 1)[-1]}", "bien", ahora)
                if not faltan:
                    self.cerrar(i["clave"], "Se recuperan todos", ahora)

    def _en_grupo(self, clave_itv: str) -> bool:
        with self._cerrojo:
            return any(clave_itv in (i.get("miembros") or []) for i in self.incidentes
                       if not i.get("fin") and i["tipo"] == "grupo")

    # --- para la pantalla
    def lista(self, panel=None) -> list[dict]:
        with self._cerrojo:
            todos = json.loads(json.dumps(self.incidentes))
        orden = {"alta": 0, "media": 1, "baja": 2}
        for i in todos:
            i["afecta"] = afecta(self.casa, i.get("eids") or [], panel)
            i["gravedad"] = gravedad(self.casa, i.get("eids") or []) if i["tipo"] in ("itv", "orden") else ""
            i["pasos"].sort(key=lambda p: p["ts"])
        todos.sort(key=lambda i: (i.get("fin") is not None, orden.get(i["gravedad"], 1) if not i.get("fin") else 0,
                                  -(i.get("fin") or i["inicio"])))
        return todos


def afecta(casa, eids: list[str], panel=None) -> list[str]:
    """Qué autos, scripts y tarjetas del panel usan estos aparatos."""
    out: list[str] = []
    if not eids:
        return out
    autos = getattr(casa, "autos", None)

    def usa(o) -> bool:
        t = json.dumps(o, ensure_ascii=False) if o is not None else ""
        return any(f'"{e}"' in t or f" {e}" in t or f"{e}\n" in t for e in eids)

    if autos:
        out += [f"Auto «{r['nombre']}»" for r in autos.reglas.values() if usa(r.get("original"))]
        out += [f"Script «{s['nombre']}»" for s in autos.scripts.values() if usa(s.get("original"))]
    if panel is not None and usa(panel):
        out.append("El panel")
    return out


ACTUA = ("light.", "switch.", "cover.", "climate.", "fan.", "lock.", "valve.")
NO_VIVO = ("unavailable", "unknown", "None", "")


def diagnostico(casa, desde: float, ahora: float | None = None, estricto: bool = True) -> dict:
    """Cuánto de la casa ha vuelto tras un arranque (o la vuelta de la luz).

    Cuenta los aparatos que se mandan (luces, enchufes, persianas, aires…): en Zigbee, los que han hablado o
    Zigbee2MQTT ha dado por vivos desde «desde»; en lo demás, los que tienen un estado de verdad. Aparte, los
    sensores de gravedad alta (fugas, humo, puertas…) que siguen sin comunicación, y las autos que los usan."""
    from . import itv as _itv

    ahora = ahora or time.time()
    total, bien, faltan = 0, 0, []          # faltan: (nombre, gravedad, eids, ya_antes)
    z = getattr(casa, "zigbee", None)
    de_z: set[str] = set()
    if z is not None and getattr(z, "conectado", False):
        visto = _itv._ultimo_visto_zigbee()
        for a in z.aparatos_zigbee():
            ents = [e for e in a.get("entidades") or [] if not _itv._es_diagnostico(e)]
            de_z.update(a.get("entidades") or [])
            if not ents:
                continue
            g = gravedad(casa, ents)
            manda = any(e.startswith(ACTUA) for e in ents)
            if a.get("disponible") == "offline":
                if manda or g == "alta":
                    ya = (visto.get(a.get("ieee") or "") or 0) < desde - 3600
                    faltan.append((a["nombre"], g, ents, ya))
                if manda:
                    total += 1
                continue
            if not manda:
                continue
            total += 1
            if not estricto or max(z.hablo.get(a["tema"], 0), getattr(z, "confirmado", {}).get(a["tema"], 0)) >= desde - 60:
                bien += 1
            else:
                faltan.append((a["nombre"], g, ents, False))
    for e, f in list((getattr(casa, "fuente", {}) or {}).items()):
        if e in de_z or not e.startswith(ACTUA) or _itv._es_diagnostico(e) or f in ("guardado", "copia", "nada", "ialabhome"):
            continue
        total += 1
        if str((casa.estados.get(e) or {}).get("state")) in NO_VIVO:
            faltan.append((casa.vista(e)["nombre"], gravedad(casa, [e]), [e], False))
        else:
            bien += 1
    pct = round(100 * bien / total) if total else 100
    malos = [e for _, _, ents, _ in faltan for e in ents]
    autos = [a for a in afecta(casa, malos) if not a.startswith("El panel")]
    orden = {"alta": 0, "media": 1, "baja": 2}
    faltan.sort(key=lambda x: (orden.get(x[1], 1), x[3], x[0]))
    nombres = [f"{n} ({g}{', ya estaba así' if ya else ''})" for n, g, _, ya in faltan]
    texto = f"La casa ha recuperado el {pct} % ({bien} de {total} aparatos que se mandan)."
    if nombres:
        texto += " Sigue sin responder: " + ", ".join(nombres[:10]) + ("…" if len(nombres) > 10 else "") + "."
    if autos:
        texto += " Autos que no pueden funcionar: " + ", ".join(autos[:8]) + ("…" if len(autos) > 8 else "") + "."
    return {"pct": pct, "bien": bien, "total": total, "faltan": nombres, "autos": autos, "texto": texto,
            "grave": any(g == "alta" and not ya for _, g, _, ya in faltan)}
