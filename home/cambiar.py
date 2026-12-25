"""Cambiar un aparato por otro sin rehacer la casa.

Se elige la entidad vieja (la del aparato averiado) y la nueva. Si son de dos aparatos con varias entidades
(un PIR: movimiento, pila, luz…), se emparejan también las demás por su tipo. Antes de cambiar se enseña
dónde se usa cada una (panel, autos, scripts, ajustes); al confirmar se hace una copia de seguridad y la
nueva ocupa el sitio de la vieja en todo, con su nombre. La vieja pasa a llamarse «… (viejo)».
"""
from __future__ import annotations

import json

from . import config, dispositivos
from .diagnostico import cambiar_en


def _firma(casa, eid: str) -> tuple:
    a = (casa.estados.get(eid) or {}).get("attributes") or {}
    return eid.split(".", 1)[0], a.get("device_class") or "", a.get("unit_of_measurement") or ""


def _cola(eid: str) -> str:
    return eid.split(".", 1)[1].rsplit("_", 1)[-1]


def emparejar(casa, viejo: str, nuevo: str) -> tuple[list[tuple[str, str]], list[str]]:
    """Pares (vieja, nueva). La elegida va siempre; si son de dos aparatos, las demás por tipo y unidad."""
    if viejo == nuevo:
        raise ValueError("es el mismo")
    for e in (viejo, nuevo):
        if e not in casa.estados:
            raise ValueError(f"«{e}» no existe")
    # De distinto tipo también se deja (la casa manda): la pantalla avisa antes de que lo que mande órdenes puede no valer.
    pares, sin = [(viejo, nuevo)], []
    av, an = dispositivos.aparato_de(casa, viejo), dispositivos.aparato_de(casa, nuevo)
    if av and an and av["id"] != an["id"]:
        libres = [i for i in an["ids"] if i != nuevo]
        for v in av["ids"]:
            if v == viejo:
                continue
            cands = [n for n in libres if _firma(casa, n) == _firma(casa, v)]
            if not any(_firma(casa, v)[1:]):         # no dice qué mide: solo si se llama igual
                cands = [n for n in cands if _cola(n) == _cola(v)]
            if len(cands) > 1:
                cands = [n for n in cands if _cola(n) == _cola(v)] or cands
            if len(cands) == 1:
                pares.append((v, cands[0]))
                libres.remove(cands[0])
            else:
                sin.append(v)
    return pares, sin


def _cambia(o, pares):
    for v, n in pares:
        o = cambiar_en(o, v, n)
    return o


def _integraciones() -> dict:
    try:
        return json.loads((config.DATOS / "integraciones.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def usos(casa, panel, pares) -> dict:
    """Dónde sale cada entidad vieja: cuántas veces en el panel y qué autos, scripts y ajustes la usan."""
    from .integraciones import CATALOGO

    def cuenta(o, eid) -> int:
        return json.dumps(o, ensure_ascii=False).count(f'"{eid}"') if o is not None else 0

    out = []
    autos = getattr(casa, "autos", None)
    integ = _integraciones()
    for v, n in pares:
        u = {"viejo": v, "nuevo": n, "nombre_viejo": casa.vista(v)["nombre"], "nombre_nuevo": casa.vista(n)["nombre"],
             "panel": 0, "autos": [], "scripts": [], "ajustes": []}
        if panel is not None:
            u["panel"] = max(cuenta(panel, v), 1) if _cambia(panel, [(v, n)]) != panel else 0
        if autos:
            u["autos"] = [r["nombre"] for r in autos.reglas.values()
                          if r.get("original") and _cambia(r["original"], [(v, n)]) != r["original"]]
            u["scripts"] = [s["nombre"] for s in autos.scripts.values()
                            if s.get("original") and _cambia(s["original"], [(v, n)]) != s["original"]]
        u["ajustes"] = [(CATALOGO.get(k) or {}).get("nombre", k) for k, d in integ.items()
                        if isinstance(d, dict) and _cambia(d, [(v, n)]) != d]
        out.append(u)
    return {"pares": out}


def hacer(casa, panel, viejo: str, nuevo: str) -> tuple[list[str], object]:
    """Hace el cambio. Devuelve (lo que ha hecho, panel nuevo o None si no cambia)."""
    from . import copias, integraciones

    pares, _ = emparejar(casa, viejo, nuevo)
    copia = copias.hacer("antes_de_cambiar")
    hecho = [f"Copia de seguridad hecha antes de cambiar ({copia['fecha']})"]
    nuevo_panel = None
    if panel is not None:
        p2 = _cambia(panel, pares)
        if p2 != panel:
            nuevo_panel = p2
            hecho.append("Panel cambiado")
    autos = getattr(casa, "autos", None)
    if autos:
        import yaml

        for rid, r in list(autos.reglas.items()):
            if r.get("original") and (cfg := _cambia(r["original"], pares)) != r["original"]:
                try:
                    autos.guardar_texto(rid, yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False))
                    hecho.append(f"Auto «{r['nombre']}» cambiada")
                except ValueError as exc:
                    hecho.append(f"⚠️ Auto «{r['nombre']}»: no la pude cambiar ({exc})")
        for sid, s in list(autos.scripts.items()):
            if s.get("original") and (cfg := _cambia(s["original"], pares)) != s["original"]:
                try:
                    autos.guardar_script(sid, yaml.safe_dump(cfg, allow_unicode=True, sort_keys=False))
                    hecho.append(f"Script «{s['nombre']}» cambiado")
                except ValueError as exc:
                    hecho.append(f"⚠️ Script «{s['nombre']}»: no lo pude cambiar ({exc})")
    integ = _integraciones()
    integ2 = _cambia(integ, pares)
    if integ2 != integ:
        f = integraciones._fichero()
        tmp = f.with_suffix(".tmp")
        tmp.write_text(json.dumps(integ2, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(f)
        hecho.append("Ajustes cambiados (se aplican al reiniciar)")
    # el nuevo se queda el nombre (y el icono propio) del viejo; el viejo pasa a «… (viejo)»
    for v, n in pares:
        propio = casa.renombres.get(v)
        if v == viejo or propio:
            nombre = propio or casa.vista(v)["nombre"]
            casa.renombrar(n, nombre)
            casa.renombrar(v, f"{nombre} (viejo)")
        icono = (casa.ajustes_ent.get(v) or {}).get("icono")
        if icono:
            casa.ajustar(n, icono=icono)
    hecho.append(f"«{casa.vista(nuevo)['nombre']}» ocupa su sitio ({len(pares)} entidad{'es' if len(pares) != 1 else ''})")
    casa.log("CAMBIAR · " + viejo + " → " + nuevo + ": " + "; ".join(hecho[1:]))
    return hecho, nuevo_panel
